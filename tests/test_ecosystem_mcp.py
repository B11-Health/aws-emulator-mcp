"""Subprocess protocol and tool-allowlist tests for the offline companion."""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
SCRIPT=ROOT/"scripts/ecosystem_mcp.py"

def req(i,method,params=None):
    r={"jsonrpc":"2.0","id":i,"method":method}
    if params is not None:r["params"]=params
    return r

def call(i,name,args=None,modern=False):
    p={"name":name,"arguments":args or {}}
    if modern:p["_meta"]={"io.modelcontextprotocol/protocolVersion":"2026-07-28","io.modelcontextprotocol/clientCapabilities":{}}
    return req(i,"tools/call",p)

class CompanionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        requests=[req(1,"initialize",{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"qa","version":"1"}}),
            {"jsonrpc":"2.0","method":"notifications/initialized"},req(2,"tools/list"),
            call(3,"ecosystem_discover",{"service":"lambda","query":"Invoke","limit":10}),
            call(4,"s3_create_bucket",{"bucket":"not-allowed"}),call(5,"ecosystem_summary",modern=True),
            call(6,"ecosystem_operation",{"service":"events","operation":"TestEventPattern"}),
            call(7,"ecosystem_workloads",{"service":"stepfunctions"}),call(8,"ecosystem_service",{"service":"bedrock"}),
            call(9,"ecosystem_discover",{"limit":101}),call(10,"ecosystem_operation",{"service":"lambda","operation":"invented"}),
            call(11,"aws_sdk_invoke",{"service":"s3","operation":"CreateBucket"}),
            call(30,"architecture_catalog"),
            call(31,"architecture_plan",{"requirements":"gateway_lambda_test,order_persistence,duplicate_rejection"}),
            call(32,"architecture_plan",{"requirements":"gateway_lambda_test,order_persistence,duplicate_rejection","allow_host":True}),
            call(33,"architecture_plan",{"requirements":"gateway_lambda_test,order_persistence","allow_host":True,"target":"production"}),
            call(34,"architecture_plan",{"requirements":"invented"}),
            call(35,"architecture_plan",{"requirements":"order_persistence","allow_host":"true"}),
            call(36,"architecture_plan",{"requirements":"order_validation,order_persistence,duplicate_rejection,invalid_no_write,cfn_order_table,workflow_lambda_task,workflow_dynamodb_task"}),
            call(37,"architecture_plan",{"requirements":"x"*513}),
            call(38,"architecture_plan",{"requirements":"kms_context_crypto"}),
            call(40,"diagnostic_catalog"),
            call(41,"diagnostic_review",{"run_id":"ecosys-3367ad2702014b4e833178f3"},modern=True),
            call(42,"diagnostic_review",{"run_id":"../../private.pem"}),
            call(43,"diagnostic_review",{"run_id":"ecosys-3367ad2702014b4e833178f3","path":"other.json"}),
            call(44,"diagnostic_review",{}),
            call(45,"repair_execute",{"run_id":"ecosys-3367ad2702014b4e833178f3"}),
            call(50,"application_catalog"),
            call(51,"application_evidence",{"application_id":"worker-recovery"},modern=True),
            call(52,"application_assess",{"requirements":"forced_retry_idempotency"}),
            call(53,"application_assess",{"requirements":"forced_retry_idempotency","allow_host":True}),
            call(54,"application_assess",{"requirements":"tenant_scoped_index,iam_authorization","allow_host":True}),
            call(55,"application_assess",{"requirements":"forced_retry_idempotency","allow_host":True,"target":"production"}),
            call(56,"application_evidence",{"application_id":"../../secret.pem"}),
            call(57,"application_assess",{"requirements":"forced_retry_idempotency","allow_host":"true"}),
            call(58,"application_execute",{"application_id":"worker-recovery"}),
            call(59,"application_evidence",{"application_id":"worker-recovery","path":"private.pem"})]
        text="\n".join(map(json.dumps,requests))+'\n{"jsonrpc":"2.0","id":12,"id":13,"method":"tools/list"}\n'
        r=subprocess.run([sys.executable,"-B",str(SCRIPT)],input=text,capture_output=True,text=True,timeout=20,cwd=ROOT)
        if r.returncode:raise RuntimeError(r.stderr)
        cls.rows={x["id"]:x for x in map(json.loads,r.stdout.splitlines())}
    def content(self,i):return json.loads(self.rows[i]["result"]["content"][0]["text"])
    def test_legacy_identity(self):
        self.assertEqual(self.rows[1]["result"]["serverInfo"]["name"],"aws-emulator-ecosystem-registry")
    def test_exact_read_only_allowlist(self):
        tools=self.rows[2]["result"]["tools"]
        self.assertEqual({t["name"] for t in tools},{"development_pattern","development_guide","development_review","ecosystem_summary","ecosystem_discover","ecosystem_service","ecosystem_operation","ecosystem_workloads","architecture_catalog","architecture_plan","diagnostic_catalog","diagnostic_review","application_catalog","application_evidence","application_assess"})
        self.assertTrue(all(t["annotations"]["readOnlyHint"] and not t["annotations"]["destructiveHint"] for t in tools))
    def test_paged_discovery(self):
        self.assertTrue(any(x["operation"]=="Invoke" and x["status"]=="mixed_observations" for x in self.content(3)["results"]))
    def test_execution_tools_rejected(self):
        for i in (4,11):self.assertEqual(self.rows[i]["error"]["code"],-32602)
    def test_modern_summary(self):
        self.assertEqual(self.rows[5]["result"]["resultType"],"complete")
        self.assertEqual(self.content(5)["modeledOperations"],20786)
    def test_mixed_evidence(self):
        self.assertEqual(self.content(6)["status"],"mixed_observations")
    def test_filtered_workloads_and_service(self):
        self.assertEqual(self.content(7)["workloads"][0]["id"],"workflow-execution")
        self.assertEqual(self.content(8)["operationsWithResponse"],1)
    def test_bad_arguments_and_operation(self):
        self.assertEqual(self.rows[9]["error"]["code"],-32602)
        self.assertTrue(self.rows[10]["result"]["isError"])
    def test_architecture_tools(self):
        self.assertIn("order_persistence",self.content(30)["requirements"])
        self.assertEqual(self.content(31)["verdict"],"REQUIRES_HOST_APPROVAL")
        self.assertIsNone(self.content(31)["selectedRecipe"])
        self.assertEqual(self.content(32)["selectedRecipe"],"host_order_persistence")
        self.assertEqual(self.content(33)["verdict"],"PRODUCTION_PARITY_UNVERIFIED")
        self.assertIsNone(self.content(33)["selectedRecipe"])
        self.assertTrue(self.rows[34]["result"]["isError"])
        self.assertEqual(self.rows[35]["error"]["code"],-32602)
        self.assertEqual(self.content(36)["verdict"],"BLOCKED_BY_RECORDED_FAILURE")
        self.assertEqual(self.rows[37]["error"]["code"],-32602)
        self.assertEqual(self.content(38)["verdict"],"REQUIRES_LIFECYCLE_REVIEW")
    def test_diagnostic_advisory_tools(self):
        cat=self.content(40)
        self.assertEqual(len(cat["cases"]),3)
        self.assertEqual(cat["syntheticCoverage"]["holdDecisions"],40957)
        report=self.content(41)
        self.assertEqual([x["decision"] for x in report["decisions"]],["HEALTHY","REPAIR","HEALTHY"])
        self.assertEqual(report["repairAuthority"],"NONE")
        self.assertEqual(report["currentHealth"],"NOT_CHECKED")
        self.assertEqual(report["signatureVerification"],"NOT_CHECKED")
        self.assertEqual(report["ledgerAcceptance"],"NOT_CHECKED")
        self.assertTrue(self.rows[42]["result"]["isError"])
        for i in (43,44,45):self.assertEqual(self.rows[i]["error"]["code"],-32602)
    def test_business_application_tools(self):
        cat=self.content(50)
        self.assertEqual(len(cat["applications"]),5)
        self.assertEqual(len(cat["requirements"]),24)
        e=self.content(51)
        self.assertEqual(e["claimEvidence"]["forced_retry_idempotency"]["effect-after-retry"],1)
        self.assertEqual(e["defectCounterexamples"],[{"assertion":"effect-after-retry","expected":1,"observed":2}])
        self.assertEqual(e["executionAuthority"],"NONE")
        self.assertEqual(self.content(52)["verdict"],"REQUIRES_HOST_APPROVAL")
        self.assertEqual(self.content(53)["selectedApplication"],"worker-recovery")
        self.assertEqual(self.content(54)["verdict"],"NO_SINGLE_APPLICATION")
        self.assertEqual(self.content(55)["verdict"],"PRODUCTION_PARITY_UNVERIFIED")
        self.assertIsNone(self.content(55)["selectedApplication"])
        self.assertTrue(self.rows[56]["result"]["isError"])
        for i in (57,58,59):self.assertEqual(self.rows[i]["error"]["code"],-32602)
    def test_duplicate_json_rejected(self):
        self.assertEqual(self.rows[None]["error"]["code"],-32700)

    def test_malformed_unicode_and_nonfinite_inputs_do_not_kill_process(self):
        messages=[
            json.dumps(call(20,"ecosystem_service",{"service":chr(0xd800)})),
            '{"jsonrpc":"2.0","id":21,"method":"ping","params":{"ignored":1e9999}}',
            json.dumps(call(22,"ecosystem_discover",{"query":"", "limit":1})),
            json.dumps(call(23,"ecosystem_discover",{"query":chr(0x732b), "limit":1})),
            json.dumps(call(24,"ecosystem_service",{"service":"x"*129})),
            json.dumps(req(25,"ping"))]
        r=subprocess.run([sys.executable,"-B",str(SCRIPT)],input=("\n".join(messages)+"\n").encode(),capture_output=True,timeout=20,cwd=ROOT,env=dict(os.environ,PYTHONIOENCODING="cp1252"))
        self.assertEqual(r.returncode,0,r.stderr)
        rows=[json.loads(line) for line in r.stdout.decode("utf-8").splitlines()]
        self.assertEqual(len(rows),6)
        self.assertEqual([x["error"]["code"] for x in rows[:2]],[-32700,-32700])
        self.assertFalse(rows[2]["result"]["isError"])
        self.assertEqual(json.loads(rows[3]["result"]["content"][0]["text"])["query"],chr(0x732b))
        self.assertEqual(rows[4]["error"]["code"],-32602)
        self.assertEqual(rows[5]["id"],25)

if __name__=="__main__":
    unittest.main()

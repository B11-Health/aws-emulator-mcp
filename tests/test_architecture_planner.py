"""Offline planner and archived adapter mutation tests."""
import copy
from pathlib import Path
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import ecosystem_registry as e
import architecture_planner as p
import adaptive_registry as a
import verify_app_evidence as safe

class PlannerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reg=e.build()
        cls.requirements="gateway_lambda_test,order_persistence,duplicate_rejection"
    def plan(self,requirements=None,**kw):
        return p.plan(self.reg,self.requirements if requirements is None else requirements,**kw)
    def test_host_is_not_implicitly_allowed(self):
        d=self.plan()
        self.assertEqual(d["verdict"],"REQUIRES_HOST_APPROVAL")
        self.assertIsNone(d["selectedRecipe"])
        self.assertEqual(d["candidates"][0]["mode"],"host_mediated")
        self.assertFalse(d["candidates"][0]["hostAllowed"])
        self.assertTrue(any(x["status"]=="BLOCKED_BY_RECORDED_FAILURE" for x in d["candidates"]))
    def test_host_opt_in_selects_exact_recipe(self):
        d=self.plan(allow_host=True)
        self.assertEqual(d["selectedRecipe"],"host_order_persistence")
        self.assertEqual(d["unmetLocalRequirements"],[])
        self.assertEqual(d["candidates"][0]["evidence"]["assertions"],31)
    def test_production_never_selected(self):
        d=self.plan(allow_host=True,target="production")
        self.assertIsNone(d["selectedRecipe"])
        self.assertEqual(d["verdict"],"PRODUCTION_PARITY_UNVERIFIED")
        self.assertEqual(d["localCandidate"],"host_order_persistence")
        self.assertIn("production_parity",[x["requirement"] for x in d["nextTests"]])
    def test_no_silent_composition(self):
        d=self.plan("event_filter_delivery,order_persistence",allow_host=True)
        self.assertEqual(d["verdict"],"NO_SINGLE_RECIPE")
        self.assertIsNone(d["selectedRecipe"])
        self.assertTrue(all(x["missing"] for x in d["candidates"]))
    def test_native_transport_requirement_not_replaced(self):
        d=self.plan("order_persistence,lambda_direct_tls",allow_host=True)
        self.assertEqual(d["verdict"],"BLOCKED_BY_RECORDED_FAILURE")
        self.assertIsNone(d["selectedRecipe"])
    def test_workflow_failure(self):
        d=self.plan("workflow_lambda_task")
        self.assertEqual(d["verdict"],"BLOCKED_BY_RECORDED_FAILURE")
        self.assertTrue(d["candidates"][0]["blockers"])
    def test_catalog_is_not_inference(self):
        d=self.plan("bedrock_inference")
        self.assertEqual(d["verdict"],"REQUIRES_TESTING")
        self.assertIsNone(d["selectedRecipe"])
    def test_deployed_stage_not_inferred(self):
        self.assertEqual(self.plan("gateway_lambda_test,public_http_stage")["verdict"],"NO_SINGLE_RECIPE")
    def test_recovery_and_concurrency_not_inferred(self):
        for req in ("crash_recovery","concurrent_orders","iam_enforcement"):
            d=self.plan("order_persistence,"+req,allow_host=True)
            self.assertIsNone(d["selectedRecipe"])
    def test_known_narrow_contracts(self):
        for req,recipe in (("event_filter_delivery","event_approval"),("workflow_choice","simple_workflow"),("gateway_lambda_test","gateway_order_compute")):
            self.assertEqual(self.plan(req)["selectedRecipe"],recipe)
    def test_all_advertised_recipe_requirements_representable(self):
        for recipe in p.RECIPES:
            req=",".join(recipe["capabilities"])
            d=self.plan(req,allow_host=True)
            self.assertIn(recipe["id"],[x["id"] for x in d["candidates"] if not x["missing"]])
    def test_domain_capability_gates(self):
        for req,recipe in (("secret_version_lifecycle","secret_versioning"),("vpc_config_lifecycle","vpc_configuration"),("container_control_plane","container_configuration")):
            self.assertEqual(self.plan(req)["selectedRecipe"],recipe)
        self.assertEqual(self.plan("kms_context_crypto")["verdict"],"REQUIRES_LIFECYCLE_REVIEW")
        self.assertIsNone(self.plan("kms_context_crypto")["selectedRecipe"])
        self.assertIsNone(self.plan("container_control_plane,container_execution")["selectedRecipe"])
        self.assertIsNone(self.plan("secret_version_lifecycle,kms_context_crypto")["selectedRecipe"])
        self.assertIsNone(self.plan("vpc_config_lifecycle,iam_enforcement")["selectedRecipe"])
        self.assertIsNone(self.plan("secret_version_lifecycle",target="production")["selectedRecipe"])
    def test_analytics_constraints(self):
        self.assertEqual(self.plan("stream_ordered_readback")["selectedRecipe"],"kinesis_stream")
        self.assertEqual(self.plan("stream_lake_sql,local_sql_rollback")["verdict"],"REQUIRES_HOST_APPROVAL")
        self.assertEqual(self.plan("stream_lake_sql,local_sql_rollback",allow_host=True)["selectedRecipe"],"host_lake_analytics")
        self.assertEqual(self.plan("athena_sql_execution",allow_host=True)["verdict"],"BLOCKED_BY_RECORDED_FAILURE")
        self.assertIsNone(self.plan("stream_lake_sql,athena_sql_execution",allow_host=True)["selectedRecipe"])
        self.assertIsNone(self.plan("stream_lake_sql,relational_transaction",allow_host=True)["selectedRecipe"])
        self.assertIsNone(self.plan("stream_lake_sql",allow_host=True,target="production")["selectedRecipe"])

    def test_full_workload_binding(self):
        reg=copy.deepcopy(self.reg)
        w=next(x for x in reg["workloads"] if x["id"]=="host_order_adapter")
        w.update(services=[],evidenceKind="invented",limits="no durable write tested")
        with self.assertRaisesRegex(p.InvalidPlan,"full evidence binding mismatch"):
            p.plan(reg,"order_persistence",True)

    def test_input_rejection(self):
        for req in ("","unknown","order_persistence,order_persistence","order_persistence,","x"*513,True,[]):
            with self.assertRaises(p.InvalidPlan):self.plan(req if req is not None else "")
        for kw in ({"allow_host":1},{"target":"staging"}):
            with self.assertRaises(p.InvalidPlan):self.plan(**kw)
    def test_evidence_identity_required(self):
        reg=copy.deepcopy(self.reg)
        next(w for w in reg["workloads"] if w["id"]=="host_order_adapter")["report"]="wrong.json"
        with self.assertRaisesRegex(p.InvalidPlan,"binding mismatch"):
            p.plan(reg,self.requirements,True)
    def test_missing_blocker_cannot_promote(self):
        reg=copy.deepcopy(self.reg);reg["caveats"]=[]
        with self.assertRaisesRegex(p.InvalidPlan,"missing recorded blocker"):
            p.plan(reg,self.requirements,True)
    def test_mutated_adapter_record_rejected(self):
        doc=safe.parse_json((ROOT/"examples/adaptive-lab"/a.REPORT).read_bytes())
        source=(ROOT/"examples/serverless-lab/compute_handler.py").read_bytes()
        row=next(x for x in doc["cases"][0]["checks"] if x["name"]=="final exact state")
        row["expected"]=row["observed"]=[]
        with self.assertRaisesRegex(a.InvalidAdaptiveEvidence,"assertion mismatch"):a.validate(doc,source)
    def test_trace_order_required(self):
        doc=safe.parse_json((ROOT/"examples/adaptive-lab"/a.REPORT).read_bytes())
        source=(ROOT/"examples/serverless-lab/compute_handler.py").read_bytes()
        doc["calls"].reverse()
        with self.assertRaisesRegex(a.InvalidAdaptiveEvidence,"ordered trace mismatch"):a.validate(doc,source)

if __name__=="__main__":unittest.main()

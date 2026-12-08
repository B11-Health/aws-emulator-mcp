"""Offline consistency, coverage classification and mutation regressions."""
import copy
import importlib.util
import json
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import ecosystem_registry as registry

class EcosystemTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.reg=registry.build()
        cls.services,cls.docs,cls.files=registry.load(registry.ROOT)

    def test_catalog_counts(self):
        r=registry.summary(self.reg)
        self.assertEqual((r["modeledServices"],r["modeledOperations"]),(456,20786))
        self.assertEqual((r["operationsWithRecordedCalls"],r["operationsWithResponse"],r["servicesWithResponse"]),(142,122,22))
        self.assertEqual(r["unprobedOperations"],20644)
        self.assertEqual(r["productionParity"],"UNVERIFIED")

    def test_review_calls_are_not_unprobed_or_promoted(self):
        r=registry.summary(self.reg)
        self.assertEqual(r["operationsWithPrimaryTrace"],126)
        self.assertEqual(r["operationsWithReviewAttempts"],52)
        self.assertEqual(r["reviewCallRecords"],282)
        op=registry.operation(self.reg,"stepfunctions","StartExecution")
        self.assertEqual(op["status"],"observed_in_review")
        self.assertEqual(op["counts"],{})
        self.assertEqual(op["reviewCounts"]["responded"],3)
        self.assertTrue(all(x["promotionEligible"] is False and x["runServiceExecution"]=="WORKFLOW_FAILURE_RECORDED" for x in op["reviewObservations"]))
        self.assertTrue(all(x["httpStatus"]==200 and x["runBusinessInvariant"]=="NOT_ESTABLISHED" for x in op["reviewObservations"]))
        invoke=registry.operation(self.reg,"lambda","Invoke")
        self.assertTrue(any(x["runServiceExecution"]=="FUNCTION_ERROR_RECORDED" for x in invoke["reviewObservations"]))

    def test_workloads_and_scopes(self):
        rows={r["id"]:r for r in self.reg["workloads"]}
        self.assertEqual(len(rows),19)
        self.assertEqual(rows["eventbridge_routing"]["tier"],"cross_service")
        self.assertEqual((rows["eventbridge_routing"]["assertions"],rows["eventbridge_routing"]["cleanupChecks"]),(9,4))
        self.assertEqual(rows["workflow-execution"]["tier"],"workflow_runtime")
        self.assertEqual(rows["workflow-execution"]["evidenceKind"],"recorded_boolean_checks")

    def test_lambda_invoke_has_scoped_evidence(self):
        self.assertEqual(registry.operation(self.reg,"lambda","Invoke")["status"],"mixed_observations")
        self.assertEqual(registry.operation(self.reg,"lambda","InvokeAsync")["status"],"modeled_unprobed")
        self.assertEqual(next(x for x in self.reg["workloads"] if x["id"]=="lambda_compute")["tier"],"compute_runtime")

    def test_bedrock_catalog_does_not_prove_inference(self):
        self.assertEqual(registry.operation(self.reg,"bedrock","ListFoundationModels")["status"],"observed_response")
        self.assertEqual(registry.operation(self.reg,"bedrock-runtime","InvokeModel")["status"],"modeled_unprobed")

    def test_timestamp_limitation_preserved(self):
        r=registry.operation(self.reg,"events","TestEventPattern")
        self.assertEqual(r["status"],"mixed_observations")
        self.assertGreater(r["counts"]["api_error"],0)
        self.assertIn("+00:00",r["caveats"][0]["detail"])

    def test_ordinary_api_error_not_unsupported(self):
        r=registry.operation(self.reg,"ssm","GetParameter")
        self.assertEqual(r["status"],"mixed_observations")
        self.assertNotIn("unsupported",r["counts"])

    def test_failed_runs_preserved(self):
        history=self.reg["history"]
        self.assertTrue(any(r["status"]=="blocked" for r in history))
        self.assertTrue(any(r["status"]=="review" for r in history))
        self.assertIn("cleanup",self.reg["caveats"][1]["detail"])

    def test_discovery_paging(self):
        first=registry.discover(self.reg,limit=100)
        self.assertEqual(first["totalMatches"],456)
        self.assertEqual(first["nextOffset"],100)
        second=registry.discover(self.reg,offset=100,limit=100)
        self.assertFalse(set(x["id"] for x in first["results"]) & set(x["id"] for x in second["results"]))
        self.assertIsNone(registry.discover(self.reg,offset=450,limit=100)["nextOffset"])
        self.assertEqual(registry.discover(self.reg,"lambda","invoke")["totalMatches"],len([x for x in self.services["lambda"]["operations"] if "invoke" in x.lower()]))

    def test_invalid_pagination_and_service(self):
        for args in (dict(limit=101),dict(offset=-1),dict(limit=True),dict(service="not-a-service")):
            with self.assertRaises(registry.RegistryError):
                registry.discover(self.reg,**args)

    def test_tampered_archive_fails(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"archive";shutil.copytree(registry.ROOT,p)
            f=p/registry.ROUTE;f.write_bytes(f.read_bytes()+b" ")
            with self.assertRaisesRegex(registry.RegistryError,"archive digest mismatch"):
                registry.build(p)

    def test_changed_manifest_fails(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"archive";shutil.copytree(registry.ROOT,p)
            f=p/"manifest.json";f.write_bytes(f.read_bytes()+b" ")
            with self.assertRaisesRegex(registry.RegistryError,"snapshot manifest digest mismatch"):
                registry.build(p)

    def test_unlisted_report_fails(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"archive";shutil.copytree(registry.ROOT,p)
            (p/"routing/evidence/unlisted.json").write_text("{}")
            with self.assertRaisesRegex(registry.RegistryError,"unlisted or missing report"):
                registry.build(p)

    def test_rewritten_expected_and_observed_not_accepted(self):
        docs=copy.deepcopy(self.docs)
        row=docs[registry.ROUTE]["cases"][0]["checks"][-1]
        row.update(expected=[],observed=[])
        with self.assertRaisesRegex(registry.RegistryError,"assertion mismatch"):
            registry.verified_workloads(docs,self.files)

    def test_boolean_cannot_replace_integer(self):
        docs=copy.deepcopy(self.docs)
        row=next(x for x in docs[registry.ROUTE]["cases"][0]["checks"] if x["name"]=="target registration accepted")
        row.update(expected=False,observed=False)
        with self.assertRaisesRegex(registry.RegistryError,"assertion mismatch"):
            registry.verified_workloads(docs,self.files)

    def test_failed_case_cannot_be_promoted(self):
        docs=copy.deepcopy(self.docs);docs[registry.ROUTE]["cases"][0]["behavior"]="failed"
        with self.assertRaisesRegex(registry.RegistryError,"case did not pass"):
            registry.verified_workloads(docs,self.files)

    def test_missing_cleanup_fails(self):
        docs=copy.deepcopy(self.docs);docs[registry.ROUTE]["cases"][0]["cleanup"].pop()
        with self.assertRaisesRegex(registry.RegistryError,"cleanup scope mismatch"):
            registry.verified_workloads(docs,self.files)

    def test_observer_wrong_report_hash_fails(self):
        docs=copy.deepcopy(self.docs);docs[registry.OBSERVER]["observations"][0]["reportSha256"]="0"*64
        with self.assertRaisesRegex(registry.RegistryError,"observer report hash mismatch"):
            registry.verified_workloads(docs,self.files)

    def test_200_required_for_success_label(self):
        docs=copy.deepcopy(self.docs);docs[registry.NATIVE]["results"][0]["httpStatus"]=400
        with patch.object(registry,"load",return_value=(self.services,docs,self.files)):
            with self.assertRaisesRegex(registry.RegistryError,"invalid successful HTTP"):
                registry.build()

    def test_missing_frozen_trace_rejected(self):
        docs=copy.deepcopy(self.docs);docs[registry.ROUTE]["calls"]=[]
        with patch.object(registry,"load",return_value=(self.services,docs,self.files)):
            with self.assertRaisesRegex(registry.RegistryError,"frozen trace mismatch"):
                registry.build()

    def test_invented_operation_rejected(self):
        docs=copy.deepcopy(self.docs)
        docs[registry.FINAL]["calls"].append({"case":"invented","phase":"positive","service":"lambda","operation":"Invoke","http":200,"result":"responded"})
        with patch.object(registry,"load",return_value=(self.services,docs,self.files)):
            with self.assertRaisesRegex(registry.RegistryError,"frozen trace mismatch"):
                registry.build()

    def test_observer_requires_both_runs(self):
        docs=copy.deepcopy(self.docs)
        docs[registry.OBSERVER]["observations"][0]=copy.deepcopy(docs[registry.OBSERVER]["observations"][1])
        with self.assertRaisesRegex(registry.RegistryError,"observer coverage mismatch"):
            registry.verified_workloads(docs,self.files)

    def test_contradictory_native_case_rejected(self):
        docs=copy.deepcopy(self.docs);docs[registry.STATEFUL]["cases"][-1]["error"]="execution failed"
        with self.assertRaisesRegex(registry.RegistryError,"native case failed"):
            registry.verified_workloads(docs,self.files)

    def test_duplicate_probe_rejected(self):
        docs=copy.deepcopy(self.docs);docs[registry.NATIVE]["results"][0]=copy.deepcopy(docs[registry.NATIVE]["results"][1])
        with patch.object(registry,"load",return_value=(self.services,docs,self.files)):
            with self.assertRaisesRegex(registry.RegistryError,"probe count or identity"):
                registry.build()

    def test_diagnostic_input_matrix_rejected(self):
        docs=copy.deepcopy(self.docs)
        for sample in docs[registry.PATTERN]["samples"]:sample["time"]="2026-12-08T09:00:00Z"
        with patch.object(registry,"load",return_value=(self.services,docs,self.files)):
            with self.assertRaisesRegex(registry.RegistryError,"timestamp input matrix"):
                registry.build()

if __name__=="__main__":
    unittest.main()

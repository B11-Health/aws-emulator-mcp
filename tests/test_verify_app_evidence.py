"""Mutation tests for the offline evidence gate."""
import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location("gate",ROOT/"scripts/verify_app_evidence.py")
gate=importlib.util.module_from_spec(spec)
spec.loader.exec_module(gate)

class EvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.evidence=Path(self.temp.name)/"evidence"
        shutil.copytree(ROOT/"examples/app-benchmark/evidence",self.evidence)

    def edit(self,filename,fn):
        p=self.evidence/filename
        r=json.loads(p.read_text(encoding="utf-8"))
        fn(r)
        p.write_text(json.dumps(r),encoding="utf-8")

    def fails(self):
        with self.assertRaises(gate.InvalidEvidence):
            gate.verify_bundle(ROOT,self.evidence)

    def test_recorded_bundle(self):
        r=gate.verify_bundle(ROOT,self.evidence)
        self.assertEqual((r["positiveAssertions"],r["detectedViolations"],r["cleanupChecks"]),(21,10,12))
        self.assertEqual(r["executionAuthenticity"],"UNVERIFIED")

    def test_rewritten_invariant(self):
        self.edit("logistics-final.json",lambda r:r["cases"][0]["positive"]["assertions"][3].update(expected=2,observed=2))
        self.fails()

    def test_wrong_failure_mode(self):
        self.edit("crash-after-commit.json",lambda r:r["negative"]["assertions"][6].update(observed=3))
        self.fails()

    def test_forged_pass_flag(self):
        self.edit("saas-documents-final.json",lambda r:r["cases"][0]["negative"]["assertions"][0].update(passed=True))
        self.fails()

    def test_missing_assertion(self):
        self.edit("crash-after-commit.json",lambda r:r["positive"]["assertions"].pop())
        self.fails()

    def test_boolean_is_not_integer(self):
        self.edit("crash-after-commit.json",lambda r:r["positive"]["assertions"][6].update(observed=True))
        self.fails()

    def test_missing_null_observation(self):
        self.edit("crash-after-commit.json",lambda r:r["positive"]["assertions"][0].update(observedPresent=False))
        self.fails()

    def test_cleanup_not_true(self):
        self.edit("saas-documents-final.json",lambda r:r["cases"][0]["positive"]["cleanup"].update(bucketAbsent=1))
        self.fails()

    def test_missing_source(self):
        self.edit("crash-after-commit.json",lambda r:r["source"].pop("scripts/app_recovery.py"))
        self.fails()

    def test_wrong_source_hash(self):
        self.edit("crash-after-commit.json",lambda r:r["source"].update({"scripts/app_recovery.py":"0"*64}))
        self.fails()

    def test_claimed_aws_parity(self):
        self.edit("crash-after-commit.json",lambda r:r.update(productionParity="VERIFIED"))
        self.fails()

    def test_duplicate_run_id(self):
        previous=json.loads((self.evidence/"logistics-final.json").read_text(encoding="utf-8"))["runId"]
        self.edit("crash-after-commit.json",lambda r:r.update(runId=previous))
        self.fails()

    def test_duplicate_json_key(self):
        p=self.evidence/"logistics-final.json"
        p.write_text('{"status":"FAIL",'+p.read_text(encoding="utf-8").lstrip()[1:],encoding="utf-8")
        self.fails()

    def test_missing_report(self):
        (self.evidence/"crash-after-commit.json").unlink()
        self.fails()

    def test_namespace_mismatch(self):
        self.edit("crash-after-commit.json",lambda r:r["negative"].update(resourcePrefix="mcp-recovery-"+"f"*20+"-bad"))
        self.fails()

if __name__=="__main__":
    unittest.main()

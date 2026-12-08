"""Mutation tests for the offline evidence gate."""
import importlib.util
import json
import shutil
import tempfile
import time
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
        self.assertEqual(gate.verify_bundle(ROOT,self.evidence)["status"],"PASS")

    def edit(self,filename,fn):
        p=self.evidence/filename
        r=json.loads(p.read_text(encoding="utf-8"))
        fn(r)
        p.write_text(json.dumps(r),encoding="utf-8")

    def fails(self,reason):
        with self.assertRaisesRegex(gate.InvalidEvidence,reason):
            gate.verify_bundle(ROOT,self.evidence)

    def test_recorded_bundle(self):
        r=gate.verify_bundle(ROOT,self.evidence)
        self.assertEqual((r["positiveAssertions"],r["detectedViolations"],r["cleanupChecks"]),(21,10,12))
        self.assertEqual(r["executionAuthenticity"],"UNVERIFIED")

    def test_rewritten_invariant(self):
        self.edit("logistics-final.json",lambda r:r["cases"][0]["positive"]["assertions"][3].update(expected=2,observed=2))
        self.fails('changed invariant: deliveries')

    def test_wrong_failure_mode(self):
        self.edit("crash-after-commit.json",lambda r:r["negative"]["assertions"][6].update(observed=3))
        self.fails('unexpected observation: effect-after-retry')

    def test_forged_pass_flag(self):
        self.edit("saas-documents-final.json",lambda r:r["cases"][0]["negative"]["assertions"][0].update(passed=True))
        self.fails('pass flag mismatch: tenant-a-read')

    def test_missing_assertion(self):
        self.edit("crash-after-commit.json",lambda r:r["positive"]["assertions"].pop())
        self.fails('assertion coverage mismatch')

    def test_boolean_is_not_integer(self):
        self.edit("crash-after-commit.json",lambda r:r["positive"]["assertions"][6].update(observed=True))
        self.fails('unexpected observation: effect-after-retry')

    def test_missing_null_observation(self):
        self.edit("crash-after-commit.json",lambda r:r["positive"]["assertions"][0].update(observedPresent=False))
        self.fails('missing observation: initial-effect')

    def test_cleanup_not_true(self):
        self.edit("saas-documents-final.json",lambda r:r["cases"][0]["positive"]["cleanup"].update(bucketAbsent=1))
        self.fails('cleanup not verified')

    def test_missing_source(self):
        self.edit("crash-after-commit.json",lambda r:r["source"].pop("scripts/app_recovery.py"))
        self.fails('source file coverage fields mismatch')

    def test_wrong_source_hash(self):
        self.edit("crash-after-commit.json",lambda r:r["source"].update({"scripts/app_recovery.py":"0"*64}))
        self.fails('source mismatch: scripts/app_recovery.py')

    def test_claimed_aws_parity(self):
        self.edit("crash-after-commit.json",lambda r:r.update(productionParity="VERIFIED"))
        self.fails('unsupported claim')

    def test_duplicate_run_id(self):
        previous=json.loads((self.evidence/"logistics-final.json").read_text(encoding="utf-8"))["runId"]
        self.edit("crash-after-commit.json",lambda r:r.update(runId=previous))
        self.fails('invalid or repeated run ID')

    def test_duplicate_json_key(self):
        p=self.evidence/"logistics-final.json"
        p.write_text('{"status":"FAIL",'+p.read_text(encoding="utf-8").lstrip()[1:],encoding="utf-8")
        self.fails('duplicate JSON key: status')

    def test_missing_report(self):
        (self.evidence/"crash-after-commit.json").unlink()
        self.fails('crash-after-commit.json:.*No such file')

    def test_namespace_mismatch(self):
        self.edit("crash-after-commit.json",lambda r:r["negative"].update(resourcePrefix="mcp-recovery-"+"f"*20+"-bad"))
        self.fails('namespace mismatch or replay')

    def test_missing_capability_declaration(self):
        self.edit("logistics-final.json",lambda r:r["cases"][0].pop("requires"))
        self.fails("case fields mismatch")

    def test_changed_capability_declaration(self):
        self.edit("logistics-final.json",lambda r:r["cases"][0].update(requires=["IAM.FullProductionAccess"]))
        self.fails("capability declaration mismatch")

    def test_contradictory_authenticity_claim(self):
        self.edit("crash-after-commit.json",lambda r:r.update(executionAuthenticity="VERIFIED"))
        self.fails("report fields mismatch")

    def test_contradictory_observation_presence(self):
        self.edit("saas-documents-final.json",lambda r:r["cases"][0]["positive"]["assertions"][6].update(observedPresent=False))
        self.fails("assertion fields mismatch")

    def test_contradictory_cleanup_error(self):
        self.edit("crash-after-commit.json",lambda r:r["positive"].update(cleanupError="table exists"))
        self.fails("control fields mismatch")

    def test_future_timestamps(self):
        self.edit("crash-after-commit.json",lambda r:r.update(startedUnix=int(time.time())+3600,finishedUnix=int(time.time())+3601))
        self.fails("future timestamp")

    def test_invalid_versions(self):
        self.edit("crash-after-commit.json",lambda r:r["sdk"].update(boto3="bogus"))
        self.fails("invalid SDK version")

    def test_duplicate_assertion(self):
        self.edit("crash-after-commit.json",lambda r:r["positive"]["assertions"].append(r["positive"]["assertions"][0].copy()))
        self.fails("assertion coverage mismatch")

if __name__=="__main__":
    unittest.main()

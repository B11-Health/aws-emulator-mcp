"""Offline analytics evidence and promotion regressions."""
import copy
from pathlib import Path
import shutil
import tempfile
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import analytics_registry as a
import ecosystem_registry as e
import verify_app_evidence as safe

class AnalyticsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root=ROOT/"examples/analytics-lab"
        cls.helper=(ROOT/"examples/ecosystem/astra/tools/native_contracts.py").read_bytes()
        cls.runner=(ROOT/"examples/infrastructure-lab/isolated_lab.py").read_bytes()
        cls.reg=e.build()
    def test_archive_results(self):
        w,r,c=a.load(self.root,self.helper,self.runner)
        self.assertEqual(len(r),5)
        self.assertEqual({x["id"] for x in w},{"host_analytics","stream_readback"})
        self.assertEqual(sum(x["assertions"] for x in w),30)
        self.assertEqual(sum(x["cleanupChecks"] for x in w),6)
        self.assertEqual(len(c),2)
    def test_athena_failed_attempts_not_promoted(self):
        op=e.operation(self.reg,"athena","StartQueryExecution")
        self.assertEqual(op["status"],"observed_in_review")
        self.assertEqual(op["counts"],{})
        self.assertEqual(op["reviewCounts"],{"api_error":2})
        self.assertTrue(all(x["errorCode"]=="SerializationException" and x["promotionEligible"] is False for x in op["reviewObservations"]))
        self.assertEqual(e.operation(self.reg,"athena","GetQueryResults")["status"],"modeled_unprobed")
    def test_sqlite_not_native_relational(self):
        row=next(x for x in self.reg["workloads"] if x["id"]=="host_analytics")
        self.assertEqual(row["tier"],"host_mediated_cross_service")
        self.assertEqual(row["services"],["kinesis","s3","glue"])
        self.assertIn("Not Athena, RDS",row["limits"])
    def test_every_report_mutation_fails(self):
        for run,(_,source,_,_) in a.RUNS.items():
            d=safe.parse_json((self.root/"evidence"/(run+".json")).read_bytes())
            src=(self.root/source).read_bytes()
            a.validate(d,run,self.helper,self.runner,src)
            for key,value in (("result","invented"),("calls",[]),("sdk","wrong")):
                changed=copy.deepcopy(d);changed[key]=value
                with self.assertRaisesRegex(a.InvalidAnalyticsEvidence,"content mismatch"):
                    a.validate(changed,run,self.helper,self.runner,src)
    def test_tampered_input_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest=Path(tmp)/"archive";shutil.copytree(self.root,dest)
            f=dest/"host_analytics.py";f.write_bytes(f.read_bytes()+b" ")
            with self.assertRaisesRegex(a.InvalidAnalyticsEvidence,"archive digest mismatch"):
                a.load(dest,self.helper,self.runner)
    def test_wrong_source_binding(self):
        with self.assertRaisesRegex(a.InvalidAnalyticsEvidence,"source binding"):
            a.load(self.root,self.helper+b" ",self.runner)
    def test_blocked_run_has_no_promoted_evidence(self):
        row=next(x for x in self.reg["history"] if x["run"]=="ecosys-b5565ff6912a4f9cb832dd5a")
        self.assertEqual(row["status"],"blocked")
        self.assertEqual(row["cases"],[])
        self.assertEqual(row["error"],"NameError")
        self.assertTrue(row["teardown"]["ownedEmulatorExited"])
    def test_unlisted_report_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest=Path(tmp)/"archive";shutil.copytree(self.root,dest)
            (dest/"evidence"/"unlisted.json").write_text("{}")
            with self.assertRaisesRegex(a.InvalidAnalyticsEvidence,"report set"):
                a.load(dest,self.helper,self.runner)
if __name__=="__main__":unittest.main()

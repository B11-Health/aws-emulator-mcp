"""Offline mutation checks for separate-process observation evidence."""
import copy,json,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import verify_live_observation as v
REPORTS={
 "ecosys-f25847a1b28d4f8a8a150dad":"fd7205ca75d75d7e136c1ed48df598a1",
 "ecosys-ed573a8f10d6411ebf5f0f10":"93674207fb85893db9080a6c325098df",
}
class ObservationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.docs=[json.loads((ROOT/"examples/observation-lab/evidence"/(run+".json")).read_bytes()) for run in REPORTS]
    def test_both_actual_runs(self):
        for d in self.docs:
            r=v.verify(d,REPORTS[d["run"]])
            self.assertEqual((r["status"],r["producerAssertions"],r["observerComparisons"],r["intendedMismatches"],r["scopedCleanupChecks"]),("PASS",66,51,1,5))
            self.assertEqual(r["executionAuthenticity"],"UNVERIFIED")
    def test_external_challenge_binding(self):
        d=self.docs[0]
        with self.assertRaisesRegex(v.InvalidObservation,"external challenge mismatch"):v.verify(d,"0"*32)
    def test_relabelled_old_report_fails(self):
        d=copy.deepcopy(self.docs[0]);challenge=self.docs[1]["challenge"]
        d["challenge"]=challenge
        for e in d["observations"]:e["observation"]["challenge"]=challenge
        with self.assertRaises(v.InvalidObservation):v.verify(d,challenge)
    def test_negative_cannot_be_replaced_by_passing_result(self):
        d=copy.deepcopy(self.docs[0]);e=d["observations"][1]
        x=next(x for x in e["observation"]["checks"] if x["name"]=="exact published result")
        x["observed"]=x["expected"];x["pass"]=True
        with self.assertRaisesRegex(v.InvalidObservation,"observation mismatch"):v.verify(d,d["challenge"])
    def test_wrong_corruption_even_if_flag_false(self):
        d=copy.deepcopy(self.docs[0]);x=next(x for x in d["observations"][1]["observation"]["checks"] if x["name"]=="exact published result")
        x["observed"]="0"*64
        with self.assertRaisesRegex(v.InvalidObservation,"observation mismatch"):v.verify(d,d["challenge"])
    def test_forged_aggregate_and_expected_rejected(self):
        d=copy.deepcopy(self.docs[0]);x=next(x for x in d["observations"][0]["observation"]["checks"] if x["name"]=="independent SQL aggregates")
        x["observed"]=x["expected"]=[["east",999,2],["west",10,2]]
        with self.assertRaisesRegex(v.InvalidObservation,"observation mismatch"):v.verify(d,d["challenge"])
    def test_missing_read_or_mutating_operation_rejected(self):
        for change in ("drop","write"):
            d=copy.deepcopy(self.docs[0]);calls=d["observations"][0]["observation"]["calls"]
            if change=="drop":calls.pop()
            else:calls[-1]["operation"]="DeleteTable"
            reason="polling bound" if change=="drop" else "trace mismatch"
            with self.assertRaisesRegex(v.InvalidObservation,reason):v.verify(d,d["challenge"])
    def test_missing_absence_or_wrong_code(self):
        d=copy.deepcopy(self.docs[0]);d["observations"][3]["observation"]["calls"][1]["code"]="AccessDenied"
        with self.assertRaisesRegex(v.InvalidObservation,"trace mismatch"):v.verify(d,d["challenge"])
    def test_missing_observation_or_repeated_pid(self):
        for mode in ("missing","pid"):
            d=copy.deepcopy(self.docs[0])
            if mode=="missing":d["observations"].pop()
            else:d["observations"][1]["observation"]["pid"]=d["observations"][0]["observation"]["pid"]
            with self.assertRaises(v.InvalidObservation):v.verify(d,d["challenge"])
    def test_producer_rollback_specific_error(self):
        d=copy.deepcopy(self.docs[0]);row=next(x for x in d["cases"][0]["checks"] if x["name"]=="invalid second insert check constraint")
        row["observed"]=row["expected"]="SQLITE_CONSTRAINT_UNIQUE"
        with self.assertRaisesRegex(v.InvalidObservation,"producer invariant"):v.verify(d,d["challenge"])
    def test_source_namespace_and_exit(self):
        for mode in ("source","namespace","exit"):
            d=copy.deepcopy(self.docs[0])
            if mode=="source":d["observerSha256"]="0"*64
            elif mode=="namespace":d["isolation"]["details"]["interfaces"]=["lo","eth0"]
            else:d["teardown"]["exitCode"]=1
            with self.assertRaises(v.InvalidObservation):v.verify(d,d["challenge"])
if __name__=="__main__":unittest.main()

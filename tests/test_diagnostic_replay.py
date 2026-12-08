"""Offline replay interface tests; no live emulator or repair execution."""
import copy,hashlib,json,subprocess,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import diagnostic_replay as r
CASES={
 "ecosys-ed573a8f10d6411ebf5f0f10":("3424f15637cd7643702e9653ac66c11a73a9cfccb4d4b0587e97cbd3c787602c","93674207fb85893db9080a6c325098df"),
 "ecosys-f25847a1b28d4f8a8a150dad":("cbb7ea939755a40f02c94b346558bad041646f399a0153740ebaf4b0f8d53f6c","fd7205ca75d75d7e136c1ed48df598a1"),
}
class ReplayTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.run_id, (cls.digest,cls.challenge)=next(iter(CASES.items()))
        cls.path=ROOT/"examples/observation-lab/evidence"/(cls.run_id+".json")
        cls.raw=cls.path.read_bytes()
    def test_two_reviewed_reports(self):
        for run,(digest,challenge) in CASES.items():
            raw=(ROOT/"examples/observation-lab/evidence"/(run+".json")).read_bytes()
            out=r.replay(raw,digest,challenge)
            self.assertEqual([x["decision"] for x in out["decisions"]],["HEALTHY","REPAIR","HEALTHY"])
            self.assertEqual(out["repairAuthority"],"NONE")
            self.assertEqual(out["liveRepairExecution"],"NOT_TESTED")
            self.assertEqual(out["historicalConsistency"],"PASS")
    def test_wrong_external_digest(self):
        with self.assertRaisesRegex(ValueError,"external report digest"):r.replay(self.raw,"0"*64,self.challenge)
    def test_wrong_external_challenge(self):
        with self.assertRaises(ValueError):r.replay(self.raw,self.digest,"0"*32)
    def test_rehashed_false_evidence_still_rejected(self):
        d=json.loads(self.raw)
        row=next(x for x in d["cases"][0]["checks"] if x["name"]=="stream active")
        row["observed"]=row["expected"]="fabricated"
        raw=json.dumps(d).encode()
        with self.assertRaises(ValueError):r.replay(raw,hashlib.sha256(raw).hexdigest(),self.challenge)
    def test_cli_valid_and_invalid(self):
        for digest,expected in ((self.digest,0),("0"*64,2)):
            p=subprocess.run([sys.executable,"-B",str(ROOT/"scripts/diagnostic_replay.py"),
                "--report",str(self.path),"--expected-report-sha256",digest,"--expected-challenge",self.challenge],
                capture_output=True,text=True,timeout=12)
            self.assertEqual(p.returncode,expected,p.stderr)
            self.assertEqual(json.loads(p.stdout)["repairAuthority"],"NONE")
if __name__=="__main__":unittest.main()

"""Offline consistency and import tests, no emulator network calls."""
import copy,json,sys,tempfile,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import studio_lab as lab
from studio import Studio
from studio_control import Control
RAW=(ROOT/lab.REFERENCE).read_bytes()
def raw(d):return json.dumps(d).encode()
class LabTests(unittest.TestCase):
    def test_report_consistency(self):
        r=lab.inspect(RAW)
        self.assertEqual(len(r["assertions"]),11)
        self.assertEqual(len(r["calls"]),19)
        self.assertEqual(r["executionAuthenticity"],"UNVERIFIED")
    def test_dynamic_sequence_and_run_id(self):
        d=json.loads(RAW);d["run"]="ecosys-"+"a"*24
        d["cases"][0]["cleanup"][0]["resource"]=d["run"]+" stream"
        a=next(x for x in d["cases"][0]["checks"] if x["name"]=="readback sequence identities")
        a["observed"]=a["expected"]=["100","102","105"]
        self.assertEqual(lab.inspect(raw(d))["run"],d["run"])
    def test_reject_tampered_reports(self):
        for kind in ("missing_cleanup","wrong_value","extra_call","wrong_negative","bad_sequence","wrong_source","wrong_account","teardown","duplicate_field"):
            d=json.loads(RAW)
            if kind=="missing_cleanup":d["cases"][0]["cleanup"]=[]
            elif kind=="wrong_value":d["cases"][0]["checks"][1]["observed"]=True
            elif kind=="extra_call":d["calls"].append(d["calls"][0])
            elif kind=="wrong_negative":next(x for x in d["calls"] if x["phase"]=="negative")["code"]="AccessDenied"
            elif kind=="bad_sequence":
                a=next(x for x in d["cases"][0]["checks"] if x["name"]=="readback sequence identities")
                a["observed"]=a["expected"]=["1","01","2"]
            elif kind=="wrong_source":d["sourceSha256"]="0"*64
            elif kind=="wrong_account":d["account"]="123456789012"
            elif kind=="teardown":d["teardown"]["ownedEmulatorExited"]=False
            else:
                with self.assertRaises(ValueError):lab.inspect(b'{"run":"a","run":"b"}')
                continue
            with self.assertRaises(ValueError,msg=kind):lab.inspect(raw(d))
    def test_import_exclusive_and_inventory(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);state=root/"state.sqlite";Control(state)
            f=root/"report.json";f.write_bytes(RAW)
            self.assertEqual(lab.import_report(state,f)["status"],"RECORDED_CONSISTENCY_PASS")
            with self.assertRaises(FileExistsError):lab.import_report(state,f)
            folder=root/"lab-runs"
            (folder/("ecosys-"+"b"*24+".json")).write_bytes(b"{}")
            r=Studio(state).action("lab_runs",{})["result"]
            self.assertEqual(len(r["runs"]),1);self.assertEqual(len(r["invalid"]),1)
            self.assertEqual(r["deployment"],"HOLD")
    def test_no_user_path_or_executor(self):
        with tempfile.TemporaryDirectory() as tmp:
            s=Studio(Path(tmp)/"state.sqlite")
            self.assertEqual(s.action("lab_runs",{})["result"]["runs"],[])
            with self.assertRaises(ValueError):s.action("lab_runs",{"path":"outside"})
            with self.assertRaises(ValueError):s.action("lab_execute",{})
if __name__=="__main__":unittest.main()

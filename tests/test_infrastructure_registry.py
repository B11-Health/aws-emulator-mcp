"""Infrastructure archive verification regressions; no emulator required."""
import copy
from pathlib import Path
import sys
import tempfile
import shutil
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import infrastructure_registry as g
import verify_app_evidence as safe

class InfrastructureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root=ROOT/"examples/infrastructure-lab"
        cls.helper=(ROOT/"examples/ecosystem/astra/tools/native_contracts.py").read_bytes()
        m=safe.parse_json((cls.root/"manifest.json").read_bytes())
        cls.files={k:(cls.root/k).read_bytes() for k in m["files"]}
        cls.case="lambda_compute"
        cls.path=g.REPORTS[cls.case]
        cls.doc=safe.parse_json(cls.files[cls.path])

    def test_complete_archive(self):
        rows,reports=g.load(self.root,self.helper)
        self.assertEqual(len(reports),3)
        self.assertEqual(sum(x["assertions"] for x in rows),26)
        self.assertEqual(sum(x["cleanupChecks"] for x in rows),6)

    def test_missing_invocation_trace(self):
        d=copy.deepcopy(self.doc)
        d["calls"]=[x for x in d["calls"] if x["operation"]!="Invoke"]
        with self.assertRaisesRegex(g.InvalidInfrastructureEvidence,"trace contract mismatch"):
            g.validate(self.case,self.path,d,self.files,self.helper)

    def test_false_computation(self):
        d=copy.deepcopy(self.doc)
        r=next(x for x in d["cases"][0]["checks"] if x["name"]=="quote result 3")
        r["expected"]["total_cents"]=0;r["observed"]["total_cents"]=0
        with self.assertRaisesRegex(g.InvalidInfrastructureEvidence,"assertion mismatch"):
            g.validate(self.case,self.path,d,self.files,self.helper)

    def test_cleanup_and_teardown_are_independent(self):
        d=copy.deepcopy(self.doc);d["cases"][0]["cleanup"].pop()
        with self.assertRaisesRegex(g.InvalidInfrastructureEvidence,"cleanup scope mismatch"):
            g.validate(self.case,self.path,d,self.files,self.helper)
        d=copy.deepcopy(self.doc);d["teardown"]["ownedEmulatorExited"]=False
        with self.assertRaisesRegex(g.InvalidInfrastructureEvidence,"teardown not confirmed"):
            g.validate(self.case,self.path,d,self.files,self.helper)

    def test_isolation_claim_rejected(self):
        d=copy.deepcopy(self.doc);d["isolation"]["details"]["interfaces"]=["lo","eth0"]
        with self.assertRaisesRegex(g.InvalidInfrastructureEvidence,"namespace observations mismatch"):
            g.validate(self.case,self.path,d,self.files,self.helper)

    def test_wrong_package_rejected(self):
        d=copy.deepcopy(self.doc);d["packageSha256"]="0"*64
        with self.assertRaisesRegex(g.InvalidInfrastructureEvidence,"package digest mismatch"):
            g.validate(self.case,self.path,d,self.files,self.helper)

    def test_tampered_bytes_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/"archive";shutil.copytree(self.root,p)
            f=p/self.path;f.write_bytes(f.read_bytes()+b" ")
            with self.assertRaisesRegex(g.InvalidInfrastructureEvidence,"archive digest mismatch"):
                g.load(p,self.helper)

if __name__=="__main__":unittest.main()

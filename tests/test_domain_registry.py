"""Frozen security and infrastructure domain evidence checks."""
import copy
from pathlib import Path
import shutil
import tempfile
import sys
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import domain_registry as d
import ecosystem_registry as e
import verify_app_evidence as safe

class DomainTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root=ROOT/"examples/domain-lab"
        cls.helper=(ROOT/"examples/ecosystem/astra/tools/native_contracts.py").read_bytes()
        cls.runner=(ROOT/"examples/infrastructure-lab/isolated_lab.py").read_bytes()
        cls.source=(cls.root/"domain_lab.py").read_bytes()
        cls.reg=e.build()
    def test_all_archived_cases(self):
        w,r,c=d.load(self.root,self.helper,self.runner)
        self.assertEqual(len(r),4)
        self.assertEqual({x["id"] for x in w},{"secrets_lifecycle","network_topology","container_metadata"})
        self.assertEqual(sum(x["assertions"] for x in w),20)
        self.assertEqual(sum(x["cleanupChecks"] for x in w),6)
        self.assertEqual(c[0]["status"],"pending_key_deletion_review")
    def test_kms_pending_deletion_is_not_pass(self):
        _,reports,_=d.load(self.root,self.helper,self.runner)
        kms=next(x for _,x in reports if x["requestedCase"]=="kms_context")
        self.assertEqual(kms["result"],"review")
        self.assertEqual(kms["cases"][0]["behavior"],"pass")
        self.assertEqual(kms["keyClosure"]["keyState"],"PendingDeletion")
        self.assertEqual(kms["cases"][0]["cleanup"][1]["absence"],"unverified")
        op=e.operation(self.reg,"kms","Encrypt")
        self.assertEqual(op["status"],"observed_in_review")
        self.assertEqual(op["counts"],{})
        self.assertEqual(op["reviewCounts"],{"responded":1,"api_error":1})
        self.assertTrue(all(x["runCleanupOutcome"]=="KEY_PENDING_DELETION" and x["promotionEligible"] is False for x in op["reviewObservations"]))
    def test_domain_metadata_is_not_execution(self):
        w={x["id"]:x for x in self.reg["workloads"]}
        self.assertEqual(w["network_topology"]["tier"],"control_plane_lifecycle")
        self.assertIn("no packet flow",w["network_topology"]["limits"])
        self.assertIn("INACTIVE",w["container_metadata"]["limits"])
        self.assertEqual(e.operation(self.reg,"ecs","RunTask")["status"],"modeled_unprobed")
    def test_all_report_mutations_rejected(self):
        for run in d.RUNS:
            doc=safe.parse_json((self.root/"evidence"/(run+".json")).read_bytes())
            d.validate(doc,run,self.helper,self.runner,self.source)
            for mutation in ("trace","cleanup","assertion","version"):
                changed=copy.deepcopy(doc)
                if mutation=="trace":changed["calls"].reverse()
                elif mutation=="cleanup":changed["cases"][0]["cleanup"].pop()
                elif mutation=="assertion":changed["cases"][0]["checks"][0]["observed"]=None
                else:changed["sdk"]="wrong"
                with self.assertRaisesRegex(d.InvalidDomainEvidence,"content mismatch"):
                    d.validate(changed,run,self.helper,self.runner,self.source)
    def test_kms_false_promotion_rejected(self):
        run=next(x for x,s in d.RUNS.items() if s[0]=="kms_context")
        doc=safe.parse_json((self.root/"evidence"/(run+".json")).read_bytes())
        doc["result"]="pass"
        doc["keyClosure"]["permanentAbsence"]="VERIFIED"
        with self.assertRaisesRegex(d.InvalidDomainEvidence,"content mismatch"):
            d.validate(doc,run,self.helper,self.runner,self.source)
    def test_wrong_helper_rejected(self):
        with self.assertRaisesRegex(d.InvalidDomainEvidence,"source binding mismatch"):
            d.load(self.root,self.helper+b" ",self.runner)
    def test_unlisted_report_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest=Path(tmp)/"archive";shutil.copytree(self.root,dest)
            (dest/"evidence"/"unlisted.json").write_text("{}")
            with self.assertRaisesRegex(d.InvalidDomainEvidence,"report set"):
                d.load(dest,self.helper,self.runner)
    def test_byte_tampering_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            dest=Path(tmp)/"archive";shutil.copytree(self.root,dest)
            f=dest/"domain_lab.py";f.write_bytes(f.read_bytes()+b" ")
            with self.assertRaisesRegex(d.InvalidDomainEvidence,"archive digest mismatch"):
                d.load(dest,self.helper,self.runner)

if __name__=="__main__":unittest.main()

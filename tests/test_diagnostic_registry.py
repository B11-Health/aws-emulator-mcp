"""Pinned diagnostic catalog and mutation tests."""
import copy,sys,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import diagnostic_registry as d

class CatalogTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.records=d.build()
    def test_three_actual_archives(self):
        self.assertEqual(set(self.records),set(d.ARCHIVE))
        for run in self.records:
            row=d.review(self.records,run)
            self.assertEqual([x["decision"] for x in row["decisions"]],["HEALTHY","REPAIR","HEALTHY"])
            self.assertEqual(row["reportSha256"],d.ARCHIVE[run][1])
            self.assertEqual(row["repairAuthority"],"NONE")
            self.assertEqual(row["signatureVerification"],"NOT_CHECKED")
            self.assertEqual(row["ledgerAcceptance"],"NOT_CHECKED")
    def test_unknown_ids_not_paths(self):
        for run in ("../other.json","",None,[],42,"ecosys-invented"):
            with self.assertRaisesRegex(ValueError,"unknown archived"):d.review(self.records,run)
    def test_policy_digest_required(self):
        original=d.safe.read_regular
        def read(root,name):
            b=original(root,name)
            return b+b" " if name==d.POLICY else b
        with patch.object(d.safe,"read_regular",side_effect=read):
            with self.assertRaisesRegex(ValueError,"policy digest"):d.build()
    def test_report_digest_required(self):
        original=d.safe.read_regular
        path=next(iter(d.ARCHIVE.values()))[0]
        def read(root,name):
            b=original(root,name)
            return b+b" " if name==path else b
        with patch.object(d.safe,"read_regular",side_effect=read):
            with self.assertRaisesRegex(ValueError,"external report digest"):d.build()
    def test_review_is_copy(self):
        run=next(iter(self.records))
        result=d.review(self.records,run)
        result["decisions"].clear()
        self.assertEqual(len(d.review(self.records,run)["decisions"]),3)
    def test_catalog_distinguishes_live_and_synthetic(self):
        out=d.catalog(self.records)
        self.assertEqual(out["currentHealth"],"NOT_CHECKED")
        self.assertEqual(out["supportedFaults"]["recorded"],["corrupted summary"])
        self.assertIn("missing summary",out["supportedFaults"]["syntheticOnly"])
        self.assertEqual(out["syntheticCoverage"]["holdDecisions"],40957)
        self.assertEqual(out["repairAuthority"],"NONE")
if __name__=="__main__":unittest.main()

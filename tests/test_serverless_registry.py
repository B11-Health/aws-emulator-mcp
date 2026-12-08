"""Serverless evidence regressions, no emulator required."""
import copy
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import serverless_registry as g
import ecosystem_registry as e
import infrastructure_registry as infra
import verify_app_evidence as safe

class ServerlessTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.root=ROOT/"examples/serverless-lab"
        cls.helper=(ROOT/"examples/ecosystem/astra/tools/native_contracts.py").read_bytes()
        cls.runner=(ROOT/"examples/infrastructure-lab/isolated_lab.py").read_bytes()
        cls.source=(cls.root/"compute_handler.py").read_bytes()
        cls.doc=safe.parse_json((cls.root/"evidence"/(g.PASS+".json")).read_bytes())

    def test_archive_preserves_every_attempt(self):
        w,r,c=g.load(self.root,self.helper,self.runner)
        self.assertEqual((w["assertions"],w["cleanupChecks"]),(10,3))
        self.assertEqual(len(r),8)
        self.assertEqual(sum(d["result"]=="pass" for _,d in r),1)
        self.assertTrue(all(d["teardown"]["ownedEmulatorExited"] for _,d in r))
        self.assertTrue(any("_ssl" in x["detail"] for x in c))

    def test_review_not_promoted(self):
        reg=e.build()
        ids={x["id"] for x in reg["workloads"]}
        self.assertIn("gateway_lambda_proxy",ids)
        self.assertNotIn("lambda_storage",ids)
        self.assertNotIn("workflow_storage",ids)
        self.assertEqual(sum(x["report"].startswith("examples/serverless-lab/") and x["status"]=="review" for x in reg["history"]),7)

    def test_reviewed_report_semantic_mutations_fail(self):
        root=ROOT/"examples/serverless-lab/evidence"
        for run in g.RUNS:
            doc=safe.parse_json((root/(run+".json")).read_bytes())
            g.validate_reviewed_report(doc)
            doc["calls"].reverse()
            with self.assertRaisesRegex(g.InvalidServerlessEvidence,"content mismatch"):
                g.validate_reviewed_report(doc)
        doc=safe.parse_json((root/"ecosys-6bcceac54e4a4fd8b293e6b4.json").read_bytes())
        del doc["functionFailure"]
        with self.assertRaisesRegex(g.InvalidServerlessEvidence,"content mismatch"):
            g.validate_reviewed_report(doc)
        doc=safe.parse_json((root/(g.PASS+".json")).read_bytes())
        doc["isolation"]["details"]["innerPid"]=True
        with self.assertRaisesRegex(g.InvalidServerlessEvidence,"content mismatch"):
            g.validate_reviewed_report(doc)

    def test_reordered_gateway_trace(self):
        d=copy.deepcopy(self.doc);d["calls"].reverse()
        with self.assertRaisesRegex(g.InvalidServerlessEvidence,"ordered trace mismatch"):g.validate_gateway(d,self.source)

    def test_missing_negative_invocation(self):
        d=copy.deepcopy(self.doc);d["calls"]=[x for x in d["calls"] if x["phase"]!="negative"]
        with self.assertRaisesRegex(g.InvalidServerlessEvidence,"ordered trace mismatch"):g.validate_gateway(d,self.source)

    def test_wrong_business_result(self):
        d=copy.deepcopy(self.doc);x=next(x for x in d["cases"][0]["checks"] if x["name"]=="gateway computation order-1")
        x["observed"][1]["total_cents"]=x["expected"][1]["total_cents"]=0
        with self.assertRaisesRegex(g.InvalidServerlessEvidence,"assertion mismatch"):g.validate_gateway(d,self.source)

    def test_missing_cleanup_observation(self):
        d=copy.deepcopy(self.doc);d["calls"]=[x for x in d["calls"] if not(x["phase"]=="cleanup" and x["operation"]=="GetRestApi")]
        with self.assertRaisesRegex(g.InvalidServerlessEvidence,"ordered trace mismatch"):g.validate_gateway(d,self.source)

    def test_tampered_review_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/"archive";shutil.copytree(self.root,p)
            f=next(f for f in (p/"evidence").glob("*.json") if f.stem!=g.PASS)
            f.write_bytes(f.read_bytes()+b" ")
            with self.assertRaisesRegex(g.InvalidServerlessEvidence,"archive digest mismatch"):g.load(p,self.helper,self.runner)

    def test_prior_infrastructure_trace_order(self):
        root=ROOT/"examples/infrastructure-lab"
        m=safe.parse_json((root/"manifest.json").read_bytes())
        files={k:(root/k).read_bytes() for k in m["files"]}
        for case,path in infra.REPORTS.items():
            d=safe.parse_json(files[path]);d["calls"].reverse()
            with self.assertRaisesRegex(infra.InvalidInfrastructureEvidence,"ordered trace mismatch"):
                infra.validate(case,path,d,files,self.helper)

    def test_prior_post_delete_listing_required(self):
        root=ROOT/"examples/infrastructure-lab"
        m=safe.parse_json((root/"manifest.json").read_bytes())
        files={k:(root/k).read_bytes() for k in m["files"]}
        case="gateway_mock";path=infra.REPORTS[case];d=safe.parse_json(files[path])
        del d["calls"][-1]
        with self.assertRaisesRegex(infra.InvalidInfrastructureEvidence,"ordered trace mismatch"):
            infra.validate(case,path,d,files,self.helper)

    def test_prior_missing_probe_summary(self):
        _,docs,files=e.load(e.ROOT)
        docs[e.FINAL]["probes"]=[]
        with self.assertRaisesRegex(e.RegistryError,"frozen Astra probe summary mismatch"):
            e.verified_workloads(docs,files)

if __name__=="__main__":unittest.main()

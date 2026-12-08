"""Offline fresh-bundle consistency checks, including actual archived factory runs."""
import copy
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import application_factory as f

EVIDENCE=ROOT/"examples/application-factory/evidence"
DIGESTS={
 "stream":"8fe115b8d7ca7fedd1597e656f5d3c92f300772a8b3b3ca0a67db7b8c0cef9dd",
 "analytics":"802cbfb29b9112852b76a95c22ba529a33e12cca72a7a978cc4e3f3e0ca338ba",
}

class FactoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.bundle=EVIDENCE/"analytics"
        cls.approved=DIGESTS["analytics"]
        cls.c=f.validate_contract(f.read(cls.bundle/"contract.json"),cls.approved)
        cls.receipt=f.safe.parse_json(f.read(cls.bundle/"receipt.json"))
        cls.report=f.safe.parse_json(f.read(cls.bundle/"evidence"/cls.receipt["reportFile"]))
        cls.start=f.time_value(cls.receipt["started"])
        cls.end=f.time_value(cls.receipt["finished"])

    def test_actual_bundles(self):
        for name,n,cleanup in (("stream",11,1),("analytics",19,5)):
            result=f.verify_bundle(EVIDENCE/name,DIGESTS[name])
            self.assertEqual((result["status"],result["assertions"],result["cleanupChecks"]),("PASS",n,cleanup))
            self.assertEqual(result["executionAuthenticity"],"UNVERIFIED")
            self.assertEqual(result["authorization"],"DIGEST_MATCH_ONLY")

    def test_explicit_host_permission_and_native_gaps(self):
        for req,allow in ((["stream_lake_sql"],False),(["athena_sql_execution"],True),(["stream_lake_sql","relational_transaction"],True)):
            with self.assertRaises(f.InvalidFactory):f.prepare(req,allow)

    def test_contract_external_digest_required(self):
        with self.assertRaisesRegex(f.InvalidFactory,"external contract digest mismatch"):
            f.validate_contract(f.read(self.bundle/"contract.json"),"0"*64)

    def test_changed_contract_not_accepted_even_if_rehashed(self):
        for field,value in (("allowHost",False),("target","production"),("recipe","kinesis_stream"),("runnerSources",{}),("executionAuthenticity","VERIFIED"),("launchPolicy",{"maxSeconds":999})):
            d=copy.deepcopy(self.c);d[field]=value;raw=f.canonical(d)
            with self.assertRaises(f.InvalidFactory):f.validate_contract(raw,f.sha(raw))

    def test_expiry_bound(self):
        d=copy.deepcopy(self.c);d["expiresAt"]=f.stamp(f.time_value(d["issuedAt"])+f.dt.timedelta(hours=1));raw=f.canonical(d)
        with self.assertRaisesRegex(f.InvalidFactory,"validity"):
            f.validate_contract(raw,f.sha(raw))

    def test_reversed_sequence_receipts(self):
        d=copy.deepcopy(self.report)
        row=next(x for x in d["cases"][0]["checks"] if x["name"]=="stream sequence identities")
        row["observed"].reverse();row["expected"].reverse()
        with self.assertRaisesRegex(f.InvalidFactory,"sequence receipt mismatch"):f.verify_report(self.c,d,self.start,self.end)

    def test_assertion_expected_and_observed_cannot_be_rewritten(self):
        d=copy.deepcopy(self.report)
        row=next(x for x in d["cases"][0]["checks"] if x["name"]=="SQL grouped totals")
        row["expected"]=row["observed"]=[["east",0,0]]
        with self.assertRaisesRegex(f.InvalidFactory,"assertion mismatch"):f.verify_report(self.c,d,self.start,self.end)

    def test_cleanup_and_teardown_required(self):
        for mutate in ("cleanup","teardown","namespace"):
            d=copy.deepcopy(self.report)
            if mutate=="cleanup":d["cases"][0]["cleanup"].pop()
            elif mutate=="teardown":d["teardown"]["exitCode"]=1
            else:d["isolation"]["details"]["interfaces"]=["lo","eth0"]
            with self.assertRaises(f.InvalidFactory):f.verify_report(self.c,d,self.start,self.end)

    def test_mutation_and_post_delete_trace_required(self):
        for mutate in ("missing_put","missing_absence","reverse"):
            d=copy.deepcopy(self.report)
            if mutate=="reverse":d["calls"].reverse()
            elif mutate=="missing_put":
                d["calls"].pop(next(i for i,x in enumerate(d["calls"]) if x["operation"]=="PutRecord"))
            else:d["calls"].pop()
            with self.assertRaisesRegex(f.InvalidFactory,"ordered trace"):f.verify_report(self.c,d,self.start,self.end)

    def test_old_archived_report_refused(self):
        d=f.reference(self.c)
        with self.assertRaisesRegex(f.InvalidFactory,"historical run identity"):f.verify_report(self.c,d,self.start,self.end)

    def test_report_outside_launch_window_refused(self):
        d=copy.deepcopy(self.report);d["started"]=f.stamp(self.start-f.dt.timedelta(seconds=1))
        with self.assertRaisesRegex(f.InvalidFactory,"outside recorded launch"):f.verify_report(self.c,d,self.start,self.end)

    def test_bundle_tampering_and_inventory(self):
        for mutate in ("report","receipt","extra","expired"):
            with tempfile.TemporaryDirectory() as tmp:
                p=Path(tmp)/"bundle";shutil.copytree(self.bundle,p)
                if mutate=="report":
                    file=p/"evidence"/self.receipt["reportFile"];file.write_bytes(file.read_bytes()+b" ")
                elif mutate=="extra":(p/"extra.json").write_text("{}")
                else:
                    d=copy.deepcopy(self.receipt)
                    if mutate=="receipt":d["contractSha256"]="0"*64
                    else:d["started"]=f.stamp(f.time_value(self.c["expiresAt"])+f.dt.timedelta(seconds=1))
                    (p/"receipt.json").write_bytes(f.canonical(d))
                with self.assertRaises(f.InvalidFactory):f.verify_bundle(p,self.approved)

    def test_offline_verifier_subprocess(self):
        r=subprocess.run([sys.executable,"-B",str(ROOT/"scripts/application_factory.py"),"verify","--bundle",str(self.bundle),"--expected-contract-sha256",self.approved],capture_output=True,text=True,timeout=15)
        self.assertEqual(r.returncode,0,r.stdout+r.stderr)
        self.assertEqual(json.loads(r.stdout)["status"],"PASS")

if __name__=="__main__":unittest.main()

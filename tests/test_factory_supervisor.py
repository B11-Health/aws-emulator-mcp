"""Offline supervisor tests; no cloud, emulator or external calls."""
import concurrent.futures
import copy
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import factory_supervisor as s
import application_factory as f

try:
    s.att.crypto()
    CRYPTO=True
except s.att.AttestationError:
    CRYPTO=False
DEMO=ROOT/"examples/supervisor-lab/demo"
DIGEST="65b549e2934b8590d325f61d99f967390661de48c99c73a39d82e03d6b59a4f0"
FP="6b14115fa7a520cb4038d3af3838ab830241568ba85bfed5f9142258aa643ac9"

@unittest.skipUnless(CRYPTO,"optional Ed25519 backend unavailable")
class ReceiptTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.key=self.root/"public.pem"
        shutil.copyfile(DEMO/"demo-public.pem",self.key)
        self.bundle=self.root/"bundle"
        self.signed=self.root/"signed"
        shutil.copytree(DEMO/"bundle",self.bundle)
        shutil.copytree(DEMO/"signed",self.signed)
    def verify(self,key=None,fp=FP,digest=DIGEST):
        return s.verify(self.bundle,self.signed,key or self.key,fp,digest)
    def test_external_key_valid_receipt(self):
        r=self.verify()
        self.assertEqual(r["status"],"SIGNATURE_VERIFIED")
        self.assertEqual((r["assertions"],r["cleanupChecks"]),(19,5))
        self.assertEqual(r["ledgerAcceptance"],"NOT_CHECKED")
        self.assertEqual(r["claims"]["executionAuthenticity"],"UNVERIFIED")
        self.assertEqual(r,self.verify())
    def test_wrong_external_key(self):
        ser,Priv,_,_=s.att.crypto()
        wrong=self.root/"wrong.pem"
        wrong.write_bytes(Priv.generate().public_key().public_bytes(ser.Encoding.PEM,ser.PublicFormat.SubjectPublicKeyInfo))
        with self.assertRaisesRegex(s.SupervisorError,"fingerprint mismatch"):self.verify(wrong)
        wrong_fp=s.att.key_fingerprint(s.public_key(wrong))
        with self.assertRaisesRegex(s.SupervisorError,"signature verification failed"):self.verify(wrong,wrong_fp)
    def test_bundle_key_not_trust_anchor(self):
        key=self.bundle/"supplied.pem"
        shutil.copyfile(self.key,key)
        with self.assertRaisesRegex(s.SupervisorError,"outside submitted artifacts"):self.verify(key)
    def test_tampered_manifest_or_signature(self):
        m=self.signed/"manifest.json"
        raw=m.read_bytes()
        m.write_bytes(raw+b" ")
        with self.assertRaisesRegex(s.SupervisorError,"signature verification failed"):self.verify()
        m.write_bytes(raw)
        sig=self.signed/"manifest.sig";b=sig.read_bytes()
        sig.write_bytes(bytes([b[0]^1])+b[1:])
        with self.assertRaisesRegex(s.SupervisorError,"signature verification failed"):self.verify()
    def test_report_tampering(self):
        report=next((self.bundle/"evidence").glob("*.json"))
        report.write_bytes(report.read_bytes()+b" ")
        with self.assertRaisesRegex(f.InvalidFactory,"report digest mismatch"):self.verify()
    def test_wrong_contract_digest(self):
        with self.assertRaisesRegex(f.InvalidFactory,"external contract digest mismatch"):self.verify(digest="0"*64)

@unittest.skipUnless(CRYPTO and sys.platform.startswith("linux"),"Linux private ledger and Ed25519 required")
class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/"state"
        s.init(self.root)
        self.contract=Path(self.tmp.name)/"contract.json"
        self.c=f.prepare(["stream_ordered_readback"],False)
        f.write_new(self.contract,self.c)
        self.digest=f.sha(f.read(self.contract))
        self.fp=s.att.key_fingerprint(s.private_key(self.root).public_key())
    def approve(self):
        return s.approve(self.root,self.contract,self.digest)
    def claim(self):
        return s.claim(self.root,self.c,self.digest,self.fp)
    def state(self):
        with s.transaction(self.root) as db:return s.lookup(db,self.c["nonce"])["state"]
    def test_no_approval_no_launch(self):
        import execute_factory as launcher
        with patch.object(launcher,"execute") as launch:
            with self.assertRaisesRegex(s.SupervisorError,"no external approval"):s.execute(self.root,self.contract,self.digest)
            launch.assert_not_called()
    def test_duplicate_approval_rejected(self):
        self.approve()
        with self.assertRaises(sqlite3.IntegrityError):self.approve()
    def test_same_nonce_different_contract(self):
        self.approve()
        c=f.contract_for(["stream_lake_sql"],True,self.c["nonce"],self.c["issuedAt"],self.c["expiresAt"])
        other=self.contract.with_name("different.json")
        f.write_new(other,c)
        self.assertNotEqual(f.sha(f.read(other)),self.digest)
        with self.assertRaises(sqlite3.IntegrityError):
            s.approve(self.root,other,f.sha(f.read(other)))
        self.assertEqual(self.state(),"approved")
    def test_missing_ledger_no_launch(self):
        self.approve()
        (self.root/"ledger.sqlite3").unlink()
        import execute_factory as launcher
        with patch.object(launcher,"execute") as launch:
            with self.assertRaises(FileNotFoundError):s.execute(self.root,self.contract,self.digest)
            launch.assert_not_called()
    def test_wrong_digest_and_key(self):
        self.approve()
        for digest,fp in (("0"*64,self.fp),(self.digest,"0"*64)):
            with self.assertRaisesRegex(s.SupervisorError,"approval identity mismatch"):s.claim(self.root,self.c,digest,fp)
        self.assertEqual(self.state(),"approved")
    def test_expired_claim_rejected(self):
        self.approve()
        with patch.object(s,"now",return_value=int(f.time_value(self.c["expiresAt"]).timestamp())+1):
            with self.assertRaisesRegex(s.SupervisorError,"unavailable or expired"):self.claim()
        self.assertEqual(self.state(),"approved")
    def test_concurrent_process_claim(self):
        self.approve()
        snippet=("import sys,json;sys.path.insert(0,sys.argv[1]);import factory_supervisor as s; "
                 "s.claim(s.Path(sys.argv[2]),json.loads(sys.argv[3]),sys.argv[4],sys.argv[5])")
        args=[sys.executable,"-B","-c",snippet,str(ROOT/"scripts"),str(self.root),json.dumps(self.c),self.digest,self.fp]
        procs=[subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE) for _ in range(2)]
        results=[proc.communicate(timeout=15) for proc in procs]
        self.assertEqual(sorted(p.returncode for p in procs),[0,1])
        self.assertIn(b"challenge unavailable or expired",next(result[1] for proc,result in zip(procs,results) if proc.returncode==1))
        self.assertEqual(self.state(),"claimed")
        with self.assertRaisesRegex(s.SupervisorError,"unavailable or expired"):self.claim()
    def test_failure_consumes_challenge(self):
        self.approve()
        import execute_factory as launcher
        with patch.object(launcher,"execute",side_effect=RuntimeError("synthetic launch failure")) as launch:
            with self.assertRaisesRegex(RuntimeError,"synthetic launch failure"):s.execute(self.root,self.contract,self.digest)
            self.assertEqual(self.state(),"failed")
            with self.assertRaisesRegex(s.SupervisorError,"unavailable or expired"):s.execute(self.root,self.contract,self.digest)
            self.assertEqual(launch.call_count,1)
    def test_permissions_fail_closed(self):
        self.approve()
        path=self.root/"ledger.sqlite3";path.chmod(0o644)
        try:
            with self.assertRaisesRegex(s.SupervisorError,"private state file"):self.claim()
        finally:path.chmod(0o600)
    def test_crash_after_claim_never_reset(self):
        self.approve();self.claim()
        with self.assertRaisesRegex(s.SupervisorError,"unavailable or expired"):self.claim()
        self.assertEqual(self.state(),"claimed")

if __name__=="__main__":unittest.main()

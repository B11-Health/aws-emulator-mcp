"""Offline gate mutation tests for the actual integrated run."""
import copy,json,sys,unittest
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import closed_loop_supervisor as s
import closed_loop_gate as gate
DEMO=ROOT/"examples/closed-loop/demo"
DIGEST="0abbe0764b499b89f854c1487bd908ab60480ca6ad5f2b30eb57492b85c880d7"
FP="41e91d13f517df2e0f20fb05ee08c9920f88e12a6af57047869f6726332b7388"
MD="dfcc893d79d96dcdd5635d8a6fe095bbe47f7449d0512f00dcadb87d29e1faab"
class GateTests(unittest.TestCase):
    def setUp(self):
        self.d=json.loads((DEMO/"bundle/report.json").read_bytes())
        self.n=self.d["challenge"]
    def verify(self):return gate.verify(self.d,self.n)
    def test_actual_run(self):
        r=self.verify()
        self.assertEqual((r["producerAssertions"],r["observerComparisons"],r["intendedMismatches"],r["scopedCleanupChecks"]),(66,51,1,5))
    def test_all_producer_checks_bound(self):
        for row in self.d["cases"][0]["checks"]:
            d=copy.deepcopy(self.d)
            item=next(x for x in d["cases"][0]["checks"] if x["name"]==row["name"])
            item["observed"]=item["expected"]="fabricated"
            with self.assertRaises(ValueError):gate.verify(d,self.n)
    def test_reordered_checks(self):
        self.d["cases"][0]["checks"][0:2]=reversed(self.d["cases"][0]["checks"][0:2])
        with self.assertRaises(ValueError):self.verify()
    def test_missing_corruption_write(self):
        rows=self.d["calls"]
        rows.pop(next(i for i,x in enumerate(rows) if x["phase"]=="negative" and x["operation"]=="PutObject"))
        with self.assertRaises(ValueError):self.verify()
    def test_missing_cleanup_api(self):
        self.d["calls"].pop()
        with self.assertRaises(ValueError):self.verify()
    def test_extra_mutation(self):
        row=next(x for x in self.d["calls"] if x["operation"]=="PutObject")
        self.d["calls"].append(copy.deepcopy(row))
        with self.assertRaises(ValueError):self.verify()
    def test_relabelled_challenge(self):
        new="0"*32
        self.d["challenge"]=new
        for item in self.d["observations"]:item["observation"]["challenge"]=new
        with self.assertRaises(ValueError):gate.verify(self.d,new)
    def test_contract_scope_rehash(self):
        c=s.validate((DEMO/"bundle/contract.json").read_bytes(),DIGEST)
        c["target"]="production"
        data=s.f.canonical(c)
        with self.assertRaises(ValueError):s.validate(data,s.sha(data))
    def test_report_time_window(self):
        c=json.loads((DEMO/"bundle/contract.json").read_bytes())
        r=json.loads((DEMO/"bundle/receipt.json").read_bytes())
        self.d["started"]=s.f.stamp(s.f.time_value(r["started"])-s.dt.timedelta(seconds=1))
        with self.assertRaisesRegex(ValueError,"report time window"):s.check_report(c,r,s.f.canonical(self.d))

import shutil,tempfile,subprocess,sqlite3
from unittest.mock import patch
try:s.s.att.crypto();CRYPTO=True
except s.s.att.AttestationError:CRYPTO=False

@unittest.skipUnless(CRYPTO,"Ed25519 backend unavailable")
class SignedTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.key=self.root/"key.pem";shutil.copyfile(DEMO/"demo-public.pem",self.key)
        self.bundle=self.root/"bundle";shutil.copytree(DEMO/"bundle",self.bundle)
    def verify(self,key=None,fp=FP,digest=DIGEST):return s.verified(self.bundle,key or self.key,fp,digest)
    def test_signed_demo(self):
        m,md=self.verify();self.assertEqual(md,MD)
        self.assertEqual(m["claims"]["independentSecurityAttestation"],"UNVERIFIED")
    def test_wrong_key(self):
        ser,Priv,_,_=s.s.att.crypto()
        key=self.root/"wrong.pem";key.write_bytes(Priv.generate().public_key().public_bytes(ser.Encoding.PEM,ser.PublicFormat.SubjectPublicKeyInfo))
        with self.assertRaisesRegex(ValueError,"key fingerprint"):self.verify(key)
        with self.assertRaisesRegex(ValueError,"signature verification failed"):self.verify(key,s.s.att.key_fingerprint(s.s.public_key(key)))
    def test_changed_signature(self):
        p=self.bundle/"manifest.sig";b=p.read_bytes();p.write_bytes(bytes([b[0]^1])+b[1:])
        with self.assertRaisesRegex(ValueError,"signature verification failed"):self.verify()
    def test_changed_report_bytes(self):
        p=self.bundle/"report.json";p.write_bytes(p.read_bytes()+b" ")
        with self.assertRaisesRegex(ValueError,"signed receipt scope mismatch"):self.verify()
    def test_extra_file(self):
        (self.bundle/"extra.json").write_text("{}")
        with self.assertRaisesRegex(ValueError,"bundle inventory"):self.verify()
    def test_external_digest(self):
        with self.assertRaisesRegex(ValueError,"external contract digest mismatch"):self.verify(digest="0"*64)
    def test_signing_domain_is_distinct(self):
        key=s.s.public_key(self.key);_,_,_,InvalidSignature=s.s.att.crypto()
        with self.assertRaises(InvalidSignature):
            key.verify((self.bundle/"manifest.sig").read_bytes(),s.s.DOMAIN+(self.bundle/"manifest.json").read_bytes())

@unittest.skipUnless(CRYPTO and sys.platform.startswith("linux"),"Linux ledger and Ed25519 required")
class LedgerTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)/"state";s.s.init(self.root)
        self.path=self.root/"contract.json";self.c=s.prepare()
        s.f.write_new(self.path,self.c);self.digest=s.sha(s.f.read(self.path))
        self.fp=s.s.att.key_fingerprint(s.s.private_key(self.root).public_key())
    def approve(self):return s.approve(self.root,self.path,self.digest)
    def claim(self):return s.claim(self.root,self.c,self.digest,self.fp)
    def test_unapproved_no_launch(self):
        with patch.object(s.subprocess,"Popen") as launch:
            with self.assertRaises(ValueError):s.execute(self.root,self.path,self.digest)
            launch.assert_not_called()
    def test_duplicate_approval(self):
        self.approve()
        with self.assertRaises(sqlite3.IntegrityError):self.approve()
    def test_single_claim(self):
        self.approve();self.claim()
        with self.assertRaisesRegex(ValueError,"already consumed"):self.claim()
    def test_concurrent_claim(self):
        self.approve()
        snippet="import sys,json;sys.path.insert(0,sys.argv[1]);import closed_loop_supervisor as s;s.claim(s.Path(sys.argv[2]),json.loads(sys.argv[3]),sys.argv[4],sys.argv[5])"
        args=[sys.executable,"-B","-c",snippet,str(ROOT/"scripts"),str(self.root),json.dumps(self.c),self.digest,self.fp]
        procs=[subprocess.Popen(args,stdout=subprocess.PIPE,stderr=subprocess.PIPE) for _ in range(2)]
        results=[p.communicate(timeout=10) for p in procs]
        self.assertEqual(sorted(p.returncode for p in procs),[0,1])
        self.assertIn(b"challenge already consumed",next(r[1] for p,r in zip(procs,results) if p.returncode==1))
    def test_failed_launch_never_reopens(self):
        self.approve()
        with patch.object(s,"binary_hash",return_value="0"*64),patch.object(s.subprocess,"Popen") as launch:
            with self.assertRaisesRegex(ValueError,"unexpected emulator binary"):s.execute(self.root,self.path,self.digest)
            launch.assert_not_called()
        with s.s.transaction(self.root) as db:self.assertEqual(s.s.lookup(db,self.c["nonce"])["state"],"failed")
        with self.assertRaisesRegex(ValueError,"already consumed"):self.claim()
if __name__=="__main__":unittest.main()

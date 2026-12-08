"""External local supervisor ledger and signed factory receipts.

Trust: one local OS account and its signing key. Not independent live
observation, authenticated human identity, or production authorization.
"""
import argparse
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import stat
import sys
import tempfile
import time

import application_factory as f
import app_evidence_attestation as att

DOMAIN=b"aws-emulator-mcp:factory-supervisor:v1\x00"
AUDIENCE="aws-emulator-mcp-local-supervisor"
CLAIMS={"recordedConsistency":"PASS","supervisorStatement":"LOCAL_SIGNER",
        "executionAuthenticity":"UNVERIFIED","independentLiveObservation":"UNVERIFIED",
        "humanAuthorization":"UNVERIFIED","productionParity":"UNVERIFIED"}
class SupervisorError(ValueError):pass
def require(ok,msg):
    if not ok:raise SupervisorError(msg)
def now():return int(time.time())
def sha(raw):return hashlib.sha256(raw).hexdigest()
def supervisor_sha():
    return sha(Path(__file__).read_bytes().replace(b"\r\n",b"\n"))
def external(path):
    p=Path(path).absolute()
    require(not p.resolve().is_relative_to(f.ROOT.resolve()),"supervisor state must be external to checkout")
    return p
def private_dir(path):
    require(sys.platform.startswith("linux"),"private supervisor state requires Linux")
    p=f.safe.checked_directory(external(path))
    s=p.stat()
    require(s.st_uid==os.getuid() and stat.S_IMODE(s.st_mode)==0o700,"state directory must be owned mode 0700")
    return p
def private_file(path):
    p=Path(path)
    s=p.lstat()
    require(stat.S_ISREG(s.st_mode) and s.st_uid==os.getuid() and stat.S_IMODE(s.st_mode)==0o600 and s.st_nlink==1,"private state file must be owned mode 0600 and single-link")
    return p
def new_private(path,raw):
    fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
    with os.fdopen(fd,"wb") as out:out.write(raw)
def public_key(path):
    serialization,_,PublicKey,_=att.crypto()
    p=external(path)
    key=serialization.load_pem_public_key(f.read(p))
    require(isinstance(key,PublicKey),"external Ed25519 key required")
    return key
def private_key(root):
    serialization,PrivateKey,_,_=att.crypto()
    p=private_file(root/"signing.pem")
    key=serialization.load_pem_private_key(f.read(p),password=None)
    require(isinstance(key,PrivateKey),"Ed25519 signing key required")
    return key

def init(root):
    require(sys.platform.startswith("linux"),"initialization requires Linux")
    serialization,PrivateKey,_,_=att.crypto()
    p=external(root)
    f.safe.checked_directory(p.parent)
    p.mkdir(mode=0o700)
    private_dir(p)
    key=PrivateKey.generate()
    new_private(p/"signing.pem",key.private_bytes(serialization.Encoding.PEM,serialization.PrivateFormat.PKCS8,serialization.NoEncryption()))
    new_private(p/"public.pem",key.public_key().public_bytes(serialization.Encoding.PEM,serialization.PublicFormat.SubjectPublicKeyInfo))
    new_private(p/"ledger.sqlite3",b"")
    with transaction(p) as db:
        db.execute("""CREATE TABLE approvals(
        nonce TEXT PRIMARY KEY, digest TEXT UNIQUE NOT NULL, keyfp TEXT NOT NULL,
        supervisor TEXT NOT NULL, approved INTEGER NOT NULL, expires INTEGER NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('approved','claimed','completed','failed','accepted')),
        claimed INTEGER, completed INTEGER, run TEXT UNIQUE, manifest TEXT UNIQUE, accepted INTEGER)""")
    return {"status":"INITIALIZED","state":str(p),"keyFingerprint":att.key_fingerprint(key.public_key())}

@contextmanager
def transaction(root):
    root=private_dir(root);path=private_file(root/"ledger.sqlite3")
    db=sqlite3.connect(path,timeout=5,isolation_level=None)
    db.row_factory=sqlite3.Row
    try:
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.execute("COMMIT")
    except BaseException:
        if db.in_transaction:db.execute("ROLLBACK")
        raise
    finally:db.close()
def lookup(db,nonce):
    row=db.execute("SELECT * FROM approvals WHERE nonce=?",(nonce,)).fetchone()
    require(row is not None,"no external approval for challenge")
    return dict(row)
def approve(root,contract,digest):
    c=f.validate_contract(f.read(contract),digest)
    t=now()
    require(f.time_value(c["issuedAt"]).timestamp()<=time.time()<=f.time_value(c["expiresAt"]).timestamp(),"contract outside approval window")
    fp=att.key_fingerprint(private_key(private_dir(root)).public_key())
    with transaction(root) as db:
        db.execute("INSERT INTO approvals(nonce,digest,keyfp,supervisor,approved,expires,state) VALUES(?,?,?,?,?,?,'approved')",
            (c["nonce"],digest,fp,supervisor_sha(),t,int(f.time_value(c["expiresAt"]).timestamp())))
    return {"status":"APPROVED_BY_LOCAL_OPERATOR","nonce":c["nonce"],"contractSha256":digest,"keyFingerprint":fp}
def claim(root,c,digest,fp):
    with transaction(root) as db:
        row=lookup(db,c["nonce"])
        require(row["digest"]==digest and row["keyfp"]==fp and row["supervisor"]==supervisor_sha(),"approval identity mismatch")
        require(row["state"]=="approved" and now()<=row["expires"],"challenge unavailable or expired")
        changed=db.execute("UPDATE approvals SET state='claimed',claimed=? WHERE nonce=? AND state='approved'",(now(),c["nonce"])).rowcount
        require(changed==1,"atomic challenge claim failed")
        return lookup(db,c["nonce"])
def fail(root,nonce):
    with transaction(root) as db:
        db.execute("UPDATE approvals SET state='failed' WHERE nonce=? AND state='claimed'",(nonce,))

def snapshot(bundle,digest):
    # Verify the captured bytes, not a second read of the original directory.
    bundle=f.safe.checked_directory(bundle)
    require({x.name for x in bundle.iterdir()}=={"contract.json","receipt.json","evidence"},"bundle inventory")
    contract=f.read(bundle/"contract.json")
    receipt=f.read(bundle/"receipt.json")
    r=f.safe.parse_json(receipt)
    name=r["reportFile"]
    import re
    require(type(name) is str and re.fullmatch(r"ecosys-[a-f0-9]{24}\.json",name),"invalid report name")
    ev=f.safe.checked_directory(bundle/"evidence")
    require({x.name for x in ev.iterdir()}=={name},"evidence inventory")
    report=f.read(ev/name)
    files={"contract.json":contract,"receipt.json":receipt,"evidence/"+name:report}
    with tempfile.TemporaryDirectory(prefix="mcp-supervisor-verify-") as tmp:
        p=Path(tmp)
        (p/"evidence").mkdir()
        for rel,raw in files.items():(p/rel).write_bytes(raw)
        result=f.verify_bundle(p,digest)
    c=f.safe.parse_json(contract)
    return c,r,result,{rel:sha(raw) for rel,raw in files.items()}

def manifest(c,r,result,files,fp,approved,claimed,completed):
    return {"schemaVersion":1,"predicateType":"factory-supervisor/v1","algorithm":"Ed25519",
        "audience":AUDIENCE,"keyFingerprintSha256":fp,"supervisorSha256":supervisor_sha(),
        "contractSha256":result["contractSha256"],"nonce":c["nonce"],"recipe":c["recipe"],
        "run":result["run"],"approvedUnix":approved,"claimedUnix":claimed,"completedUnix":completed,
        "launchStarted":r["started"],"launchFinished":r["finished"],"files":files,
        "assertions":result["assertions"],"cleanupChecks":result["cleanupChecks"],"claims":dict(CLAIMS)}

def execute(root,contract,digest):
    import execute_factory as launcher
    root=private_dir(root)
    raw=f.read(contract);c=f.validate_contract(raw,digest)
    key=private_key(root);fp=att.key_fingerprint(key.public_key())
    row=claim(root,c,digest,fp)
    nonce=c["nonce"]
    try:
        runroot=root/nonce;runroot.mkdir(mode=0o700)
        new_private(runroot/"approved-contract.json",raw)
        bundle=runroot/"bundle"
        launcher.execute(runroot/"approved-contract.json",digest,bundle)
        cc,r,result,files=snapshot(bundle,digest)
        require(cc["nonce"]==nonce,"challenge binding mismatch")
        completed=now()
        m=manifest(cc,r,result,files,fp,row["approved"],row["claimed"],completed)
        data=f.canonical(m);sig=key.sign(DOMAIN+data)
        signed=runroot/"signed";signed.mkdir(mode=0o700)
        new_private(signed/"manifest.json",data)
        new_private(signed/"manifest.sig",sig)
        with transaction(root) as db:
            changed=db.execute("UPDATE approvals SET state='completed',completed=?,run=?,manifest=? WHERE nonce=? AND state='claimed'",
               (completed,result["run"],sha(data),nonce)).rowcount
            require(changed==1,"completion ledger mismatch")
        return {"status":"SIGNED_LOCAL_RECEIPT","nonce":nonce,"run":result["run"],
                "bundle":str(bundle),"signed":str(signed),"manifestSha256":sha(data),
                "keyFingerprint":fp,"assertions":result["assertions"],"cleanupChecks":result["cleanupChecks"],
                "claims":dict(CLAIMS)}
    except BaseException:
        fail(root,nonce)
        raise

def verified(bundle,signed,keypath,expected_fp,digest):
    bundle=f.safe.checked_directory(bundle);signed=f.safe.checked_directory(signed)
    kp=external(keypath).resolve()
    require(not kp.is_relative_to(bundle.resolve()) and not kp.is_relative_to(signed.resolve()),"trust key must be outside submitted artifacts")
    key=public_key(keypath)
    fp=att.key_fingerprint(key)
    require(f.hex64(expected_fp) and fp==expected_fp,"external key fingerprint mismatch")
    require({x.name for x in signed.iterdir()}=={"manifest.json","manifest.sig"},"signature inventory")
    data=f.read(signed/"manifest.json");sig=f.read(signed/"manifest.sig")
    require(len(sig)==64,"invalid signature length")
    _,_,_,InvalidSignature=att.crypto()
    try:key.verify(sig,DOMAIN+data)
    except InvalidSignature as exc:raise SupervisorError("signature verification failed") from exc
    m=f.safe.parse_json(data)
    c,r,result,files=snapshot(bundle,digest)
    for k in ("approvedUnix","claimedUnix","completedUnix"):
        require(type(m[k]) is int,"invalid supervisor time type")
    issued=int(f.time_value(c["issuedAt"]).timestamp());expires=int(f.time_value(c["expiresAt"]).timestamp())
    start=int(f.time_value(r["started"]).timestamp());end=int(f.time_value(r["finished"]).timestamp())
    require(issued<=m["approvedUnix"]<=m["claimedUnix"]<=start<=expires and start<=end<=m["completedUnix"]<=end+30,"supervisor time ordering mismatch")
    expected=manifest(c,r,result,files,fp,m["approvedUnix"],m["claimedUnix"],m["completedUnix"])
    require(data==f.canonical(expected),"signed manifest scope mismatch")
    return m,sha(data)

def verify(bundle,signed,keypath,expected_fp,digest):
    m,md=verified(bundle,signed,keypath,expected_fp,digest)
    return {"status":"SIGNATURE_VERIFIED","manifestSha256":md,"nonce":m["nonce"],"run":m["run"],
            "assertions":m["assertions"],"cleanupChecks":m["cleanupChecks"],"claims":dict(CLAIMS),
            "ledgerAcceptance":"NOT_CHECKED"}
def accept(root,bundle,signed,keypath,expected_fp,digest):
    m,md=verified(bundle,signed,keypath,expected_fp,digest)
    with transaction(root) as db:
        row=lookup(db,m["nonce"])
        require(row["state"]=="completed","challenge not completed or already accepted")
        require((row["digest"],row["keyfp"],row["supervisor"],row["run"],row["manifest"],row["approved"],row["claimed"],row["completed"])==
           (digest,expected_fp,m["supervisorSha256"],m["run"],md,m["approvedUnix"],m["claimedUnix"],m["completedUnix"]),"signed receipt does not match trusted ledger")
        changed=db.execute("UPDATE approvals SET state='accepted',accepted=? WHERE nonce=? AND state='completed'",(now(),m["nonce"])).rowcount
        require(changed==1,"atomic acceptance failed")
    return {"status":"ACCEPTED_ONCE","nonce":m["nonce"],"run":m["run"],"manifestSha256":md,"claims":dict(CLAIMS)}

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    subs=ap.add_subparsers(dest="action",required=True)
    p=subs.add_parser("init");p.add_argument("--state",type=Path,required=True)
    for name in ("approve","execute"):
        p=subs.add_parser(name)
        p.add_argument("--state",type=Path,required=True)
        p.add_argument("--contract",type=Path,required=True)
        p.add_argument("--expected-contract-sha256",required=True)
    for name in ("verify","accept"):
        p=subs.add_parser(name)
        if name=="accept":p.add_argument("--state",type=Path,required=True)
        p.add_argument("--bundle",type=Path,required=True)
        p.add_argument("--signed",type=Path,required=True)
        p.add_argument("--trust-key",type=Path,required=True)
        p.add_argument("--expected-key-fingerprint",required=True)
        p.add_argument("--expected-contract-sha256",required=True)
    a=ap.parse_args()
    try:
        if a.action=="init":result=init(a.state)
        elif a.action=="approve":result=approve(a.state,a.contract,a.expected_contract_sha256)
        elif a.action=="execute":result=execute(a.state,a.contract,a.expected_contract_sha256)
        else:
            args=(a.bundle,a.signed,a.trust_key,a.expected_key_fingerprint,a.expected_contract_sha256)
            result=verify(*args) if a.action=="verify" else accept(a.state,*args)
        print(json.dumps(result,indent=2));return 0
    except (ValueError,RuntimeError,TypeError,KeyError,OSError,OverflowError,sqlite3.Error) as exc:
        print(json.dumps({"status":"HOLD","error":str(exc)}));return 2
if __name__=="__main__":sys.exit(main())

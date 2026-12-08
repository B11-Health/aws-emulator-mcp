"""Bounded local closed-loop supervisor. Fixed recipe, no arbitrary execution.

Same trusted OS user; signatures attest recorded consistency, not independent
security attestation, authenticated human identity or production parity.
"""
import argparse,datetime as dt,hashlib,json,os,re,secrets,signal,sqlite3,subprocess,sys,tempfile,time
from pathlib import Path
import application_factory as f
import factory_supervisor as s
import closed_loop_gate as gate
import verify_live_observation as v

ROOT=f.ROOT
DOMAIN=b"aws-emulator-mcp:closed-loop:v1\x00"
RECIPE="observed_analytics"
RUNNER="examples/observation-lab/observed_analytics.py"
SOURCES=(RUNNER,"examples/observation-lab/live_observer.py",
    "examples/infrastructure-lab/isolated_lab.py","examples/ecosystem/astra/tools/native_contracts.py")
VERIFIERS=("scripts/closed_loop_supervisor.py","scripts/closed_loop_gate.py","scripts/verify_live_observation.py",
    "scripts/verify_app_evidence.py","scripts/factory_supervisor.py","scripts/application_factory.py",
    "scripts/app_evidence_attestation.py","scripts/architecture_planner.py","scripts/ecosystem_registry.py",
    "scripts/analytics_registry.py","scripts/domain_registry.py","scripts/adaptive_registry.py",
    "scripts/serverless_registry.py","scripts/infrastructure_registry.py")
BINARY=Path("/home/codeg/.local/bin/aws-emulator")
PYTHON=Path("/home/codeg/.local/share/aws-emulator-mcp-agent-benchmark/venv/bin/python")
UNSHARE=Path("/usr/bin/unshare")
CLAIMS={"recordedConsistency":"PASS","separateProcessObservation":"RECORDED",
    "faultDetectionAndRestoration":"RECORDED_FIXED_SYNTHETIC_CASE",
    "executionAuthenticity":"UNVERIFIED","independentSecurityAttestation":"UNVERIFIED",
    "humanAuthorization":"UNVERIFIED","productionParity":"UNVERIFIED"}
def need(ok,msg):
    if not ok:raise ValueError(msg)
def sha(b):return hashlib.sha256(b).hexdigest()
def code_hash():return sha(Path(__file__).read_bytes().replace(b"\r\n",b"\n"))
def source_bytes():return {p:f.safe.read_regular(ROOT,p) for p in SOURCES}
def contract(nonce,issued,expires):
    need(type(nonce) is str and re.fullmatch(r"[a-f0-9]{32}",nonce),"challenge format")
    need(dt.timedelta(seconds=1)<=f.time_value(expires)-f.time_value(issued)<=dt.timedelta(minutes=10),"approval duration")
    return dict(schemaVersion=1,predicateType="closed-loop-local/v1",nonce=nonce,issuedAt=issued,expiresAt=expires,
        recipe=RECIPE,allowHost=True,target="local",fault="synthetic S3 summary east=999",
        permittedRepair="restore exact reviewed summary once",maxSeconds=35,
        sources={p:sha(b) for p,b in source_bytes().items()},
        verifierSources={p:sha(f.safe.read_regular(ROOT,p).replace(b"\r\n",b"\n")) for p in VERIFIERS},
        traceReferenceSha256=gate.REF_SHA,emulatorBinarySha256=f.BINARY_SHA,
        isolation="disposable loopback network/PID namespaces; no filesystem sandbox",claims=dict(CLAIMS))
def prepare():
    t=f.utc()
    return contract(secrets.token_hex(16),f.stamp(t),f.stamp(t+dt.timedelta(minutes=10)))
def validate(raw,digest):
    need(f.hex64(digest) and sha(raw)==digest,"external contract digest mismatch")
    c=f.safe.parse_json(raw)
    need(f.equal(c,contract(c["nonce"],c["issuedAt"],c["expiresAt"])),"contract differs from reviewed scope")
    return c
def in_window(c):
    need(f.time_value(c["issuedAt"])<=f.utc()<=f.time_value(c["expiresAt"]),"approval window expired or not started")
def approve(root,path,digest):
    c=validate(f.read(path),digest);in_window(c)
    fp=s.att.key_fingerprint(s.private_key(s.private_dir(root)).public_key())
    with s.transaction(root) as db:
        db.execute("INSERT INTO approvals(nonce,digest,keyfp,supervisor,approved,expires,state) VALUES(?,?,?,?,?,?,'approved')",
            (c["nonce"],digest,fp,code_hash(),s.now(),int(f.time_value(c["expiresAt"]).timestamp())))
    return dict(status="APPROVED_LOCAL_CONTRACT",nonce=c["nonce"],contractSha256=digest,keyFingerprint=fp)
def claim(root,c,digest,fp):
    with s.transaction(root) as db:
        row=s.lookup(db,c["nonce"])
        need((row["digest"],row["keyfp"],row["supervisor"])==(digest,fp,code_hash()),"approval identity mismatch")
        in_window(c)
        need(row["state"]=="approved" and s.now()<=row["expires"],"challenge already consumed or expired")
        need(db.execute("UPDATE approvals SET state='claimed',claimed=? WHERE nonce=? AND state='approved'",(s.now(),c["nonce"])).rowcount==1,"claim conflict")
        return s.lookup(db,c["nonce"])
def binary_hash():
    with BINARY.open("rb") as x:return hashlib.file_digest(x,"sha256").hexdigest()

def manifest(c,digest,fp,receipt,report,result,approved,claimed,completed):
    return dict(schemaVersion=1,predicateType="closed-loop-local-receipt/v1",
        algorithm="Ed25519",keyFingerprintSha256=fp,contractSha256=digest,challenge=c["nonce"],
        recipe=RECIPE,supervisorSha256=code_hash(),run=result["run"],
        approvedUnix=approved,claimedUnix=claimed,completedUnix=completed,
        receipt=receipt,reportSha256=sha(report),claims=dict(CLAIMS),
        result=result)
def execute(root,path,digest):
    root=s.private_dir(root)
    raw=f.read(path);c=validate(raw,digest)
    key=s.private_key(root);fp=s.att.key_fingerprint(key.public_key())
    row=claim(root,c,digest,fp);nonce=c["nonce"]
    try:
        runroot=root/nonce;runroot.mkdir(mode=0o700)
        bundle=runroot/"bundle";bundle.mkdir(mode=0o700)
        s.new_private(bundle/"contract.json",raw)
        src=source_bytes()
        need({p:sha(b) for p,b in src.items()}==c["sources"],"source changed after approval")
        before=binary_hash()
        need(before==c["emulatorBinarySha256"],"unexpected emulator binary")
        with tempfile.TemporaryDirectory(prefix="mcp-closed-loop-source-") as tmp:
            stage=Path(tmp)/"src";stage.mkdir(mode=0o700)
            output=Path(tmp)/"output";output.mkdir(mode=0o700)
            for p,b in src.items():
                dest=stage/p;dest.parent.mkdir(parents=True,exist_ok=True)
                s.new_private(dest,b)
            in_window(c)
            started=f.utc()
            args=[str(UNSHARE),"-Urnpf","--kill-child","--mount-proc","--",str(PYTHON),
                "-I","-B",str(stage/RUNNER),str(output),nonce]
            proc=subprocess.Popen(args,env={"HOME":tmp,"PATH":"/usr/bin:/bin","LANG":"C.UTF-8"},
                stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,start_new_session=True)
            status="completed"
            try:proc.wait(timeout=c["maxSeconds"])
            except subprocess.TimeoutExpired:
                status="timeout"
                os.killpg(proc.pid,signal.SIGKILL);proc.wait(timeout=3)
            finished=f.utc()
            entries=list(output.iterdir())
            report=None
            if len(entries)==1 and re.fullmatch(r"ecosys-[a-f0-9]{24}\.json",entries[0].name):
                report=f.read(entries[0]);s.new_private(bundle/"report.json",report)
            receipt=dict(started=f.stamp(started),finished=f.stamp(finished),
                returnCode=proc.returncode,launchStatus=status,binaryBefore=before,binaryAfter=binary_hash())
            s.new_private(bundle/"receipt.json",f.canonical(receipt))
            need(report is not None,"missing or extra execution evidence")
        need(receipt["launchStatus"]=="completed" and proc.returncode==0,"launch did not pass")
        result=check_report(c,receipt,report)
        completed=s.now()
        m=manifest(c,digest,fp,receipt,report,result,row["approved"],row["claimed"],completed)
        data=f.canonical(m)
        s.new_private(bundle/"manifest.json",data)
        s.new_private(bundle/"manifest.sig",key.sign(DOMAIN+data))
        with s.transaction(root) as db:
            need(db.execute("UPDATE approvals SET state='completed',completed=?,run=?,manifest=? WHERE nonce=? AND state='claimed'",
                (completed,result["run"],sha(data),nonce)).rowcount==1,"completion conflict")
        return dict(status="SIGNED_CLOSED_LOOP_RECEIPT",bundle=str(bundle),keyFingerprint=fp,
            manifestSha256=sha(data),result=result,claims=dict(CLAIMS))
    except BaseException:
        s.fail(root,nonce);raise

def check_report(c,r,report):
    need(set(r)=={"started","finished","returnCode","launchStatus","binaryBefore","binaryAfter"},"receipt schema")
    need(type(r["returnCode"]) is int and r["returnCode"]==0 and r["launchStatus"]=="completed","receipt launch verdict")
    need(r["binaryBefore"]==r["binaryAfter"]==c["emulatorBinarySha256"],"binary binding")
    start,end=f.time_value(r["started"]),f.time_value(r["finished"])
    need(f.time_value(c["issuedAt"])<=start<=f.time_value(c["expiresAt"]) and start<=end<=start+dt.timedelta(seconds=40),"receipt time window")
    d=f.safe.parse_json(report)
    need(start<=f.time_value(d["started"])<=f.time_value(d["finished"])<=end,"report time window")
    return gate.verify(d,c["nonce"])

def verified(bundle,keypath,fp,digest):
    bundle=f.safe.checked_directory(bundle)
    need(set(x.name for x in bundle.iterdir())=={"contract.json","report.json","receipt.json","manifest.json","manifest.sig"},"bundle inventory")
    need(not Path(keypath).resolve().is_relative_to(bundle.resolve()),"trust key inside bundle")
    key=s.public_key(keypath)
    need(f.hex64(fp) and s.att.key_fingerprint(key)==fp,"external key fingerprint mismatch")
    files={name:f.read(bundle/name) for name in ("contract.json","report.json","receipt.json","manifest.json","manifest.sig")}
    data=files["manifest.json"];sig=files["manifest.sig"]
    need(len(sig)==64,"signature size")
    _,_,_,InvalidSignature=s.att.crypto()
    try:key.verify(sig,DOMAIN+data)
    except InvalidSignature as exc:raise ValueError("signature verification failed") from exc
    m=f.safe.parse_json(data);c=validate(files["contract.json"],digest)
    r=f.safe.parse_json(files["receipt.json"])
    result=check_report(c,r,files["report.json"])
    for k in ("approvedUnix","claimedUnix","completedUnix"):need(type(m[k]) is int,"supervisor timestamp type")
    start=int(f.time_value(r["started"]).timestamp());end=int(f.time_value(r["finished"]).timestamp())
    need(int(f.time_value(c["issuedAt"]).timestamp())<=m["approvedUnix"]<=m["claimedUnix"]<=start<=int(f.time_value(c["expiresAt"]).timestamp())
        and start<=end<=m["completedUnix"]<=end+30,"supervisor time ordering")
    expected=manifest(c,digest,fp,r,files["report.json"],result,m["approvedUnix"],m["claimedUnix"],m["completedUnix"])
    need(data==f.canonical(expected),"signed receipt scope mismatch")
    return m,sha(data)

def accept(root,bundle,key,fp,digest):
    m,md=verified(bundle,key,fp,digest)
    with s.transaction(root) as db:
        row=s.lookup(db,m["challenge"])
        need(row["state"]=="completed","challenge not completed or already accepted")
        need((row["digest"],row["keyfp"],row["supervisor"],row["run"],row["manifest"],row["approved"],row["claimed"],row["completed"])==
             (digest,fp,code_hash(),m["run"],md,m["approvedUnix"],m["claimedUnix"],m["completedUnix"]),"ledger binding mismatch")
        need(db.execute("UPDATE approvals SET state='accepted',accepted=? WHERE nonce=? AND state='completed'",
            (s.now(),m["challenge"])).rowcount==1,"acceptance conflict")
    return dict(status="ACCEPTED_ONCE",manifestSha256=md,challenge=m["challenge"],result=m["result"],claims=dict(CLAIMS))

def main():
    ap=argparse.ArgumentParser(description=__doc__);subs=ap.add_subparsers(dest="cmd",required=True)
    p=subs.add_parser("init");p.add_argument("--state",type=Path,required=True)
    p=subs.add_parser("prepare");p.add_argument("--out",type=Path,required=True)
    for name in ("approve","execute"):
        p=subs.add_parser(name);p.add_argument("--state",type=Path,required=True)
        p.add_argument("--contract",type=Path,required=True);p.add_argument("--expected-contract-sha256",required=True)
    for name in ("verify","accept"):
        p=subs.add_parser(name)
        if name=="accept":p.add_argument("--state",type=Path,required=True)
        p.add_argument("--bundle",type=Path,required=True);p.add_argument("--trust-key",type=Path,required=True)
        p.add_argument("--expected-key-fingerprint",required=True);p.add_argument("--expected-contract-sha256",required=True)
    a=ap.parse_args()
    try:
        if a.cmd=="init":out=s.init(a.state)
        elif a.cmd=="prepare":
            c=prepare();f.safe.checked_directory(a.out.parent);f.write_new(a.out,c)
            out=dict(status="PREPARED_NOT_AUTHORIZED",contractSha256=sha(f.read(a.out)),challenge=c["nonce"],expiresAt=c["expiresAt"])
        elif a.cmd=="approve":out=approve(a.state,a.contract,a.expected_contract_sha256)
        elif a.cmd=="execute":out=execute(a.state,a.contract,a.expected_contract_sha256)
        else:
            args=(a.bundle,a.trust_key,a.expected_key_fingerprint,a.expected_contract_sha256)
            if a.cmd=="accept":out=accept(a.state,*args)
            else:
                m,md=verified(*args);out=dict(status="SIGNATURE_VERIFIED",manifestSha256=md,ledgerAcceptance="NOT_CHECKED",result=m["result"],claims=m["claims"])
        print(json.dumps(out,indent=2));return 0
    except (ValueError,RuntimeError,TypeError,KeyError,OSError,OverflowError,sqlite3.Error,subprocess.SubprocessError) as e:
        print(json.dumps({"status":"HOLD","error":str(e)}));return 2
if __name__=="__main__":sys.exit(main())

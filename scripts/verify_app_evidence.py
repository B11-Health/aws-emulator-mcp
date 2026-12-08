"""Offline gate: verify recorded evidence consistency, not execution authenticity."""
import argparse
import hashlib
import json
import os
import stat
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASE = {"scripts/app_benchmark.py", "examples/app-benchmark/workloads.py",
        "src/aws_emulator_mcp/server.py", "src/aws_emulator_mcp/sdk_run.py",
        "src/aws_emulator_mcp/aws_sdk.py"}
RECOVERY = BASE | {"scripts/app_recovery.py", "examples/app-benchmark/crash_worker.py"}
LOGISTICS = {"state":"DELIVERED", "sequence":3, "transitions":3, "deliveries":1, "queue-empty":0}
SAAS = {"tenant-a-read":"synthetic-alpha", "tenant-a-index":"tenant-a/invoice-7",
        "tenant-a-sha256":hashlib.sha256(b"synthetic-alpha").hexdigest(),
        "tenant-b-read":"synthetic-bravo", "tenant-b-index":"tenant-b/invoice-7",
        "tenant-b-sha256":hashlib.sha256(b"synthetic-bravo").hexdigest(),
        "unknown-tenant-read":None, "unscoped-index":False}
CRASH = {"initial-effect":None, "crash-exit":73, "effect-after-crash":1, "retry-exit":0,
         "same-message":True, "same-body":True, "effect-after-retry":1, "immediate-receive-count":0}
SPECS = {
    "logistics-final.json": ("logistics", LOGISTICS,
        {"state":"IN_TRANSIT", "sequence":2, "transitions":5, "deliveries":2},
        {"tableAbsent","queueAbsent"}),
    "saas-documents-final.json": ("saas-documents", SAAS,
        {"tenant-a-read":"synthetic-bravo", "tenant-a-index":None, "tenant-b-index":None,
         "unknown-tenant-read":"synthetic-bravo", "unscoped-index":True},
        {"tableAbsent","bucketAbsent"}),
    "crash-after-commit.json": ("crash-after-commit", CRASH,
        {"effect-after-retry":2}, {"tableAbsent","queueAbsent"}),
}

REQUIREMENTS = {
    "logistics": ["SQS.SendMessage", "SQS.ReceiveMessage", "DynamoDB.UpdateItem"],
    "saas-documents": ["S3.PutObject", "S3.GetObject", "DynamoDB.PutItem"],
}
REPORT_FIELDS = {"account", "emulatorVersion", "finishedUnix", "isolation", "mode",
                 "productionParity", "runId", "schemaVersion", "sdk", "source",
                 "startedUnix", "status"}
CONTROL_FIELDS = {"assertions", "cleanup", "resourcePrefix", "status", "violations"}
ASSERTION_FIELDS = {"expected", "id", "observed", "passed"}

class InvalidEvidence(ValueError):
    pass

def require(condition, reason):
    if not condition:
        raise InvalidEvidence(reason)

def exact_fields(obj, fields, label):
    require(isinstance(obj, dict) and set(obj) == fields, label + " fields mismatch")

def equal(a,b):
    return type(a) is type(b) and a == b

def no_duplicate_keys(pairs):
    obj={}
    for key,value in pairs:
        require(key not in obj, "duplicate JSON key: "+key)
        obj[key]=value
    return obj

def invalid_constant(value):
    raise InvalidEvidence("invalid JSON constant: "+value)

def checked_stat(path):
    try:
        info=path.lstat()
    except FileNotFoundError as exc:
        raise InvalidEvidence("missing regular file or directory: "+str(path)) from exc
    reparse=getattr(info,"st_file_attributes",0) & getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0)
    require(not stat.S_ISLNK(info.st_mode) and not reparse,"symlink or reparse point rejected: "+str(path))
    return info

def checked_directory(base):
    base=Path(base).absolute()
    require(".." not in base.parts,"ambiguous base path")
    for p in reversed((base,*base.parents)):
        require(stat.S_ISDIR(checked_stat(p).st_mode),"not a directory: "+str(p))
    return base

def read_regular(base,name,limit=1048576):
    base=checked_directory(base)
    rel=Path(name)
    require(rel.parts and not rel.is_absolute() and ".." not in rel.parts and not rel.drive,"invalid relative path")
    path=base
    for component in rel.parts[:-1]:
        path=path/component
        require(stat.S_ISDIR(checked_stat(path).st_mode),"not a directory: "+str(path))
    path=path/rel.parts[-1]
    before=checked_stat(path)
    require(stat.S_ISREG(before.st_mode),"not a regular file: "+str(rel))
    flags=os.O_RDONLY | getattr(os,"O_BINARY",0) | getattr(os,"O_NOFOLLOW",0) | getattr(os,"O_NONBLOCK",0)
    with os.fdopen(os.open(path,flags),"rb") as stream:
        actual=os.fstat(stream.fileno())
        require(stat.S_ISREG(actual.st_mode),"not a regular file: "+str(rel))
        require((actual.st_dev,actual.st_ino)==(before.st_dev,before.st_ino),"file changed during open")
        require(actual.st_size<=limit,"file too large: "+str(rel))
        data=stream.read(limit+1)
    require(len(data)<=limit,"file too large: "+str(rel))
    return data

def parse_json(data):
    text=data.decode("utf-8")
    depth=0
    quoted=escaped=False
    for ch in text:
        if quoted:
            if escaped:escaped=False
            elif ch=="\\":escaped=True
            elif ch=='"':quoted=False
        elif ch=='"':quoted=True
        elif ch in "[{":
            depth+=1
            require(depth<=64,"JSON nesting exceeds 64")
        elif ch in "]}":depth-=1
    return json.loads(text,object_pairs_hook=no_duplicate_keys,parse_constant=invalid_constant)

def check_evidence_inventory(evidence_dir):
    base=checked_directory(evidence_dir)
    extra={p.name for p in base.iterdir() if p.suffix.lower()==".json"}-set(SPECS)
    require(not extra,"unexpected evidence JSON: "+", ".join(sorted(extra)))

def load_report(path):
    return parse_json(read_regular(path.parent,path.name))

def verify_source(report,root,recovery):
    source=report["source"]
    if not recovery:
        exact_fields(source, {"files", "sha256"}, "source manifest")
    files=source if recovery else source["files"]
    if not recovery:
        require(set(source)=={"files","sha256"}, "unexpected source manifest fields")
        canonical=json.dumps(files,sort_keys=True,separators=(",",":")).encode()
        require(source["sha256"]==hashlib.sha256(canonical).hexdigest(), "manifest hash mismatch")
    exact_fields(files, RECOVERY if recovery else BASE, "source file coverage")
    for name,digest in files.items():
        require(isinstance(digest,str) and re.fullmatch(r"[0-9a-f]{64}",digest),"invalid source digest")
        require(hashlib.sha256(read_regular(root,name)).hexdigest()==digest, "source mismatch: "+name)

def verify_control(control,expected,changes,cleanup,recovery,bad):
    exact_fields(control, CONTROL_FIELDS | ({"defective"} if recovery else {"mutation", "expectedViolations"}), "control")
    require(control["status"]=="PASS","control failed")
    require(control["defective" if recovery else "mutation"] is bad,"control label mismatch")
    rows=control["assertions"]
    require(isinstance(rows,list),"assertions must be a list")
    for row in rows:
        exact_fields(row, ASSERTION_FIELDS | ({"observedPresent"} if recovery else set()), "assertion")
        require(isinstance(row["id"],str),"invalid assertion id")
    ids=[r["id"] for r in rows]
    require(len(ids)==len(set(ids)) and set(ids)==set(expected),"assertion coverage mismatch")
    violations=sorted(changes) if bad else []
    for row in rows:
        key=row["id"]
        require(equal(row["expected"],expected[key]),"changed invariant: "+key)
        observed=changes.get(key,expected[key]) if bad else expected[key]
        require(equal(row["observed"],observed),"unexpected observation: "+key)
        require(row["passed"] is equal(observed,expected[key]),"pass flag mismatch: "+key)
        if recovery:
            require(row["observedPresent"] is True,"missing observation: "+key)
    require(control["violations"]==violations,"violation list mismatch")
    if not recovery:
        require(control["expectedViolations"]==violations,"negative contract mismatch")
    exact_fields(control["cleanup"], cleanup, "cleanup")
    require(all(v is True for v in control["cleanup"].values()),"cleanup not verified")
    prefix=control["resourcePrefix"]
    stem="mcp-recovery-" if recovery else "mcp-bench-"
    suffix="-bad" if bad else "-good"
    require(isinstance(prefix,str) and re.fullmatch(stem+r"[0-9a-f]{20}"+suffix,prefix),"invalid namespace")
    return prefix[:-len(suffix)]

def verify_bundle(root,evidence_dir, *, now=None):
    # Historical reports remain valid; this is a clock sanity check, not freshness.
    now=time.time() if now is None else now
    check_evidence_inventory(evidence_dir)
    run_ids,namespaces=set(),set()
    results=[]
    for filename,(case_id,expected,changes,cleanup) in SPECS.items():
        try:
            report=load_report(evidence_dir/filename)
            recovery=case_id=="crash-after-commit"
            exact_fields(report, REPORT_FIELDS | ({"scenario", "positive", "negative"} if recovery else {"cases"}), "report")
            require(equal(report["schemaVersion"],1),"unsupported schema")
            require(report["status"]=="PASS" and "error" not in report,"report failed")
            require(report["mode"]=="trusted-native-sdk" and report["account"]=="000000000000","not local native SDK evidence")
            require(report["productionParity"]=="UNVERIFIED" and report["isolation"]=="local endpoint; not OS-enforced","unsupported claim")
            run_id=report["runId"]
            require(isinstance(run_id,str) and re.fullmatch(r"[0-9a-f]{32}",run_id) and run_id not in run_ids,"invalid or repeated run ID")
            run_ids.add(run_id)
            start,end=report["startedUnix"],report["finishedUnix"]
            require(type(start) is int and type(end) is int and 0<start<=end,"invalid timestamps")
            require(end <= now + 300, "future timestamp")
            exact_fields(report["sdk"], {"boto3", "botocore"}, "sdk")
            require(all(isinstance(v,str) and re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+",v) for v in report["sdk"].values()), "invalid SDK version")
            require(isinstance(report["emulatorVersion"],str) and re.fullmatch(r"Version: [0-9]+\.[0-9]+\.[0-9]+",report["emulatorVersion"]), "invalid emulator version")
            verify_source(report,root,recovery)
            if recovery:
                require(report["scenario"]==case_id,"unexpected scenario")
                case=report
            else:
                require(isinstance(report["cases"],list) and len(report["cases"])==1,"expected one case")
                case=report["cases"][0]
                exact_fields(case, {"id", "status", "requires", "positive", "negative"}, "case")
                require(case["requires"] == REQUIREMENTS[case_id], "capability declaration mismatch")
                require(case["id"]==case_id and case["status"]=="PASS" and "error" not in case,"unexpected or failed case")
            good=verify_control(case["positive"],expected,changes,cleanup,recovery,False)
            bad=verify_control(case["negative"],expected,changes,cleanup,recovery,True)
            require(good==bad and good not in namespaces,"namespace mismatch or replay")
            namespaces.add(good)
            results.append(dict(scenario=case_id,positiveAssertions=len(expected),detectedViolations=len(changes),cleanupChecks=2*len(cleanup)))
        except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError) as exc:
            raise InvalidEvidence(filename+": "+str(exc)) from exc
    return dict(status="PASS",scope="recorded-evidence-consistency-only",productionParity="UNVERIFIED",
                executionAuthenticity="UNVERIFIED",scenarios=results,
                **{k:sum(r[k] for r in results) for k in ("positiveAssertions","detectedViolations","cleanupChecks")})

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--evidence-dir",type=Path,default=ROOT/"examples/app-benchmark/evidence")
    args=parser.parse_args()
    try:
        result=verify_bundle(ROOT,args.evidence_dir)
    except (OSError,ValueError,RuntimeError) as exc:
        print(json.dumps(dict(status="FAIL",error=str(exc))))
        return 1
    print(json.dumps(result,indent=2))
    return 0

if __name__=="__main__":
    sys.exit(main())

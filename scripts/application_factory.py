"""Prepare exact contracts and verify fresh reports for two fixed application recipes.

Historical consistency, not signed execution proof or authenticated authorization.
Only execute_factory.py launches workloads; this module has no execution interface.
"""
import argparse
import datetime as dt
import hashlib
import json
from pathlib import Path
import re
import secrets
import sys

import analytics_registry as analytics
import architecture_planner as planner
import ecosystem_registry as registry
import verify_app_evidence as safe

ROOT=Path(__file__).resolve().parents[1]
RECIPES={
 "kinesis_stream":("stream_readback","examples/analytics-lab/analytics_lab.py","ecosys-3d3fbf0fcfba4fe8a75a25ee"),
 "host_lake_analytics":("host_analytics","examples/analytics-lab/host_analytics.py","ecosys-0bfc1922cf8044c3b4da6898"),
}
HELPER="examples/ecosystem/astra/tools/native_contracts.py"
BASE="examples/infrastructure-lab/isolated_lab.py"
BINARY_SHA="d22feccbf8fe522ea9c90ce4cb4e4c197f8dcfdd1c3e83e0420a9fd2e5dd7462"
SCOPE="fresh recorded local contract consistency; execution authenticity and production parity unverified"
class InvalidFactory(ValueError):pass
def require(ok,msg):
    if not ok:raise InvalidFactory(msg)
def sha(raw):return hashlib.sha256(raw).hexdigest()
def canonical(value):return json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode("utf-8")
def equal(a,b):return canonical(a)==canonical(b)
def utc():return dt.datetime.now(dt.timezone.utc)
def stamp(value):return value.isoformat(timespec="microseconds")
def time_value(value):
    require(type(value) is str and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{6}\+00:00",value),"invalid UTC timestamp")
    return dt.datetime.fromisoformat(value)
def hex64(value):return type(value) is str and re.fullmatch(r"[a-f0-9]{64}",value) is not None
def exact(obj,fields,msg):
    require(type(obj) is dict and set(obj)==set(fields),msg)
def read(path):return safe.read_regular(Path(path).parent,Path(path).name)
def write_new(path,value):
    with Path(path).open("xb") as out:out.write(canonical(value)+b"\n")

def source_bytes(recipe):
    _,runner,_=RECIPES[recipe]
    return {name:safe.read_regular(ROOT,name) for name in (runner,HELPER,BASE)}

def contract_for(requirements,allow_host,nonce,issued,expires):
    require(type(requirements) is list and all(type(x) is str for x in requirements),"requirements must be list of catalog IDs")
    require(type(allow_host) is bool,"allowHost must be boolean")
    require(type(nonce) is str and re.fullmatch(r"[a-f0-9]{32}",nonce),"invalid contract nonce")
    start,end=time_value(issued),time_value(expires)
    require(dt.timedelta(seconds=1)<=end-start<=dt.timedelta(minutes=10),"contract validity must be 1-600 seconds")
    reg=registry.build()
    plan=planner.plan(reg,",".join(requirements),allow_host,"local")
    require(plan["requirements"]==requirements,"noncanonical requirements")
    selected=plan["selectedRecipe"]
    require(plan["verdict"]=="RECORDED_LOCAL_FIT" and selected in RECIPES,"no executable reviewed recipe: "+plan["verdict"])
    case,runner,reference=RECIPES[selected]
    src=source_bytes(selected)
    # Registry already validates all archived input bytes; bind the exact
    # trusted code snapshot as well, including the offline verifier itself.
    code_names=["scripts/application_factory.py","scripts/execute_factory.py","scripts/architecture_planner.py",
        "scripts/ecosystem_registry.py","scripts/verify_app_evidence.py","scripts/analytics_registry.py",
        "scripts/serverless_registry.py","scripts/infrastructure_registry.py","scripts/domain_registry.py","scripts/adaptive_registry.py"]
    code={x:sha(safe.read_regular(ROOT,x).replace(b"\r\n",b"\n")) for x in code_names}
    return dict(schemaVersion=1,nonce=nonce,issuedAt=issued,expiresAt=expires,
        requirements=requirements,allowHost=allow_host,target="local",recipe=selected,case=case,
        snapshotManifests=plan["snapshotManifests"],runnerSources={k:sha(v) for k,v in src.items()},
        verifierSources=code,referenceRun=reference,emulatorBinarySha256=BINARY_SHA,
        launchPolicy={"network":"loopback_only","pidNamespace":True,"freshHome":True,"filesystemSandbox":False,"maxSeconds":25},
        scope=SCOPE,executionAuthenticity="UNVERIFIED",productionParity="UNVERIFIED")

def prepare(requirements,allow_host):
    now=utc()
    return contract_for(requirements,allow_host,secrets.token_hex(16),stamp(now),stamp(now+dt.timedelta(minutes=10)))

def validate_contract(raw,approved):
    require(hex64(approved) and sha(raw)==approved,"external contract digest mismatch")
    c=safe.parse_json(raw)
    require(type(c) is dict,"contract must be object")
    expected=contract_for(c["requirements"],c["allowHost"],c["nonce"],c["issuedAt"],c["expiresAt"])
    require(equal(c,expected),"contract differs from reviewed recipe or source snapshot")
    return c

def reference(c):
    run=c["referenceRun"]
    raw=safe.read_regular(ROOT,"examples/analytics-lab/evidence/"+run+".json")
    d=safe.parse_json(raw)
    require(sha(canonical(d))==analytics.RUNS[run][3],"reference report changed")
    return d

def replace_ids(value,old,new):
    if type(value) is str:return value.replace(old,new).replace(old.replace("-","_"),new.replace("-","_"))
    if type(value) is list:return [replace_ids(x,old,new) for x in value]
    if type(value) is dict:return {k:replace_ids(v,old,new) for k,v in value.items()}
    return value

def verify_trace(actual,ref):
    require(type(actual) is list and len(actual)<=100,"call trace bound")
    # Only reviewed polling calls can vary in repetition count.
    def bounds(row,count):
        if row["result"]=="responded" and row["service"]=="kinesis":
            if row["operation"]=="DescribeStreamSummary":
                if row["phase"]=="positive":return (1,12)
                if row["phase"]=="cleanup":return (0,11)
            if row["operation"]=="GetRecords" and row["phase"]=="positive":return (1,6)
        return (count,count)
    groups=[]
    for row in ref:
        if groups and equal(groups[-1][0],row):groups[-1][1]+=1
        else:groups.append([row,1])
    pos=0
    for row,count in groups:
        low,high=bounds(row,count)
        seen=0
        while pos<len(actual) and equal(actual[pos],row):
            pos+=1;seen+=1
        require(low<=seen<=high,"ordered trace mismatch: "+row["phase"]+"/"+row["operation"])
    require(pos==len(actual),"unexpected call trace suffix")

def verify_report(c,d,launch_start,launch_end):
    ref=reference(c)
    exact(d,ref,"report schema mismatch")
    run=d["run"]
    require(type(run) is str and re.fullmatch(r"ecosys-[a-f0-9]{24}",run) and run not in analytics.RUNS,"invalid or historical run identity")
    started,finished=time_value(d["started"]),time_value(d["finished"])
    require(launch_start<=started<=finished<=launch_end,"report timestamps outside recorded launch")
    dynamic={"run","started","finished","host","isolation","calls","cases"}
    require(equal({k:v for k,v in d.items() if k not in dynamic},{k:v for k,v in ref.items() if k not in dynamic}),"report static environment mismatch")
    host=d["host"];exact(host,ref["host"],"host schema mismatch")
    require(hex64(host["caFileSha256"]) and type(host["listenerPid"]) is int and 1<host["listenerPid"]<65536,"host dynamic identity mismatch")
    require(equal({k:v for k,v in host.items() if k not in ("caFileSha256","listenerPid")},{k:v for k,v in ref["host"].items() if k not in ("caFileSha256","listenerPid")}),"host static identity mismatch")
    require(host["binarySha256"]==c["emulatorBinarySha256"],"emulator binary mismatch")
    iso=d["isolation"];exact(iso,ref["isolation"],"isolation schema")
    require(equal({k:v for k,v in iso.items() if k!="details"},{k:v for k,v in ref["isolation"].items() if k!="details"}),"isolation scope mismatch")
    details=iso["details"];exact(details,ref["isolation"]["details"],"namespace schema")
    require(equal({k:v for k,v in details.items() if k not in ("netNamespace","pidNamespace")},{"interfaces":["lo"],"mainRoutes":[],"innerPid":1}),"namespace isolation mismatch")
    require(type(details["netNamespace"]) is str and re.fullmatch(r"net:\[\d+\]",details["netNamespace"]) and type(details["pidNamespace"]) is str and re.fullmatch(r"pid:\[\d+\]",details["pidNamespace"]),"namespace identity mismatch")
    require(type(d["cases"]) is list and len(d["cases"])==1,"case count mismatch")
    case=d["cases"][0]
    expected=replace_ids(ref["cases"][0],ref["run"],run)
    exact(case,expected,"case schema mismatch")
    checks=case["checks"]
    require(type(checks) is list and len(checks)==len(expected["checks"]),"assertion count mismatch")
    for row,wanted in zip(checks,expected["checks"]):
        exact(row,wanted,"assertion schema mismatch")
        require(row["name"]==wanted["name"],"assertion order mismatch")
        if row["name"] in ("stream sequence identities","readback sequence identities"):
            seq=row["observed"]
            require(type(seq) is list and len(seq)==len(wanted["observed"]) and all(type(x) is str and re.fullmatch(r"[0-9]{1,129}",x) for x in seq),"sequence receipt format")
            require(all(int(a)<int(b) for a,b in zip(seq,seq[1:])) and equal(seq,row["expected"]),"sequence receipt mismatch")
        else:require(equal(row,wanted),"assertion mismatch: "+row["name"])
    require(equal({k:v for k,v in case.items() if k!="checks"},{k:v for k,v in expected.items() if k!="checks"}),"case verdict or cleanup mismatch")
    verify_trace(d["calls"],ref["calls"])
    return {"run":run,"assertions":len(checks),"cleanupChecks":len(case["cleanup"])}

def verify_bundle(bundle,approved):
    bundle=safe.checked_directory(bundle)
    require({p.name for p in bundle.iterdir()}=={"contract.json","receipt.json","evidence"},"bundle scope mismatch")
    raw=read(bundle/"contract.json")
    c=validate_contract(raw,approved)
    receipt=safe.parse_json(read(bundle/"receipt.json"))
    exact(receipt,{"schemaVersion","contractSha256","started","finished","returnCode","launchStatus","reportFile","reportSha256","binaryBefore","binaryAfter"},"receipt schema mismatch")
    require(type(receipt["schemaVersion"]) is int and receipt["schemaVersion"]==1 and receipt["contractSha256"]==approved,"receipt contract binding mismatch")
    require(receipt["launchStatus"]=="completed" and type(receipt["returnCode"]) is int and receipt["returnCode"]==0,"launch did not complete successfully")
    require(receipt["binaryBefore"]==receipt["binaryAfter"]==c["emulatorBinarySha256"],"launcher binary identity mismatch")
    start,end=time_value(receipt["started"]),time_value(receipt["finished"])
    require(time_value(c["issuedAt"])<=start<=time_value(c["expiresAt"]) and start<=end<=start+dt.timedelta(seconds=30),"receipt outside execution budget or approval window")
    name=receipt["reportFile"]
    require(type(name) is str and re.fullmatch(r"ecosys-[a-f0-9]{24}\.json",name),"report filename invalid")
    evidence=safe.checked_directory(bundle/"evidence")
    require({p.name for p in evidence.iterdir()}=={name},"unexpected evidence inventory")
    report=read(evidence/name)
    require(hex64(receipt["reportSha256"]) and sha(report)==receipt["reportSha256"],"report digest mismatch")
    d=safe.parse_json(report)
    result=verify_report(c,d,start,end)
    require(name==result["run"]+".json","report name and run differ")
    return dict(status="PASS",contractSha256=approved,reportSha256=sha(report),recipe=c["recipe"],**result,
        scope=SCOPE,executionAuthenticity="UNVERIFIED",productionParity="UNVERIFIED",authorization="DIGEST_MATCH_ONLY")

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    sub=ap.add_subparsers(dest="cmd",required=True)
    p=sub.add_parser("prepare");p.add_argument("--requirements",required=True);p.add_argument("--allow-host",action="store_true");p.add_argument("--out",type=Path,required=True)
    v=sub.add_parser("verify");v.add_argument("--bundle",type=Path,required=True);v.add_argument("--expected-contract-sha256",required=True)
    a=ap.parse_args()
    try:
        if a.cmd=="prepare":
            c=prepare([x.strip() for x in a.requirements.split(",")],a.allow_host)
            safe.checked_directory(a.out.parent)
            write_new(a.out,c)
            print(json.dumps({"status":"PREPARED_NOT_AUTHORIZED","contract":str(a.out),"contractSha256":sha(read(a.out)),"recipe":c["recipe"],"expiresAt":c["expiresAt"]},indent=2))
        else:print(json.dumps(verify_bundle(a.bundle,a.expected_contract_sha256),indent=2))
        return 0
    except (ValueError,RuntimeError,TypeError,KeyError,OSError,OverflowError) as exc:
        print(json.dumps({"status":"HOLD","error":str(exc)}));return 2
if __name__=="__main__":sys.exit(main())

"""Verify challenge-bound separate-process observations; no execution or live AWS.

A PASS is consistency of recorded observations, not authenticated freshness
or protection from a malicious process under the same operating-system user.
"""
import argparse,hashlib,json,re,sys
from pathlib import Path
import verify_app_evidence as safe
ROOT=Path(__file__).resolve().parents[1]
LAB=ROOT/"examples/observation-lab"
class InvalidObservation(ValueError):pass
def need(ok,msg):
    if not ok:raise InvalidObservation(msg)
def sha(b):return hashlib.sha256(b).hexdigest()
def canon(x):return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def same(a,b,msg):need(canon(a)==canon(b),msg)
def expected(name,challenge):
    unique=[[f"sale-{i}-{challenge}",r,n] for i,r,n in [(1,"east",10),(2,"west",7),(3,"east",15),(4,"west",3)]]
    rows=unique+[unique[1]]
    csv=("id,region,amount\n"+"".join(",".join(map(str,row))+"\n" for row in rows)).encode()
    summary={"challenge":challenge,"regions":[["east",25,2],["west",10,2]],"uniqueSales":4}
    corrupted={**summary,"regions":[["east",999,2],["west",10,2]]}
    live={"local STS identity":"000000000000","stream state":["ACTIVE",1],"complete shard inventory":[1,False],
        "exact event bytes":[sha(json.dumps(x,separators=(",",":")).encode()) for x in rows],
        "strict sequence order":True,"partition keys":["synthetic-sales"]*5,"bounded trailing events":[],
        "complete object inventory":[["input/sales.csv","results/summary.json"],False,False],
        "exact source object":sha(csv),"exact published result":sha(canon(summary)),
        "catalog database":name.replace("-","_"),"catalog source":"s3://"+name+"/input/",
        "catalog schema":[["id","string"],["region","string"],["amount","int"]],
        "durable rows":unique,"independent SQL aggregates":[["east",25,2],["west",10,2]]}
    absent={"local STS identity":"000000000000","stream absent":True,"bucket absent":True,"catalog table absent":True,"catalog database absent":True,"SQLite files absent":[]}
    return live,absent,sha(canon(corrupted))
def trace(calls,mode):
    need(type(calls) is list and len(calls)<=17,"observer trace bound")
    if mode=="absent":
        seq=[("sts","GetCallerIdentity",200,None),("kinesis","DescribeStreamSummary",400,"ResourceNotFoundException"),
            ("s3","HeadBucket",404,"404"),("glue","GetTable",400,"EntityNotFoundException"),
            ("glue","GetDatabase",400,"EntityNotFoundException")]
    else:
        fixed=[("sts","GetCallerIdentity"),("kinesis","DescribeStreamSummary"),("kinesis","ListShards"),("kinesis","GetShardIterator")]
        tail=[("s3","ListObjectsV2"),("s3","GetObject"),("s3","GetObject"),("glue","GetDatabase"),("glue","GetTable")]
        count=len(calls)-len(fixed)-len(tail)
        need(3<=count<=8,"observer stream polling bound")
        seq=[(s,o,200,None) for s,o in fixed+[("kinesis","GetRecords")]*count+tail]
    rows=[dict(service=s,operation=o,http=h,**({"code":c} if c is not None else {})) for s,o,h,c in seq]
    same(calls,rows,"ordered read-only observation trace mismatch")
def checks(rows,values,changed=None):
    need(type(rows) is list and len(rows)==len(values),"observation check count")
    for row,(label,value) in zip(rows,values.items()):
        observed=changed[1] if changed and changed[0]==label else value
        same(row,{"name":label,"observed":observed,"expected":value,"pass":not(changed and changed[0]==label)},"observation mismatch: "+label)

def verify(d,challenge):
    need(type(challenge) is str and re.fullmatch(r"[a-f0-9]{32}",challenge),"external challenge format")
    name=d["run"]
    need(type(name) is str and re.fullmatch(r"ecosys-[a-f0-9]{24}",name),"run identity")
    same(d["challenge"],challenge,"external challenge mismatch")
    same([d["requestedCase"],d["result"],d["account"],d["origin"],d["sdk"],d["sqliteVersion"],d["parity"],d["architecture"]],
        ["observed_analytics","pass","000000000000","https://127.0.0.1:9297","1.44.20","3.45.1","unmeasured","host-mediated SQLite analytics; not Athena or RDS"],"run scope")
    for field,path in (("workloadSha256","examples/observation-lab/observed_analytics.py"),("observerSha256","examples/observation-lab/live_observer.py"),
                       ("runnerBaseSha256","examples/infrastructure-lab/isolated_lab.py"),("sourceSha256","examples/ecosystem/astra/tools/native_contracts.py")):
        same(d[field],sha(safe.read_regular(ROOT,path)),"source binding: "+field)
    same(d["host"]["binarySha256"],"d22feccbf8fe522ea9c90ce4cb4e4c197f8dcfdd1c3e83e0420a9fd2e5dd7462","binary identity")
    same(d["host"]["telemetryFlag"],"off","telemetry")
    same(d["teardown"],{"ownedEmulatorExited":True,"exitCode":0,"namespaceExitExpected":True,"sameSessionCleanupRequiredForPass":True},"teardown")
    ns=d["isolation"]["details"]
    same([ns["interfaces"],ns["mainRoutes"],ns["innerPid"],d["isolation"]["filesystem"]],[["lo"],[],1,"not sandboxed"],"namespace scope")
    need(re.fullmatch(r"net:\[\d+\]",ns["netNamespace"]) and re.fullmatch(r"pid:\[\d+\]",ns["pidNamespace"]),"namespace format")
    live,absent,corrupt=expected(name,challenge)
    same(len(d["cases"]),1,"case count")
    c=d["cases"][0]
    same([c["id"],c["behavior"]],["observed_analytics","pass"],"case verdict")
    need("error" not in c and "failedCheck" not in c,"case failure")
    resources=[name+" local SQLite",name.replace("-","_")+" table",name.replace("-","_")+" database",name+" bucket",name+" stream"]
    same(c["cleanup"],[{"resource":r,"absence":"verified"} for r in resources],"producer cleanup scope")
    pc={x["name"]:x for x in c["checks"]}
    need(len(c["checks"])==len(pc)==66,"producer check count")
    for key,x in pc.items():same(x["observed"],x["expected"],"producer check mismatch: "+key)
    for key,val in (("valid first insert visible inside transaction",[f"sale-5-{challenge}","east",99]),
        ("invalid second insert check constraint","SQLITE_CONSTRAINT_CHECK"),("complete empty bucket",[[],False,False]),
        ("transaction rollback exact",live["durable rows"]),("replay unchanged",live["durable rows"]),("observer read corrupted bytes",corrupt)):
        same(pc[key]["observed"],val,"producer invariant: "+key)
    seq=pc["stream sequence identities"]["observed"]
    need(type(seq) is list and len(seq)==5 and all(type(x) is str and re.fullmatch(r"[0-9]{1,129}",x) for x in seq) and all(int(a)<int(b) for a,b in zip(seq,seq[1:])),"receipt order")
    observations=d["observations"]
    same([x["stage"] for x in observations],["baseline","corrupt_summary","restored","post_cleanup"],"stage order")
    pids=[]
    for entry in observations:
        stage=entry["stage"];o=entry["observation"]
        negative=stage=="corrupt_summary";mode="absent" if stage=="post_cleanup" else "live"
        same(entry["returnCode"],3 if negative else 0,"observer exit: "+stage)
        same([o["schemaVersion"],o["run"],o["challenge"],o["mode"],o["sourceSha256"],o["netNamespace"],o["pidNamespace"]],
            [1,name,challenge,mode,d["observerSha256"],ns["netNamespace"],ns["pidNamespace"]],"observer identity")
        need(type(o["pid"]) is int and o["pid"]>1 and o["pid"]!=d["host"]["listenerPid"],"observer PID")
        pids.append(o["pid"])
        same(o["scope"],"separate read-only process; same OS trust domain","observer scope")
        same(o["result"],"mismatch" if negative else "pass","observer verdict")
        same(o["failedChecks"],["exact published result"] if negative else [],"negative control verdict")
        checks(o["checks"],absent if mode=="absent" else live,("exact published result",corrupt) if negative else None)
        trace(o["calls"],mode)
        if mode=="live":same(o["sequenceReceipts"],seq,"observer receipt binding")
        else:need("sequenceReceipts" not in o,"unexpected cleanup receipts")
    need(len(set(pids))==4,"observer process identities repeated")
    return dict(status="PASS",run=name,challenge=challenge,producerAssertions=66,observerComparisons=51,
        intendedMismatches=1,scopedCleanupChecks=5,executionAuthenticity="UNVERIFIED",productionParity="UNVERIFIED",
        scope="recorded separate-process observation consistency; same OS trust domain")
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--report",type=Path,required=True);p.add_argument("--expected-challenge",required=True)
    a=p.parse_args()
    try:
        print(json.dumps(verify(safe.parse_json(safe.read_regular(a.report.parent,a.report.name)),a.expected_challenge),indent=2));return 0
    except (ValueError,KeyError,TypeError,OSError,RuntimeError) as e:
        print(json.dumps({"status":"HOLD","error":str(e)}));return 2
if __name__=="__main__":sys.exit(main())

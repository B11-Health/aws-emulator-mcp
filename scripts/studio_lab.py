"""Fixed native stream report inspection. Consistency only, not execution proof."""
import argparse,datetime as dt,hashlib,json,re,sys
from pathlib import Path
import verify_app_evidence as safe
ROOT=Path(__file__).resolve().parents[1]
REFERENCE="examples/analytics-lab/evidence/ecosys-3d3fbf0fcfba4fe8a75a25ee.json"
PINS={"examples/analytics-lab/analytics_lab.py":"8226eb366df55ee38b191ca10957f48f096e6cc51a6f1889f404b3323b023804",
      "examples/infrastructure-lab/isolated_lab.py":"8dd760486668930f1bc859b3fcd8953355a32213aea030c0c1e4b6713df9a1eb",
      "examples/ecosystem/astra/tools/native_contracts.py":"4fa7a6004ed72c7b5027b094530d0dc4445faf048ee41e57065901d43f7fd934"}
RUN=r"ecosys-[0-9a-f]{24}"
LIMITS={"executionAuthenticity":"UNVERIFIED","productionParity":"UNVERIFIED","currentHealth":"NOT_CHECKED","executionAuthority":"NONE","deployment":"HOLD"}
def need(ok,msg):
    if not ok:raise ValueError(msg)
def sha(raw):return hashlib.sha256(raw).hexdigest()
def same(a,b):return json.dumps(a,sort_keys=True,allow_nan=False)==json.dumps(b,sort_keys=True,allow_nan=False)
def require_equal(a,b,msg):need(same(a,b),msg)
def ref():
    for name,digest in PINS.items():need(sha(safe.read_regular(ROOT,name))==digest,"source pin mismatch: "+name)
    raw=safe.read_regular(ROOT,REFERENCE)
    need(sha(raw)=="50e3635003b9f6ebbfcf18b6aa6dd518ff99a64727d95f261b2dbc2aea195f4e","reference report pin")
    return safe.parse_json(raw)
def inspect(raw):
    d=safe.parse_json(raw);r=ref()
    require_equal(sorted(d),sorted(r),"report fields")
    run=d["run"];need(type(run) is str and re.fullmatch(RUN,run),"run ID")
    for k in ("schemaVersion","baseCommit","origin","region","sdk","sourceSha256","probes","parity","workloadSha256","requestedCase","runnerBaseSha256","account","result","teardown"):
        require_equal(d[k],r[k],"report mismatch: "+k)
    start,end=(dt.datetime.fromisoformat(d[k]) for k in ("started","finished"))
    need(start.tzinfo is not None and end.tzinfo is not None and 0<=(end-start).total_seconds()<=35,"time bounds")
    host=d["host"];require_equal(sorted(host),sorted(r["host"]),"host fields")
    for k in ("build","binarySha256","telemetryFlag"):require_equal(host[k],r["host"][k],"host "+k)
    need(type(host["listenerPid"]) is int and host["listenerPid"]>1 and type(host["caFileSha256"]) is str and re.fullmatch("[a-f0-9]{64}",host["caFileSha256"]),"host metadata")
    iso=d["isolation"];require_equal(sorted(iso),sorted(r["isolation"]),"isolation fields")
    for k in ("network","process","filesystem"):require_equal(iso[k],r["isolation"][k],"isolation "+k)
    detail=iso["details"];require_equal(sorted(detail),sorted(r["isolation"]["details"]),"namespace fields")
    for k in ("interfaces","mainRoutes","innerPid"):require_equal(detail[k],r["isolation"]["details"][k],"namespace "+k)
    for k,prefix in (("netNamespace","net"),("pidNamespace","pid")):need(type(detail[k]) is str and re.fullmatch(prefix+r":\[[0-9]+\]",detail[k]),"namespace identity")
    need(type(d["cases"]) is list and len(d["cases"])==1,"one reviewed case required")
    c=d["cases"][0];expected=r["cases"][0]
    require_equal(sorted(c),sorted(expected),"case fields")
    require_equal(c["id"],"stream_readback","case ID");require_equal(c["behavior"],"pass","case behavior")
    require_equal(c["cleanup"],[{"resource":run+" stream","absence":"verified"}],"cleanup mismatch")
    need(type(c["checks"]) is list and len(c["checks"])==11,"assertion inventory")
    for a,b in zip(c["checks"],expected["checks"]):
        require_equal(sorted(a),sorted(b),"assertion fields")
        require_equal(a["name"],b["name"],"assertion sequence")
        if a["name"]=="readback sequence identities":
            seq=a["observed"]
            need(type(seq) is list and len(seq)==3 and all(type(x) is str and re.fullmatch("[0-9]{1,129}",x) for x in seq) and len(set(int(x) for x in seq))==3,"sequence receipt shape")
            need([int(x) for x in seq]==sorted(int(x) for x in seq),"sequence ordering")
            require_equal(a["expected"],seq,"receipt comparison")
        else:
            require_equal(a["observed"],b["observed"],"observed "+a["name"])
            require_equal(a["expected"],b["expected"],"expected "+a["name"])
    # Explicit sequence of SDK calls, with bounded readiness/deletion polling.
    def call(phase,op,code=None):
        row={"case":"preflight" if phase=="preflight" else "stream_readback","phase":phase,"service":"sts" if phase=="preflight" else "kinesis","operation":op,"http":400 if code else 200,"result":"api_error" if code else "responded"}
        if code:row["code"]=code
        return row
    calls=d["calls"];need(type(calls) is list and 15<=len(calls)<=40,"call count")
    i=0
    def take(row):
        nonlocal i
        need(i<len(calls) and same(calls[i],row),"call trace at "+str(i));i+=1
    def repeat(row,lo,hi):
        nonlocal i
        n=0
        while i<len(calls) and same(calls[i],row):i+=1;n+=1
        need(lo<=n<=hi,"poll bound")
    missing="ResourceNotFoundException"
    take(call("preflight","GetCallerIdentity"));take(call("precondition","DescribeStreamSummary",missing))
    take(call("positive","CreateStream"));repeat(call("positive","DescribeStreamSummary"),1,12)
    take(call("positive","ListShards"))
    for _ in range(3):take(call("positive","PutRecord"))
    take(call("positive","GetShardIterator"));repeat(call("positive","GetRecords"),1,5)
    take(call("negative","PutRecord",missing));take(call("negative","GetRecords"))
    take(call("cleanup","DeleteStream"));repeat(call("cleanup","DescribeStreamSummary"),0,11)
    take(call("cleanup","DescribeStreamSummary",missing));take(call("cleanup","DescribeStreamSummary",missing))
    need(i==len(calls),"extra calls")
    return {"run":run,"status":"RECORDED_CONSISTENCY_PASS","reportSha256":sha(raw),"started":d["started"],"finished":d["finished"],"durationSeconds":round((end-start).total_seconds(),3),"emulatorVersion":host["build"][0],"sdk":d["sdk"],"assertions":c["checks"],"cleanup":c["cleanup"],"calls":calls,"ownedEmulatorExited":True,**LIMITS}

def inventory(directory):
    directory=Path(directory)
    if not directory.exists():return {"runs":[],"invalid":[],"scope":"Operator-imported native stream reports; not current health",**LIMITS}
    safe.checked_directory(directory)
    paths=sorted(directory.iterdir())
    need(len(paths)<=50,"Lab report limit: 50 entries")
    runs=[];invalid=[]
    for p in paths:
        if not re.fullmatch(RUN+r"\.json",p.name):continue
        try:
            row=inspect(safe.read_regular(directory,p.name))
            need(p.name==row["run"]+".json","file/run mismatch")
            runs.append(row)
        except (ValueError,OSError,KeyError,TypeError,RuntimeError,OverflowError,AttributeError,RecursionError):
            invalid.append({"run":p.stem,"status":"HOLD_INVALID_REPORT"})
    return {"runs":sorted(runs,key=lambda r:r["finished"],reverse=True),"invalid":invalid,"scope":"Operator-imported native stream reports; not current health",**LIMITS}

def import_report(state,report):
    # Only explicit local operator CLI imports. No web/MCP write endpoint.
    from studio_control import external
    state=external(state);need(state.is_file(),"Existing Studio state required")
    report=Path(report).absolute()
    raw=safe.read_regular(report.parent,report.name)
    row=inspect(raw)
    folder=state.parent/"lab-runs"
    folder.mkdir(exist_ok=True);safe.checked_directory(folder)
    need(len(list(folder.iterdir()))<50,"Lab report limit reached")
    with (folder/(row["run"]+".json")).open("xb") as f:f.write(raw)
    return {"run":row["run"],"reportSha256":row["reportSha256"],"status":row["status"],**LIMITS}

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--state",type=Path,required=True)
    p.add_argument("--import-report",type=Path,required=True)
    a=p.parse_args();print(json.dumps(import_report(a.state,a.import_report),indent=2))

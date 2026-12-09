"""Fixed stream experiment requests. Local operator approval only; no remote execution."""
import argparse,datetime as dt,hashlib,json,os,re,subprocess,sys,time
from pathlib import Path
from studio_control import Control,canon,now,uid,shape,external,need
import studio_lab as lab
ROOT=Path(__file__).resolve().parents[1]
BINARY="/home/codeg/.local/bin/aws-emulator"
SDK="/home/codeg/.local/share/aws-emulator-mcp-agent-benchmark/venv/bin/python"
BINARY_SHA="d22feccbf8fe522ea9c90ce4cb4e4c197f8dcfdd1c3e83e0420a9fd2e5dd7462"
RECIPE="kinesis-stream-readback"
WINDOW=600
RUN_WINDOW=90
MAX=50
def digest(obj):return hashlib.sha256(canon(obj).encode()).hexdigest()
def contract(id,created):
    return {"schemaVersion":1,"request":id,"created":created,"expires":created+WINDOW,
        "recipe":RECIPE,"runner":"examples/analytics-lab/analytics_lab.py","case":"stream_readback",
        "sources":dict(lab.PINS),"binarySha256":BINARY_SHA,"sdkVersion":"1.44.20",
        "origin":"https://127.0.0.1:9297","account":"000000000000",
        "isolation":"disposable Linux network/PID namespaces; not filesystem sandbox",
        "maxRunnerSeconds":35,"approval":"LOCAL_OPERATOR_CLI_ONLY","deployment":"HOLD"}
class Requests:
    def __init__(self,c):
        self.c=c
        with c.tx() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS lab_requests(
              id TEXT PRIMARY KEY, created INTEGER NOT NULL, expires INTEGER NOT NULL,
              contract TEXT NOT NULL, digest TEXT NOT NULL UNIQUE, state TEXT NOT NULL,
              claimed INTEGER, deadline INTEGER, finished INTEGER, stage TEXT NOT NULL,
              run TEXT UNIQUE, report_hash TEXT UNIQUE, report BLOB);
            """)
        with c.tx() as db:
            if "clock" not in {r["name"] for r in db.execute("PRAGMA table_info(lab_requests)")}:
                db.execute("ALTER TABLE lab_requests ADD COLUMN clock TEXT")
    def expire(self,db):
        t=now()
        db.execute("UPDATE lab_requests SET state='expired',finished=?,stage='request expired' WHERE state='pending' AND expires<=?",(t,t))
        db.execute("UPDATE lab_requests SET state='hold',finished=?,stage='operator run deadline elapsed; inspect retained artifacts' WHERE state='running' AND deadline<=?",(t,t))
    def get(self,db,id):
        need(type(id) is str and re.fullmatch("[a-f0-9]{24}",id),"invalid request ID")
        r=db.execute("SELECT * FROM lab_requests WHERE id=?",(id,)).fetchone()
        need(r is not None,"unknown experiment request");return r
    def view(self,r):
        return {**{k:r[k] for k in ("id","created","expires","digest","state","claimed","finished","stage","run","report_hash")},
            "contract":json.loads(r["contract"]),"clock":json.loads(r["clock"]) if r["clock"] else None,"release":"HOLD"}
    def api(self,action,args):
        with self.c.tx() as db:
            self.expire(db)
            if action=="snapshot":
                shape(args,())
                return {"requests":[self.view(r) for r in db.execute("SELECT * FROM lab_requests ORDER BY created DESC,id")],
                    "recipe":RECIPE,"approval":"LOCAL_OPERATOR_CLI_ONLY","executionAuthority":"NONE","deployment":"HOLD"}
            if action=="create":
                shape(args,())
                need(db.execute("SELECT COUNT(*) FROM lab_requests").fetchone()[0]<MAX,"request limit")
                lab.ref()
                id=uid();t=now();obj=contract(id,t);h=digest(obj)
                db.execute("INSERT INTO lab_requests(id,created,expires,contract,digest,state,stage) VALUES(?,?,?,?,?,'pending','awaiting local approval')",(id,t,t+WINDOW,canon(obj),h))
                return self.view(self.get(db,id))
            if action=="cancel":
                shape(args,("request",));r=self.get(db,args["request"])
                need(r["state"]=="pending","only pending requests can be canceled")
                db.execute("UPDATE lab_requests SET state='canceled',finished=?,stage='canceled before approval' WHERE id=?",(now(),r["id"]))
                return self.view(self.get(db,r["id"]))
            raise ValueError("unknown experiment request action")
    def claim(self,id,h):
        with self.c.tx() as db:
            self.expire(db);r=self.get(db,id)
            need(r["state"]=="pending" and r["expires"]>now(),"request unavailable or already consumed")
            obj=contract(id,r["created"])
            need(r["contract"]==canon(obj) and r["expires"]==obj["expires"] and r["digest"]==digest(obj)==h,"contract digest mismatch")
            need(not db.execute("SELECT 1 FROM lab_requests WHERE state='running'").fetchone(),"another experiment running")
            lab.ref()
            t=now()
            db.execute("UPDATE lab_requests SET state='running',claimed=?,deadline=?,stage='local approval recorded; checking fixed environment' WHERE id=?",(t,t+RUN_WINDOW,id))
            return obj
    def stage(self,id,label):
        with self.c.tx() as db:
            self.expire(db);r=self.get(db,id)
            need(r["state"]=="running","experiment no longer running")
            db.execute("UPDATE lab_requests SET stage=? WHERE id=?",(label,id))
    def fail(self,id):
        with self.c.tx() as db:
            db.execute("UPDATE lab_requests SET state='hold',finished=?,stage='experiment stopped; retained output requires review' WHERE id=? AND state='running'",(now(),id))
    def finish(self,id,raw,clock):
        row=lab.inspect(raw)
        with self.c.tx() as db:
            self.expire(db);r=self.get(db,id)
            need(r["state"]=="running","request no longer active")
            start,end=(dt.datetime.fromisoformat(row[k]).timestamp() for k in ("started","finished"))
            check_clock(clock,r["claimed"],r["deadline"],start,end)
            imported=lab.inventory(self.c.path.parent/"lab-runs")
            need(row["run"] not in {x["run"] for x in imported["runs"]+imported["invalid"]},"already imported run")
            need(not db.execute("SELECT 1 FROM lab_requests WHERE run=? OR report_hash=?",(row["run"],row["reportSha256"])).fetchone(),"report already accepted")
            db.execute("UPDATE lab_requests SET state='complete',finished=?,stage='recorded report consistency passed',run=?,report_hash=?,report=?,clock=? WHERE id=?",
                (now(),row["run"],row["reportSha256"],raw,canon(clock),id))
            return self.view(self.get(db,id))
    def reports(self):
        with self.c.tx() as db:
            rows=db.execute("SELECT * FROM lab_requests WHERE state='complete'").fetchall()
        runs=[];invalid=[]
        for r in rows:
            try:
                result=lab.inspect(r["report"])
                need(result["run"]==r["run"] and result["reportSha256"]==r["report_hash"],"stored report changed")
                obj=contract(r["id"],r["created"])
                need(r["contract"]==canon(obj) and r["digest"]==digest(obj),"stored contract changed")
                start,end=(dt.datetime.fromisoformat(result[k]).timestamp() for k in ("started","finished"))
                check_clock(json.loads(r["clock"]),r["claimed"],r["deadline"],start,end)
                obj=contract(r["id"],r["created"])
                need(r["contract"]==canon(obj) and r["digest"]==digest(obj),"stored contract changed")
                start,end=(dt.datetime.fromisoformat(result[k]).timestamp() for k in ("started","finished"))
                check_clock(json.loads(r["clock"]),r["claimed"],r["deadline"],start,end)
                obj=contract(r["id"],r["created"])
                need(r["contract"]==canon(obj) and r["digest"]==digest(obj),"stored contract changed")
                start,end=(dt.datetime.fromisoformat(result[k]).timestamp() for k in ("started","finished"))
                check_clock(json.loads(r["clock"]),r["claimed"],r["deadline"],start,end)
                obj=contract(r["id"],r["created"])
                need(r["contract"]==canon(obj) and r["digest"]==digest(obj),"stored contract changed")
                start,end=(dt.datetime.fromisoformat(result[k]).timestamp() for k in ("started","finished"))
                check_clock(json.loads(r["clock"]),r["claimed"],r["deadline"],start,end)
                result["requestId"]=r["id"];runs.append(result)
            except (ValueError,OSError,KeyError,TypeError,RuntimeError,AttributeError):
                invalid.append({"run":r["run"],"status":"HOLD_INVALID_REPORT"})
        return runs,invalid

def host_path(path):
    p=Path(path).resolve()
    if os.name=="nt":
        need(re.fullmatch("[A-Za-z]:",p.drive) is not None,"local drive required")
        s="/mnt/"+p.drive[0].lower()+"/"+p.as_posix()[3:]
        need(re.fullmatch(r"/[A-Za-z0-9_./-]+",s),"this WSL preview needs a simple local path without spaces")
        return s
    need(sys.platform.startswith("linux"),"native Linux/WSL host required")
    return str(p)
def host_prefix():
    if os.name=="nt":
        wsl=Path(os.environ.get("SystemRoot","C:/Windows"))/"System32/wsl.exe"
        need(wsl.is_file(),"WSL not installed")
        return [str(wsl),"-d","Ubuntu","--"]
    need(sys.platform.startswith("linux"),"native Linux/WSL host required")
    return []
def binary_check(prefix):
    raw=subprocess.check_output([*prefix,"/usr/bin/sha256sum",BINARY],timeout=8)
    need(raw.decode("ascii").split()[0]==BINARY_SHA,"reviewed emulator binary unavailable or changed")
def check_clock(clock,claimed,deadline,start,end):
    # Runner timestamps are measured in WSL's clock domain. The ledger
    # remains on the Windows clock. Both samples must be close to host UTC.
    import math
    shape(clock,("before","after"))
    b,a=clock["before"],clock["after"]
    for sample in (b,a):
        shape(sample,("hostBefore","runner","hostAfter"))
        need(all(type(v) in (int,float) and math.isfinite(v) for v in sample.values()),"invalid clock sample")
        x,y,z=(sample[k] for k in ("hostBefore","runner","hostAfter"))
        need(0<=z-x<=8 and x-5<=y<=z+5,"runner/host clock sample out of bounds")
    need(claimed<=b["hostBefore"]<=b["hostAfter"]<=a["hostBefore"]<=a["hostAfter"]<=deadline and a["hostAfter"]<=time.time(),"host run window mismatch")
    need(0<=a["runner"]-b["runner"]<=50,"runner elapsed bound")
    need(b["runner"]<=start<=end<=a["runner"],"report outside measured runner clock window")
    # Compare elapsed ranges, not the absolute offsets.
    low=a["hostBefore"]-b["hostAfter"];high=a["hostAfter"]-b["hostBefore"]
    need(low-3<=a["runner"]-b["runner"]<=high+3,"runner clock drift")
def clock_sample(prefix):
    before=time.time()
    raw=subprocess.check_output([*prefix,"/usr/bin/date","+%s.%N"],timeout=8)
    after=time.time()
    return {"hostBefore":before,"runner":float(raw.decode("ascii").strip()),"hostAfter":after}

def execute(req,id,h):
    # This is deliberately a terminal-only entrypoint. No HTTP/MCP code
    # calls execute(), and no arbitrary command, endpoint or recipe is accepted.
    obj=req.claim(id,h)
    try:
        root=req.c.path.parent/"lab-experiments"
        root.mkdir(exist_ok=True);lab.safe.checked_directory(root)
        work=root/id
        work.mkdir(mode=0o700)
        source=work/"source";source.mkdir()
        out=work/"output";out.mkdir()
        prefix=host_prefix()
        binary_check(prefix)
        for name,d in obj["sources"].items():
            raw=lab.safe.read_regular(ROOT,name)
            need(lab.sha(raw)==d,"runner source changed")
            p=source/name;p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(raw)
        runner=host_path(source/obj["runner"]);folder=host_path(out)
        req.stage(id,"running reviewed synthetic stream experiment")
        cmd=[*prefix,"/usr/bin/timeout","--kill-after=3s","35s","/usr/bin/unshare","-Urnpf","--kill-child","--mount-proc","--",SDK,"-I","-B",runner,"stream_readback",folder]
        before=clock_sample(prefix)
        with (work/"stdout.log").open("xb") as log,(work/"stderr.log").open("xb") as err:
            result=subprocess.run(cmd,stdout=log,stderr=err,timeout=43)
        after=clock_sample(prefix)
        req.stage(id,"validating exact report and cleanup")
        need(result.returncode==0,"runner failed; raw output retained")
        binary_check(prefix)
        for name,d in obj["sources"].items():
            need(lab.sha(lab.safe.read_regular(source,name))==d,"runner snapshot changed")
        paths=list(out.iterdir())
        need(len(paths)==1 and re.fullmatch(lab.RUN+r"\.json",paths[0].name),"expected one report")
        raw=lab.safe.read_regular(out,paths[0].name)
        need(lab.inspect(raw)["run"]+".json"==paths[0].name,"report name mismatch")
        return req.finish(id,raw,{"before":before,"after":after})
    except (Exception,KeyboardInterrupt):
        req.fail(id)
        raise
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--state",type=Path,required=True)
    sub=p.add_subparsers(dest="action",required=True)
    sub.add_parser("status")
    run=sub.add_parser("approve-run",help="Locally approve and execute the exact fixed contract once")
    run.add_argument("--request",required=True);run.add_argument("--digest",required=True)
    a=p.parse_args()
    try:
        state=external(a.state);need(state.is_file(),"existing Studio state required")
        req=Requests(Control(state))
        result=req.api("snapshot",{}) if a.action=="status" else execute(req,a.request,a.digest)
        print(json.dumps(result,indent=2));return 0
    except (ValueError,OSError,RuntimeError,subprocess.SubprocessError,KeyboardInterrupt) as exc:
        print("Experiment stopped: "+str(exc)[:200],file=sys.stderr);return 2
if __name__=="__main__":raise SystemExit(main())

"""Fixed synthetic ride-dispatch integration test using the standard SDK."""
import concurrent.futures
import hashlib
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import closing
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from allocation import Allocation
spec=importlib.util.spec_from_file_location("isolated_lab",HERE.parent/"infrastructure-lab/isolated_lab.py")
lab=importlib.util.module_from_spec(spec);spec.loader.exec_module(lab)

class SerialClient:
    def __init__(self,r):self.r=r
    def get_item(self,**kw):return self.r.call("dynamodb","GetItem",**kw)
    def put_item(self,**kw):return self.r.call("dynamodb","PutItem",**kw)
    def transact_write_items(self,**kw):return self.r.call("dynamodb","TransactWriteItems",**kw)

def atomic_allocation(r,n):
    table=r.name
    def absent():r.missing("dynamodb","DescribeTable",{"ResourceNotFoundException"},TableName=table)
    absent()
    def describe():
        try:return r.call("dynamodb","DescribeTable",TableName=table)["Table"]["TableStatus"]
        except n.ClientError as exc:
            if exc.response["Error"]["Code"]=="ResourceNotFoundException":return "ABSENT"
            raise
        except n.botocore.exceptions.ReadTimeoutError:return "READ_TIMEOUT"
    def remove():
        deadline=time.monotonic()+7
        while time.monotonic()<deadline:
            state=describe()
            if state=="ABSENT":return
            if state=="ACTIVE":
                r.call("dynamodb","DeleteTable",TableName=table);break
            time.sleep(.25)
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            if describe()=="ABSENT":return
            time.sleep(.25)
        raise n.CheckFailure("table deletion deadline")
    r.cleanup(table+" table",remove,absent)
    r.phase="positive"
    r.call("dynamodb","CreateTable",TableName=table,AttributeDefinitions=[{"AttributeName":"id","AttributeType":"S"}],KeySchema=[{"AttributeName":"id","KeyType":"HASH"}],BillingMode="PAY_PER_REQUEST")
    deadline=time.monotonic()+8
    status="UNKNOWN";r.data["readiness"]=[]
    while time.monotonic()<deadline:
        status=describe();r.data["readiness"].append(status)
        if status=="ACTIVE":break
        time.sleep(.25)
    r.check("table ready",status,"ACTIVE")
    store=Allocation(SerialClient(r),table)
    def observe(ride,state,driver,version):
        return {"id":"ride#"+ride,"state":state,"driver":driver,"version":version}
    for ride in ("a","b","c","d","e"):store.create(ride)
    r.check("five initial rides",[store.get("ride#"+x) for x in ("a","b","c","d","e")],[observe(x,"REQUESTED","NONE",0) for x in ("a","b","c","d","e")])
    r.data["races"]=[]
    def race(label,inputs):
        barrier=threading.Barrier(2,timeout=5)
        cfg=n.Config(connect_timeout=1,read_timeout=3,retries={"total_max_attempts":1},proxies={},inject_host_prefix=False,ignore_configured_endpoint_urls=True,endpoint_discovery_enabled=False)
        clients=[r.session.client("dynamodb",endpoint_url=n.ORIGIN,verify=str(n.CA),config=cfg) for _ in inputs]
        for c in clients:c.meta.events.register_first("before-send.*.*",n.guard_url)
        def attempt(i):
            ride,driver,command=inputs[i];client=clients[i]
            row={"ride":ride,"driver":driver,"command":command,"calls":[]}
            class Probe:
                def invoke(self,op,kw):
                    trace={"operation":op};row["calls"].append(trace)
                    if op=="transact_write_items":
                        barrier.wait();trace["beginNs"]=time.monotonic_ns()
                    try:
                        result=getattr(client,op)(**kw);trace["http"]=result["ResponseMetadata"]["HTTPStatusCode"];return result
                    except n.ClientError as e:
                        trace.update(http=e.response["ResponseMetadata"]["HTTPStatusCode"],code=e.response["Error"]["Code"],reasons=[x.get("Code") for x in e.response.get("CancellationReasons",[])])
                        raise
                    finally:
                        if op=="transact_write_items":trace["endNs"]=time.monotonic_ns()
                def get_item(self,**kw):return self.invoke("get_item",kw)
                def transact_write_items(self,**kw):return self.invoke("transact_write_items",kw)
            try:row["outcome"]=Allocation(Probe(),table).change("assign",ride,driver,0,command)
            except Exception as e:row["outcome"]={"status":"ERROR","type":type(e).__name__,"code":getattr(e,"response",{}).get("Error",{}).get("Code")}
            return row
        try:
            with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:rows=list(pool.map(attempt,(0,1)))
        finally:
            for c in clients:c.close()
        r.data["races"].append({"label":label,"attempts":rows});r.flush()
        tx=[x for row in rows for x in row["calls"] if x["operation"]=="transact_write_items"]
        r.check(label+" two transaction attempts",len(tx),2)
        r.check(label+" overlap",max(x["beginNs"] for x in tx)<min(x["endNs"] for x in tx),True)
        r.check(label+" one winner",sorted(x["outcome"]["status"] for x in rows),["APPLIED","CONFLICT"])
        return next(x for x in rows if x["outcome"]["status"]=="APPLIED"),next(x for x in rows if x["outcome"]["status"]=="CONFLICT")
    win,lose=race("same driver",[("a","driver1","a1"),("b","driver1","b1")])
    a,b,cmd=win["ride"],lose["ride"],win["command"]
    r.check("winner ride committed",store.get("ride#"+a),observe(a,"ASSIGNED","driver1",1))
    r.check("loser ride unchanged",store.get("ride#"+b),observe(b,"REQUESTED","NONE",0))
    r.check("one driver ownership",store.get("driver#driver1"),{"id":"driver#driver1","ride":a})
    r.check("losing receipt absent",store.get("command#"+lose["command"]),None)
    r.check("winning receipt bound",store.get("command#"+cmd)["ride"],a)
    r.phase="negative"
    r.check("busy driver rejected",store.change("assign",b,"driver1",0,"busy")["status"],"CONFLICT")
    r.check("busy rejection no side effect",[store.get("ride#"+b),store.get("command#busy")],[observe(b,"REQUESTED","NONE",0),None])
    r.phase="positive"
    r.check("finish frees driver",store.change("finish",a,"driver1",1,"finish1")["status"],"APPLIED")
    r.check("completed and released",[store.get("ride#"+a),store.get("driver#driver1")],[observe(a,"COMPLETED","driver1",2),None])
    r.check("driver reallocated",store.change("assign",b,"driver1",0,"reuse")["status"],"APPLIED")
    r.phase="negative"
    r.check("old assignment replay",store.change("assign",a,"driver1",0,cmd)["status"],"REPLAY")
    r.check("old finish replay",store.change("finish",a,"driver1",1,"finish1")["status"],"REPLAY")
    r.check("changed command rejected",store.change("assign",b,"driver2",0,cmd)["status"],"CONFLICT")
    r.check("old completion cannot release new lock",store.change("finish",a,"driver1",1,"late")["status"],"CONFLICT")
    r.check("new assignment preserved",[store.get("ride#"+b),store.get("driver#driver1"),store.get("command#late")],[observe(b,"ASSIGNED","driver1",1),{"id":"driver#driver1","ride":b},None])
    r.phase="positive"
    w,l=race("same ride",[("c","driver2","c1"),("c","driver3","c2")])
    r.check("one ride ownership",[store.get("ride#c"),store.get("driver#"+w["driver"]),store.get("driver#"+l["driver"]),store.get("command#"+l["command"])],[observe("c","ASSIGNED",w["driver"],1),{"id":"driver#"+w["driver"],"ride":"c"},None,None])
    w,l=race("same command",[("d","driver4","shared"),("e","driver5","shared")])
    r.check("receipt conflict rolls back preceding mutations",[store.get("ride#"+l["ride"]),store.get("driver#"+l["driver"])],[observe(l["ride"],"REQUESTED","NONE",0),None])
    r.check("receipt winner exact ownership",[store.get("ride#"+w["ride"]),store.get("driver#"+w["driver"]),store.get("command#shared")["ride"]],[observe(w["ride"],"ASSIGNED",w["driver"],1),{"id":"driver#"+w["driver"],"ride":w["ride"]},w["ride"]])

def run(folder):
    isolation=lab.namespace()
    binary_version=subprocess.check_output([str(lab.BINARY),"-v"],text=True,timeout=4).strip().splitlines()
    lab.require(binary_version[0]==lab.PINNED_VERSION and binary_version[-1]==lab.PINNED_COMMIT,"unexpected emulator build")
    with tempfile.TemporaryDirectory(prefix="atomic-allocation-home-") as d:
        home=Path(d)
        os.environ.clear();os.environ.update(HOME=str(home),PATH="/usr/bin:/bin",LANG="C.UTF-8",AWS_EC2_METADATA_DISABLED="true")
        process=subprocess.Popen([str(lab.BINARY),"--bind","127.0.0.1","--port","9297","--telemetry","off","--auth","on","--idle-timeout","20"],env=dict(os.environ),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        r=None
        try:
            lab.wait_ready(process,home)
            n=lab.load_helpers()
            r=n.Run(folder)
            r.data["workloadSha256"]=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
            r.data["applicationSha256"]=hashlib.sha256((HERE/"allocation.py").read_bytes()).hexdigest()
            r.data["host"]={"build":binary_version,"binarySha256":hashlib.sha256(lab.BINARY.read_bytes()).hexdigest(),"caFileSha256":hashlib.sha256(n.CA.read_bytes()).hexdigest(),"telemetryFlag":"off","listenerPid":process.pid}
            r.data["isolation"]={"network":"loopback-only Linux network namespace","process":"disposable PID namespace","filesystem":"not sandboxed","details":isolation}
            lab.require(n.boto3.__version__==n.botocore.__version__=="1.44.20","SDK version mismatch")
            sys.addaudithook(n.guard_socket)
            r.session=n.make_session()
            lab.require(r.call("sts","GetCallerIdentity")["Account"]==lab.ACCOUNT,"unexpected account")
            r.data["account"]=lab.ACCOUNT
            r.execute(lab.lambda_runner(n,atomic_allocation))
            c=r.data["cases"][0]
            r.data["result"]="pass" if c["behavior"]=="pass" and len(c["checks"])==29 and len(c["cleanup"])==1 and all(x["absence"]=="verified" and "deleteError" not in x for x in c["cleanup"]) else "review"
        except Exception as exc:
            if r is None:raise
            r.data.update(result="blocked",error=type(exc).__name__)
        finally:
            if process.poll() is None:
                process.terminate()
                try:process.wait(timeout=3)
                except subprocess.TimeoutExpired:process.kill();process.wait(timeout=3)
            if r is not None:
                r.data["teardown"]={"ownedEmulatorExited":process.poll() is not None,"exitCode":process.returncode}
                if process.returncode!=0:r.data["result"]="review"
                r.data["finished"]=n.UTC();r.flush()
        print(r.path,r.data["result"])
        return int(r.data["result"]!="pass")
if __name__=="__main__":
    if len(sys.argv)!=2 or not Path(sys.argv[1]).is_dir():raise SystemExit("usage: run.py EXISTING_EVIDENCE_DIRECTORY")
    sys.exit(run(Path(sys.argv[1]).resolve()))

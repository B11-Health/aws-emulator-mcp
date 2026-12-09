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
from rides import RideStore
spec=importlib.util.spec_from_file_location("isolated_lab",HERE.parent/"infrastructure-lab/isolated_lab.py")
lab=importlib.util.module_from_spec(spec);spec.loader.exec_module(lab)

class TracedClient:
    def __init__(self,r):self.r=r
    def get_item(self,**kw):return self.r.call("dynamodb","GetItem",**kw)
    def put_item(self,**kw):return self.r.call("dynamodb","PutItem",**kw)
    def update_item(self,**kw):return self.r.call("dynamodb","UpdateItem",**kw)

def ride_dispatch(r,n):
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
        # A successful create response is not a readiness guarantee.
        # No further delete until the named table is observed ACTIVE.
        deadline=time.monotonic()+7
        while time.monotonic()<deadline:
            state=describe()
            if state=="ABSENT":return
            if state=="ACTIVE":
                try:r.call("dynamodb","DeleteTable",TableName=table)
                except n.ClientError as exc:
                    if exc.response["Error"]["Code"] not in ("ResourceInUseException","ResourceNotFoundException"):raise
                break
            time.sleep(.25)
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            if describe()=="ABSENT":return
            time.sleep(.25)
        raise n.CheckFailure("table deletion deadline")
    r.cleanup(table+" table",remove,absent)
    r.phase="positive"
    r.call("dynamodb","CreateTable",TableName=table,AttributeDefinitions=[{"AttributeName":"id","AttributeType":"S"}],
        KeySchema=[{"AttributeName":"id","KeyType":"HASH"}],BillingMode="PAY_PER_REQUEST")
    deadline=time.monotonic()+8
    status="UNKNOWN"
    readiness=[]
    while time.monotonic()<deadline:
        status=describe();readiness.append(status)
        if status=="ACTIVE":break
        time.sleep(.25)
    r.data["readiness"]=readiness
    r.check("table ready",status,"ACTIVE")
    store=RideStore(TracedClient(r),table)
    def observe():return store.get("ride-1")
    initial={"id":"ride-1","rider":"rider-1","pickup":"A","destination":"B","state":"REQUESTED","driver":"UNASSIGNED","version":0,"lastCommand":"CREATE"}
    r.check("ride created",store.create("ride-1","rider-1","A","B")["status"],"CREATED")
    r.check("initial durable state",observe(),initial)
    r.phase="negative"
    r.check("create replay",store.create("ride-1","rider-1","A","B")["status"],"REPLAY")
    r.check("conflicting create",store.create("ride-1","rider-2","A","B")["status"],"CONFLICT")
    r.check("create conflict no mutation",observe(),initial)
    before=len(r.data["calls"])
    try:store.create("ride-invalid","rider-1","A","A")
    except ValueError:r.check("invalid input rejected",True,True)
    else:raise n.CheckFailure("invalid input accepted")
    r.check("invalid input no SDK call",len(r.data["calls"]),before)
    r.phase="positive"
    # Distinct SDK clients and a shared barrier. Record each update's
    # client-side invocation interval, not inferred server scheduling.
    barrier=threading.Barrier(2,timeout=5)
    config=n.Config(connect_timeout=1,read_timeout=3,retries={"total_max_attempts":1},
        proxies={},inject_host_prefix=False,ignore_configured_endpoint_urls=True,endpoint_discovery_enabled=False)
    clients=[r.session.client("dynamodb",endpoint_url=n.ORIGIN,verify=str(n.CA),config=config) for _ in range(2)]
    for c in clients:c.meta.events.register_first("before-send.*.*",n.guard_url)
    def compete(i):
        actor="driver-"+str(i+1);cmd="accept-"+str(i+1)
        client=clients[i];row={"driver":actor,"command":cmd}
        class Probe:
            def update_item(self,**kw):
                barrier.wait();row["beginNs"]=time.monotonic_ns()
                try:
                    out=client.update_item(**kw);row["http"]=out["ResponseMetadata"]["HTTPStatusCode"];return out
                except n.ClientError as exc:
                    row["http"]=exc.response["ResponseMetadata"]["HTTPStatusCode"];row["error"]=exc.response["Error"]["Code"];raise
                finally:row["endNs"]=time.monotonic_ns()
            def get_item(self,**kw):return client.get_item(**kw)
        row["outcome"]=RideStore(Probe(),table).transition("ride-1","ACCEPT",actor,0,cmd)
        return row
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
            attempts=list(pool.map(compete,(0,1)))
    finally:
        for client in clients:client.close()
    r.data["concurrentAttempts"]=attempts
    r.check("competing SDK invocation intervals overlap",max(x["beginNs"] for x in attempts)<min(x["endNs"] for x in attempts),True)
    r.check("one assignment winner",sorted(x["outcome"]["status"] for x in attempts),["APPLIED","CONFLICT"])
    winner=next(x for x in attempts if x["outcome"]["status"]=="APPLIED")
    loser=next(x for x in attempts if x["outcome"]["status"]=="CONFLICT")
    r.check("losing conditional response",[loser["http"],loser.get("error")],[400,"ConditionalCheckFailedException"])
    driver,cmd=winner["driver"],winner["command"]
    expected={**initial,"state":"ACCEPTED","driver":driver,"version":1,"lastCommand":cmd}
    r.check("independent assignment readback",observe(),expected)
    r.phase="negative"
    r.check("winning accept replay",store.transition("ride-1","ACCEPT",driver,0,cmd)["status"],"REPLAY")
    r.check("wrong driver cannot start",store.transition("ride-1","START",loser["driver"],1,"wrong-start")["status"],"CONFLICT")
    r.check("stale version cannot start",store.transition("ride-1","START",driver,0,"stale-start")["status"],"CONFLICT")
    r.check("rejections preserve accepted state",observe(),expected)
    r.phase="positive"
    r.check("start applied",store.transition("ride-1","START",driver,1,"start")["status"],"APPLIED")
    expected.update(state="IN_PROGRESS",version=2,lastCommand="start")
    r.check("start durable",observe(),expected)
    r.check("complete applied",store.transition("ride-1","COMPLETE",driver,2,"complete")["status"],"APPLIED")
    expected.update(state="COMPLETED",version=3,lastCommand="complete")
    r.check("completion durable",observe(),expected)
    r.phase="negative"
    r.check("complete replay",store.transition("ride-1","COMPLETE",driver,2,"complete")["status"],"REPLAY")
    r.check("terminal transition rejected",store.transition("ride-1","START",driver,3,"late-start")["status"],"CONFLICT")
    r.check("terminal state preserved",observe(),expected)

def run(folder):
    isolation=lab.namespace()
    binary_version=subprocess.check_output([str(lab.BINARY),"-v"],text=True,timeout=4).strip().splitlines()
    lab.require(binary_version[0]==lab.PINNED_VERSION and binary_version[-1]==lab.PINNED_COMMIT,"unexpected emulator build")
    with tempfile.TemporaryDirectory(prefix="ride-dispatch-home-") as d:
        home=Path(d)
        os.environ.clear();os.environ.update(HOME=str(home),PATH="/usr/bin:/bin",LANG="C.UTF-8",AWS_EC2_METADATA_DISABLED="true")
        process=subprocess.Popen([str(lab.BINARY),"--bind","127.0.0.1","--port","9297","--telemetry","off","--auth","on","--idle-timeout","20"],env=dict(os.environ),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        r=None
        try:
            lab.wait_ready(process,home)
            n=lab.load_helpers()
            r=n.Run(folder)
            r.data["workloadSha256"]=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
            r.data["applicationSha256"]=hashlib.sha256((HERE/"rides.py").read_bytes()).hexdigest()
            r.data["host"]={"build":binary_version,"binarySha256":hashlib.sha256(lab.BINARY.read_bytes()).hexdigest(),"caFileSha256":hashlib.sha256(n.CA.read_bytes()).hexdigest(),"telemetryFlag":"off","listenerPid":process.pid}
            r.data["isolation"]={"network":"loopback-only Linux network namespace","process":"disposable PID namespace","filesystem":"not sandboxed","details":isolation}
            lab.require(n.boto3.__version__==n.botocore.__version__=="1.44.20","SDK version mismatch")
            sys.addaudithook(n.guard_socket)
            r.session=n.make_session()
            lab.require(r.call("sts","GetCallerIdentity")["Account"]==lab.ACCOUNT,"unexpected account")
            r.data["account"]=lab.ACCOUNT
            r.execute(lab.lambda_runner(n,ride_dispatch))
            c=r.data["cases"][0]
            r.data["result"]="pass" if c["behavior"]=="pass" and len(c["checks"])==23 and len(c["cleanup"])==1 and all(x["absence"]=="verified" and "deleteError" not in x for x in c["cleanup"]) else "review"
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

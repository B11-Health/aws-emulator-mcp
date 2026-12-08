"""Fixed host-mediated Kinesis -> S3/Glue -> SQLite analytics proof.

SQLite runs on the trusted local coordinator, not Athena or RDS.
"""
import csv
import hashlib
import importlib.util
import io
import json
import os
import re
from pathlib import Path
import sqlite3
import sys
import time
HERE=Path(__file__).resolve().parent
parent=HERE.parent/"infrastructure-lab/isolated_lab.py"
spec=importlib.util.spec_from_file_location("isolated_lab",parent)
lab=importlib.util.module_from_spec(spec)
spec.loader.exec_module(lab)
ACCOUNT=lab.ACCOUNT
CHALLENGE=None
INPUT=None
COLUMNS=[["id","string"],["region","string"],["amount","int"]]

def observe_stage(r,n,stage,mode,failed,receipts):
    result=subprocess.run([sys.executable,"-I","-B",str(HERE/"live_observer.py"),r.name,CHALLENGE,mode],
        capture_output=True,timeout=12,env=dict(os.environ))
    lab.require(len(result.stdout)<=65536 and len(result.stderr)<=8192,"observer output bound")
    try:ob=json.loads(result.stdout)
    except ValueError:raise n.CheckFailure("observer output invalid") from None
    r.data["observations"].append({"stage":stage,"returnCode":result.returncode,"observation":ob})
    r.flush()
    r.check(stage+" observer exit",result.returncode,3 if failed else 0)
    r.check(stage+" observer result",ob.get("result"),"mismatch" if failed else "pass")
    r.check(stage+" identity",[ob.get("run"),ob.get("challenge"),ob.get("mode")],[r.name,CHALLENGE,mode])
    r.check(stage+" observer source",ob.get("sourceSha256"),r.data["observerSha256"])
    ns=r.data["isolation"]["details"]
    r.check(stage+" namespace",[ob.get("netNamespace"),ob.get("pidNamespace")],[ns["netNamespace"],ns["pidNamespace"]])
    r.check(stage+" separate process",type(ob.get("pid")) is int and ob["pid"]>1 and ob["pid"]!=r.data["host"]["listenerPid"],True)
    expected_live=["local STS identity","stream state","complete shard inventory","exact event bytes","strict sequence order","partition keys","bounded trailing events","complete object inventory","exact source object","exact published result","catalog database","catalog source","catalog schema","durable rows","independent SQL aggregates"]
    expected_absent=["local STS identity","stream absent","bucket absent","catalog table absent","catalog database absent","SQLite files absent"]
    checks=ob["checks"]
    r.check(stage+" exact observation set",[x["name"] for x in checks],expected_live if mode=="live" else expected_absent)
    mismatches=[x["name"] for x in checks if json.dumps(x["observed"],sort_keys=True,separators=(",",":"))!=json.dumps(x["expected"],sort_keys=True,separators=(",",":"))]
    r.check(stage+" computed mismatch list",mismatches,failed)
    r.check(stage+" observer failure list",ob["failedChecks"],failed)
    r.check(stage+" typed observation verdicts",[x["pass"] for x in checks],[x["name"] not in failed for x in checks])
    if mode=="live":r.check(stage+" producer/observer sequence agreement",ob["sequenceReceipts"],receipts)
    return ob

def observed_analytics(r,n):
    name=r.name
    bucket=name
    database=name.replace("-","_")
    stream=name
    table="sales"
    def stream_absent():r.missing("kinesis","DescribeStreamSummary",{"ResourceNotFoundException"},StreamName=stream)
    def bucket_absent():r.missing("s3","HeadBucket",{"404","NoSuchBucket","NotFound"},Bucket=bucket)
    def db_absent():r.missing("glue","GetDatabase",{"EntityNotFoundException"},Name=database)
    def table_absent():r.missing("glue","GetTable",{"EntityNotFoundException"},DatabaseName=database,Name=table)
    stream_absent();bucket_absent();db_absent()
    def remove_stream():
        r.call("kinesis","DeleteStream",StreamName=stream,EnforceConsumerDeletion=True)
        for _ in range(12):
            try:stream_absent();return
            except n.CheckFailure:time.sleep(.25)
        raise n.CheckFailure("stream deletion deadline")
    r.cleanup(name+" stream",remove_stream,stream_absent)
    r.phase="positive"
    r.call("kinesis","CreateStream",StreamName=stream,ShardCount=1)
    for _ in range(12):
        state=r.call("kinesis","DescribeStreamSummary",StreamName=stream)["StreamDescriptionSummary"]
        if state["StreamStatus"]=="ACTIVE":break
        time.sleep(.25)
    r.check("stream active",state["StreamStatus"],"ACTIVE")
    shards=r.call("kinesis","ListShards",StreamName=stream)
    r.check("single shard",len(shards["Shards"]),1)
    r.check("complete shard inventory",bool(shards.get("NextToken")),False)
    sid=shards["Shards"][0]["ShardId"]
    payloads=[json.dumps(x,separators=(",",":")).encode() for x in INPUT]
    receipts=[]
    for payload in payloads:
        receipt=r.call("kinesis","PutRecord",StreamName=stream,Data=payload,PartitionKey="synthetic-sales")
        lab.require(receipt["ShardId"]==sid,"unexpected receipt shard")
        receipts.append(receipt["SequenceNumber"])
    r.check("unique stream receipts",len(set(receipts)),5)
    token=r.call("kinesis","GetShardIterator",StreamName=stream,ShardId=sid,ShardIteratorType="TRIM_HORIZON")["ShardIterator"]
    records=[]
    for _ in range(6):
        v=r.call("kinesis","GetRecords",ShardIterator=token,Limit=100)
        records.extend(v["Records"]);token=v["NextShardIterator"]
        if len(records)>=5:break
        time.sleep(.2)
    r.check("exact stream bytes",[hashlib.sha256(x["Data"]).hexdigest() for x in records],[hashlib.sha256(x).hexdigest() for x in payloads])
    r.check("strict receipt order",all(int(a)<int(b) for a,b in zip(receipts,receipts[1:])),True)
    r.check("stream sequence identities",[x["SequenceNumber"] for x in records],receipts)
    r.check("stream partition identities",[x["PartitionKey"] for x in records],["synthetic-sales"]*5)
    buf=io.StringIO(newline="")
    writer=csv.writer(buf,lineterminator="\n")
    writer.writerow([x[0] for x in COLUMNS]);writer.writerows(json.loads(x["Data"]) for x in records)
    data=buf.getvalue().encode()
    def remove_bucket():
        listing=r.call("s3","ListObjectsV2",Bucket=bucket)
        lab.require(not listing.get("IsTruncated"),"unexpected object pagination")
        for x in listing.get("Contents",[]):r.call("s3","DeleteObject",Bucket=bucket,Key=x["Key"])
        empty=r.call("s3","ListObjectsV2",Bucket=bucket)
        r.check("complete empty bucket",[empty.get("Contents",[]),bool(empty.get("IsTruncated")),bool(empty.get("NextContinuationToken"))],[[],False,False])
        r.call("s3","DeleteBucket",Bucket=bucket)
    r.cleanup(name+" bucket",remove_bucket,bucket_absent)
    r.call("s3","CreateBucket",Bucket=bucket)
    def get(key):
        with r.call("s3","GetObject",Bucket=bucket,Key=key)["Body"] as body:
            value=body.read(65537)
        lab.require(len(value)<=65536,"object too large")
        return value
    r.call("s3","PutObject",Bucket=bucket,Key="input/sales.csv",Body=data)
    received=get("input/sales.csv")
    r.check("lake bytes exact",received.decode(),data.decode())
    r.cleanup(database+" database",lambda:r.call("glue","DeleteDatabase",Name=database),db_absent)
    r.call("glue","CreateDatabase",DatabaseInput={"Name":database})
    r.check("catalog database",r.call("glue","GetDatabase",Name=database)["Database"]["Name"],database)
    r.phase="precondition";table_absent()
    r.cleanup(database+" table",lambda:r.call("glue","DeleteTable",DatabaseName=database,Name=table),table_absent)
    r.phase="positive"
    location="s3://"+bucket+"/input/"
    r.call("glue","CreateTable",DatabaseName=database,TableInput={"Name":table,"TableType":"EXTERNAL_TABLE","StorageDescriptor":{"Columns":[{"Name":a,"Type":b} for a,b in COLUMNS],"Location":location}})
    sd=r.call("glue","GetTable",DatabaseName=database,Name=table)["Table"]["StorageDescriptor"]
    r.check("catalog source location",sd["Location"],location)
    cols=[[x["Name"],x["Type"]] for x in sd["Columns"]]
    r.check("catalog source schema",cols,COLUMNS)
    parsed=list(csv.reader(io.StringIO(received.decode())))
    r.check("CSV header matches catalog",parsed[0],[x[0] for x in cols])
    rows=[[x[0],x[1],int(x[2])] for x in parsed[1:]]
    r.check("cataloged records exact",rows,INPUT)

    dbfile=Path(os.environ["HOME"])/"analytics.sqlite3"
    lab.require(not dbfile.exists(),"unexpected SQLite file")
    def remove_sql():
        dbfile.unlink(missing_ok=True)
    def sql_absent():
        if dbfile.exists():raise n.CheckFailure("SQLite file remains")
    r.cleanup(name+" local SQLite",remove_sql,sql_absent)
    import contextlib
    def connect():
        return sqlite3.connect(dbfile,timeout=2)
    def snapshot():
        with contextlib.closing(connect()) as con:
            return [list(x) for x in con.execute("SELECT id,region,amount FROM sales ORDER BY id")]
    with contextlib.closing(connect()) as con:
        with con:
            con.execute("CREATE TABLE sales(id TEXT PRIMARY KEY NOT NULL,region TEXT NOT NULL,amount INTEGER NOT NULL CHECK(amount>0))")
            con.executemany("INSERT INTO sales VALUES(?,?,?) ON CONFLICT(id) DO NOTHING",rows)
    r.check("durable unique sales",snapshot(),INPUT[:4])
    r.phase="negative"
    with contextlib.closing(connect()) as con:
        with con:
            attempted="sale-5-"+CHALLENGE
            con.execute("INSERT INTO sales VALUES(?,?,?)",(attempted,"east",99))
            r.check("valid first insert visible inside transaction",list(con.execute("SELECT id,region,amount FROM sales WHERE id=?",(attempted,)).fetchone()),[attempted,"east",99])
            try:
                con.execute("INSERT INTO sales VALUES(?,?,?)",("sale-6-"+CHALLENGE,"east",-1))
            except sqlite3.IntegrityError as exc:
                r.check("invalid second insert check constraint",exc.sqlite_errorname,"SQLITE_CONSTRAINT_CHECK")
                con.rollback()
            else:raise n.CheckFailure("invalid batch accepted")
    r.check("transaction rollback exact",snapshot(),INPUT[:4])
    r.phase="positive"
    with contextlib.closing(connect()) as con:
        with con:
            con.executemany("INSERT INTO sales VALUES(?,?,?) ON CONFLICT(id) DO NOTHING",rows)
    r.check("replay unchanged",snapshot(),INPUT[:4])
    with contextlib.closing(connect()) as con:
        grouped=[list(x) for x in con.execute("SELECT region,SUM(amount),COUNT(*) FROM sales GROUP BY region ORDER BY region")]
    r.check("SQL grouped totals",grouped,[["east",25,2],["west",10,2]])
    result=json.dumps({"challenge":CHALLENGE,"regions":grouped,"uniqueSales":len(snapshot())},sort_keys=True,separators=(",",":")).encode()
    r.call("s3","PutObject",Bucket=bucket,Key="results/summary.json",Body=result)
    r.check("published analytics exact bytes",get("results/summary.json").decode(),result.decode())
    observe_stage(r,n,"baseline","live",[],receipts)
    corrupt=json.dumps({"challenge":CHALLENGE,"regions":[["east",999,2],["west",10,2]],"uniqueSales":4},sort_keys=True,separators=(",",":")).encode()
    r.phase="negative"
    r.call("s3","PutObject",Bucket=bucket,Key="results/summary.json",Body=corrupt)
    try:
        ob=observe_stage(r,n,"corrupt_summary","live",["exact published result"],receipts)
        check=next(x for x in ob["checks"] if x["name"]=="exact published result")
        r.check("observer read corrupted bytes",check["observed"],hashlib.sha256(corrupt).hexdigest())
    finally:
        r.phase="positive"
        r.call("s3","PutObject",Bucket=bucket,Key="results/summary.json",Body=result)
    observe_stage(r,n,"restored","live",[],receipts)

import os, subprocess, tempfile
def run(case,folder):
    isolation=lab.namespace()
    binary_version=subprocess.check_output([str(lab.BINARY),"-v"],text=True,timeout=4).strip().splitlines()
    lab.require(binary_version[0]==lab.PINNED_VERSION and binary_version[-1]==lab.PINNED_COMMIT,"unexpected emulator build")
    with tempfile.TemporaryDirectory(prefix="mcp-isolated-home-") as d:
        home=Path(d)
        # Keep the child environment deliberately small and credential-free.
        os.environ.clear()
        os.environ.update(HOME=str(home),PATH="/usr/bin:/bin",LANG="C.UTF-8",AWS_EC2_METADATA_DISABLED="true")
        process=subprocess.Popen([str(lab.BINARY),"--bind","127.0.0.1","--port","9297","--telemetry","off","--auth","on","--idle-timeout","20"],
                                 env=dict(os.environ),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        n=None;r=None
        try:
            lab.wait_ready(process,home)
            n=lab.load_helpers()
            r=n.Run(folder)
            r.data["workloadSha256"]=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
            r.data["host"]={"build":binary_version,"binarySha256":hashlib.sha256(lab.BINARY.read_bytes()).hexdigest(),
                            "caFileSha256":hashlib.sha256(n.CA.read_bytes()).hexdigest(),
                            "telemetryFlag":"off","listenerPid":process.pid}
            r.data["isolation"]={"network":"loopback-only Linux network namespace","process":"disposable PID namespace","filesystem":"not sandboxed","details":isolation}
            r.data["requestedCase"]=case
            r.data["challenge"]=CHALLENGE
            r.data["observations"]=[]
            r.data["observerSha256"]=hashlib.sha256((HERE/"live_observer.py").read_bytes()).hexdigest()
            r.data["architecture"]="host-mediated SQLite analytics; not Athena or RDS"
            r.data["sqliteVersion"]=sqlite3.sqlite_version
            r.data["runnerBaseSha256"]=hashlib.sha256(parent.read_bytes()).hexdigest()
            lab.require(n.boto3.__version__==n.botocore.__version__=="1.44.20","SDK version mismatch")
            sys.addaudithook(n.guard_socket)
            r.session=n.make_session()
            lab.require(r.call("sts","GetCallerIdentity")["Account"]==ACCOUNT,"unexpected STS identity")
            r.data["account"]=ACCOUNT
            fn={"observed_analytics":observed_analytics}[case]
            r.execute(lab.lambda_runner(n,fn))
            c=r.data["cases"][0]
            r.phase="observe_cleanup"
            observe_stage(r,n,"post_cleanup","absent",[],None)
            r.data["result"]="pass" if c["behavior"]=="pass" and c["checks"] and c["cleanup"] and all(x["absence"]=="verified" and "deleteError" not in x and "verifyError" not in x for x in c["cleanup"]) and [x["stage"] for x in r.data["observations"]]==["baseline","corrupt_summary","restored","post_cleanup"] else "review"
        except Exception as exc:
            if r is None:raise
            r.data.update(result="blocked",error=type(exc).__name__,reason=type(exc).__name__)
        finally:
            if process.poll() is None:
                process.terminate()
                try:process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill();process.wait(timeout=3)
            if r is not None:
                r.data["teardown"]={"ownedEmulatorExited":process.poll() is not None,"exitCode":process.returncode,
                                   "namespaceExitExpected":True,"sameSessionCleanupRequiredForPass":True}
                if not r.data["teardown"]["ownedEmulatorExited"] or process.returncode!=0:r.data["result"]="review"
                r.data["finished"]=n.UTC();r.flush()
        print(r.path,r.data["result"])
        return int(r.data["result"]!="pass")







if __name__=="__main__":
    if len(sys.argv)!=3 or not Path(sys.argv[1]).is_dir() or not re.fullmatch(r"[a-f0-9]{32}",sys.argv[2]):raise SystemExit("usage: observed_analytics.py EXISTING_EVIDENCE_DIRECTORY CHALLENGE")
    CHALLENGE=sys.argv[2]
    INPUT=[[f"sale-{i}-{CHALLENGE}",region,amount] for i,region,amount in [(1,"east",10),(2,"west",7),(3,"east",15),(4,"west",3),(2,"west",7)]]
    sys.exit(run("observed_analytics",Path(sys.argv[1]).resolve()))

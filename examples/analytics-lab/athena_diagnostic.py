"""Fixed synthetic analytics and stream cases, disposable loopback emulator."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import time
HERE=Path(__file__).resolve().parent
parent=HERE.parent/"infrastructure-lab/isolated_lab.py"
spec=importlib.util.spec_from_file_location("isolated_lab",parent)
lab=importlib.util.module_from_spec(spec)
spec.loader.exec_module(lab)
ACCOUNT=lab.ACCOUNT

def athena_diagnostic(r,n):
    bucket=r.name
    db=r.name.replace("-","_")
    table="sales"
    dataset=b"region,amount\neast,10\nwest,7\neast,15\nwest,3\n"
    def bucket_absent():r.missing("s3","HeadBucket",{"404","NoSuchBucket","NotFound"},Bucket=bucket)
    def db_absent():r.missing("glue","GetDatabase",{"EntityNotFoundException"},Name=db)
    def table_absent():r.missing("glue","GetTable",{"EntityNotFoundException"},DatabaseName=db,Name=table)
    bucket_absent();db_absent()
    def remove_bucket():
        v=r.call("s3","ListObjectsV2",Bucket=bucket)
        lab.require(not v.get("IsTruncated"),"unexpected object pagination")
        for x in v.get("Contents",[]):r.call("s3","DeleteObject",Bucket=bucket,Key=x["Key"])
        r.check("bucket empty before deletion",r.call("s3","ListObjectsV2",Bucket=bucket).get("Contents",[]),[])
        r.call("s3","DeleteBucket",Bucket=bucket)
    r.cleanup(bucket+" bucket",remove_bucket,bucket_absent)
    r.phase="positive"
    r.call("s3","CreateBucket",Bucket=bucket)
    r.call("s3","PutObject",Bucket=bucket,Key="input/sales.csv",Body=dataset)
    with r.call("s3","GetObject",Bucket=bucket,Key="input/sales.csv")["Body"] as body:
        data=body.read(65537)
    r.check("source bytes digest",hashlib.sha256(data).hexdigest(),hashlib.sha256(dataset).hexdigest())
    r.cleanup(db+" database",lambda:r.call("glue","DeleteDatabase",Name=db),db_absent)
    r.call("glue","CreateDatabase",DatabaseInput={"Name":db})
    r.check("catalog database",r.call("glue","GetDatabase",Name=db)["Database"]["Name"],db)
    r.phase="precondition";table_absent()
    r.cleanup(db+" table",lambda:r.call("glue","DeleteTable",DatabaseName=db,Name=table),table_absent)
    r.phase="positive"
    location="s3://"+bucket+"/input/"
    columns=[{"Name":"region","Type":"string"},{"Name":"amount","Type":"int"}]
    inp={"Name":table,"TableType":"EXTERNAL_TABLE","Parameters":{"skip.header.line.count":"1","classification":"csv"},"StorageDescriptor":{
        "Columns":columns,"Location":location,
        "InputFormat":"org.apache.hadoop.mapred.TextInputFormat",
        "OutputFormat":"org.apache.hadoop.hive.ql.io.HiveIgnoreKeyTextOutputFormat",
        "SerdeInfo":{"SerializationLibrary":"org.apache.hadoop.hive.serde2.lazy.LazySimpleSerDe","Parameters":{"field.delim":","}}}}
    r.call("glue","CreateTable",DatabaseName=db,TableInput=inp)
    sd=r.call("glue","GetTable",DatabaseName=db,Name=table)["Table"]["StorageDescriptor"]
    r.check("catalog location",sd["Location"],location)
    r.check("catalog schema",[[x["Name"],x["Type"]] for x in sd["Columns"]],[["region","string"],["amount","int"]])
    def query(sql):
        qid=r.call("athena","StartQueryExecution",QueryString=sql,QueryExecutionContext={"Database":db},ResultConfiguration={"OutputLocation":"s3://"+bucket+"/results/"})["QueryExecutionId"]
        for _ in range(12):
            v=r.call("athena","GetQueryExecution",QueryExecutionId=qid)["QueryExecution"]
            status=v["Status"]["State"]
            if status in ("SUCCEEDED","FAILED","CANCELLED"):return qid,status
            time.sleep(.25)
        r.call("athena","StopQueryExecution",QueryExecutionId=qid)
        raise n.CheckFailure("query deadline")
    r.data["diagnostic"]="minimal SELECT 1 with standard SDK; no database context"
    try:
        qid=r.call("athena","StartQueryExecution",QueryString="SELECT 1 AS result",ResultConfiguration={"OutputLocation":"s3://"+bucket+"/results/"})["QueryExecutionId"]
    except n.ClientError as exc:
        r.data["queryFailure"]={"code":exc.response["Error"]["Code"],"http":exc.response["ResponseMetadata"]["HTTPStatusCode"]}
        raise
    for _ in range(12):
        status=r.call("athena","GetQueryExecution",QueryExecutionId=qid)["QueryExecution"]["Status"]["State"]
        if status in ("SUCCEEDED","FAILED","CANCELLED"):break
        time.sleep(.25)
    else:
        r.call("athena","StopQueryExecution",QueryExecutionId=qid)
        raise n.CheckFailure("query deadline")
    r.data["queryOutcome"]=status
    r.check("minimal query completed",status,"SUCCEEDED")
    r.check("minimal query result",[[c.get("VarCharValue") for c in row["Data"]] for row in r.call("athena","GetQueryResults",QueryExecutionId=qid)["ResultSet"]["Rows"]],[["result"],["1"]])

def stream_readback(r,n):
    name=r.name
    def absent():r.missing("kinesis","DescribeStreamSummary",{"ResourceNotFoundException"},StreamName=name)
    absent()
    def delete():
        r.call("kinesis","DeleteStream",StreamName=name,EnforceConsumerDeletion=True)
        for _ in range(12):
            try:absent();return
            except n.CheckFailure:time.sleep(.25)
        raise n.CheckFailure("stream deletion deadline")
    r.cleanup(name+" stream",delete,absent)
    r.phase="positive"
    r.call("kinesis","CreateStream",StreamName=name,ShardCount=1)
    for _ in range(12):
        state=r.call("kinesis","DescribeStreamSummary",StreamName=name)["StreamDescriptionSummary"]
        if state["StreamStatus"]=="ACTIVE":break
        time.sleep(.25)
    r.check("stream active",state["StreamStatus"],"ACTIVE")
    r.check("one shard",state["OpenShardCount"],1)
    shards=r.call("kinesis","ListShards",StreamName=name)
    r.check("shard count",len(shards["Shards"]),1)
    sid=shards["Shards"][0]["ShardId"]
    data=[b"sale-1,east,10",b"sale-2,west,7",b"sale-3,east,15"]
    receipts=[]
    for payload in data:
        v=r.call("kinesis","PutRecord",StreamName=name,Data=payload,PartitionKey="synthetic-orders")
        r.check("receipt shard "+str(len(receipts)),v["ShardId"],sid)
        receipts.append(v["SequenceNumber"])
    r.check("unique sequence receipts",len(set(receipts)),3)
    iterator=r.call("kinesis","GetShardIterator",StreamName=name,ShardId=sid,ShardIteratorType="TRIM_HORIZON")["ShardIterator"]
    records=[]
    for _ in range(5):
        v=r.call("kinesis","GetRecords",ShardIterator=iterator,Limit=100)
        records.extend(v["Records"])
        iterator=v["NextShardIterator"]
        if len(records)>=3:break
        time.sleep(.2)
    r.check("ordered payload digests",[hashlib.sha256(x["Data"]).hexdigest() for x in records],[hashlib.sha256(x).hexdigest() for x in data])
    r.check("readback sequence identities",[x["SequenceNumber"] for x in records],receipts)
    r.check("partition identity",[x["PartitionKey"] for x in records],["synthetic-orders"]*3)
    r.phase="negative"
    r.missing("kinesis","PutRecord",{"ResourceNotFoundException"},StreamName=name+"-absent",Data=b"negative",PartitionKey="synthetic-orders")
    r.check("no extra records after negative",r.call("kinesis","GetRecords",ShardIterator=iterator,Limit=100)["Records"],[])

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
            r.data["runnerBaseSha256"]=hashlib.sha256(parent.read_bytes()).hexdigest()
            lab.require(n.boto3.__version__==n.botocore.__version__=="1.44.20","SDK version mismatch")
            sys.addaudithook(n.guard_socket)
            r.session=n.make_session()
            lab.require(r.call("sts","GetCallerIdentity")["Account"]==ACCOUNT,"unexpected STS identity")
            r.data["account"]=ACCOUNT
            fn={"athena_diagnostic":athena_diagnostic,"stream_readback":stream_readback}[case]
            r.execute(lab.lambda_runner(n,fn))
            c=r.data["cases"][0]
            r.data["result"]="pass" if c["behavior"]=="pass" and c["checks"] and c["cleanup"] and all(x["absence"]=="verified" and "deleteError" not in x for x in c["cleanup"]) else "review"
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
                if not r.data["teardown"]["ownedEmulatorExited"]:r.data["result"]="review"
                r.data["finished"]=n.UTC();r.flush()
        print(r.path,r.data["result"])
        return int(r.data["result"]!="pass")






if __name__=="__main__":
    if len(sys.argv)!=3 or sys.argv[1] not in ("athena_diagnostic","stream_readback") or not Path(sys.argv[2]).is_dir():raise SystemExit("usage: analytics_lab.py CASE EXISTING_EVIDENCE_DIRECTORY")
    sys.exit(run(sys.argv[1],Path(sys.argv[2]).resolve()))

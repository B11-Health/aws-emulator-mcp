"""Fixed-registry business verification, trusted native local SDK lane."""
import argparse,hashlib,json,re,sys,time,uuid
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"src"),str(ROOT/"examples"/"app-benchmark")]
from aws_emulator_mcp import server as aws

REGISTRY={
 "logistics":{"requires":["SQS.SendMessage","SQS.ReceiveMessage","DynamoDB.UpdateItem"],"assertions":["state","sequence","transitions","deliveries","queue-empty"],"negative":["state","sequence","transitions","deliveries"]},
 "saas-documents":{"requires":["S3.PutObject","S3.GetObject","DynamoDB.PutItem"],"assertions":["tenant-a-read","tenant-a-index","tenant-a-sha256","tenant-b-read","tenant-b-index","tenant-b-sha256","unknown-tenant-read","unscoped-index"],"negative":["tenant-a-read","tenant-a-index","tenant-b-index","unknown-tenant-read","unscoped-index"]},
}
def eq(rows,name,expected,observed):
    rows.append(dict(id=name,expected=expected,observed=observed,passed=expected==observed))
def item(table,key):
    return aws.dynamo("GetItem",{"TableName":table,"Key":{"id":{"S":key}},"ConsistentRead":True}).get("Item",{})
def field(row,name,kind):
    v=row.get(name,{}).get(kind)
    return int(v) if kind=="N" and v is not None else v
def logistics(sdk,name,bad,rows):
    import workloads
    aws.dynamodb_create_table(name)
    url=aws.sqs_create_queue(name)["queue_url"]
    if not url.startswith(aws.ENDPOINT+"/"):raise RuntimeError("Nonlocal queue URL")
    for seq,state in [(1,"CREATED"),(2,"IN_TRANSIT"),(3,"DELIVERED"),(3,"DELIVERED"),(2,"IN_TRANSIT")]:
        aws.sqs_send_message(name,json.dumps(dict(shipment="shipment-1",seq=seq,state=state)))
        workloads.consume(sdk,url,name,bad)
    row=item(name,"shipment-1")
    eq(rows,"state","DELIVERED",field(row,"state","S"))
    eq(rows,"sequence",3,field(row,"seq","N"))
    eq(rows,"transitions",3,field(row,"transitions","N"))
    eq(rows,"deliveries",1,field(row,"deliveries","N"))
    eq(rows,"queue-empty",0,len(aws.sqs_receive_messages(name)["messages"]))
def saas(sdk,name,bad,rows):
    import workloads
    aws.s3_create_bucket(name);aws.dynamodb_create_table(name)
    docs={"tenant-a":"synthetic-alpha","tenant-b":"synthetic-bravo"}
    for tenant,payload in docs.items():workloads.upload(sdk,name,name,tenant,"invoice-7",payload,bad)
    for tenant,payload in docs.items():
        eq(rows,tenant+"-read",payload,workloads.retrieve(sdk,name,name,tenant,"invoice-7",bad))
        eq(rows,tenant+"-index",tenant+"/invoice-7",field(item(name,tenant+":invoice-7"),"message","S"))
        obs=aws.s3_get_object(name,tenant+"/invoice-7")["text"]
        eq(rows,tenant+"-sha256",hashlib.sha256(payload.encode()).hexdigest(),hashlib.sha256(obs.encode()).hexdigest())
    eq(rows,"unknown-tenant-read",None,workloads.retrieve(sdk,name,name,"tenant-c","invoice-7",bad))
    eq(rows,"unscoped-index",False,bool(item(name,"invoice-7")))
DRIVERS={"logistics":logistics,"saas-documents":saas}

def absent(name, resource):
    """Require named resource lookup, not a possibly truncated listing."""
    try:
        if resource=="table":aws.dynamodb_describe_table(name)
        elif resource=="queue":aws.sqs_query("GetQueueUrl",{"QueueName":name})
        elif resource=="bucket":aws.request("HEAD","/"+name,service="s3")
        else:raise ValueError("Unknown resource")
    except aws.LocalError as x:
        msg=str(x)
        markers={"table":"ResourceNotFoundException","queue":"QueueDoesNotExist","bucket":"Emulator HTTP 404:"}
        if markers[resource] in msg:return True
        raise
    return False

def cleanup(name,scenario):
    results={}
    resources=["table","queue" if scenario=="logistics" else "bucket"]
    for resource in resources:
        try:
            if not absent(name,resource):
                if resource=="table":aws.dynamodb_delete_table(name)
                elif resource=="queue":aws.sqs_delete_queue(name)
                else:
                    for obj in aws.s3_list_objects(name)["keys"]:aws.s3_delete_object(name,obj)
                    aws.s3_delete_bucket(name)
            results[resource+"Absent"]=absent(name,resource)
        except Exception as x:
            results[resource+"Absent"]=False
            results[resource+"Error"]=type(x).__name__
    return results

def evaluate(scenario, rows, bad):
    spec=REGISTRY[scenario]
    complete=sorted(r["id"] for r in rows)==sorted(spec["assertions"])
    observed=sorted(r["id"] for r in rows if r["expected"]!=r["observed"])
    expected=sorted(spec["negative"]) if bad else []
    return complete and observed==expected, observed, expected

def control(sdk,scenario,run_id,bad):
    name="mcp-bench-"+run_id+"-"+("bad" if bad else "good")
    rows=[]
    result=dict(resourcePrefix=name,mutation=bad,assertions=rows,status="FAIL")
    if not all(absent(name,k) for k in ("table","queue","bucket")):
        result["error"]="Namespace exists; no writes";return result
    try:
        DRIVERS[scenario](sdk,name,bad,rows)
        passed,observed,expected=evaluate(scenario,rows,bad)
        result.update(violations=observed,expectedViolations=expected)
        result["status"]="PASS" if passed else "FAIL"
    except Exception as x:result["error"]=type(x).__name__+": "+str(x)[:400]
    finally:
        result["cleanup"]=cleanup(name,scenario)
        if not result["cleanup"] or any(v is not True for v in result["cleanup"].values()):result["status"]="FAIL"
    return result

def manifest():
    paths=["scripts/app_benchmark.py","examples/app-benchmark/workloads.py",
           "src/aws_emulator_mcp/server.py","src/aws_emulator_mcp/sdk_run.py","src/aws_emulator_mcp/aws_sdk.py"]
    files={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in paths}
    return dict(files=files,sha256=hashlib.sha256(json.dumps(files,sort_keys=True,separators=(",",":")).encode()).hexdigest())

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--case",choices=["all",*REGISTRY],default="all");args=p.parse_args()
    report=dict(schemaVersion=1,runId=uuid.uuid4().hex,startedUnix=int(time.time()),
        mode="trusted-native-sdk",productionParity="UNVERIFIED",isolation="local endpoint; not OS-enforced",
        source=manifest(),cases=[],status="BLOCKED")
    try:
        if not re.fullmatch(r"https://127\.0\.0\.1:[0-9]{1,5}",aws.ENDPOINT):raise RuntimeError("Local HTTPS required")
        report["account"]=aws.identity()["Account"]
        if report["account"]!="000000000000":raise RuntimeError("Unexpected account")
        import boto3,botocore,workloads
        report["sdk"]=dict(boto3=boto3.__version__,botocore=botocore.__version__)
        sdk=workloads.clients()
        report["emulatorVersion"]=aws.doctor().get("emulator_version")
    except Exception as x:
        report["error"]=type(x).__name__+": "+str(x)[:400]
        print(json.dumps(report,indent=2));return 2
    for scenario in REGISTRY if args.case=="all" else [args.case]:
        rid=uuid.uuid4().hex[:20]
        entry=dict(id=scenario,requires=REGISTRY[scenario]["requires"],status="FAIL")
        report["cases"].append(entry)
        try:
            entry["positive"]=control(sdk,scenario,rid,False)
            entry["negative"]=control(sdk,scenario,rid,True)
            entry["status"]="PASS" if all(entry[k]["status"]=="PASS" for k in ("positive","negative")) else "FAIL"
        except Exception as x:entry["error"]=type(x).__name__+": "+str(x)[:400]
    report["status"]="PASS" if report["cases"] and all(x["status"]=="PASS" for x in report["cases"]) else "FAIL"
    report["finishedUnix"]=int(time.time());print(json.dumps(report,indent=2))
    return 0 if report["status"]=="PASS" else 1

if __name__=="__main__":sys.exit(main())

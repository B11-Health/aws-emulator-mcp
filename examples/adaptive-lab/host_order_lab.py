"""Fixed host-mediated order app. Not a substitute for AWS-native orchestration.

Runs in the disposable loopback/PID namespace; the trusted host coordinator
invokes API Gateway's AWS_PROXY test method and writes to DynamoDB via SDK.
"""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import time

HERE=Path(__file__).resolve().parent
SOURCE=HERE.parent/"serverless-lab/orchestration_lab.py"
spec=importlib.util.spec_from_file_location("prior_serverless",SOURCE)
prior=importlib.util.module_from_spec(spec)
spec.loader.exec_module(prior)
lab=prior.lab
parent=prior.parent
ACCOUNT=prior.ACCOUNT
REGION=prior.REGION

def provision_table(r,n):
    name=r.name
    table=name+"-orders"
    def table_absent():
        r.missing("dynamodb","DescribeTable",{"ResourceNotFoundException"},TableName=table)
    def stack_absent():
        try:r.call("cloudformation","DescribeStacks",StackName=name)
        except n.ClientError as exc:
            if exc.response["Error"]["Code"]=="ValidationError" and "does not exist" in exc.response["Error"].get("Message","").lower():return
            raise
        raise n.CheckFailure("stack remains")
    r.phase="precondition"
    table_absent();stack_absent()
    from botocore.exceptions import ReadTimeoutError
    def wait_absent(fn):
        for _ in range(16):
            try:fn();return
            except (n.CheckFailure,ReadTimeoutError):time.sleep(.3)
        raise n.CheckFailure("absence deadline")
    def delete_stack():
        r.call("cloudformation","DeleteStack",StackName=name)
        wait_absent(stack_absent)
    r.cleanup(table,lambda:None,lambda:wait_absent(table_absent))
    r.cleanup(name+" stack",delete_stack,stack_absent)
    r.phase="positive"
    template={"AWSTemplateFormatVersion":"2010-09-09","Resources":{"Orders":{
        "Type":"AWS::DynamoDB::Table","Properties":{"TableName":table,
        "BillingMode":"PAY_PER_REQUEST","AttributeDefinitions":[{"AttributeName":"id","AttributeType":"S"}],
        "KeySchema":[{"AttributeName":"id","KeyType":"HASH"}]}}}}
    r.call("cloudformation","CreateStack",StackName=name,TemplateBody=json.dumps(template),OnFailure="ROLLBACK")
    for _ in range(16):
        status=r.call("cloudformation","DescribeStacks",StackName=name)["Stacks"][0]["StackStatus"]
        if status=="CREATE_COMPLETE":break
        if not status.endswith("_IN_PROGRESS"):raise n.CheckFailure("stack creation failed")
        time.sleep(.3)
    r.check("stack ready",status,"CREATE_COMPLETE")
    res=r.call("cloudformation","DescribeStackResources",StackName=name)["StackResources"]
    r.check("stack table identity",[[x["ResourceType"],x["PhysicalResourceId"]] for x in res],[["AWS::DynamoDB::Table",table]])
    time.sleep(.6)
    for _ in range(12):
        try:
            if r.call("dynamodb","DescribeTable",TableName=table)["Table"]["TableStatus"]=="ACTIVE":break
        except ReadTimeoutError:pass
        except n.ClientError as exc:
            if exc.response["Error"]["Code"]!="ResourceNotFoundException":raise
        time.sleep(.3)
    else:raise n.CheckFailure("table readiness deadline")
    r.check("table active",True,True)
    return table

def host_order(r,n):
    name=r.name
    table=provision_table(r,n)
    role,fn=prior.provision_compute(r,n)
    owned={"id":None}
    def named():
        found=[];position=None;seen=set()
        for _ in range(5):
            args={"limit":100}
            if position:args["position"]=position
            reply=r.call("apigateway","GetRestApis",**args)
            found.extend(x for x in reply.get("items",[]) if x["name"]==name)
            position=reply.get("position")
            if not position:return found
            lab.require(position not in seen,"repeated API pagination token")
            seen.add(position)
        raise n.CheckFailure("API listing pagination budget")
    def absent():
        if owned["id"] is not None:
            r.missing("apigateway","GetRestApi",{"NotFoundException"},restApiId=owned["id"])
        elif named():raise n.CheckFailure("API remains")
    def delete():
        if owned["id"] is not None:r.call("apigateway","DeleteRestApi",restApiId=owned["id"])
        else:
            for a in named():r.call("apigateway","DeleteRestApi",restApiId=a["id"])
    r.phase="precondition";absent()
    r.cleanup(name+" api",delete,absent)
    r.phase="positive"
    aid=r.call("apigateway","CreateRestApi",name=name,endpointConfiguration={"types":["REGIONAL"]})["id"]
    owned["id"]=aid
    r.check("gateway identity",r.call("apigateway","GetRestApi",restApiId=aid)["name"],name)
    roots=[x["id"] for x in r.call("apigateway","GetResources",restApiId=aid)["items"] if x["path"]=="/"]
    r.check("gateway root count",len(roots),1)
    rid=r.call("apigateway","CreateResource",restApiId=aid,parentId=roots[0],pathPart="orders")["id"]
    common={"restApiId":aid,"resourceId":rid,"httpMethod":"POST"}
    r.call("apigateway","PutMethod",**common,authorizationType="NONE")
    uri=f"arn:aws:apigateway:{REGION}:lambda:path/2015-03-31/functions/{fn}/invocations"
    r.call("apigateway","PutIntegration",**common,type="AWS_PROXY",integrationHttpMethod="POST",uri=uri)
    r.call("lambda","AddPermission",FunctionName=name,StatementId="gateway",Action="lambda:InvokeFunction",Principal="apigateway.amazonaws.com",SourceArn=f"arn:aws:execute-api:{REGION}:{ACCOUNT}:{aid}/*/POST/orders")
    stored=r.call("apigateway","GetIntegration",**common)
    r.check("gateway proxy configured",[stored["type"],stored["uri"]],["AWS_PROXY",uri])

    def row(id,qty):
        return {"id":{"S":id},"quantity":{"N":str(qty)},"total":{"N":str(qty*425)}}
    def scan(label,expected):
        v=r.call("dynamodb","Scan",TableName=table,ConsistentRead=True)
        r.check(label+" complete","LastEvaluatedKey" not in v,True)
        r.check(label,sorted(v["Items"],key=lambda x:x["id"]["S"]),expected)
    def submit(id,qty):
        v=r.call("apigateway","TestInvokeMethod",**common,pathWithQueryString="/orders",headers={"Content-Type":"application/json"},body=json.dumps({"id":id,"quantity":qty}))
        payload=json.loads(v["body"])
        if v["status"]==400:
            r.check("handler rejection payload",payload,{"accepted":False,"error":"invalid order"})
            return [400,{"error":"invalid order"}]
        r.check("handler accepted "+id+" "+str(qty),v["status"],201)
        r.check("handler business result "+id+" "+str(qty),payload,
                {"id":id,"quantity":qty,"total_cents":qty*425,"accepted":True})
        item={"id":{"S":payload["id"]},"quantity":{"N":str(payload["quantity"])},"total":{"N":str(payload["total_cents"])}}
        try:r.call("dynamodb","PutItem",TableName=table,Item=item,ConditionExpression="attribute_not_exists(id)")
        except n.ClientError as exc:
            if exc.response["Error"]["Code"]=="ConditionalCheckFailedException":
                return [409,{"error":"duplicate order","id":id}]
            raise
        return [201,{"id":payload["id"],"quantity":payload["quantity"],"total_cents":payload["total_cents"]}]
    scan("initial exact state",[])
    r.phase="positive"
    r.check("first order committed",submit("order-1",2),[201,{"id":"order-1","quantity":2,"total_cents":850}])
    scan("first exact state",[row("order-1",2)])
    r.phase="negative"
    r.check("duplicate rejected by storage",submit("order-1",9),[409,{"error":"duplicate order","id":"order-1"}])
    scan("duplicate preserved original",[row("order-1",2)])
    r.check("invalid rejected by handler",submit("order-2",-1),[400,{"error":"invalid order"}])
    scan("invalid no effect",[row("order-1",2)])
    r.phase="positive"
    r.check("second order committed",submit("order-2",3),[201,{"id":"order-2","quantity":3,"total_cents":1275}])
    scan("final exact state",[row("order-1",2),row("order-2",3)])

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
            r.data["coordinatorBaseSha256"]=hashlib.sha256(SOURCE.read_bytes()).hexdigest()
            r.data["architecture"]="host-mediated; not AWS-native orchestration"
            r.data["runnerBaseSha256"]=hashlib.sha256(parent.read_bytes()).hexdigest()
            lab.require(n.boto3.__version__==n.botocore.__version__=="1.44.20","SDK version mismatch")
            sys.addaudithook(n.guard_socket)
            r.session=n.make_session()
            lab.require(r.call("sts","GetCallerIdentity")["Account"]==ACCOUNT,"unexpected STS identity")
            r.data["account"]=ACCOUNT
            fn={"host_order":host_order}[case]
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
    if len(sys.argv)!=2 or not Path(sys.argv[1]).is_dir():raise SystemExit("usage: host_order_lab.py EXISTING_EVIDENCE_DIRECTORY")
    sys.exit(run("host_order",Path(sys.argv[1]).resolve()))

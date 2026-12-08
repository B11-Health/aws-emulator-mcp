"""Pure Lambda computation, Gateway proxy, and Step Functions storage contracts."""
import base64
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import sys
import time
import zipfile

HERE=Path(__file__).resolve().parent
parent=HERE.parent/"infrastructure-lab/isolated_lab.py"
spec=importlib.util.spec_from_file_location("isolated_lab",parent)
lab=importlib.util.module_from_spec(spec)
spec.loader.exec_module(lab)
ACCOUNT=lab.ACCOUNT
REGION=lab.REGION

def provision_compute(r,n):
    name=r.name
    role=f"arn:aws:iam::{ACCOUNT}:role/{name}"
    fn=f"arn:aws:lambda:{REGION}:{ACCOUNT}:function:{name}"
    def role_absent():r.missing("iam","GetRole",{"NoSuchEntity","NoSuchEntityException"},RoleName=name)
    def fn_absent():r.missing("lambda","GetFunctionConfiguration",{"ResourceNotFoundException"},FunctionName=name)
    role_absent();fn_absent()
    r.cleanup(name+" role",lambda:r.call("iam","DeleteRole",RoleName=name),role_absent)
    r.phase="positive"
    trust={"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":["lambda.amazonaws.com","states.amazonaws.com"]},"Action":"sts:AssumeRole"}]}
    r.call("iam","CreateRole",RoleName=name,AssumeRolePolicyDocument=json.dumps(trust))
    r.check("role identity",r.call("iam","GetRole",RoleName=name)["Role"]["Arn"],role)
    source=(HERE/"compute_handler.py").read_bytes()
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w",compression=zipfile.ZIP_STORED) as z:
        z.writestr(zipfile.ZipInfo("compute_handler.py",date_time=(2026,1,1,0,0,0)),source)
    code=buf.getvalue()
    r.data.update(handlerSha256=hashlib.sha256(source).hexdigest(),packageSha256=hashlib.sha256(code).hexdigest())
    r.cleanup(name+" function",lambda:r.call("lambda","DeleteFunction",FunctionName=name),fn_absent)
    r.call("lambda","CreateFunction",FunctionName=name,Runtime="python3.12",Role=role,Handler="compute_handler.lambda_handler",Code={"ZipFile":code},Timeout=3,MemorySize=128)
    for _ in range(12):
        config=r.call("lambda","GetFunctionConfiguration",FunctionName=name)
        if config.get("State")!="Pending":break
        time.sleep(.25)
    r.check("function active",config.get("State"),"Active")
    r.check("function identity",config["FunctionArn"],fn)
    r.check("function code hash",config["CodeSha256"],base64.b64encode(hashlib.sha256(code).digest()).decode())
    return role,fn

def expected(id,qty):
    return {"id":id,"quantity":qty,"total_cents":qty*425,"accepted":True}

def gateway_compute(r,n):
    name=r.name
    role,fn=provision_compute(r,n)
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
        elif named():raise n.CheckFailure("API still exists")
    def delete():
        if owned["id"] is not None:
            r.call("apigateway","DeleteRestApi",restApiId=owned["id"])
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
    def invoke(body):
        v=r.call("apigateway","TestInvokeMethod",**common,pathWithQueryString="/orders",headers={"Content-Type":"application/json"},body=json.dumps(body))
        try:parsed=json.loads(v["body"])
        except (KeyError,ValueError,TypeError):parsed={"unparseable":True}
        return [v["status"],parsed]
    for id,qty in (("order-1",2),("order-2",3)):
        r.check("gateway computation "+id,invoke({"id":id,"quantity":qty}),[201,expected(id,qty)])
    r.phase="negative"
    r.check("gateway invalid order rejected",invoke({"id":"order-2","quantity":-1}),[400,{"accepted":False,"error":"invalid order"}])

def workflow_storage(r,n):
    name=r.name
    table=name+"-orders"
    role=f"arn:aws:iam::{ACCOUNT}:role/{name}"
    def role_absent():r.missing("iam","GetRole",{"NoSuchEntity","NoSuchEntityException"},RoleName=name)
    role_absent()
    r.cleanup(name+" role",lambda:r.call("iam","DeleteRole",RoleName=name),role_absent)
    r.phase="positive"
    r.call("iam","CreateRole",RoleName=name,AssumeRolePolicyDocument=json.dumps({"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"states.amazonaws.com"},"Action":"sts:AssumeRole"}]}))
    r.check("role identity",r.call("iam","GetRole",RoleName=name)["Role"]["Arn"],role)
    arn=f"arn:aws:states:{REGION}:{ACCOUNT}:stateMachine:{name}"
    def table_absent():r.missing("dynamodb","DescribeTable",{"ResourceNotFoundException"},TableName=table)
    def wait_table_absent():
        from botocore.exceptions import ReadTimeoutError
        for _ in range(16):
            try:table_absent();return
            except (n.CheckFailure,ReadTimeoutError):time.sleep(.3)
        raise n.CheckFailure("table absence deadline")
    def stack_absent():
        try:r.call("cloudformation","DescribeStacks",StackName=name)
        except n.ClientError as exc:
            if exc.response["Error"]["Code"]=="ValidationError" and "does not exist" in exc.response["Error"].get("Message","").lower():return
            raise
        raise n.CheckFailure("stack still exists")
    def state_absent():r.missing("stepfunctions","DescribeStateMachine",{"StateMachineDoesNotExist","ResourceNotFoundException"},stateMachineArn=arn)
    r.phase="precondition"
    table_absent();stack_absent();state_absent()
    def wait_stack(target):
        for _ in range(16):
            status=r.call("cloudformation","DescribeStacks",StackName=name)["Stacks"][0]["StackStatus"]
            if status==target:return
            if not status.endswith("_IN_PROGRESS"):raise n.CheckFailure("stack status "+status)
            time.sleep(.3)
        raise n.CheckFailure("stack readiness deadline")
    def delete_stack():
        r.call("cloudformation","DeleteStack",StackName=name)
        for _ in range(16):
            try:stack_absent();return
            except n.CheckFailure:time.sleep(.3)
        raise n.CheckFailure("stack deletion deadline")
    r.cleanup(table,lambda:None,wait_table_absent)
    r.cleanup(name+" stack",delete_stack,stack_absent)
    r.phase="positive"
    template={"AWSTemplateFormatVersion":"2010-09-09","Resources":{"Orders":{"Type":"AWS::DynamoDB::Table","Properties":{"TableName":table,"BillingMode":"PAY_PER_REQUEST","AttributeDefinitions":[{"AttributeName":"id","AttributeType":"S"}],"KeySchema":[{"AttributeName":"id","KeyType":"HASH"}]}}}}
    r.call("cloudformation","CreateStack",StackName=name,TemplateBody=json.dumps(template),OnFailure="ROLLBACK")
    wait_stack("CREATE_COMPLETE")
    r.check("stack provisioned table",r.call("cloudformation","DescribeStackResources",StackName=name)["StackResources"][0]["PhysicalResourceId"],table)
    from botocore.exceptions import ReadTimeoutError
    for _ in range(12):
        try:
            if r.call("dynamodb","DescribeTable",TableName=table)["Table"]["TableStatus"]=="ACTIVE":break
        except ReadTimeoutError:pass
        except n.ClientError as exc:
            if exc.response["Error"]["Code"]!="ResourceNotFoundException":raise
        time.sleep(.3)
    else:raise n.CheckFailure("table readiness deadline")
    def verify_rows(label,expected_rows):
        reply=r.call("dynamodb","Scan",TableName=table,ConsistentRead=True)
        r.check(label+" complete scan","LastEvaluatedKey" not in reply,True)
        r.check(label,sorted(reply["Items"],key=lambda x:x["id"]["S"]),expected_rows)
    def item(id,qty):
        return {"id":{"S":id},"quantity":{"N":str(qty)},"total":{"N":str(qty*425)}}
    verify_rows("initial state",[])
    definition={"StartAt":"Validate","States":{
        "Validate":{"Type":"Choice","Choices":[{"Variable":"$.accepted","BooleanEquals":True,"Next":"Persist"}],"Default":"Invalid"},
        "Invalid":{"Type":"Fail","Error":"InvalidOrder","Cause":"synthetic validation failed"},
        "Persist":{"Type":"Task","Resource":"arn:aws:states:::dynamodb:putItem","Parameters":{"TableName":table,"Item.$":"$.record","ConditionExpression":"attribute_not_exists(id)"},"ResultPath":"$.write","End":True}}}
    def delete_state():
        r.call("stepfunctions","DeleteStateMachine",stateMachineArn=arn)
        for _ in range(12):
            try:state_absent();return
            except n.CheckFailure:time.sleep(.25)
        raise n.CheckFailure("state machine deletion deadline")
    r.cleanup(name+" state machine",delete_state,state_absent)
    created=r.call("stepfunctions","CreateStateMachine",name=name,definition=json.dumps(definition),roleArn=role,type="STANDARD")
    r.check("workflow identity",created["stateMachineArn"],arn)
    r.check("workflow definition",json.loads(r.call("stepfunctions","DescribeStateMachine",stateMachineArn=arn)["definition"]),definition)
    def execute(label,id,qty):
        ex=r.call("stepfunctions","StartExecution",stateMachineArn=arn,name=label,input=json.dumps({"id":id,"quantity":qty,"total_cents":qty*425,"accepted":qty>0,"record":item(id,qty)}))["executionArn"]
        for _ in range(16):
            v=r.call("stepfunctions","DescribeExecution",executionArn=ex)
            if v["status"] not in ("RUNNING","PENDING_REDRIVE"):return v
            time.sleep(.25)
        raise n.CheckFailure("workflow execution deadline")
    first=execute("first","order-1",2)
    r.data["executionResults"]=[{"label":"first","status":first["status"],"error":first.get("error")}]
    r.check("first workflow succeeded",first["status"],"SUCCEEDED")
    output=json.loads(first["output"])
    r.check("workflow preserved total",output["total_cents"],850)
    verify_rows("first persisted",[item("order-1",2)])
    r.phase="negative"
    duplicate=execute("duplicate","order-1",9)
    r.data["executionResults"].append({"label":"duplicate","status":duplicate["status"],"error":duplicate.get("error")})
    r.check("duplicate workflow rejected",duplicate["status"],"FAILED")
    r.check("duplicate failure reason",duplicate.get("error") in ("DynamoDB.ConditionalCheckFailedException","DynamoDb.ConditionalCheckFailedException","ConditionalCheckFailedException"),True)
    verify_rows("duplicate preserved",[item("order-1",2)])
    invalid=execute("invalid","order-2",-1)
    r.data["executionResults"].append({"label":"invalid","status":invalid["status"],"error":invalid.get("error")})
    r.check("invalid workflow rejected",[invalid["status"],invalid.get("error")],["FAILED","InvalidOrder"])
    verify_rows("invalid no effect",[item("order-1",2)])
    r.phase="positive"
    second=execute("second","order-2",3)
    r.data["executionResults"].append({"label":"second","status":second["status"],"error":second.get("error")})
    r.check("second workflow succeeded",second["status"],"SUCCEEDED")
    r.check("second preserved total",json.loads(second["output"])["total_cents"],1275)
    verify_rows("final exact state",[item("order-1",2),item("order-2",3)])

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
            fn={"workflow_storage":workflow_storage}[case]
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
    if len(sys.argv)!=3 or sys.argv[1] != "workflow_storage" or not Path(sys.argv[2]).is_dir():
        raise SystemExit("usage: orchestration_lab.py CASE EXISTING_EVIDENCE_DIRECTORY")
    sys.exit(run(sys.argv[1],Path(sys.argv[2]).resolve()))

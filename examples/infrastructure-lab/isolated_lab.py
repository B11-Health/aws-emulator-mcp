"""Disposable namespace-contained emulator runner for fixed infrastructure contracts.

Run only using the documented unshare user/network/PID namespace launcher.
No arbitrary user workloads or endpoints. The trusted emulator binary and
SDK are preinstalled. Network isolation does not imply filesystem isolation.
"""
import base64
import configparser
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time
import zipfile

HERE=Path(__file__).resolve().parent
ASTRA=HERE.parent/"ecosystem/astra/tools/native_contracts.py"
BINARY=Path("/home/codeg/.local/bin/aws-emulator")
PINNED_VERSION="Version: 1.0.322"
PINNED_COMMIT="Commit: 7753983c6e495ec3612695b1336bf4936fc7b7fd"
ACCOUNT="000000000000"
ORIGIN="https://127.0.0.1:9297"
REGION="us-east-1"

def require(ok,message):
    if not ok:raise RuntimeError(message)

def namespace():
    require(os.getpid()==1,"must be PID 1 in a disposable PID namespace")
    subprocess.run(["/usr/sbin/ip","link","set","lo","up"],check=True,capture_output=True,timeout=3)
    links=json.loads(subprocess.check_output(["/usr/sbin/ip","-j","link"],timeout=3))
    require([x["ifname"] for x in links]==["lo"],"unexpected network interface")
    routes=json.loads(subprocess.check_output(["/usr/sbin/ip","-j","route","show","table","main"],timeout=3))
    require(not routes,"unexpected non-loopback route")
    return {"interfaces":["lo"],"mainRoutes":routes,"netNamespace":os.readlink("/proc/self/ns/net"),
            "pidNamespace":os.readlink("/proc/self/ns/pid"),"innerPid":os.getpid()}

def load_helpers():
    spec=importlib.util.spec_from_file_location("native_contracts",ASTRA)
    n=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(n)
    return n

def wait_ready(process,home):
    import socket
    ca=home/".aws/emulator/9297/ca.pem"
    credentials=ca.parent/"emulator_credentials"
    for _ in range(70):
        require(process.poll() is None,"emulator exited during startup")
        if ca.is_file() and credentials.is_file():
            try:
                with socket.create_connection(("127.0.0.1",9297),timeout=.1):return
            except OSError:pass
        time.sleep(.1)
    raise RuntimeError("emulator readiness timeout")

def run(case,folder):
    isolation=namespace()
    binary_version=subprocess.check_output([str(BINARY),"-v"],text=True,timeout=4).strip().splitlines()
    require(binary_version[0]==PINNED_VERSION and binary_version[-1]==PINNED_COMMIT,"unexpected emulator build")
    with tempfile.TemporaryDirectory(prefix="mcp-isolated-home-") as d:
        home=Path(d)
        # Keep the child environment deliberately small and credential-free.
        os.environ.clear()
        os.environ.update(HOME=str(home),PATH="/usr/bin:/bin",LANG="C.UTF-8",AWS_EC2_METADATA_DISABLED="true")
        process=subprocess.Popen([str(BINARY),"--bind","127.0.0.1","--port","9297","--telemetry","off","--auth","on","--idle-timeout","20"],
                                 env=dict(os.environ),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        n=None;r=None
        try:
            wait_ready(process,home)
            n=load_helpers()
            r=n.Run(folder)
            r.data["workloadSha256"]=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
            r.data["host"]={"build":binary_version,"binarySha256":hashlib.sha256(BINARY.read_bytes()).hexdigest(),
                            "caFileSha256":hashlib.sha256(n.CA.read_bytes()).hexdigest(),
                            "telemetryFlag":"off","listenerPid":process.pid}
            r.data["isolation"]={"network":"loopback-only Linux network namespace","process":"disposable PID namespace","filesystem":"not sandboxed","details":isolation}
            r.data["requestedCase"]=case
            sys.addaudithook(n.guard_socket)
            r.session=n.make_session()
            require(r.call("sts","GetCallerIdentity")["Account"]==ACCOUNT,"unexpected STS identity")
            r.data["account"]=ACCOUNT
            fn={"lambda_compute":lambda_compute,"cloudformation_stack":cloudformation_stack,"gateway_mock":gateway_mock}[case]
            r.execute(lambda_runner(n,fn))
            c=r.data["cases"][0]
            r.data["result"]="pass" if c["behavior"]=="pass" and c["checks"] and c["cleanup"] and all(x["absence"]=="verified" and "deleteError" not in x for x in c["cleanup"]) else "review"
        except Exception as exc:
            if r is None:raise
            r.data.update(result="blocked",error=type(exc).__name__,reason=str(exc)[:150] if isinstance(exc,RuntimeError) else type(exc).__name__)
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

def lambda_runner(n,fn):
    def wrapped(r):return fn(r,n)
    wrapped.__name__=fn.__name__
    return wrapped

def payload(response):
    with response["Payload"] as stream:
        raw=stream.read(65537)
    require(len(raw)<=65536,"oversized response")
    return json.loads(raw)

def lambda_compute(r,n):
    name=r.name
    role_arn=f"arn:aws:iam::{ACCOUNT}:role/{name}"
    fn_arn=f"arn:aws:lambda:{REGION}:{ACCOUNT}:function:{name}"
    def role_absent():
        r.missing("iam","GetRole",{"NoSuchEntity","NoSuchEntityException"},RoleName=name)
    def function_absent():
        r.missing("lambda","GetFunctionConfiguration",{"ResourceNotFoundException"},FunctionName=name)
    role_absent();function_absent()
    r.cleanup(name+" role",lambda:r.call("iam","DeleteRole",RoleName=name),role_absent)
    r.phase="positive"
    trust={"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}
    r.call("iam","CreateRole",RoleName=name,AssumeRolePolicyDocument=json.dumps(trust))
    r.check("role identity",r.call("iam","GetRole",RoleName=name)["Role"]["Arn"],role_arn)
    source=(HERE/"quote_handler.py").read_bytes()
    r.data["handlerSha256"]=hashlib.sha256(source).hexdigest()
    package=io.BytesIO()
    with zipfile.ZipFile(package,"w",compression=zipfile.ZIP_STORED) as z:
        z.writestr(zipfile.ZipInfo("quote_handler.py",date_time=(2026,1,1,0,0,0)),source)
    code=package.getvalue()
    r.data["packageSha256"]=hashlib.sha256(code).hexdigest()
    r.cleanup(name+" function",lambda:r.call("lambda","DeleteFunction",FunctionName=name),function_absent)
    created=r.call("lambda","CreateFunction",FunctionName=name,Runtime="python3.12",Role=role_arn,Handler="quote_handler.lambda_handler",Code={"ZipFile":code},Timeout=3,MemorySize=128)
    r.check("function identity",created["FunctionArn"],fn_arn)
    for _ in range(6):
        config=r.call("lambda","GetFunctionConfiguration",FunctionName=name)
        if config.get("State","Active")!="Pending":break
        time.sleep(.25)
    r.check("handler configured",config["Handler"],"quote_handler.lambda_handler")
    r.check("code hash",config["CodeSha256"],base64.b64encode(hashlib.sha256(code).digest()).decode())
    r.check("function active",config.get("State"),"Active")
    for qty,price,discount,expected in [(3,425,100,1175),(7,99,13,680)]:
        response=r.call("lambda","Invoke",FunctionName=name,InvocationType="RequestResponse",Payload=json.dumps({"quantity":qty,"unit_cents":price,"discount_cents":discount,"marker":name}).encode())
        value=payload(response)
        r.check("invoke without function error "+str(qty),"FunctionError" not in response,True)
        r.check("quote result "+str(qty),value,{"total_cents":expected,"marker":name,"quantity":qty})
    r.phase="negative"
    response=r.call("lambda","Invoke",FunctionName=name,InvocationType="RequestResponse",Payload=json.dumps({"quantity":-1,"unit_cents":425,"discount_cents":0,"marker":name}).encode())
    value=payload(response)
    r.check("invalid quote function error",bool(response.get("FunctionError")),True)
    r.check("invalid quote rejected",value.get("errorMessage")=="invalid quantity",True)
    r.missing("lambda","Invoke",{"ResourceNotFoundException"},FunctionName=name+"-absent",InvocationType="RequestResponse",Payload=b"{}")

def cloudformation_stack(r,n):
    name=r.name
    qname=name+"-queue"
    queue_arn=f"arn:aws:sqs:{REGION}:{ACCOUNT}:{qname}"
    topic_arn=f"arn:aws:sns:{REGION}:{ACCOUNT}:{name}"
    queue_codes={"AWS.SimpleQueueService.NonExistentQueue","QueueDoesNotExist"}
    def stack_absent():
        try:r.call("cloudformation","DescribeStacks",StackName=name)
        except n.ClientError as e:
            if e.response["Error"]["Code"]=="ValidationError" and "does not exist" in e.response["Error"].get("Message","").lower():return
            raise
        raise n.CheckFailure("stack still exists")
    def queue_absent():r.missing("sqs","GetQueueUrl",queue_codes,QueueName=qname)
    def topic_absent():r.missing("sns","GetTopicAttributes",{"NotFound","NotFoundException"},TopicArn=topic_arn)
    stack_absent();queue_absent();topic_absent()
    def template(timeout):
        return json.dumps({"AWSTemplateFormatVersion":"2010-09-09","Resources":{
            "Orders":{"Type":"AWS::SQS::Queue","Properties":{"QueueName":qname,"VisibilityTimeout":timeout}},
            "Notice":{"Type":"AWS::SNS::Topic","Properties":{"TopicName":name}}}})
    def wait_for(wanted):
        for _ in range(12):
            info=r.call("cloudformation","DescribeStacks",StackName=name)["Stacks"][0]
            status=info["StackStatus"]
            if status==wanted:return info
            if not status.endswith("_IN_PROGRESS"):raise n.CheckFailure("stack state "+status)
            time.sleep(.25)
        raise n.CheckFailure("stack did not reach "+wanted)
    def delete_stack():
        r.call("cloudformation","DeleteStack",StackName=name)
        for _ in range(12):
            try:stack_absent();return
            except n.CheckFailure:time.sleep(.25)
        raise n.CheckFailure("stack deletion timeout")
    # Verify child absence after stack deletion, without independent child
    # deletion that could mask defects. Namespace teardown is the fallback.
    r.cleanup(qname,lambda:None,queue_absent)
    r.cleanup(name+" topic",lambda:None,topic_absent)
    r.cleanup(name+" stack",delete_stack,stack_absent)
    r.phase="positive"
    r.call("cloudformation","ValidateTemplate",TemplateBody=template(30))
    r.call("cloudformation","CreateStack",StackName=name,TemplateBody=template(30),OnFailure="ROLLBACK")
    info=wait_for("CREATE_COMPLETE")
    r.check("stack created",info["StackStatus"],"CREATE_COMPLETE")
    resources=r.call("cloudformation","DescribeStackResources",StackName=name)["StackResources"]
    r.check("declared resource types",sorted([x["ResourceType"] for x in resources]),["AWS::SNS::Topic","AWS::SQS::Queue"])
    url=r.call("sqs","GetQueueUrl",QueueName=qname)["QueueUrl"]
    allowed={ORIGIN+"/"+ACCOUNT+"/"+qname,"https://sqs."+REGION+".amazonaws.com/"+ACCOUNT+"/"+qname}
    require(url in allowed,"unexpected queue identifier")
    def attrs():return r.call("sqs","GetQueueAttributes",QueueUrl=url,AttributeNames=["QueueArn","VisibilityTimeout"])["Attributes"]
    r.check("queue created by stack",attrs()["QueueArn"],queue_arn)
    r.check("initial queue visibility",attrs()["VisibilityTimeout"],"30")
    r.check("topic created by stack",r.call("sns","GetTopicAttributes",TopicArn=topic_arn)["Attributes"]["TopicArn"],topic_arn)
    r.call("sqs","SendMessage",QueueUrl=url,MessageBody=name)
    messages=r.call("sqs","ReceiveMessage",QueueUrl=url,MaxNumberOfMessages=10,WaitTimeSeconds=1).get("Messages",[])
    r.check("stack queue accepts data",[x["Body"] for x in messages],[name])
    for m in messages:r.call("sqs","DeleteMessage",QueueUrl=url,ReceiptHandle=m["ReceiptHandle"])
    r.call("cloudformation","UpdateStack",StackName=name,TemplateBody=template(43))
    r.check("stack updated",wait_for("UPDATE_COMPLETE")["StackStatus"],"UPDATE_COMPLETE")
    r.check("updated queue visibility",attrs()["VisibilityTimeout"],"43")
    r.phase="negative"
    r.missing("cloudformation","ValidateTemplate",{"ValidationError"},TemplateBody="{not-json")

def gateway_mock(r,n):
    name=r.name
    def named():
        return [x for x in r.call("apigateway","GetRestApis",limit=100).get("items",[]) if x["name"]==name]
    r.check("api initially absent",named(),[])
    def absent():
        if named():raise n.CheckFailure("API still listed")
    def delete():
        for api in named():r.call("apigateway","DeleteRestApi",restApiId=api["id"])
    r.cleanup(name+" api",delete,absent)
    r.phase="positive"
    api=r.call("apigateway","CreateRestApi",name=name,endpointConfiguration={"types":["REGIONAL"]})
    apiid=api["id"]
    r.check("api stored",r.call("apigateway","GetRestApi",restApiId=apiid)["name"],name)
    roots=[x["id"] for x in r.call("apigateway","GetResources",restApiId=apiid)["items"] if x["path"]=="/"]
    r.check("root count",len(roots),1)
    resource=r.call("apigateway","CreateResource",restApiId=apiid,parentId=roots[0],pathPart="quote")
    resourceid=resource["id"]
    r.check("resource path",resource["path"],"/quote")
    common={"restApiId":apiid,"resourceId":resourceid,"httpMethod":"GET"}
    r.call("apigateway","PutMethod",**common,authorizationType="NONE")
    r.call("apigateway","PutIntegration",**common,type="MOCK",requestTemplates={"application/json":'{"statusCode": 200}'})
    r.call("apigateway","PutMethodResponse",**common,statusCode="200",responseModels={"application/json":"Empty"})
    marker=json.dumps({"status":"ready","marker":name},separators=(",",":"))
    r.call("apigateway","PutIntegrationResponse",**common,statusCode="200",responseTemplates={"application/json":marker})
    method=r.call("apigateway","GetMethod",**common)
    r.check("stored mock integration",method["methodIntegration"]["type"],"MOCK")
    result=r.call("apigateway","TestInvokeMethod",**common,pathWithQueryString="/quote",headers={"Content-Type":"application/json"})
    r.check("mock invocation status",result["status"],200)
    r.check("mock invocation body",json.loads(result["body"]),{"status":"ready","marker":name})
    r.phase="negative"
    r.missing("apigateway","GetResource",{"NotFoundException"},restApiId=apiid,resourceId="missing")

if __name__=="__main__":
    if len(sys.argv)!=3 or sys.argv[1] not in ("lambda_compute","cloudformation_stack","gateway_mock") or not Path(sys.argv[2]).is_dir():
        raise SystemExit("usage: isolated_lab.py CASE EXISTING_EVIDENCE_DIRECTORY")
    sys.exit(run(sys.argv[1],Path(sys.argv[2]).resolve()))

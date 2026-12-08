"""Trusted fixed-probe native coverage audit; no arbitrary SDK operation inputs."""
import concurrent.futures
import datetime
import hashlib
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from aws_emulator_mcp import server, sdk_run, aws_sdk
import boto3
import botocore
import botocore.session
from botocore.config import Config
from botocore.exceptions import ClientError

ENDPOINT = "https://127.0.0.1:9297"
if server.ENDPOINT != ENDPOINT:
    raise RuntimeError("unexpected emulator endpoint")
def audit(event, args):
    if event == "socket.connect":
        if not isinstance(args[1], tuple) or args[1][:2] != ("127.0.0.1", 9297):
            raise RuntimeError("nonlocal connect blocked")
    elif event == "socket.getaddrinfo":
        if args[0] != "127.0.0.1" or str(args[1]) != "9297":
            raise RuntimeError("nonlocal DNS blocked")
sys.addaudithook(audit)
env = sdk_run.child_environment()
assert env["AWS_ENDPOINT_URL"] == ENDPOINT
assert env["AWS_ACCESS_KEY_ID"].startswith("EMULATOR")
for name in list(os.environ):
    if name.upper().startswith("AWS_") or name.upper().endswith("_PROXY"):
        del os.environ[name]
os.environ.update({k:v for k,v in env.items() if k.startswith("AWS_")})
def before_send(request, **kwargs):
    u = urlsplit(request.url)
    if u.scheme != "https" or u.netloc != "127.0.0.1:9297":
        raise RuntimeError("nonlocal request blocked")
def client(service):
    c = boto3.Session(aws_access_key_id=env["AWS_ACCESS_KEY_ID"],
        aws_secret_access_key=env["AWS_SECRET_ACCESS_KEY"],
        aws_session_token=env.get("AWS_SESSION_TOKEN"),region_name=env["AWS_REGION"]).client(
        service, endpoint_url=ENDPOINT, verify=env["AWS_CA_BUNDLE"],
        config=Config(proxies={},connect_timeout=3,read_timeout=5,
                      retries={"total_max_attempts":1},s3={"addressing_style":"path"}))
    c.meta.events.register("before-send.*.*", before_send)
    return c
sts=client("sts")
try:
    account=sts.get_caller_identity()["Account"]
    if account!="000000000000": raise RuntimeError("wrong STS identity")
finally:
    sts.close()

import uuid
NAME="mcp-wide-"+uuid.uuid4().hex[:16]
doctor=server.doctor()
assert doctor["ready"] and doctor["account_verified"]
def need(ok,label):
    if not ok: raise AssertionError(label)
def absent(call,codes):
    try: call()
    except ClientError as e:
        if e.response["Error"]["Code"] in codes: return True
        raise
    return False
def run_case(label,service,test):
    row={"case":label,"service":service,"resourceName":NAME,"checks":{},"cleanup":"not_created"}
    c=client(service)
    try:
        test(row,c)
        row["status"]="PASS" if row["checks"] and all(row["checks"].values()) and row["cleanup"]=="verified_absent" else "FAIL"
    except Exception as e:
        row["status"]="FAIL";row["errorType"]=type(e).__name__
        if isinstance(e,ClientError):
            row["errorCode"]=e.response["Error"]["Code"];row["operation"]=e.operation_name
        elif isinstance(e,AssertionError):row["reason"]=str(e)
    finally:c.close()
    return row
def ssm(r,c):
    name="/mcp-lab/"+NAME;r["resourceName"]=name
    lookup=lambda:c.get_parameter(Name=name)
    codes={"ParameterNotFound"}
    need(absent(lookup,codes),"name must be absent")
    try:
        c.put_parameter(Name=name,Value="synthetic-v1",Type="String",Overwrite=False)
        r["checks"]["read_original"]=lookup()["Parameter"]["Value"]=="synthetic-v1"
        r["checks"]["duplicate_rejected"]=False
        try:c.put_parameter(Name=name,Value="unexpected",Type="String",Overwrite=False)
        except ClientError as e:
            if e.response["Error"]["Code"]=="ParameterAlreadyExists":r["checks"]["duplicate_rejected"]=True
            else:raise
        c.put_parameter(Name=name,Value="synthetic-v2",Type="String",Overwrite=True)
        r["checks"]["update_persisted"]=lookup()["Parameter"]["Value"]=="synthetic-v2"
    finally:
        try:
            if not absent(lookup,codes):c.delete_parameter(Name=name)
            r["cleanup"]="verified_absent" if absent(lookup,codes) else "NOT_ABSENT"
        except Exception as e:r["cleanup"]="FAILED:"+type(e).__name__
def logs(r,c):
    group="/mcp-lab/"+NAME;r["resourceName"]=group
    stream="synthetic-stream"
    def exists():
        return any(x["logGroupName"]==group for x in c.describe_log_groups(logGroupNamePrefix=group).get("logGroups",[]))
    need(not exists(),"group must be absent")
    try:
        c.create_log_group(logGroupName=group)
        c.create_log_stream(logGroupName=group,logStreamName=stream)
        message="synthetic-observability-"+NAME
        c.put_log_events(logGroupName=group,logStreamName=stream,logEvents=[{"timestamp":int(time.time()*1000),"message":message}])
        r["checks"]["log_persisted"]=any(x.get("message")==message for x in c.get_log_events(logGroupName=group,logStreamName=stream,startFromHead=True).get("events",[]))
        r["checks"]["missing_stream_rejected"]=absent(lambda:c.get_log_events(logGroupName=group,logStreamName="missing-"+NAME),{"ResourceNotFoundException"})
    finally:
        try:
            if exists():c.delete_log_group(logGroupName=group)
            r["cleanup"]="verified_absent" if not exists() else "NOT_ABSENT"
        except Exception as e:r["cleanup"]="FAILED:"+type(e).__name__
def events(r,c):
    lookup=lambda:c.describe_event_bus(Name=NAME)
    codes={"ResourceNotFoundException"}
    need(absent(lookup,codes),"bus must be absent")
    try:
        bus=c.create_event_bus(Name=NAME)
        r["checks"]["bus_persisted"]=lookup().get("Arn")==bus.get("EventBusArn")
        reply=c.put_events(Entries=[{"Source":"mcp.synthetic","DetailType":"CoverageTest","Detail":json.dumps({"id":NAME}),"EventBusName":NAME}])
        r["checks"]["event_accepted"]=reply.get("FailedEntryCount")==0 and bool(reply.get("Entries",[{}])[0].get("EventId"))
        r["note"]="Acknowledgement only; no rule or delivery claimed."
    finally:
        try:
            if not absent(lookup,codes):c.delete_event_bus(Name=NAME)
            r["cleanup"]="verified_absent" if absent(lookup,codes) else "NOT_ABSENT"
        except Exception as e:r["cleanup"]="FAILED:"+type(e).__name__

def steps(r,c):
    arn="arn:aws:states:"+env["AWS_REGION"]+":000000000000:stateMachine:"+NAME
    r["resourceName"]=arn
    lookup=lambda:c.describe_state_machine(stateMachineArn=arn)
    codes={"StateMachineDoesNotExist","ResourceNotFoundException"}
    need(absent(lookup,codes),"state machine must be absent")
    try:
        definition={"StartAt":"Check","States":{"Check":{"Type":"Choice","Choices":[{"Variable":"$.approved","BooleanEquals":True,"Next":"Accepted"}],"Default":"Rejected"},"Accepted":{"Type":"Pass","Result":{"result":"accepted"},"End":True},"Rejected":{"Type":"Fail","Error":"Rejected"}}}
        created=c.create_state_machine(name=NAME,definition=json.dumps(definition),roleArn="arn:aws:iam::000000000000:role/mcp-synthetic",type="STANDARD")
        need(created.get("stateMachineArn")==arn,"unexpected ARN")
        r["checks"]["definition_persisted"]=json.loads(lookup()["definition"])==definition
        for approved in (True,False):
            ex=c.start_execution(stateMachineArn=arn,name="positive" if approved else "negative",input=json.dumps({"approved":approved}))["executionArn"]
            for _ in range(12):
                info=c.describe_execution(executionArn=ex)
                if info.get("status") not in ("RUNNING","PENDING_REDRIVE"):break
                time.sleep(.25)
            r["checks"]["accepted_execution" if approved else "rejected_execution"]=(info.get("status")=="SUCCEEDED" and json.loads(info.get("output","null"))=={"result":"accepted"}) if approved else (info.get("status")=="FAILED")
        r["note"]="Synthetic workflow; no IAM enforcement or external task invocation claimed. Execution history retention not asserted."
    finally:
        try:
            if not absent(lookup,codes):c.delete_state_machine(stateMachineArn=arn)
            for _ in range(12):
                if absent(lookup,codes):break
                time.sleep(.25)
            r["cleanup"]="verified_absent" if absent(lookup,codes) else "NOT_ABSENT"
        except Exception as e:r["cleanup"]="FAILED:"+type(e).__name__
cases=[("configuration-lifecycle","ssm",ssm),("observability-roundtrip","logs",logs),("event-bus-acknowledgement","events",events),("workflow-execution","stepfunctions",steps)]
report={"schemaVersion":1,"mode":"trusted-native-fixed-stateful","emulatorVersion":doctor["emulator_version"],"sdkVersion":botocore.__version__,"account":account,"endpoint":ENDPOINT,"cases":[run_case(*x) for x in cases],"sourceSha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),"scope":"Synthetic local named resource lifecycle; no OS sandbox or AWS parity claim."}
print(json.dumps(report,indent=2))

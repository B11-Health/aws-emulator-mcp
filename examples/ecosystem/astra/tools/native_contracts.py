"""Fixed native experiments for a trusted WSL process. No caller-supplied SDK operations."""
import configparser
import datetime as dt
import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import time
import uuid
from contextlib import closing
from pathlib import Path
from urllib.parse import urlsplit

import boto3
import botocore
import botocore.session
from botocore.config import Config
from botocore.exceptions import ClientError
from botocore import xform_name

ORIGIN = "https://127.0.0.1:9297"
ADDR = ("127.0.0.1", 9297)
ACCOUNT = "000000000000"
REGION = "us-east-1"
SOURCE = "bfc850dba1d014c6d36225b394ce124b43fa3fc5"
HOME = Path.home()
CREDS = HOME / ".aws/emulator/9297"
CA = CREDS / "ca.pem"
UTC = lambda: dt.datetime.now(dt.timezone.utc).isoformat()

# Each response is projected to a count. Never retain account listings or values.
PROBES = [
    ("lambda", "ListFunctions", {"MaxItems": 1}, "Functions"),
    ("apigateway", "GetRestApis", {"limit": 1}, "items"),
    ("stepfunctions", "ListStateMachines", {"maxResults": 1}, "stateMachines"),
    ("events", "ListEventBuses", {"Limit": 1}, "EventBuses"),
    ("sns", "ListTopics", {}, "Topics"),
    ("kms", "ListKeys", {"Limit": 1}, "Keys"),
    ("iam", "ListRoles", {"MaxItems": 1}, "Roles"),
    ("cloudformation", "ListStacks", {}, "StackSummaries"),
    ("ec2", "DescribeVpcs", {"MaxResults": 5}, "Vpcs"),
    ("rds", "DescribeDBInstances", {"MaxRecords": 20}, "DBInstances"),
    ("ecs", "ListClusters", {"maxResults": 1}, "clusterArns"),
    ("bedrock", "ListFoundationModels", {}, "modelSummaries"),
]
class CheckFailure(Exception):
    pass

class SafetyStop(Exception):
    pass

def guard_url(request, **unused):
    url = urlsplit(request.url)
    if (url.scheme, url.netloc) != ("https", "127.0.0.1:9297"):
        raise SafetyStop("URL outside the pinned HTTPS origin")

def guard_socket(event, args):
    if event == "socket.connect" and args[1] != ADDR:
        raise SafetyStop("unexpected socket destination")
    if event == "socket.getaddrinfo" and args[:2] != ADDR:
        raise SafetyStop("unexpected resolver request")
    if event in {"socket.gethostbyaddr", "socket.gethostbyname", "socket.sendto"}:
        raise SafetyStop("unexpected resolver or datagram operation")

def make_session():
    for key in list(os.environ):
        if key.startswith(("AWS_", "BOTO_")) or "PROXY" in key.upper():
            del os.environ[key]
    os.environ.update(AWS_CONFIG_FILE=os.devnull, AWS_SHARED_CREDENTIALS_FILE=os.devnull,
                      BOTO_CONFIG=os.devnull, AWS_EC2_METADATA_DISABLED="true")
    if not CA.is_file() or CA.is_symlink():
        raise SafetyStop("missing or indirect emulator CA")
    parser = configparser.ConfigParser(interpolation=None)
    cred = CREDS / "emulator_credentials"
    if not cred.is_file() or cred.is_symlink() or not parser.read(cred):
        raise SafetyStop("missing or indirect emulator-issued credentials")
    profile = parser["default"] if parser.has_section("default") else parser[parser.sections()[0]]
    key = profile.get("aws_access_key_id", "")
    secret = profile.get("aws_secret_access_key", "")
    if not key.startswith("EMULATOR") or not secret:
        raise SafetyStop("credential origin")
    base = botocore.session.Session()
    base.get_component("data_loader").search_paths[:] = [str(Path(botocore.__file__).parent / "data")]
    return boto3.Session(aws_access_key_id=key, aws_secret_access_key=secret,
                         aws_session_token=profile.get("aws_session_token"), region_name=REGION,
                         botocore_session=base)

def preflight():
    binary = HOME / ".local/bin/aws-emulator"
    output = subprocess.check_output(["ss", "-Hltnp", "sport = :9297"], text=True, timeout=3)
    match = re.search(r'127\.0\.0\.1:9297\s+\S+\s+users:\(\("aws-emulator",pid=(\d+)', output)
    if not match or len(output.strip().splitlines()) != 1:
        raise SafetyStop("listener identity")
    proc = Path("/proc") / match[1]
    if not os.path.samefile(proc / "exe", binary):
        raise SafetyStop("listener executable mismatch")
    argv = (proc / "cmdline").read_bytes().split(b"\0")
    if not any(argv[i:i+2] in ([b"--telemetry", b"off"], [b"-t", b"off"]) for i in range(len(argv))):
        raise SafetyStop("no explicit telemetry-off flag on listener")
    version = subprocess.check_output([str(proc / "exe"), "-v"], text=True, timeout=4).strip().splitlines()
    if version[0] != "Version: 1.0.322" or version[-1] != "Commit: 7753983c6e495ec3612695b1336bf4936fc7b7fd":
        raise SafetyStop("review required for different emulator build")
    if (boto3.__version__, botocore.__version__) != ("1.44.20", "1.44.20"):
        raise SafetyStop("SDK version mismatch")
    return {"build":version, "listenerPid":int(match[1]), "telemetryFlag":"off",
            "caFileSha256":hashlib.sha256(CA.read_bytes()).hexdigest()}

class Run:
    def __init__(self, folder):
        self.start = time.monotonic()
        self.name = "ecosys-" + uuid.uuid4().hex[:24]
        self.path = folder / (self.name + ".json")
        self.path.touch(exist_ok=False)
        self.data = {"schemaVersion":"1.0.0", "run":self.name, "baseCommit":SOURCE,
                     "started":UTC(), "origin":ORIGIN, "region":REGION, "sdk":boto3.__version__,
                     "sourceSha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                     "probes":[], "cases":[], "calls":[], "parity":"unmeasured"}
        self.case = "preflight"
        self.phase = "preflight"
        self.flush()

    def flush(self):
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2) + "\n")
        tmp.replace(self.path)

    def call(self, service, operation, **params):
        if time.monotonic() - self.start > (115 if self.phase == "cleanup" else 78):
            raise TimeoutError("budget")
        config = Config(connect_timeout=1, read_timeout=2, retries={"total_max_attempts":1},
                        proxies={}, inject_host_prefix=False, ignore_configured_endpoint_urls=True,
                        endpoint_discovery_enabled=False)
        row = {"case":self.case, "phase":self.phase, "service":service, "operation":operation}
        self.data["calls"].append(row)
        try:
            with closing(self.session.client(service, endpoint_url=ORIGIN, verify=str(CA), config=config)) as c:
                c.meta.events.register_first("before-send.*.*", guard_url)
                result = getattr(c, xform_name(operation))(**params)
            status = result["ResponseMetadata"]["HTTPStatusCode"]
            row.update(http=status, result="responded")
            if not 200 <= status < 300:
                raise CheckFailure("unexpected HTTP status")
            return result
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code")
            http = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
            row.update(http=http, code=code, result="unsupported" if http == 501 or code in
                       {"NotImplemented", "NotImplementedException"} else "api_error")
            raise
        except Exception as exc:
            row.update(result="client_or_transport_failure", error=type(exc).__name__)
            raise
        finally:
            self.flush()

    def missing(self, service, op, codes, **params):
        try:
            self.call(service, op, **params)
        except ClientError as exc:
            if exc.response["Error"]["Code"] in codes and 400 <= exc.response["ResponseMetadata"]["HTTPStatusCode"] < 500:
                return
            raise
        raise CheckFailure("expected refusal: " + op)

    def check(self, label, observed, expected):
        self.current["checks"].append({"name":label, "observed":observed, "expected":expected})
        if type(expected) is not type(observed) or observed != expected:
            raise CheckFailure(label)

    def cleanup(self, name, action, absence):
        # Register before the mutation, after a scoped pre-absence check.
        self.tasks.append((name, action, absence))

    def execute(self, fn):
        self.case, self.phase, self.tasks = fn.__name__, "precondition", []
        self.current = {"id":self.case, "checks":[], "cleanup":[], "behavior":"pending"}
        self.data["cases"].append(self.current)
        try:
            fn(self)
            self.current["behavior"] = "pass"
        except SafetyStop:
            raise
        except Exception as exc:
            self.current.update(behavior="failed", error=type(exc).__name__)
            if isinstance(exc, CheckFailure):
                self.current["failedCheck"] = str(exc)
        finally:
            self.phase = "cleanup"
            for name, action, absence in reversed(self.tasks):
                item = {"resource":name}
                self.current["cleanup"].append(item)
                try:
                    action()
                except Exception as exc:
                    item["deleteError"] = type(exc).__name__
                try:
                    absence()
                    item["absence"] = "verified"
                except Exception as exc:
                    item.update(absence="unverified", verifyError=type(exc).__name__)
            self.flush()

def parameter(r):
    name = "/" + r.name + "/revision"
    def absent():
        r.missing("ssm","GetParameter",{"ParameterNotFound"},Name=name)
    absent()
    r.cleanup(name,lambda:r.call("ssm","DeleteParameter",Name=name),absent)
    r.phase = "positive"
    r.call("ssm","PutParameter",Name=name,Type="String",Value="draft",Overwrite=False)
    r.phase = "negative"
    r.missing("ssm","PutParameter",{"ParameterAlreadyExists"},Name=name,Type="String",Value="wrong",Overwrite=False)
    r.phase = "observe"
    first = r.call("ssm","GetParameter",Name=name)["Parameter"]
    r.check("rejection preserved revision", [first["Value"], first["Version"]], ["draft", 1])
    r.phase = "positive"
    r.call("ssm","PutParameter",Name=name,Type="String",Value="approved",Overwrite=True)
    r.phase = "observe"
    last = r.call("ssm","GetParameter",Name=name)["Parameter"]
    r.check("published revision", [last["Value"], last["Version"]], ["approved", 2])

def audit_log(r):
    group, stream = "/" + r.name, "reviewed"
    def absent():
        r.missing("logs","DescribeLogStreams",{"ResourceNotFoundException"},logGroupName=group)
    absent()
    r.cleanup(group,lambda:r.call("logs","DeleteLogGroup",logGroupName=group),absent)
    r.phase = "positive"
    r.call("logs","CreateLogGroup",logGroupName=group)
    r.call("logs","CreateLogStream",logGroupName=group,logStreamName=stream)
    event = {"timestamp":int(time.time()*1000), "message":r.name}
    r.call("logs","PutLogEvents",logGroupName=group,logStreamName=stream,logEvents=[event])
    r.phase = "negative"
    r.missing("logs","PutLogEvents",{"ResourceNotFoundException"},logGroupName=group,
              logStreamName="absent",logEvents=[dict(event,message="denied")])
    r.phase = "observe"
    events = r.call("logs","GetLogEvents",logGroupName=group,logStreamName=stream,startFromHead=True)["events"]
    r.check("one accepted event", [e["message"] for e in events], [r.name])

def event_bus(r):
    name = r.name
    def absent():
        r.missing("events","DescribeEventBus",{"ResourceNotFoundException"},Name=name)
    absent()
    r.cleanup(name,lambda:r.call("events","DeleteEventBus",Name=name),absent)
    r.phase = "positive"
    r.call("events","CreateEventBus",Name=name)
    r.phase = "observe"
    meta = r.call("events","DescribeEventBus",Name=name)
    r.check("bus identity",meta["Arn"],f"arn:aws:events:{REGION}:{ACCOUNT}:event-bus/{name}")
    pattern = json.dumps({"source":["mission.review"],"detail":{"decision":["approved"]}})
    for decision, expected in [("approved",True),("draft",False)]:
        r.phase = "positive" if expected else "negative"
        event = {"version":"0","id":str(uuid.uuid4()),"source":"mission.review","account":ACCOUNT,
                 "detail-type":"Review","time":UTC().replace("+00:00","Z"),"region":REGION,"resources":[],"detail":{"decision":decision}}
        result = r.call("events","TestEventPattern",EventPattern=pattern,Event=json.dumps(event))
        r.check("pattern " + decision,result["Result"],expected)

def topic_delivery(r):
    name = r.name
    topic = f"arn:aws:sns:{REGION}:{ACCOUNT}:{name}"
    queue = f"arn:aws:sqs:{REGION}:{ACCOUNT}:{name}"
    def topic_absent():
        r.missing("sns","GetTopicAttributes",{"NotFound","NotFoundException"},TopicArn=topic)
    def queue_absent():
        r.missing("sqs","GetQueueUrl",{"AWS.SimpleQueueService.NonExistentQueue","QueueDoesNotExist"},QueueName=name)
    queue_absent()
    topic_absent()
    def delete_queue():
        url = r.call("sqs","GetQueueUrl",QueueName=name)["QueueUrl"]
        r.call("sqs","DeleteQueue",QueueUrl=url)
    r.cleanup(name,delete_queue,queue_absent)
    r.phase = "positive"
    url = r.call("sqs","CreateQueue",QueueName=name)["QueueUrl"]
    actual = r.call("sqs","GetQueueAttributes",QueueUrl=url,AttributeNames=["QueueArn"])
    r.check("queue identity",actual["Attributes"]["QueueArn"],queue)
    policy = {"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"sns.amazonaws.com"},
              "Action":"sqs:SendMessage","Resource":queue,"Condition":{"ArnEquals":{"aws:SourceArn":topic}}}]}
    r.call("sqs","SetQueueAttributes",QueueUrl=url,Attributes={"Policy":json.dumps(policy)})
    r.cleanup(topic,lambda:r.call("sns","DeleteTopic",TopicArn=topic),topic_absent)
    actual = r.call("sns","CreateTopic",Name=name)
    r.check("topic identity",actual["TopicArn"],topic)
    sub = r.call("sns","Subscribe",TopicArn=topic,Protocol="sqs",Endpoint=queue,
                 Attributes={"RawMessageDelivery":"true"},ReturnSubscriptionArn=True)["SubscriptionArn"]
    if not re.fullmatch(re.escape(topic) + r":[0-9A-Fa-f-]{36}", sub):
        raise CheckFailure("subscription ownership")
    r.cleanup(sub,lambda:r.call("sns","Unsubscribe",SubscriptionArn=sub),
              lambda:r.missing("sns","GetSubscriptionAttributes",{"NotFound","NotFoundException"},SubscriptionArn=sub))
    r.phase = "negative"
    r.missing("sns","Publish",{"NotFound","NotFoundException"},TopicArn=topic+"-absent",Message=name+"-bad")
    r.phase = "positive"
    r.call("sns","Publish",TopicArn=topic,Message=name)
    r.phase = "observe"
    bodies = []
    for _ in range(4):
        messages = r.call("sqs","ReceiveMessage",QueueUrl=url,MaxNumberOfMessages=10,WaitTimeSeconds=1).get("Messages",[])
        bodies.extend(m["Body"] if m["Body"] in {name,name+"-bad"} else "unexpected-body" for m in messages)
        for m in messages:
            r.call("sqs","DeleteMessage",QueueUrl=url,ReceiptHandle=m["ReceiptHandle"])
    r.check("only published marker in observation window",bodies,[name])

def main():
    if len(sys.argv) != 2 or not Path(sys.argv[1]).is_dir():
        raise SystemExit("Usage: native_contracts.py EXISTING_EVIDENCE_DIRECTORY")
    r = Run(Path(sys.argv[1]))
    try:
        r.data["host"] = preflight()
        sys.addaudithook(guard_socket)
        r.session = make_session()
        identity = r.call("sts","GetCallerIdentity")
        if identity.get("Account") != ACCOUNT:
            raise SafetyStop("local account mismatch")
        r.data["account"] = ACCOUNT
        r.phase = "read_only"
        for service, op, params, field in PROBES:
            r.case = "probe"
            row = {"service":service,"operation":op,"parameters":params,"listField":field}
            r.data["probes"].append(row)
            try:
                reply = r.call(service,op,**params)
                val = reply.get(field)
                row["outcome"] = "observed" if isinstance(val,list) else "shape_mismatch"
                if isinstance(val,list):
                    row["firstPageCount"] = len(val)
            except SafetyStop:
                raise
            except Exception:
                row["outcome"] = r.data["calls"][-1]["result"]
        for fn in (parameter,audit_log,event_bus,topic_delivery):
            r.execute(fn)
        ok = all(p["outcome"] == "observed" for p in r.data["probes"])
        ok &= all(c["behavior"] == "pass" and c["cleanup"] and
                  all(x["absence"]=="verified" and "deleteError" not in x for x in c["cleanup"]) for c in r.data["cases"])
        r.data["result"] = "pass" if ok else "review"
    except Exception as exc:
        r.data.update(result="blocked",error=type(exc).__name__)
        if isinstance(exc,SafetyStop):
            r.data["reason"] = str(exc)
    finally:
        r.data["finished"] = UTC()
        r.flush()
    print(r.path, r.data["result"])
    return 0 if r.data["result"] == "pass" else 1

if __name__ == "__main__":
    raise SystemExit(main())

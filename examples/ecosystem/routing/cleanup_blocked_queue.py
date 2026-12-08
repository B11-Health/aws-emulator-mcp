"""Cleanup only the queue created by the known blocked routing attempt."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys

BASE=Path(__file__).resolve().parents[1]
path=BASE/"astra/tools/native_contracts.py"
spec=importlib.util.spec_from_file_location("ecosystem_native",path)
n=importlib.util.module_from_spec(spec)
spec.loader.exec_module(n)
NAME="ecosys-6393b52ad7f047b58676ea83"
report=Path(__file__).parent/"evidence"/(NAME+".json")
original=json.loads(report.read_bytes())
if original["run"]!=NAME or original["result"]!="blocked" or original["account"]!=n.ACCOUNT:
    raise RuntimeError("unexpected original run")
if not any(x["service"]=="sqs" and x["operation"]=="CreateQueue" and x["result"]=="responded" for x in original["calls"]):
    raise RuntimeError("no create evidence")
r=n.Run(report.parent)
r.data["diagnosticSha256"]=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
r.data["originalRun"]=NAME
r.data["originalReportSha256"]=hashlib.sha256(report.read_bytes()).hexdigest()
try:
    r.data["host"]=n.preflight()
    sys.addaudithook(n.guard_socket)
    r.session=n.make_session()
    if r.call("sts","GetCallerIdentity")["Account"]!=n.ACCOUNT:raise n.SafetyStop("wrong identity")
    r.data["account"]=n.ACCOUNT
    r.case="owned-queue-cleanup"
    r.phase="cleanup"
    url=r.call("sqs","GetQueueUrl",QueueName=NAME)["QueueUrl"]
    allowed={n.ORIGIN+"/"+n.ACCOUNT+"/"+NAME,"https://sqs."+n.REGION+".amazonaws.com/"+n.ACCOUNT+"/"+NAME}
    if url not in allowed:raise n.SafetyStop("unexpected returned queue identifier")
    arn=r.call("sqs","GetQueueAttributes",QueueUrl=url,AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
    if arn!=f"arn:aws:sqs:{n.REGION}:{n.ACCOUNT}:{NAME}":raise n.SafetyStop("queue ARN mismatch")
    r.call("sqs","DeleteQueue",QueueUrl=url)
    r.missing("sqs","GetQueueUrl",{"AWS.SimpleQueueService.NonExistentQueue","QueueDoesNotExist"},QueueName=NAME)
    r.data.update(result="pass",absence="verified")
except Exception as e:
    r.data.update(result="review",error=type(e).__name__)
finally:
    r.data["finished"]=n.UTC();r.flush()
print(r.path,r.data["result"])
sys.exit(int(r.data["result"]!="pass"))

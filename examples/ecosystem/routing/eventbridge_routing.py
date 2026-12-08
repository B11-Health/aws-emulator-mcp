"""Fixed synthetic EventBridge rule-to-SQS delivery test, using reviewed Astra guard."""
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

def routing(r):
    name=r.name
    rule="approved-only"
    target="synthetic-queue"
    queue_arn=f"arn:aws:sqs:{n.REGION}:{n.ACCOUNT}:{name}"
    missing={"ResourceNotFoundException"}
    queue_missing={"AWS.SimpleQueueService.NonExistentQueue","QueueDoesNotExist"}
    allowed_urls={n.ORIGIN+"/"+n.ACCOUNT+"/"+name,"https://sqs."+n.REGION+".amazonaws.com/"+n.ACCOUNT+"/"+name}
    def queue_absent():
        r.missing("sqs","GetQueueUrl",queue_missing,QueueName=name)
    def bus_absent():
        r.missing("events","DescribeEventBus",missing,Name=name)
    def rule_absent():
        r.missing("events","DescribeRule",missing,Name=rule,EventBusName=name)
    def delete_queue():
        url=r.call("sqs","GetQueueUrl",QueueName=name)["QueueUrl"]
        if url not in allowed_urls:
            raise n.SafetyStop("unexpected queue URL")
        r.call("sqs","DeleteQueue",QueueUrl=url)
    queue_absent()
    bus_absent()
    r.cleanup(name+" queue",delete_queue,queue_absent)
    r.phase="positive"
    url=r.call("sqs","CreateQueue",QueueName=name)["QueueUrl"]
    if url not in allowed_urls:
        raise n.SafetyStop("unexpected queue URL")
    attrs=r.call("sqs","GetQueueAttributes",QueueUrl=url,AttributeNames=["QueueArn"])
    r.check("queue identity",attrs["Attributes"]["QueueArn"],queue_arn)
    r.cleanup(name+" bus",lambda:r.call("events","DeleteEventBus",Name=name),bus_absent)
    bus=r.call("events","CreateEventBus",Name=name)
    r.check("bus identity",r.call("events","DescribeEventBus",Name=name)["Arn"],bus["EventBusArn"])
    r.phase="precondition"
    rule_absent()
    r.cleanup(name+" rule",lambda:r.call("events","DeleteRule",Name=rule,EventBusName=name),rule_absent)
    pattern={"source":["mission.routing"],"detail-type":["Review"],"detail":{"decision":["approved"]}}
    r.phase="positive"
    arn=r.call("events","PutRule",Name=rule,EventBusName=name,EventPattern=json.dumps(pattern),State="ENABLED")["RuleArn"]
    info=r.call("events","DescribeRule",Name=rule,EventBusName=name)
    r.check("rule identity",info["Arn"],arn)
    r.check("stored pattern",json.loads(info["EventPattern"]),pattern)
    policy={"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"events.amazonaws.com"},"Action":"sqs:SendMessage","Resource":queue_arn,"Condition":{"ArnEquals":{"aws:SourceArn":arn}}}]}
    r.call("sqs","SetQueueAttributes",QueueUrl=url,Attributes={"Policy":json.dumps(policy)})
    def get_targets():
        return r.call("events","ListTargetsByRule",Rule=rule,EventBusName=name)["Targets"]
    def target_absent():
        if any(t["Id"]==target for t in get_targets()):
            raise n.CheckFailure("target still exists")
    target_absent()
    def remove():
        reply=r.call("events","RemoveTargets",Rule=rule,EventBusName=name,Ids=[target])
        if reply["FailedEntryCount"]!=0:raise n.CheckFailure("remove target failed")
    r.cleanup(name+" target",remove,target_absent)
    put=r.call("events","PutTargets",Rule=rule,EventBusName=name,Targets=[{"Id":target,"Arn":queue_arn}])
    r.check("target registration accepted",put["FailedEntryCount"],0)
    r.check("target persisted",[(x["Id"],x["Arn"]) for x in get_targets()],[(target,queue_arn)])

    for decision in ("draft","approved"):
        r.phase="negative" if decision=="draft" else "positive"
        reply=r.call("events","PutEvents",Entries=[{"Source":"mission.routing","DetailType":"Review","Detail":json.dumps({"marker":name+"-"+decision,"decision":decision}),"EventBusName":name}])
        r.check("event accepted "+decision,reply["FailedEntryCount"],0)
        if len(reply["Entries"])!=1 or not reply["Entries"][0].get("EventId"):
            raise n.CheckFailure("missing event receipt")
    r.phase="observe"
    delivered=[]
    for _ in range(5):
        items=r.call("sqs","ReceiveMessage",QueueUrl=url,MaxNumberOfMessages=10,WaitTimeSeconds=1).get("Messages",[])
        for item in items:
            try:
                event=json.loads(item["Body"])
                detail=event["detail"]
                value=[event["source"],event["detail-type"],detail["marker"],detail["decision"]]
            except (ValueError,KeyError,TypeError):
                value=["unexpected-body"]
            delivered.append(value)
            r.call("sqs","DeleteMessage",QueueUrl=url,ReceiptHandle=item["ReceiptHandle"])
    r.check("only approved event delivered in bounded window",delivered,[["mission.routing","Review",name+"-approved","approved"]])

def main():
    if len(sys.argv)!=2 or not Path(sys.argv[1]).is_dir():
        raise SystemExit("usage: eventbridge_routing.py EXISTING_EVIDENCE_DIRECTORY")
    r=n.Run(Path(sys.argv[1]))
    r.data["workloadSha256"]=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
    r.data["scope"]="Fixed local event routing; bounded delivery observation; not IAM enforcement, exactly-once semantics, or AWS parity."
    try:
        r.data["host"]=n.preflight()
        sys.addaudithook(n.guard_socket)
        r.session=n.make_session()
        if r.call("sts","GetCallerIdentity")["Account"]!=n.ACCOUNT:
            raise n.SafetyStop("wrong account")
        r.data["account"]=n.ACCOUNT
        r.execute(routing)
        case=r.data["cases"][0]
        r.data["result"]="pass" if case["behavior"]=="pass" and len(case["checks"])==9 and len(case["cleanup"])==4 and all(x["absence"]=="verified" and "deleteError" not in x for x in case["cleanup"]) else "review"
    except Exception as e:
        r.data.update(result="blocked",error=type(e).__name__)
    finally:
        r.data["finished"]=n.UTC()
        r.flush()
    print(r.path,r.data["result"])
    return int(r.data["result"]!="pass")
if __name__=="__main__":
    raise SystemExit(main())

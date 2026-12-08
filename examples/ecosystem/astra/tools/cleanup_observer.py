"""Read-only second-process observer. Only run-owned resource identifiers may be supplied."""
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import sys

path = Path(__file__).with_name("native_contracts.py")
spec = importlib.util.spec_from_file_location("mission_native",path)
n = importlib.util.module_from_spec(spec)
spec.loader.exec_module(n)

def main():
    folder, *reports = map(Path,sys.argv[1:])
    if not 1 <= len(reports) <= 3:
        raise SystemExit("usage: cleanup_observer.py EXISTING_EVIDENCE_DIR CASE_REPORT [CASE_REPORT...]")
    r = n.Run(folder)
    try:
        r.data["observerSha256"] = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
        r.data["host"] = n.preflight()
        sys.addaudithook(n.guard_socket)
        r.session = n.make_session()
        if r.call("sts","GetCallerIdentity").get("Account") != n.ACCOUNT:
            raise n.SafetyStop("local account mismatch")
        r.data["account"] = n.ACCOUNT
        r.phase = "cleanup"
        r.data["observations"] = []
        for report in reports:
            if report.stat().st_size>65536: raise ValueError("oversized report")
            raw = report.read_bytes()
            orig = json.loads(raw)
            name = orig["run"]
            if not re.fullmatch("ecosys-[a-f0-9]{24}",name): raise ValueError("namespace")
            topic = f"arn:aws:sns:{n.REGION}:{n.ACCOUNT}:{name}"
            names = [i["resource"] for c in orig["cases"] if c["id"]=="topic_delivery" for i in c["cleanup"]]
            subscriptions = [x for x in names if re.fullmatch(re.escape(topic)+":[0-9a-f-]{36}",x)]
            if len(subscriptions)!=1: raise ValueError("ambiguous subscription")
            r.case = name
            checks = [
                ("ssm","GetParameter",{"ParameterNotFound"},{"Name":"/"+name+"/revision"}),
                ("logs","DescribeLogStreams",{"ResourceNotFoundException"},{"logGroupName":"/"+name}),
                ("events","DescribeEventBus",{"ResourceNotFoundException"},{"Name":name}),
                ("sns","GetSubscriptionAttributes",{"NotFound","NotFoundException"},{"SubscriptionArn":subscriptions[0]}),
                ("sns","GetTopicAttributes",{"NotFound","NotFoundException"},{"TopicArn":topic}),
                ("sqs","GetQueueUrl",{"AWS.SimpleQueueService.NonExistentQueue","QueueDoesNotExist"},{"QueueName":name})]
            row = {"run":name,"reportSha256":hashlib.sha256(raw).hexdigest(),"checks":[]}
            r.data["observations"].append(row)
            for service,op,codes,args in checks:
                r.missing(service,op,codes,**args)
                row["checks"].append({"service":service,"operation":op,"absence":"verified"})
        r.data["result"]="pass"
    finally:
        r.data["finished"]=n.UTC()
        r.flush()
    print(r.path,r.data["result"])
if __name__=="__main__":
    main()

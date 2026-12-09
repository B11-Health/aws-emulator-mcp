"""Fixed synthetic ride-dispatch integration test using the standard SDK."""
import concurrent.futures
import hashlib
import importlib.util
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from contextlib import closing
HERE=Path(__file__).resolve().parent
sys.path.insert(0,str(HERE))
from outbox import Outbox,canonical,sha,parse
spec=importlib.util.spec_from_file_location("isolated_lab",HERE.parent/"infrastructure-lab/isolated_lab.py")
lab=importlib.util.module_from_spec(spec);spec.loader.exec_module(lab)

class Client:
    def __init__(self,r,service):self.r=r;self.service=service
    def get_item(self,**kw):return self.r.call(self.service,"GetItem",**kw)
    def transact_write_items(self,**kw):return self.r.call(self.service,"TransactWriteItems",**kw)
    def update_item(self,**kw):return self.r.call(self.service,"UpdateItem",**kw)
    def send_message(self,**kw):return self.r.call(self.service,"SendMessage",**kw)
    def delete_message(self,**kw):return self.r.call(self.service,"DeleteMessage",**kw)
class Interrupted(Exception):pass
def interrupt():raise Interrupted("injected interruption at acknowledged boundary")
def outbox_delivery(r,n):
    table=r.name
    def absent():r.missing("dynamodb","DescribeTable",{"ResourceNotFoundException"},TableName=table)
    absent()
    def describe():
        try:return r.call("dynamodb","DescribeTable",TableName=table)["Table"]["TableStatus"]
        except n.ClientError as exc:
            if exc.response["Error"]["Code"]=="ResourceNotFoundException":return "ABSENT"
            raise
        except n.botocore.exceptions.ReadTimeoutError:return "READ_TIMEOUT"
    def remove():
        deadline=time.monotonic()+7
        while time.monotonic()<deadline:
            state=describe()
            if state=="ABSENT":return
            if state=="ACTIVE":
                r.call("dynamodb","DeleteTable",TableName=table);break
            time.sleep(.25)
        deadline=time.monotonic()+7
        while time.monotonic()<deadline:
            if describe()=="ABSENT":return
            time.sleep(.25)
        raise n.CheckFailure("table deletion deadline")
    r.cleanup(table+" table",remove,absent)
    r.phase="positive"
    r.call("dynamodb","CreateTable",TableName=table,AttributeDefinitions=[{"AttributeName":"id","AttributeType":"S"}],KeySchema=[{"AttributeName":"id","KeyType":"HASH"}],BillingMode="PAY_PER_REQUEST")
    deadline=time.monotonic()+8
    status="UNKNOWN";r.data["readiness"]=[]
    while time.monotonic()<deadline:
        status=describe();r.data["readiness"].append(status)
        if status=="ACTIVE":break
        time.sleep(.25)
    r.check("table ready",status,"ACTIVE")
    r.phase="precondition"
    def queue_absent():r.missing("sqs","GetQueueUrl",{"AWS.SimpleQueueService.NonExistentQueue","QueueDoesNotExist"},QueueName=table)
    queue_absent()
    def remove_queue():
        url=r.call("sqs","GetQueueUrl",QueueName=table)["QueueUrl"]
        r.call("sqs","DeleteQueue",QueueUrl=url)
    r.cleanup(table+" queue",remove_queue,queue_absent)
    r.phase="positive"
    url=r.call("sqs","CreateQueue",QueueName=table,Attributes={"VisibilityTimeout":"30"})["QueueUrl"]
    attrs=r.call("sqs","GetQueueAttributes",QueueUrl=url,AttributeNames=["QueueArn","VisibilityTimeout"])["Attributes"]
    r.check("owned queue identity",attrs["QueueArn"],f"arn:aws:sqs:{n.REGION}:{n.ACCOUNT}:{table}")
    r.check("visibility configured",attrs["VisibilityTimeout"],"30")
    store=Outbox(Client(r,"dynamodb"),Client(r,"sqs"),table,url)
    body=canonical({"event":"event1","order":"order1","quantity":3,"type":"order.created"})
    pending={"id":"outbox#event1","body":body,"digest":sha(body),"state":"PENDING"}
    effect={"id":"effect#event1","order":"order1","quantity":3,"digest":sha(body)}
    receipt={"id":"receipt#event1","digest":sha(body)}
    r.check("business commit",store.create("order1","event1",3),"CREATED")
    r.check("atomic order and pending event",[store.read("order#order1"),store.read("outbox#event1")],[{"id":"order#order1","event":"event1","quantity":3},pending])
    r.phase="negative"
    r.check("identical producer replay",store.create("order1","event1",3),"REPLAY")
    r.check("event collision rejects new order",store.create("order2","event1",4),"CONFLICT")
    r.check("event collision rolls back order",store.read("order#order2"),None)
    r.check("order collision rejects new event",store.create("order1","event2",4),"CONFLICT")
    r.check("order collision rolls back event",store.read("outbox#event2"),None)
    r.check("producer state unchanged",store.read("outbox#event1"),pending)
    def recv():
        for _ in range(4):
            ms=r.call("sqs","ReceiveMessage",QueueUrl=url,MaxNumberOfMessages=1,WaitTimeSeconds=1,VisibilityTimeout=30).get("Messages",[])
            if ms:return ms[0]
        raise n.CheckFailure("expected message absent")
    def interrupted(fn,label):
        try:fn()
        except Interrupted:r.check(label,True,True)
        else:raise n.CheckFailure("interruption not reached")
    r.phase="positive"
    interrupted(lambda:store.publish("event1",interrupt),"relay interrupted after send")
    r.check("event remains pending after send",store.read("outbox#event1"),pending)
    first=recv()
    r.check("message from interrupted relay",first["Body"],body)
    r.check("relay retry",store.publish("event1"),"SENT")
    r.check("outbox marked sent",store.read("outbox#event1"),{**pending,"state":"SENT"})
    r.check("completed relay no resend",store.publish("event1"),"ALREADY_SENT")
    interrupted(lambda:store.consume(first,interrupt),"consumer interrupted after durable effect")
    r.check("effect and receipt committed before ack",[store.read("effect#event1"),store.read("receipt#event1")],[effect,receipt])
    # The first receipt is still in flight; the relay's second message is visible.
    second=recv()
    r.check("distinct queue sends",[second["Body"],second["MessageId"]!=first["MessageId"]],[body,True])
    r.check("second send deduplicated",store.consume(second),"REPLAY")
    r.call("sqs","ChangeMessageVisibility",QueueUrl=url,ReceiptHandle=first["ReceiptHandle"],VisibilityTimeout=0)
    again=recv()
    r.check("forced redelivery same message",[again["MessageId"],again["Body"]],[first["MessageId"],body])
    r.check("redelivery deduplicated",store.consume(again),"REPLAY")
    r.check("durable effect unchanged",[store.read("effect#event1"),store.read("receipt#event1")],[effect,receipt])
    r.phase="negative"
    bad=canonical({"event":"event1","order":"order1","quantity":9,"type":"order.created"})
    r.call("sqs","SendMessage",QueueUrl=url,MessageBody=bad)
    poison=recv()
    r.check("mismatched event held",store.consume(poison),"HOLD")
    r.call("sqs","ChangeMessageVisibility",QueueUrl=url,ReceiptHandle=poison["ReceiptHandle"],VisibilityTimeout=0)
    held=recv()
    r.check("held event was not acknowledged",[held["MessageId"],held["Body"]],[poison["MessageId"],bad])
    # Explicitly remove the synthetic invalid test message, not an application ack.
    r.call("sqs","DeleteMessage",QueueUrl=url,ReceiptHandle=held["ReceiptHandle"])
    before=len(r.data["calls"])
    try:store.consume({"Body":'{"event":"event1","event":"event2"}',"ReceiptHandle":"fixture"})
    except ValueError:r.check("duplicate JSON keys rejected",True,True)
    else:raise n.CheckFailure("invalid message accepted")
    r.check("invalid body no SDK calls",len(r.data["calls"]),before)
    r.phase="observe"
    page=r.call("dynamodb","Scan",TableName=table,ConsistentRead=True)
    r.check("complete scan",bool(page.get("LastEvaluatedKey")),False)
    from outbox import decode
    actual=sorted((decode(x) for x in page["Items"]),key=lambda x:x["id"])
    expected=sorted([effect,receipt,{"id":"order#order1","event":"event1","quantity":3},{**pending,"state":"SENT"}],key=lambda x:x["id"])
    r.check("exact final durable inventory",actual,expected)
    empty=[]
    for _ in range(2):empty.extend(r.call("sqs","ReceiveMessage",QueueUrl=url,MaxNumberOfMessages=10,WaitTimeSeconds=1).get("Messages",[]))
    r.check("no visible messages in final polls",len(empty),0)

def run(folder):
    isolation=lab.namespace()
    binary_version=subprocess.check_output([str(lab.BINARY),"-v"],text=True,timeout=4).strip().splitlines()
    lab.require(binary_version[0]==lab.PINNED_VERSION and binary_version[-1]==lab.PINNED_COMMIT,"unexpected emulator build")
    with tempfile.TemporaryDirectory(prefix="event-outbox-home-") as d:
        home=Path(d)
        os.environ.clear();os.environ.update(HOME=str(home),PATH="/usr/bin:/bin",LANG="C.UTF-8",AWS_EC2_METADATA_DISABLED="true")
        process=subprocess.Popen([str(lab.BINARY),"--bind","127.0.0.1","--port","9297","--telemetry","off","--auth","on","--idle-timeout","20"],env=dict(os.environ),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        r=None
        try:
            lab.wait_ready(process,home)
            n=lab.load_helpers()
            r=n.Run(folder)
            r.data["workloadSha256"]=hashlib.sha256(Path(__file__).read_bytes()).hexdigest()
            r.data["applicationSha256"]=hashlib.sha256((HERE/"outbox.py").read_bytes()).hexdigest()
            r.data["host"]={"build":binary_version,"binarySha256":hashlib.sha256(lab.BINARY.read_bytes()).hexdigest(),"caFileSha256":hashlib.sha256(n.CA.read_bytes()).hexdigest(),"telemetryFlag":"off","listenerPid":process.pid}
            r.data["isolation"]={"network":"loopback-only Linux network namespace","process":"disposable PID namespace","filesystem":"not sandboxed","details":isolation}
            lab.require(n.boto3.__version__==n.botocore.__version__=="1.44.20","SDK version mismatch")
            sys.addaudithook(n.guard_socket)
            r.session=n.make_session()
            lab.require(r.call("sts","GetCallerIdentity")["Account"]==lab.ACCOUNT,"unexpected account")
            r.data["account"]=lab.ACCOUNT
            r.execute(lab.lambda_runner(n,outbox_delivery))
            c=r.data["cases"][0]
            r.data["result"]="pass" if c["behavior"]=="pass" and len(c["checks"])==31 and len(c["cleanup"])==2 and all(x["absence"]=="verified" and "deleteError" not in x for x in c["cleanup"]) else "review"
        except Exception as exc:
            if r is None:raise
            r.data.update(result="blocked",error=type(exc).__name__)
        finally:
            if process.poll() is None:
                process.terminate()
                try:process.wait(timeout=3)
                except subprocess.TimeoutExpired:process.kill();process.wait(timeout=3)
            if r is not None:
                r.data["teardown"]={"ownedEmulatorExited":process.poll() is not None,"exitCode":process.returncode}
                if process.returncode!=0:r.data["result"]="review"
                r.data["finished"]=n.UTC();r.flush()
        print(r.path,r.data["result"])
        return int(r.data["result"]!="pass")
if __name__=="__main__":
    if len(sys.argv)!=2 or not Path(sys.argv[1]).is_dir():raise SystemExit("usage: run.py EXISTING_EVIDENCE_DIRECTORY")
    sys.exit(run(Path(sys.argv[1]).resolve()))

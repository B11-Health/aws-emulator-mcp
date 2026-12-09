"""Durable event outbox with standard DynamoDB and SQS clients.

Known-event relay: discovery/scheduling and external side effects are separate.
"""
import hashlib,json,re

def ident(s):
    if type(s) is not str or not re.fullmatch("[A-Za-z0-9_-]{1,64}",s):raise ValueError("invalid identifier")
    return s
def typed(row):
    return {k:{"N":str(v)} if type(v) is int else {"S":v} for k,v in row.items()}
def decode(item):
    return {k:int(v["N"]) if "N" in v else v["S"] for k,v in item.items()} if item else None
def canonical(d):
    return json.dumps(d,sort_keys=True,separators=(",",":"),allow_nan=False)
def parse(body):
    def unique(pairs):
        d={}
        for k,v in pairs:
            if k in d:raise ValueError("duplicate key")
            d[k]=v
        return d
    if type(body) is not str or len(body)>1024:raise ValueError("event size")
    d=json.loads(body,object_pairs_hook=unique)
    if type(d) is not dict or set(d)!={"event","order","quantity","type"} or d["type"]!="order.created":raise ValueError("event shape")
    ident(d["event"]);ident(d["order"])
    if type(d["quantity"]) is not int or not 1<=d["quantity"]<=100 or canonical(d)!=body:raise ValueError("invalid event")
    return d
def sha(body):return hashlib.sha256(body.encode()).hexdigest()
def conditional(e,n):
    r=getattr(e,"response",{});reasons=r.get("CancellationReasons")
    return (r.get("Error",{}).get("Code")=="TransactionCanceledException" and r.get("ResponseMetadata",{}).get("HTTPStatusCode")==400
        and type(reasons) is list and len(reasons)==n and all(type(x) is dict and x.get("Code") in ("None","ConditionalCheckFailed") for x in reasons)
        and any(x["Code"]=="ConditionalCheckFailed" for x in reasons))
class Outbox:
    def __init__(self,db,queue,table,url):
        self.db=db;self.queue=queue;self.table=table;self.url=url
    def read(self,key):
        return decode(self.db.get_item(TableName=self.table,Key=typed({"id":key}),ConsistentRead=True).get("Item"))
    def put(self,row):
        return {"Put":{"TableName":self.table,"Item":typed(row),"ConditionExpression":"attribute_not_exists(id)"}}
    def create(self,order,event,quantity):
        body=canonical({"order":ident(order),"event":ident(event),"quantity":quantity,"type":"order.created"})
        parse(body)
        order_row={"id":"order#"+order,"event":event,"quantity":quantity}
        out={"id":"outbox#"+event,"body":body,"digest":sha(body),"state":"PENDING"}
        try:self.db.transact_write_items(TransactItems=[self.put(order_row),self.put(out)])
        except Exception as e:
            if not conditional(e,2):raise
            a,b=self.read(order_row["id"]),self.read(out["id"])
            if a==order_row and b in (out,{**out,"state":"SENT"}):return "REPLAY"
            return "CONFLICT"
        return "CREATED"
    def publish(self,event,after_send=lambda:None):
        row=self.read("outbox#"+ident(event))
        if not row:raise ValueError("missing event")
        body=row["body"];d=parse(body)
        if d["event"]!=event or sha(body)!=row["digest"] or row["state"] not in ("PENDING","SENT"):raise ValueError("outbox mismatch")
        if row["state"]=="SENT":return "ALREADY_SENT"
        self.queue.send_message(QueueUrl=self.url,MessageBody=body)
        after_send()
        self.db.update_item(TableName=self.table,Key=typed({"id":row["id"]}),
            UpdateExpression="SET #s=:sent",ConditionExpression="#s=:pending AND #d=:digest",
            ExpressionAttributeNames={"#s":"state","#d":"digest"},
            ExpressionAttributeValues={":sent":{"S":"SENT"},":pending":{"S":"PENDING"},":digest":{"S":row["digest"]}})
        return "SENT"
    def consume(self,message,after_commit=lambda:None):
        body=message["Body"];d=parse(body);event=d["event"]
        receipt={"id":"receipt#"+event,"digest":sha(body)}
        effect={"id":"effect#"+event,"order":d["order"],"quantity":d["quantity"],"digest":sha(body)}
        # Accept only an event matching the durable producer record.
        origin=self.read("outbox#"+event)
        if not origin or origin.get("body")!=body or origin.get("digest")!=sha(body):return "HOLD"
        try:
            self.db.transact_write_items(TransactItems=[self.put(effect),self.put(receipt)])
            result="APPLIED"
        except Exception as e:
            if not conditional(e,2):raise
            if self.read(receipt["id"])!=receipt or self.read(effect["id"])!=effect:return "HOLD"
            result="REPLAY"
        after_commit()
        self.queue.delete_message(QueueUrl=self.url,ReceiptHandle=message["ReceiptHandle"])
        return result

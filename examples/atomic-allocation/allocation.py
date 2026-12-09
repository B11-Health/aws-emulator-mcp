"""Portable DynamoDB allocation with transactional ride, driver and receipt rows."""
import hashlib,json,re

def ident(s):
    if type(s) is not str or not re.fullmatch("[A-Za-z0-9_-]{1,64}",s):raise ValueError("invalid ID")
    return s
def typed(row):
    return {k:{"N":str(v)} if type(v) is int else {"S":v} for k,v in row.items()}
def decode(row):
    return {k:int(v["N"]) if "N" in v else v["S"] for k,v in row.items()} if row else None
def rejected(e):
    r=getattr(e,"response",{})
    reasons=r.get("CancellationReasons")
    return (r.get("Error",{}).get("Code")=="TransactionCanceledException"
        and r.get("ResponseMetadata",{}).get("HTTPStatusCode")==400
        and type(reasons) is list and len(reasons)==3
        and all(type(x) is dict and x.get("Code") in ("None","ConditionalCheckFailed") for x in reasons)
        and any(x["Code"]=="ConditionalCheckFailed" for x in reasons))
class Allocation:
    def __init__(self,client,table):
        self.c=client;self.table=ident(table)
    def get(self,key):
        return decode(self.c.get_item(TableName=self.table,Key=typed({"id":key}),ConsistentRead=True).get("Item"))
    def create(self,ride):
        row={"id":"ride#"+ident(ride),"state":"REQUESTED","driver":"NONE","version":0}
        self.c.put_item(TableName=self.table,Item=typed(row),ConditionExpression="attribute_not_exists(id)")
        return row
    def change(self,action,ride,driver,version,command):
        ride,driver,command=map(ident,(ride,driver,command))
        if driver=="NONE" or action not in ("assign","finish") or type(version) is not int or not 0<=version<1000000:raise ValueError("invalid allocation")
        key="ride#"+ride;lock="driver#"+driver;receipt="command#"+command
        payload={"action":action,"ride":ride,"driver":driver,"version":version,"command":command}
        digest=hashlib.sha256(json.dumps(payload,sort_keys=True,separators=(",",":")).encode()).hexdigest()
        expected={"id":receipt,"digest":digest,"action":action,"ride":ride,"driver":driver,"version":version+1}
        def replay():
            row=self.get(receipt)
            if row is None:return None
            return {"status":"REPLAY","version":version+1} if row==expected else {"status":"CONFLICT"}
        prior=replay()
        if prior is not None:return prior
        before,after=("REQUESTED","ASSIGNED") if action=="assign" else ("ASSIGNED","COMPLETED")
        update={"TableName":self.table,"Key":typed({"id":key}),
                "UpdateExpression":"SET #s=:after,#v=:next,#d=:driver",
                "ConditionExpression":"#s=:before AND #v=:v AND #d=:owner",
                "ExpressionAttributeNames":{"#s":"state","#v":"version","#d":"driver"},
                "ExpressionAttributeValues":{":"+k:v for k,v in typed({"after":after,"next":version+1,"driver":driver,"before":before,"v":version,"owner":"NONE" if action=="assign" else driver}).items()}}
        if action=="assign":
            ownership={"Put":{"TableName":self.table,"Item":typed({"id":lock,"ride":ride}),"ConditionExpression":"attribute_not_exists(id)"}}
        else:
            ownership={"Delete":{"TableName":self.table,"Key":typed({"id":lock}),"ConditionExpression":"#r=:ride","ExpressionAttributeNames":{"#r":"ride"},"ExpressionAttributeValues":{":ride":{"S":ride}}}}
        items=[{"Update":update},ownership,{"Put":{"TableName":self.table,"Item":typed(expected),"ConditionExpression":"attribute_not_exists(id)"}}]
        try:self.c.transact_write_items(TransactItems=items)
        except Exception as e:
            if not rejected(e):raise
            return replay() or {"status":"CONFLICT"}
        return {"status":"APPLIED","version":version+1}

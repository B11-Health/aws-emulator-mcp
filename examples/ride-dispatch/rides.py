"""Portable ride lifecycle storage: ordinary AWS SDK client injected by caller.

One ride record, compare-and-set state/version, one winning assignment.
This is not a complete rideshare service or a cross-ride driver lock.
"""
import re
STATES={"ACCEPT":("REQUESTED","ACCEPTED"),"START":("ACCEPTED","IN_PROGRESS"),"COMPLETE":("IN_PROGRESS","COMPLETED"),"CANCEL":("REQUESTED","CANCELED")}
def identifier(value):
    if type(value) is not str or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}",value):
        raise ValueError("invalid identifier")
    return value
def point(value):
    if type(value) is not str or not 1<=len(value.strip())<=120 or not value.isprintable():
        raise ValueError("invalid location label")
    return value.strip()
def conditional(exc):
    response=getattr(exc,"response",{})
    return response.get("Error",{}).get("Code")=="ConditionalCheckFailedException" and response.get("ResponseMetadata",{}).get("HTTPStatusCode")==400
def decode(item):
    if not item:return None
    return {k:int(v["N"]) if "N" in v else v["S"] for k,v in item.items()}
class RideStore:
    def __init__(self,client,table):
        self.client=client;self.table=identifier(table)
    def get(self,ride):
        return decode(self.client.get_item(TableName=self.table,Key={"id":{"S":identifier(ride)}},ConsistentRead=True).get("Item"))
    def create(self,ride,rider,pickup,destination):
        ride,rider=identifier(ride),identifier(rider)
        pickup,destination=point(pickup),point(destination)
        if pickup==destination:raise ValueError("pickup equals destination")
        row={"id":ride,"rider":rider,"pickup":pickup,"destination":destination,"state":"REQUESTED","driver":"UNASSIGNED","version":0,"lastCommand":"CREATE"}
        item={k:{"N":str(v)} if type(v) is int else {"S":v} for k,v in row.items()}
        try:
            self.client.put_item(TableName=self.table,Item=item,ConditionExpression="attribute_not_exists(id)")
            return {"status":"CREATED","ride":row}
        except Exception as e:
            if not conditional(e):raise
            current=self.get(ride)
            if current and all(current.get(k)==row[k] for k in ("id","rider","pickup","destination")):
                return {"status":"REPLAY","ride":current}
            return {"status":"CONFLICT","ride":None}
    def transition(self,ride,action,actor,version,command):
        ride,actor,command=identifier(ride),identifier(actor),identifier(command)
        if actor=="UNASSIGNED":raise ValueError("reserved actor")
        if type(version) is not int or not 0<=version<1000000 or type(action) is not str or action not in STATES:
            raise ValueError("invalid transition")
        before,after=STATES[action]
        names={"#s":"state","#v":"version","#d":"driver","#c":"lastCommand","#r":"rider"}
        values={":before":{"S":before},":after":{"S":after},":v":{"N":str(version)},":next":{"N":str(version+1)},":actor":{"S":actor},":cmd":{"S":command}}
        condition="#s = :before AND #v = :v"
        update="SET #s = :after, #v = :next, #c = :cmd"
        if action=="ACCEPT":
            condition+=" AND #d = :unassigned";values[":unassigned"]={"S":"UNASSIGNED"};update+=", #d = :actor"
        elif action=="CANCEL":condition+=" AND #r = :actor"
        else:condition+=" AND #d = :actor"
        # DynamoDB rejects unused aliases. Use only aliases present in expressions.
        names={k:v for k,v in names.items() if k in update+" "+condition}
        try:
            self.client.update_item(TableName=self.table,Key={"id":{"S":ride}},UpdateExpression=update,ConditionExpression=condition,ExpressionAttributeNames=names,ExpressionAttributeValues=values)
            return {"status":"APPLIED","version":version+1}
        except Exception as e:
            if not conditional(e):raise
            current=self.get(ride)
            role="rider" if action=="CANCEL" else "driver"
            if current and current.get("state")==after and current.get("version")==version+1 and current.get("lastCommand")==command and current.get(role)==actor:
                return {"status":"REPLAY","version":version+1}
            return {"status":"CONFLICT"}

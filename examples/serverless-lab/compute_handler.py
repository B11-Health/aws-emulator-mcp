"""Synthetic business logic: no imports beyond JSON, no I/O or credentials."""
import json

def lambda_handler(event,context):
    proxy=isinstance(event,dict) and "body" in event
    try:
        obj=json.loads(event["body"]) if proxy else event
        id=obj["id"];qty=obj["quantity"]
        if id not in ("order-1","order-2") or type(qty) is not int or not 1<=qty<=10:
            raise ValueError()
        value={"id":id,"quantity":qty,"total_cents":qty*425,"accepted":True}
        status=201
    except (KeyError,TypeError,ValueError):
        value={"accepted":False,"error":"invalid order"}
        status=400
    if proxy:
        return {"statusCode":status,"headers":{"Content-Type":"application/json"},"body":json.dumps(value)}
    if value["accepted"]:
        value["record"]={"id":{"S":id},"quantity":{"N":str(qty)},"total":{"N":str(qty*425)}}
    return value

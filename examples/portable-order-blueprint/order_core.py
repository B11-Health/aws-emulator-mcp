"""Portable order contract: strict input, integer money, one conditional write.

Business logic is independent of Lambda, SDK, network and emulator.
An order ID is unique in this synthetic single-tenant application.
A duplicate is a conflict, not proof that the original payload matched.
"""
import json
import re

MAX_BODY_BYTES=4096
PRICE_CENTS=425
ID_PATTERN=re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}",re.ASCII)

class InvalidOrder(ValueError):pass
class DuplicateOrder(Exception):pass
class StorageUnavailable(Exception):pass

def unique_pairs(pairs):
    result={}
    for key,value in pairs:
        if key in result:raise InvalidOrder("duplicate field")
        result[key]=value
    return result

def invalid_constant(value):
    raise InvalidOrder("nonfinite number")

def decode_order(body):
    if type(body) is not str or len(body)>MAX_BODY_BYTES:
        raise InvalidOrder("invalid body")
    try:
        if len(body.encode("utf-8"))>MAX_BODY_BYTES:raise InvalidOrder("body too large")
        value=json.loads(body,object_pairs_hook=unique_pairs,parse_constant=invalid_constant)
    except (ValueError,UnicodeError,RecursionError) as exc:
        raise InvalidOrder("invalid JSON body") from exc
    if type(value) is not dict or set(value)!={"id","quantity"}:
        raise InvalidOrder("invalid fields")
    order_id,qty=value["id"],value["quantity"]
    if type(order_id) is not str or not ID_PATTERN.fullmatch(order_id):
        raise InvalidOrder("invalid ID")
    if type(qty) is not int or not 1<=qty<=10:
        raise InvalidOrder("invalid quantity")
    return {"id":order_id,"quantity":qty,"total_cents":qty*PRICE_CENTS}

def response(status,body):
    headers={"content-type":"application/json","cache-control":"no-store"}
    if status==503:headers["retry-after"]="1"
    return {"statusCode":status,"headers":headers,"body":json.dumps(body,sort_keys=True,separators=(",",":"))}

def handle(event,store):
    # API Gateway HTTP API payload v2.0. Authorization is enforced by the
    # route, not inferred from a user-supplied event field.
    try:
        if type(event) is not dict or event.get("version")!="2.0" or event.get("routeKey")!="POST /orders":
            raise InvalidOrder("unsupported event")
        if event.get("isBase64Encoded") is not False:
            raise InvalidOrder("unsupported encoding")
        ctx=event.get("requestContext")
        if type(ctx) is not dict or type(ctx.get("http")) is not dict or ctx["http"].get("method")!="POST":
            raise InvalidOrder("unsupported method")
        headers=event.get("headers")
        if type(headers) is not dict:raise InvalidOrder("missing headers")
        types=[v for k,v in headers.items() if type(k) is str and k.lower()=="content-type"]
        if len(types)!=1 or type(types[0]) is not str or types[0].split(";",1)[0].strip().lower()!="application/json":
            raise InvalidOrder("unsupported media type")
        order=decode_order(event.get("body"))
    except InvalidOrder:
        return response(400,{"error":"invalid order"})
    try:
        store.create(order)
    except DuplicateOrder:
        return response(409,{"error":"duplicate order"})
    except StorageUnavailable:
        # A transport failure may happen AFTER a commit. Never claim that
        # the write failed or suggest using a new ID for an uncertain outcome.
        return response(503,{"error":"storage unavailable","outcome":"unknown","retry":"same order id"})
    return response(201,order)

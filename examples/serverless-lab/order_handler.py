"""Fixed synthetic order handler. Local DynamoDB only, no external network."""
import datetime
import hashlib
import hmac
import json
import os
import ssl
import urllib.request
import urllib.error

HOST="127.0.0.1:9297"
REGION="us-east-1"
SERVICE="dynamodb"

def _mac(key,text):
    return hmac.new(key,text.encode(),hashlib.sha256).digest()

def put_order(item):
    # These are disposable emulator-issued credentials, passed through the
    # synthetic function configuration. Never return or log credential values.
    key=os.environ["MCP_LOCAL_KEY"]
    secret=os.environ["MCP_LOCAL_SECRET"]
    if not key.startswith("EMULATOR"):
        raise RuntimeError("local credential required")
    token=os.environ.get("MCP_LOCAL_TOKEN","")
    data=json.dumps({"TableName":os.environ["MCP_ORDER_TABLE"],"Item":item,
                     "ConditionExpression":"attribute_not_exists(id)"},separators=(",",":")).encode()
    date=datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    day=date[:8]
    headers={"content-type":"application/x-amz-json-1.0","host":HOST,
             "x-amz-date":date,"x-amz-target":"DynamoDB_20120810.PutItem"}
    if token:headers["x-amz-security-token"]=token
    names=";".join(sorted(headers))
    canonical="POST\n/\n\n"+"".join(k+":"+headers[k]+"\n" for k in sorted(headers))+"\n"+names+"\n"+hashlib.sha256(data).hexdigest()
    scope=day+"/"+REGION+"/"+SERVICE+"/aws4_request"
    string="AWS4-HMAC-SHA256\n"+date+"\n"+scope+"\n"+hashlib.sha256(canonical.encode()).hexdigest()
    signing=_mac(_mac(_mac(_mac(("AWS4"+secret).encode(),day),REGION),SERVICE),"aws4_request")
    signature=hmac.new(signing,string.encode(),hashlib.sha256).hexdigest()
    headers["Authorization"]="AWS4-HMAC-SHA256 Credential="+key+"/"+scope+", SignedHeaders="+names+", Signature="+signature
    ctx=ssl.create_default_context(cadata=os.environ["MCP_LOCAL_CA"])
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):raise RuntimeError("redirect denied")
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect(),urllib.request.HTTPSHandler(context=ctx))
    req=urllib.request.Request("https://"+HOST+"/",data=data,headers=headers,method="POST")
    try:
        with opener.open(req,timeout=2) as reply:
            if reply.status!=200:raise RuntimeError("unexpected DynamoDB status")
            reply.read(65536)
        return True
    except urllib.error.HTTPError as exc:
        with exc:
            raw=exc.read(65536)
        try: code=json.loads(raw).get("__type","").split("#")[-1]
        except (ValueError,AttributeError):code=""
        if exc.code==400 and code=="ConditionalCheckFailedException":return False
        raise RuntimeError("local DynamoDB write failed") from None

def response(status,body):
    return {"statusCode":status,"headers":{"Content-Type":"application/json"},
            "body":json.dumps(body,separators=(",",":"))}

def lambda_handler(event,context):
    try:
        obj=json.loads(event["body"])
        id=obj["id"]; qty=obj["quantity"]
        if id not in ("order-1","order-2") or type(qty) is not int or not 1<=qty<=10:
            raise ValueError()
    except (KeyError,TypeError,ValueError):
        return response(400,{"error":"invalid order"})
    total=qty*425
    row={"id":{"S":id},"quantity":{"N":str(qty)},"total":{"N":str(total)}}
    if not put_order(row):return response(409,{"error":"duplicate order","id":id})
    return response(201,{"id":id,"quantity":qty,"total_cents":total})

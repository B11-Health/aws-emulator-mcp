"""Trusted sample apps; no test verdicts or provisioning."""
import json,os,re,boto3
from botocore.config import Config
from botocore.exceptions import ClientError

def clients():
    ep=os.environ.get("AWS_ENDPOINT_URL","")
    if not re.fullmatch(r"https://127\.0\.0\.1:[0-9]{1,5}",ep):
        raise RuntimeError("Local HTTPS required")
    if not os.environ.get("AWS_ACCESS_KEY_ID","").startswith("EMULATOR"):
        raise RuntimeError("Emulator credentials required")
    opts=dict(endpoint_url=ep,verify=os.environ["AWS_CA_BUNDLE"],
              config=Config(retries={"total_max_attempts":1},s3={"addressing_style":"path"}))
    if boto3.client("sts",**opts).get_caller_identity()["Account"]!="000000000000":
        raise RuntimeError("Unexpected identity")
    return {s:boto3.client(s,**opts) for s in ("sqs","dynamodb","s3")}

def consume(sdk,url,table,bad=False):
    q,db=sdk["sqs"],sdk["dynamodb"]
    msgs=q.receive_message(QueueUrl=url,MaxNumberOfMessages=1,WaitTimeSeconds=0).get("Messages",[])
    if not msgs: raise RuntimeError("No event")
    m=msgs[0]; e=json.loads(m["Body"])
    p=dict(TableName=table,Key={"id":{"S":e["shipment"]}},
      UpdateExpression="SET #seq=:seq, #state=:state ADD transitions :one, deliveries :del",
      ExpressionAttributeNames={"#seq":"seq","#state":"state"},
      ExpressionAttributeValues={":seq":{"N":str(e["seq"])},":state":{"S":e["state"]},
      ":one":{"N":"1"},":del":{"N":str(int(e["state"]=="DELIVERED"))}})
    if not bad: p["ConditionExpression"]="attribute_not_exists(#seq) OR #seq < :seq"
    try: db.update_item(**p)
    except ClientError as x:
        if bad or x.response["Error"]["Code"]!="ConditionalCheckFailedException": raise
    q.delete_message(QueueUrl=url,ReceiptHandle=m["ReceiptHandle"])

def index(tenant,doc,bad=False):
    return doc if bad else tenant+":"+doc

def upload(sdk,bucket,table,tenant,doc,payload,bad=False):
    pointer=tenant+"/"+doc
    sdk["s3"].put_object(Bucket=bucket,Key=pointer,Body=payload.encode())
    sdk["dynamodb"].put_item(TableName=table,Item={"id":{"S":index(tenant,doc,bad)},"message":{"S":pointer}})

def retrieve(sdk,bucket,table,tenant,doc,bad=False):
    item=sdk["dynamodb"].get_item(TableName=table,Key={"id":{"S":index(tenant,doc,bad)}},ConsistentRead=True).get("Item")
    if not item:return None
    body=sdk["s3"].get_object(Bucket=bucket,Key=item["message"]["S"])["Body"]
    try:return body.read().decode()
    finally:body.close()

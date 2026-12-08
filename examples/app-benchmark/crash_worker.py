"""Trusted SQS worker for a crash-after-commit recovery experiment."""
import argparse
import json
import os
import sys


CRASH_EXIT = 73

def process(sdk, url, table, *, crash=False, defective=False):
    from botocore.exceptions import ClientError
    queue, db = sdk["sqs"], sdk["dynamodb"]
    messages = queue.receive_message(QueueUrl=url, MaxNumberOfMessages=1,
        WaitTimeSeconds=0, VisibilityTimeout=30).get("Messages", [])
    if len(messages) != 1:
        raise RuntimeError("Expected one message")
    msg = messages[0]
    event = json.loads(msg["Body"])
    params = dict(TableName=table, Key={"id":{"S":event["eventId"]}},
        UpdateExpression="ADD effects :one",
        ExpressionAttributeValues={":one":{"N":"1"}})
    if not defective:
        params["ConditionExpression"] = "attribute_not_exists(effects)"
    try:
        db.update_item(**params)
    except ClientError as exc:
        if defective or exc.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
    receipt = {"messageId":msg["MessageId"], "body":msg["Body"],
               "receiptHandle":msg["ReceiptHandle"]}
    if crash:
        # Parent receives the receipt only to expedite the visibility timeout.
        # The process exits after the durable write and before DeleteMessage.
        print(json.dumps(receipt), flush=True)
        os._exit(CRASH_EXIT)
    queue.delete_message(QueueUrl=url, ReceiptHandle=msg["ReceiptHandle"])
    print(json.dumps(receipt), flush=True)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--queue-url",required=True)
    p.add_argument("--table",required=True)
    p.add_argument("--crash",action="store_true")
    p.add_argument("--defective",action="store_true")
    a=p.parse_args()
    endpoint=os.environ.get("AWS_ENDPOINT_URL","")
    if a.queue_url!=endpoint+"/000000000000/"+a.table:
        raise RuntimeError("Unexpected queue URL")
    from workloads import clients
    process(clients(),a.queue_url,a.table,crash=a.crash,defective=a.defective)

if __name__=="__main__":
    main()

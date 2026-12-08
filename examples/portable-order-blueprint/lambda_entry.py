"""AWS Lambda HTTP API adapter for the portable single-tenant order blueprint.

Requires boto3/botocore at runtime. No emulator-specific URLs or credentials.
The source ZIP is a candidate; resolved deployment dependencies remain to be
packaged and verified separately.
"""
import functools
import os
import re
import boto3
from botocore.config import Config
from botocore.exceptions import BotoCoreError,ClientError
from order_core import DuplicateOrder,StorageUnavailable,handle

TABLE_NAME=re.compile(r"[A-Za-z0-9_.-]{3,255}",re.ASCII)

class DynamoStore:
    def __init__(self,client,table):
        if type(table) is not str or not TABLE_NAME.fullmatch(table):
            raise ValueError("invalid table configuration")
        self.client=client
        self.table=table

    def create(self,order):
        try:
            result=self.client.put_item(
                TableName=self.table,
                Item={"id":{"S":order["id"]},
                      "quantity":{"N":str(order["quantity"])},
                      "total":{"N":str(order["total_cents"])}},
                ConditionExpression="attribute_not_exists(#id)",
                ExpressionAttributeNames={"#id":"id"},
                ReturnValues="NONE",
                ReturnValuesOnConditionCheckFailure="NONE")
        except ClientError as exc:
            if exc.response.get("Error",{}).get("Code")=="ConditionalCheckFailedException":
                raise DuplicateOrder() from exc
            raise StorageUnavailable() from exc
        except BotoCoreError as exc:
            raise StorageUnavailable() from exc
        if result.get("ResponseMetadata",{}).get("HTTPStatusCode")!=200:
            raise StorageUnavailable()

@functools.lru_cache(maxsize=1)
def store():
    table=os.environ.get("ORDERS_TABLE")
    if type(table) is not str or not TABLE_NAME.fullmatch(table):
        raise StorageUnavailable()
    try:
        client=boto3.client("dynamodb",config=Config(
            connect_timeout=1,read_timeout=2,
            retries={"total_max_attempts":1,"mode":"standard"},
            ignore_configured_endpoint_urls=True))
        return DynamoStore(client,table)
    except (BotoCoreError,ClientError) as exc:
        raise StorageUnavailable() from exc

class LazyStore:
    def create(self,order):
        store().create(order)

def lambda_handler(event,context):
    # Malformed input cannot initialize credentials or trigger a storage call.
    return handle(event,LazyStore())

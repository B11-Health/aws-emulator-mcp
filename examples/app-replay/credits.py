"""Local DynamoDB acceptance fixture for a one-credit event."""
import os
import re
import sys

import boto3


def apply_credit(db, table, event_id, deduplicate):
    params = {
        "TableName": table, "Key": {"id": {"S": event_id}},
        "UpdateExpression": "ADD credits :unit", "ExpressionAttributeValues": {":unit": {"N": "1"}},
    }
    if deduplicate:
        params["ConditionExpression"] = "attribute_not_exists(credits)"
    try:
        db.update_item(**params)
    except db.exceptions.ConditionalCheckFailedException:
        if not deduplicate:
            raise


def main(action):
    run_id = os.environ["MCP_REPLAY_ID"]
    if not re.fullmatch(r"[0-9a-f]{32}", run_id):
        raise ValueError("Expected the case runner's event ID")
    endpoint = os.environ.get("AWS_ENDPOINT_URL", "")
    if not re.fullmatch(r"https://127\.0\.0\.1:\d{1,5}", endpoint):
        raise ValueError("Expected the native emulator SDK endpoint")
    if not os.environ.get("AWS_ACCESS_KEY_ID", "").startswith("EMULATOR"):
        raise ValueError("Expected emulator-issued credentials")
    options = {"endpoint_url": endpoint, "verify": os.environ["AWS_CA_BUNDLE"]}
    if boto3.client("sts", **options).get_caller_identity()["Account"] != "000000000000":
        raise ValueError("Expected the local emulator account")
    db = boto3.client("dynamodb", **options)
    table = "mcp-replay-" + run_id
    if action == "prepare":
        db.create_table(TableName=table, KeySchema=[{"AttributeName": "id", "KeyType": "HASH"}],
                        AttributeDefinitions=[{"AttributeName": "id", "AttributeType": "S"}],
                        BillingMode="PAY_PER_REQUEST")
        db.get_waiter("table_exists").wait(TableName=table, WaiterConfig={"Delay": 1, "MaxAttempts": 15})
    elif action in {"apply", "apply-without-deduplication"}:
        apply_credit(db, table, run_id, deduplicate=action == "apply")
    elif action == "verify":
        item = db.get_item(TableName=table, Key={"id": {"S": run_id}}, ConsistentRead=True).get("Item", {})
        print("Observed credit count:", item.get("credits", {}).get("N", "absent"), file=sys.stderr)
        return 0 if item.get("credits") == {"N": "1"} else 3
    elif action == "cleanup":
        try:
            db.delete_table(TableName=table)
        except db.exceptions.ResourceNotFoundException:
            return 0
        db.get_waiter("table_not_exists").wait(TableName=table, WaiterConfig={"Delay": 1, "MaxAttempts": 15})
    else:
        raise ValueError("Unknown action")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))

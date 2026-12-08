"""Run a trusted crash-after-commit SQS recovery benchmark locally."""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT/"src"), str(ROOT/"scripts"), str(ROOT/"examples/app-benchmark")]
from aws_emulator_mcp import server as aws
from app_benchmark import absent, cleanup, item, field
from crash_worker import CRASH_EXIT

EXPECTED = {
    "initial-effect": None,
    "crash-exit": CRASH_EXIT,
    "effect-after-crash": 1,
    "retry-exit": 0,
    "same-message": True,
    "same-body": True,
    "effect-after-retry": 1,
    "immediate-receive-count": 0,
}
MUTATION = {"effect-after-retry"}

def matches(actual, expected):
    return type(actual) is type(expected) and actual == expected

def evaluate(observations, defective):
    if set(observations) != set(EXPECTED):
        return False, []
    violations = sorted(k for k in EXPECTED if not matches(observations[k], EXPECTED[k]))
    return set(violations) == (MUTATION if defective else set()), violations

def launch(url, name, crash, defective):
    command = [sys.executable, str(ROOT/"examples/app-benchmark/crash_worker.py"),
        "--queue-url", url, "--table", name]
    if crash: command.append("--crash")
    if defective: command.append("--defective")
    result = subprocess.run(command, capture_output=True, text=True, timeout=20)
    expected_exit = CRASH_EXIT if crash else 0
    if result.returncode != expected_exit:
        raise RuntimeError("Unexpected worker exit: "+str(result.returncode))
    receipt = json.loads(result.stdout)
    if set(receipt) != {"messageId", "body", "receiptHandle"} or not all(
        isinstance(v, str) and v for v in receipt.values()):
        raise RuntimeError("Malformed worker receipt")
    return result.returncode, receipt

def run_control(run_id, defective):
    name = "mcp-recovery-"+run_id+("-bad" if defective else "-good")
    observations = {}
    report = dict(resourcePrefix=name, defective=defective, status="FAIL")
    if not all(absent(name, k) for k in ("table", "queue")):
        report["error"] = "Namespace already exists; no writes"
        return report
    try:
        aws.dynamodb_create_table(name)
        url = aws.sqs_create_queue(name)["queue_url"]
        if url != aws.ENDPOINT+"/000000000000/"+name:
            raise RuntimeError("Unexpected local queue URL")
        body = json.dumps({"eventId":"order-1"})
        aws.sqs_send_message(name, body)
        observations["initial-effect"] = field(item(name, "order-1"), "effects", "N")
        exit_code, receipt = launch(url, name, True, defective)
        observations["crash-exit"] = exit_code
        observations["effect-after-crash"] = field(item(name,"order-1"),"effects","N")
        if receipt["body"] != body:
            raise RuntimeError("Unexpected first event")
        # Make the unacknowledged message visible without waiting 30 seconds.
        # This is a controlled recovery intervention, not proof of timer fidelity.
        aws.sqs_query("ChangeMessageVisibility", {"QueueUrl":url,
            "ReceiptHandle":receipt["receiptHandle"], "VisibilityTimeout":0})
        exit_code, retry = launch(url, name, False, defective)
        observations["retry-exit"] = exit_code
        observations["same-message"] = receipt["messageId"] == retry["messageId"]
        observations["same-body"] = receipt["body"] == retry["body"]
        observations["effect-after-retry"] = field(item(name,"order-1"),"effects","N")
        observations["immediate-receive-count"] = len(aws.sqs_receive_messages(name)["messages"])
        passed, violations = evaluate(observations, defective)
        report["violations"] = violations
        report["status"] = "PASS" if passed else "FAIL"
    except Exception as exc:
        report["error"] = type(exc).__name__+": "+str(exc)[:300]
    finally:
        report["assertions"] = [{"id":k,"expected":v,"observed":observations.get(k),
            "observedPresent":k in observations,"passed":k in observations and matches(observations[k],v)}
            for k,v in EXPECTED.items()]
        report["cleanup"] = cleanup(name,"logistics")
        if set(report["cleanup"]) != {"tableAbsent","queueAbsent"} or not all(report["cleanup"].values()):
            report["status"] = "FAIL"
    return report

def main():
    report = dict(schemaVersion=1, scenario="crash-after-commit", mode="trusted-native-sdk",
        productionParity="UNVERIFIED", isolation="local endpoint; not OS-enforced",
        status="BLOCKED", runId=uuid.uuid4().hex, startedUnix=int(time.time()))
    paths=["scripts/app_recovery.py","scripts/app_benchmark.py","examples/app-benchmark/crash_worker.py",
        "examples/app-benchmark/workloads.py","src/aws_emulator_mcp/server.py","src/aws_emulator_mcp/sdk_run.py",
        "src/aws_emulator_mcp/aws_sdk.py"]
    report["source"]={p:hashlib.sha256((ROOT/p).read_bytes()).hexdigest() for p in paths}
    try:
        if not re.fullmatch(r"https://127\.0\.0\.1:[0-9]{1,5}",aws.ENDPOINT):
            raise RuntimeError("Local HTTPS required")
        if os.environ.get("AWS_ENDPOINT_URL") != aws.ENDPOINT:
            raise RuntimeError("Run through sdk-run")
        report["account"]=aws.identity()["Account"]
        if report["account"]!="000000000000":raise RuntimeError("Unexpected identity")
        import boto3, botocore
        report["sdk"]={"boto3":boto3.__version__,"botocore":botocore.__version__}
        report["emulatorVersion"]=aws.doctor().get("emulator_version")
    except Exception as exc:
        report["error"]=type(exc).__name__+": "+str(exc)[:300]
        print(json.dumps(report,indent=2))
        return 2
    try:
        rid=uuid.uuid4().hex[:20]
        report["positive"]=run_control(rid,False)
        report["negative"]=run_control(rid,True)
        report["status"]="PASS" if all(report[k]["status"]=="PASS" for k in ("positive","negative")) else "FAIL"
    except Exception as exc:
        report["status"]="FAIL"
        report["error"]=type(exc).__name__+": "+str(exc)[:300]
    report["finishedUnix"]=int(time.time())
    print(json.dumps(report,indent=2))
    return 0 if report["status"]=="PASS" else 1

if __name__=="__main__":
    sys.exit(main())

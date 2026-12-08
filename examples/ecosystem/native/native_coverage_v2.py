"""Trusted fixed-probe native coverage audit; no arbitrary SDK operation inputs."""
import concurrent.futures
import datetime
import hashlib
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import urlsplit

from aws_emulator_mcp import server, sdk_run, aws_sdk
import boto3
import botocore
import botocore.session
from botocore.config import Config
from botocore.exceptions import ClientError

ENDPOINT = "https://127.0.0.1:9297"
if server.ENDPOINT != ENDPOINT:
    raise RuntimeError("unexpected emulator endpoint")
def audit(event, args):
    if event == "socket.connect":
        if not isinstance(args[1], tuple) or args[1][:2] != ("127.0.0.1", 9297):
            raise RuntimeError("nonlocal connect blocked")
    elif event == "socket.getaddrinfo":
        if args[0] != "127.0.0.1" or str(args[1]) != "9297":
            raise RuntimeError("nonlocal DNS blocked")
sys.addaudithook(audit)
env = sdk_run.child_environment()
assert env["AWS_ENDPOINT_URL"] == ENDPOINT
assert env["AWS_ACCESS_KEY_ID"].startswith("EMULATOR")
for name in list(os.environ):
    if name.upper().startswith("AWS_") or name.upper().endswith("_PROXY"):
        del os.environ[name]
os.environ.update({k:v for k,v in env.items() if k.startswith("AWS_")})
def before_send(request, **kwargs):
    u = urlsplit(request.url)
    if u.scheme != "https" or u.netloc != "127.0.0.1:9297":
        raise RuntimeError("nonlocal request blocked")
def client(service):
    c = boto3.Session(aws_access_key_id=env["AWS_ACCESS_KEY_ID"],
        aws_secret_access_key=env["AWS_SECRET_ACCESS_KEY"],
        aws_session_token=env.get("AWS_SESSION_TOKEN"),region_name=env["AWS_REGION"]).client(
        service, endpoint_url=ENDPOINT, verify=env["AWS_CA_BUNDLE"],
        config=Config(proxies={},connect_timeout=3,read_timeout=5,
                      retries={"total_max_attempts":1},s3={"addressing_style":"path"}))
    c.meta.events.register("before-send.*.*", before_send)
    return c
sts=client("sts")
try:
    account=sts.get_caller_identity()["Account"]
    if account!="000000000000": raise RuntimeError("wrong STS identity")
finally:
    sts.close()
def probe(item):
    svc,op=item
    started=time.monotonic()
    result={"service":svc,"operation":op,"status":"error"}
    c=None
    try:
        c=client(svc)
        method=next(k for k,v in c.meta.method_to_api_mapping.items() if v==op)
        reply=getattr(c,method)()
        result.update(status="responded",httpStatus=reply.get("ResponseMetadata",{}).get("HTTPStatusCode"))
    except StopIteration:
        result["status"]="not_modeled"
    except ClientError as exc:
        e=exc.response
        status=e.get("ResponseMetadata",{}).get("HTTPStatusCode")
        err=e.get("Error",{}).get("Code","")[:80]
        result.update(status="not_implemented" if status==501 or err in ("NotImplemented","NotImplementedException","501") else "api_error",httpStatus=status,errorCode=err)
    except Exception as exc:
        result.update(errorType=type(exc).__name__)
    finally:
        if c is not None: c.close()
    result["durationMs"]=round((time.monotonic()-started)*1000,1)
    return result
models=sorted(botocore.session.get_session().get_available_services())
doctor=server.doctor()
assert doctor["ready"]
with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
    results=list(pool.map(probe,aws_sdk.READ_ONLY_PROBES))
report={"schemaVersion":1,"mode":"trusted-native-fixed-read-only","sdkVersion":botocore.__version__,
 "emulatorVersion":doctor["emulator_version"],
 "doctorReady":doctor["ready"],"account":account,"endpoint":ENDPOINT,
 "modeledServiceCount":len(models),"modeledServiceIds":models,
 "results":results,"successfulProbes":sum(r["status"]=="responded" for r in results),
 "totalProbes":len(results),"utc":datetime.datetime.now(datetime.timezone.utc).isoformat(),
 "sourceSha256":hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
 "scope":"Fixed zero-argument read-only calls; no runtime or parity claim. Trusted script, Python network guard, no OS sandbox."}
print(json.dumps(report,indent=2))

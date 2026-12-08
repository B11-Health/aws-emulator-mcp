"""Frozen serverless evidence extension; only the fully passing proxy run is promoted."""
import base64
import hashlib
import io
import json
from pathlib import Path
import zipfile
import verify_app_evidence as safe

MANIFEST_SHA256="764679f434f108594b51cc8249eb837ba4833e5725aa84b5b30afebda1823486"
PARENT="d3588033859f906b4dadbb761acdabbf30a64ba4"
BASE="bfc850dba1d014c6d36225b394ce124b43fa3fc5"
PASS="ecosys-5d9268e6d012470f90e927ab"
RUNS={
    "ecosys-03c4b52a88ed4504b8f6c624":("lambda_storage","serverless_lab_v1.py","review"),
    "ecosys-9d06017e4cb848d08ea7f364":("lambda_storage","serverless_lab_v2.py","review"),
    "ecosys-6bcceac54e4a4fd8b293e6b4":("lambda_storage","serverless_lab.py","review"),
    "ecosys-3c47a52ac17b47baa99884a1":("gateway_compute","orchestration_lab_v1.py","review"),
    PASS:("gateway_compute","orchestration_lab.py","pass"),
    "ecosys-eeb239d5214c4cf8acd44e8e":("workflow_storage","orchestration_lab.py","review"),
    "ecosys-9fbcc9f0d68a4c048db69f3e":("workflow_storage","orchestration_direct_lab.py","review"),
    "ecosys-db4bb905bbd949d1b07726cb":("workflow_storage","workflow_dynamodb_lab.py","review"),
}
HANDLERS={"order_handler.py","compute_handler.py"}
# Freeze parsed report content as well as exact archived bytes. This is not
# a general schema or proof for future untrusted reports.
REVIEWED_REPORT_DIGESTS={'ecosys-03c4b52a88ed4504b8f6c624': 'f73ccebbcb6ee871ee1946a083b86bff085d572947d7f7136255491bab2842f5', 'ecosys-3c47a52ac17b47baa99884a1': '6dd3e541f690da2b0a3c75c86cd2f6e1f7b3930b100683ee9720d6b0fddc3242', 'ecosys-5d9268e6d012470f90e927ab': '0eefed9ce39c91df3fbad503e04d77352a3e7347f04fed936d2926a4fd2c3bbd', 'ecosys-6bcceac54e4a4fd8b293e6b4': 'a39ccdd7839625a0059859acd612f4d01a8ee8a638fc01cbfa6244f681a11626', 'ecosys-9d06017e4cb848d08ea7f364': 'c6596b8da7a3f0d0cd49df0147a81578bf419a2286a9b71ee5257039645e7259', 'ecosys-9fbcc9f0d68a4c048db69f3e': 'd5c85f3d6464b9ef80f1d5380bb794e752f5bb8f2aaa950be5afb4aa2068e33a', 'ecosys-db4bb905bbd949d1b07726cb': '68301a1ca815303414be6b5141ee78bd8f478fde2c9b0adc5e5ef8c85d07b5fb', 'ecosys-eeb239d5214c4cf8acd44e8e': '3e565e9c358a70e63a51cb62dadf518716d5c99b33025e480c497043f1479d0d'}
class InvalidServerlessEvidence(ValueError):pass
def require(ok,reason):
    if not ok:raise InvalidServerlessEvidence(reason)
def sha(data):return hashlib.sha256(data).hexdigest()
def canonical(value):return json.dumps(value,sort_keys=True,separators=(",",":"),allow_nan=False).encode()

def package(source,name):
    out=io.BytesIO()
    with zipfile.ZipFile(out,"w",compression=zipfile.ZIP_STORED) as z:
        info=zipfile.ZipInfo(name,date_time=(2026,1,1,0,0,0))
        info.create_system=3
        z.writestr(info,source)
    return out.getvalue()

def validate_reviewed_report(doc):
    require(isinstance(doc,dict) and doc.get("run") in REVIEWED_REPORT_DIGESTS,"unknown reviewed serverless report")
    require(sha(canonical(doc))==REVIEWED_REPORT_DIGESTS[doc["run"]],"reviewed serverless report content mismatch")

def validate_gateway(doc,source):
    run=doc["run"]
    require(run==PASS and doc["result"]=="pass","gateway pass identity mismatch")
    fn=f"arn:aws:lambda:us-east-1:000000000000:function:{run}"
    pkg=package(source,"compute_handler.py")
    checks={"role identity":f"arn:aws:iam::000000000000:role/{run}",
            "function active":"Active","function identity":fn,
            "function code hash":base64.b64encode(hashlib.sha256(pkg).digest()).decode(),
            "gateway identity":run,"gateway root count":1,
            "gateway proxy configured":["AWS_PROXY",f"arn:aws:apigateway:us-east-1:lambda:path/2015-03-31/functions/{fn}/invocations"],
            "gateway computation order-1":[201,{"id":"order-1","quantity":2,"total_cents":850,"accepted":True}],
            "gateway computation order-2":[201,{"id":"order-2","quantity":3,"total_cents":1275,"accepted":True}],
            "gateway invalid order rejected":[400,{"accepted":False,"error":"invalid order"}]}
    require(doc["handlerSha256"]==sha(source) and doc["packageSha256"]==sha(pkg),"gateway handler/package mismatch")
    c=doc["cases"][0]
    require(c["behavior"]=="pass" and "error" not in c and len(c["checks"])==len(checks) and {x["name"] for x in c["checks"]}==set(checks),"gateway assertion coverage mismatch")
    for x in c["checks"]:
        require(canonical(x["observed"])==canonical(x["expected"])==canonical(checks[x["name"]]),"gateway assertion mismatch: "+x["name"])
    require(len(c["cleanup"])==3 and {x["resource"] for x in c["cleanup"]}=={run+" api",run+" function",run+" role"} and all(x["absence"]=="verified" and "deleteError" not in x and "verifyError" not in x for x in c["cleanup"]),"gateway cleanup mismatch")
    require(sha(canonical(doc["calls"]))=="21510ed9c7ec49740eadad79e5cc16a30fdf097f2c8a06aa13977d115ce9272a","gateway ordered trace mismatch")

def load(root,helper_bytes,runner_base_bytes):
    m=safe.read_regular(root,"manifest.json")
    require(sha(m)==MANIFEST_SHA256,"serverless manifest digest mismatch")
    manifest=safe.parse_json(m)
    require(manifest["parentCommit"]==PARENT and manifest["emulatorVersion"]=="Version: 1.0.322" and manifest["sdkVersion"]=="1.44.20","serverless manifest version mismatch")
    expected=HANDLERS|{x[1] for x in RUNS.values()}|{"evidence/"+x+".json" for x in RUNS}
    require(set(manifest["files"])==expected,"serverless archive scope mismatch")
    actual={p.name for p in safe.checked_directory(root/"evidence").iterdir() if p.suffix.lower()==".json"}
    require(actual=={x+".json" for x in RUNS},"serverless report set mismatch")
    files={}
    for name,digest in manifest["files"].items():
        raw=safe.read_regular(root,name)
        require(sha(raw)==digest,"serverless archive digest mismatch: "+name)
        files[name]=raw
    reports=[]
    for run,(case,source,status) in RUNS.items():
        name="evidence/"+run+".json"
        d=safe.parse_json(files[name])
        require(d["run"]==run and d["requestedCase"]==case and d["result"]==status and len(d["cases"])==1 and d["cases"][0]["id"]==case,"serverless report identity mismatch")
        require(d["baseCommit"]==BASE and d["account"]=="000000000000" and d["origin"]=="https://127.0.0.1:9297" and d["sdk"]=="1.44.20" and d["parity"]=="unmeasured","serverless execution identity mismatch")
        require(d["workloadSha256"]==sha(files[source]) and d["sourceSha256"]==sha(helper_bytes) and d["runnerBaseSha256"]==sha(runner_base_bytes),"serverless source mismatch")
        require(d["host"]["build"][0]=="Version: 1.0.322" and d["host"]["telemetryFlag"]=="off","serverless emulator identity mismatch")
        require(d["isolation"]["details"]["interfaces"]==["lo"] and d["isolation"]["details"]["mainRoutes"]==[] and d["isolation"]["details"]["innerPid"]==1 and d["isolation"]["filesystem"]=="not sandboxed","serverless isolation mismatch")
        require(d["teardown"]["ownedEmulatorExited"] is True and d["teardown"]["exitCode"]==0,"serverless teardown not confirmed")
        if "handlerSha256" in d:
            handler="order_handler.py" if case=="lambda_storage" else "compute_handler.py"
            require(d["handlerSha256"]==sha(files[handler]) and d["packageSha256"]==sha(package(files[handler],handler)),"serverless handler digest mismatch")
        validate_reviewed_report(d)
        if run==PASS:validate_gateway(d,files["compute_handler.py"])
        reports.append(("examples/serverless-lab/"+name,d))
    ref=lambda run:"examples/serverless-lab/evidence/"+run+".json"
    workload=dict(id="gateway_lambda_proxy",services=["apigateway","lambda","iam"],tier="cross_service",
                  assertions=10,cleanupChecks=3,report=ref(PASS),evidenceKind="recorded_typed_checks_and_ordered_calls",
                  limits="TestInvokeMethod AWS_PROXY actual handler output and invalid request; no deployed HTTP stage, IAM enforcement or storage.",
                  isolation="loopback-only network and disposable PID namespaces; not filesystem sandboxed")
    caveats=[
        dict(service="lambda",operation="Invoke",status="runtime_dependency_limitation",report=ref("ecosys-6bcceac54e4a4fd8b293e6b4"),
             detail="Network-capable synthetic handler failed import: missing _ssl extension in tested Python runtime. TLS verification was not disabled."),
        dict(service="stepfunctions",operation="StartExecution",status="workflow_service_integration_failed",report=ref("ecosys-eeb239d5214c4cf8acd44e8e"),
             detail="Optimized Lambda invocation and separate direct Lambda ARN task both ended FAILED with Lambda.AWSLambdaException. No full workflow promotion."),
        dict(service="stepfunctions",operation="StartExecution",status="workflow_service_integration_failed",report=ref("ecosys-db4bb905bbd949d1b07726cb"),
             detail="Isolated DynamoDB putItem task ended FAILED with DynamoDB.AmazonDynamoDBException. Root cause unverified."),
        dict(service="dynamodb",operation="DescribeTable",status="readiness_cleanup_limitation",report=ref("ecosys-03c4b52a88ed4504b8f6c624"),
             detail="Initial table readiness read timed out and deletion returned ResourceInUseException. Bounded retries recovered later runs; same-session absence was not verified for this attempt or one stack deletion. Owned disposable emulator exited in all eight runs."),
    ]
    return workload,reports,caveats

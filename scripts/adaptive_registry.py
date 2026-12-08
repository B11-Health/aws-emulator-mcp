"""Pinned host-mediated alternative architecture evidence."""
import base64
import hashlib
from pathlib import Path
import verify_app_evidence as safe
import serverless_registry as sl

MANIFEST_SHA256="0c25e92aa259e39936417daf783b72128004d590003ac5f33e9e2e02fcea70c8"
RUN="ecosys-07c409cf06ef4847bd71f0c2"
REPORT="evidence/"+RUN+".json"
REF="examples/adaptive-lab/"+REPORT

class InvalidAdaptiveEvidence(ValueError):pass
def require(ok,reason):
    if not ok:raise InvalidAdaptiveEvidence(reason)
def sha(data):return hashlib.sha256(data).hexdigest()

def expected(source):
    run=RUN
    fn=f"arn:aws:lambda:us-east-1:000000000000:function:{run}"
    pkg=sl.package(source,"compute_handler.py")
    checks={"stack ready":"CREATE_COMPLETE","stack table identity":[["AWS::DynamoDB::Table",run+"-orders"]],"table active":True,
       "role identity":f"arn:aws:iam::000000000000:role/{run}","function active":"Active","function identity":fn,
       "function code hash":base64.b64encode(hashlib.sha256(pkg).digest()).decode(),
       "gateway identity":run,"gateway root count":1,
       "gateway proxy configured":["AWS_PROXY",f"arn:aws:apigateway:us-east-1:lambda:path/2015-03-31/functions/{fn}/invocations"],
       "duplicate rejected by storage":[409,{"error":"duplicate order","id":"order-1"}],
       "handler rejection payload":{"accepted":False,"error":"invalid order"},
       "invalid rejected by handler":[400,{"error":"invalid order"}]}
    def row(id,qty):
        return {"id":{"S":id},"quantity":{"N":str(qty)},"total":{"N":str(qty*425)}}
    for id,qty in (("order-1",2),("order-1",9),("order-2",3)):
        val={"id":id,"quantity":qty,"total_cents":qty*425}
        checks["handler accepted "+id+" "+str(qty)]=201
        checks["handler business result "+id+" "+str(qty)]=dict(val,accepted=True)
        if qty!=9:checks[("first" if qty==2 else "second")+" order committed"]=[201,val]
    for label,rows in (("initial exact state",[]),("first exact state",[row("order-1",2)]),
        ("duplicate preserved original",[row("order-1",2)]),("invalid no effect",[row("order-1",2)]),
        ("final exact state",[row("order-1",2),row("order-2",3)])):
        checks[label+" complete"]=True
        checks[label]=rows
    return checks

def validate(doc,source):
    require(doc["run"]==RUN and doc["requestedCase"]=="host_order" and doc["result"]=="pass" and doc["architecture"]=="host-mediated; not AWS-native orchestration","host report identity mismatch")
    require(doc["account"]=="000000000000" and doc["origin"]=="https://127.0.0.1:9297" and doc["region"]=="us-east-1" and doc["sdk"]=="1.44.20" and doc["parity"]=="unmeasured","host report environment mismatch")
    require(doc["host"]["build"][0]=="Version: 1.0.322" and doc["host"]["telemetryFlag"]=="off","emulator identity mismatch")
    require(doc["isolation"]["details"]["interfaces"]==["lo"] and doc["isolation"]["details"]["mainRoutes"]==[] and type(doc["isolation"]["details"]["innerPid"]) is int and doc["isolation"]["details"]["innerPid"]==1 and doc["isolation"]["filesystem"]=="not sandboxed","isolation mismatch")
    require(doc["teardown"]["ownedEmulatorExited"] is True and type(doc["teardown"]["exitCode"]) is int and doc["teardown"]["exitCode"]==0,"teardown mismatch")
    require(doc["handlerSha256"]==sha(source) and doc["packageSha256"]==sha(sl.package(source,"compute_handler.py")),"handler hash mismatch")
    checks=expected(source)
    require(len(doc["cases"])==1,"case count")
    c=doc["cases"][0]
    require(c["id"]=="host_order" and c["behavior"]=="pass" and "error" not in c,"case verdict")
    require(len(c["checks"])==len(checks)==31 and {x["name"] for x in c["checks"]}==set(checks),"host assertion coverage")
    for x in c["checks"]:
        require(sl.canonical(x["observed"])==sl.canonical(x["expected"])==sl.canonical(checks[x["name"]]),"host assertion mismatch: "+x["name"])
    require(len(c["cleanup"])==5 and {x["resource"] for x in c["cleanup"]}=={RUN+" "+n for n in ("api","function","role","stack")}|{RUN+"-orders"} and all(x["absence"]=="verified" and "deleteError" not in x and "verifyError" not in x for x in c["cleanup"]),"host cleanup mismatch")
    require(sha(sl.canonical(doc["calls"]))=="b5c5b5f2c469448e1d8c2a90497fcbc13054fac67ef8ef6c1c000c3eb82f72a1","host ordered trace mismatch")

def load(root,helper,runner,coordinator,handler):
    raw=safe.read_regular(root,"manifest.json")
    require(sha(raw)==MANIFEST_SHA256,"adaptive manifest digest mismatch")
    m=safe.parse_json(raw)
    require(m["parentCommit"]=="2b480d76e788fb8017aaa415b78501d081d267c1" and m["sdkVersion"]=="1.44.20" and m["emulatorVersion"]=="Version: 1.0.322","adaptive manifest identity mismatch")
    require(set(m["files"])=={"host_order_lab.py",REPORT},"adaptive archive scope")
    actual={p.name for p in safe.checked_directory(root/"evidence").iterdir() if p.suffix.lower()==".json"}
    require(actual=={Path(REPORT).name},"unexpected adaptive report")
    files={}
    for name,digest in m["files"].items():
        data=safe.read_regular(root,name)
        require(sha(data)==digest,"adaptive archive digest mismatch: "+name)
        files[name]=data
    doc=safe.parse_json(files[REPORT])
    require(doc["baseCommit"]==sl.BASE and doc["sourceSha256"]==sha(helper) and doc["runnerBaseSha256"]==sha(runner) and doc["coordinatorBaseSha256"]==sha(coordinator) and doc["workloadSha256"]==sha(files["host_order_lab.py"]),"adaptive source mismatch")
    validate(doc,handler)
    workload=dict(id="host_order_adapter",services=["apigateway","lambda","dynamodb","cloudformation","iam"],tier="host_mediated_cross_service",
        assertions=31,cleanupChecks=5,report=REF,evidenceKind="recorded_typed_checks_and_ordered_calls",
        limits="Host-controlled TestInvokeMethod and conditional DynamoDB PutItem; two sequential orders, duplicate and invalid input; no deployed endpoint, AWS-native orchestration, crash recovery, concurrency, IAM enforcement or AWS parity.",
        isolation="loopback-only network and disposable PID namespaces; not filesystem sandboxed")
    return workload,doc

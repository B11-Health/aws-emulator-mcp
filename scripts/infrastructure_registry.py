"""Pinned second archive: isolated Lambda, CloudFormation and API Gateway evidence."""
import base64
import hashlib
import io
import json
from pathlib import Path
import re
import zipfile
import verify_app_evidence as safe

MANIFEST_SHA256="36ab23472015f261fded4078811e7b438122d189fcb79e1444cf3befefacb605"
ACCOUNT="000000000000"
REGION="us-east-1"
ORIGIN="https://127.0.0.1:9297"
SDK="1.44.20"
VERSION="Version: 1.0.322"
BUILD="Commit: 7753983c6e495ec3612695b1336bf4936fc7b7fd"
PARENT="29826cf9c8b17041068d4ef02b8898c845dbbb4c"
BASE="bfc850dba1d014c6d36225b394ce124b43fa3fc5"
REPORTS={
    "lambda_compute":"evidence/ecosys-d98d148498244d3c83acdb57.json",
    "cloudformation_stack":"evidence/ecosys-3beffe658fe748e7a1bdc88c.json",
    "gateway_mock":"evidence/ecosys-d24bff1647b3419e9462db28.json",
}

class InvalidInfrastructureEvidence(ValueError):pass

def require(ok,msg):
    if not ok:raise InvalidInfrastructureEvidence(msg)

def sha(data):return hashlib.sha256(data).hexdigest()

def equal(a,b):
    return json.dumps(a,sort_keys=True,separators=(",",":"))==json.dumps(b,sort_keys=True,separators=(",",":"))

def package_hash(source):
    buf=io.BytesIO()
    with zipfile.ZipFile(buf,"w",compression=zipfile.ZIP_STORED) as z:
        info=zipfile.ZipInfo("quote_handler.py",date_time=(2026,1,1,0,0,0))
        info.create_system=3
        z.writestr(info,source)
    return sha(buf.getvalue()),base64.b64encode(hashlib.sha256(buf.getvalue()).digest()).decode()

def expected(case,run,handler):
    arn=lambda svc,kind:f"arn:aws:{svc}:{REGION}:{ACCOUNT}:{kind}{run}"
    if case=="lambda_compute":
        _,code=package_hash(handler)
        return ({"role identity":f"arn:aws:iam::{ACCOUNT}:role/{run}",
                 "function identity":arn("lambda","function:"),
                 "handler configured":"quote_handler.lambda_handler","code hash":code,
                 "function active":"Active","invoke without function error 3":True,
                 "quote result 3":{"total_cents":1175,"marker":run,"quantity":3},
                 "invoke without function error 7":True,
                 "quote result 7":{"total_cents":680,"marker":run,"quantity":7},
                 "invalid quote function error":True,"invalid quote rejected":True},
                {run+" function",run+" role"},["lambda","iam"],"compute_runtime",
                "Uploaded fixed Python handler; exact outputs and error payload observed. No IAM enforcement, AWS runtime parity or general runtime support.")
    if case=="cloudformation_stack":
        return ({"stack created":"CREATE_COMPLETE","declared resource types":["AWS::SNS::Topic","AWS::SQS::Queue"],
                 "queue created by stack":arn("sqs","")+"-queue","initial queue visibility":"30",
                 "topic created by stack":arn("sns",""),"stack queue accepts data":[run],
                 "stack updated":"UPDATE_COMPLETE","updated queue visibility":"43"},
                {run+" stack",run+" topic",run+"-queue"},["cloudformation","sns","sqs"],"infrastructure_lifecycle",
                "CloudFormation created and updated actual synthetic queue/topic; direct SDK reads and same-session stack/child absence. No rollback or all-resource-type claim.")
    require(case=="gateway_mock","unknown infrastructure case")
    return ({"api initially absent":[],"api stored":run,"root count":1,"resource path":"/quote",
             "stored mock integration":"MOCK","mock invocation status":200,
             "mock invocation body":{"status":"ready","marker":run}},
            {run+" api"},["apigateway"],"mock_runtime",
            "API Gateway TestInvokeMethod with a MOCK integration only; no deployed stage, public HTTP endpoint, authentication or Lambda integration.")

def trace_spec(case):
    # Fixed reviewed operation/phase/result tuples. Poll repetitions allowed,
    # but every listed tuple must appear and no unexpected tuple may be added.
    common={("preflight","sts","GetCallerIdentity","responded",None)}
    if case=="lambda_compute":
        good={"positive":{"iam":"CreateRole GetRole","lambda":"CreateFunction GetFunctionConfiguration Invoke"},
              "negative":{"lambda":"Invoke"},"cleanup":{"lambda":"DeleteFunction","iam":"DeleteRole"}}
        bad=[("precondition","iam","GetRole","NoSuchEntity"),("precondition","lambda","GetFunctionConfiguration","ResourceNotFoundException"),
             ("negative","lambda","Invoke","ResourceNotFoundException"),("cleanup","lambda","GetFunctionConfiguration","ResourceNotFoundException"),
             ("cleanup","iam","GetRole","NoSuchEntity")]
    elif case=="cloudformation_stack":
        good={"positive":{"cloudformation":"ValidateTemplate CreateStack DescribeStacks DescribeStackResources UpdateStack","sqs":"GetQueueUrl GetQueueAttributes SendMessage ReceiveMessage DeleteMessage","sns":"GetTopicAttributes"},
              "cleanup":{"cloudformation":"DeleteStack DescribeStacks"}}
        bad=[("precondition","cloudformation","DescribeStacks","ValidationError"),("precondition","sqs","GetQueueUrl","AWS.SimpleQueueService.NonExistentQueue"),("precondition","sns","GetTopicAttributes","NotFound"),
             ("negative","cloudformation","ValidateTemplate","ValidationError"),("cleanup","cloudformation","DescribeStacks","ValidationError"),
             ("cleanup","sns","GetTopicAttributes","NotFound"),("cleanup","sqs","GetQueueUrl","AWS.SimpleQueueService.NonExistentQueue")]
    else:
        good={"precondition":{"apigateway":"GetRestApis"},"positive":{"apigateway":"CreateRestApi GetRestApi GetResources CreateResource PutMethod PutIntegration PutMethodResponse PutIntegrationResponse GetMethod TestInvokeMethod"},
              "cleanup":{"apigateway":"GetRestApis DeleteRestApi"}}
        bad=[("negative","apigateway","GetResource","NotFoundException")]
    return common|{(phase,svc,op,"responded",None) for phase,svcs in good.items() for svc,ops in svcs.items() for op in ops.split()}|{(p,s,o,"api_error",c) for p,s,o,c in bad}

def load(root,helper_bytes):
    manifest_raw=safe.read_regular(root,"manifest.json")
    require(sha(manifest_raw)==MANIFEST_SHA256,"infrastructure manifest digest mismatch")
    m=safe.parse_json(manifest_raw)
    require(m["parentCommit"]==PARENT and m["helperBaseCommit"]==BASE and m["sdkVersion"]==SDK and m["emulatorVersion"]==VERSION,"infrastructure snapshot identity mismatch")
    require(set(m["files"])=={"isolated_lab.py","quote_handler.py",*REPORTS.values()},"infrastructure manifest file set mismatch")
    actual={p.name for p in safe.checked_directory(root/"evidence").iterdir() if p.suffix.lower()==".json"}
    require(actual=={Path(v).name for v in REPORTS.values()},"unexpected infrastructure evidence report")
    files={}
    for name,digest in m["files"].items():
        raw=safe.read_regular(root,name)
        require(sha(raw)==digest,"infrastructure archive digest mismatch: "+name)
        files[name]=raw
    workloads=[]; reports=[]
    for case,path in REPORTS.items():
        doc=safe.parse_json(files[path])
        validate(case,path,doc,files,helper_bytes)
        values,resources,services,tier,limits=expected(case,doc["run"],files["quote_handler.py"])
        ref="examples/infrastructure-lab/"+path
        workloads.append(dict(id=case,services=services,tier=tier,assertions=len(values),cleanupChecks=len(resources),report=ref,
                              evidenceKind="recorded_typed_checks_and_calls",limits=limits,
                              isolation="loopback-only network and disposable PID namespaces; not filesystem sandboxed"))
        reports.append((ref,doc))
    return workloads,reports

def validate(case,path,doc,files,helper_bytes):
    run=doc["run"]
    require(re.fullmatch(r"ecosys-[a-f0-9]{24}",run) and Path(path).stem==run,"infrastructure run identity mismatch")
    require(doc["baseCommit"]==BASE and doc["sdk"]==SDK and doc["account"]==ACCOUNT and doc["origin"]==ORIGIN and doc["region"]==REGION and doc["parity"]=="unmeasured","infrastructure account or version mismatch")
    require(doc["requestedCase"]==case and doc["result"]=="pass" and "error" not in doc,"infrastructure run did not pass")
    require(doc["sourceSha256"]==sha(helper_bytes) and doc["workloadSha256"]==sha(files["isolated_lab.py"]),"infrastructure source digest mismatch")
    require(doc["host"]["build"][0]==VERSION and doc["host"]["build"][-1]==BUILD and doc["host"]["telemetryFlag"]=="off","infrastructure emulator identity mismatch")
    require(re.fullmatch(r"[a-f0-9]{64}",doc["host"]["binarySha256"]) and re.fullmatch(r"[a-f0-9]{64}",doc["host"]["caFileSha256"]),"missing host digests")
    iso=doc["isolation"]; details=iso["details"]
    require(iso["network"]=="loopback-only Linux network namespace" and iso["process"]=="disposable PID namespace" and iso["filesystem"]=="not sandboxed","isolation scope mismatch")
    require(details["interfaces"]==["lo"] and details["mainRoutes"]==[] and type(details["innerPid"]) is int and details["innerPid"]==1 and re.fullmatch(r"net:\[\d+\]",details["netNamespace"]) and re.fullmatch(r"pid:\[\d+\]",details["pidNamespace"]),"namespace observations mismatch")
    t=doc["teardown"]
    require(t["ownedEmulatorExited"] is True and type(t["exitCode"]) is int and t["exitCode"]==0 and t["sameSessionCleanupRequiredForPass"] is True,"emulator teardown not confirmed")
    if case=="lambda_compute":
        handler=files["quote_handler.py"]
        require(doc["handlerSha256"]==sha(handler) and doc["packageSha256"]==package_hash(handler)[0],"Lambda package digest mismatch")
    checks,resources,_,_,_=expected(case,run,files["quote_handler.py"])
    require(len(doc["cases"])==1,"unexpected infrastructure case count")
    c=doc["cases"][0]
    require(c["id"]==case and c["behavior"]=="pass" and "error" not in c,"failed infrastructure case")
    require(len(c["checks"])==len(checks) and {r["name"] for r in c["checks"]}==set(checks),"infrastructure assertion set mismatch")
    for row in c["checks"]:
        require(equal(row["expected"],checks[row["name"]]) and equal(row["observed"],checks[row["name"]]),"infrastructure assertion mismatch: "+row["name"])
    require(len(c["cleanup"])==len(resources) and {r["resource"] for r in c["cleanup"]}==resources,"infrastructure cleanup scope mismatch")
    require(all(x["absence"]=="verified" and "deleteError" not in x and "verifyError" not in x for x in c["cleanup"]),"infrastructure cleanup not verified")
    trace=set()
    for row in doc["calls"]:
        code=row.get("code")
        result=row["result"]
        require(row["case"]==("preflight" if row["phase"]=="preflight" else case),"infrastructure trace case mismatch")
        require(type(row["http"]) is int and ((result=="responded" and 200<=row["http"]<300 and code is None) or (result=="api_error" and 400<=row["http"]<500 and isinstance(code,str))),"infrastructure trace status mismatch")
        trace.add((row["phase"],row["service"],row["operation"],result,code))
    require(trace==trace_spec(case),"infrastructure trace contract mismatch")
    if case=="lambda_compute":
        require(sum(x["phase"]=="positive" and x["operation"]=="Invoke" for x in doc["calls"])==2,"two successful Lambda invocations required")
    ordered_digests={
        "cloudformation_stack":"e7042dace6b891851464f9dc4895de88a6380478d8fc107bbb7f5b8d4f8527d4",
        "gateway_mock":"954608f02fc336a175707b1f08bc556cfcdca8d04a7efd3c37d767dee7bd6454",
        "lambda_compute":"dff4f853e02a695adc698ec3ab3aabac13962075f68d11f2cce4351e0f187eb6",
    }
    require(sha(json.dumps(doc["calls"],sort_keys=True,separators=(",",":")).encode())==ordered_digests[case],"infrastructure ordered trace mismatch")

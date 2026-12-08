"""Offline operation-level index over the frozen AWS ecosystem evidence snapshot."""
from collections import Counter, defaultdict
import argparse
import gzip
import hashlib
import io
import json
from pathlib import Path
import re
import sys

import verify_app_evidence as safe
import infrastructure_registry as infra
import serverless_registry as serverless
import adaptive_registry as adaptive
import domain_registry as domain
import analytics_registry as analytics

ROOT=Path(__file__).resolve().parents[1]/"examples/ecosystem"
MANIFEST_SHA256="e04d0d6c7e04d06104b34adfe37971ac51f6803fdaa9f9b3a79ccc23166d9013"
BASE="bfc850dba1d014c6d36225b394ce124b43fa3fc5"
VERSION="Version: 1.0.322"
SDK="1.44.20"
ACCOUNT="000000000000"
ORIGIN="https://127.0.0.1:9297"
FINAL="astra/evidence/ecosys-a9db38c23c5046cb9ba9a2f3.json"
ROUTE="routing/evidence/ecosys-af540767db794d73a38a1558.json"
PATTERN="astra/evidence/ecosys-7916693c16fd4ca490acf209.json"
OBSERVER="astra/evidence/ecosys-4416ea1de50c49c5886168bb.json"
NATIVE="native/native-coverage-v2.json"
STATEFUL="native/stateful-coverage.json"
CATEGORIES={
    "compute":"ec2 lambda ecs eks batch lightsail autoscaling",
    "storage":"s3 s3control s3outposts efs fsx backup glacier",
    "database":"dynamodb rds rds-data redshift neptune docdb elasticache timestream-write timestream-query",
    "network":"apigateway apigatewayv2 route53 cloudfront elbv2 elb vpc-lattice directconnect",
    "integration":"sqs sns events stepfunctions scheduler pipes mq",
    "security":"iam sts kms secretsmanager cognito-idp cognito-identity wafv2 guardduty securityhub accessanalyzer",
    "management":"ssm logs cloudwatch cloudtrail cloudformation config organizations servicecatalog",
    "ai-ml":"bedrock bedrock-runtime bedrock-agent bedrock-agent-runtime sagemaker sagemaker-runtime rekognition textract comprehend polly transcribe",
    "analytics":"athena glue emr kinesis firehose opensearch quicksight lakeformation",
    "containers":"ecr ecr-public",
}
DOMAIN={s:k for k,v in CATEGORIES.items() for s in v.split()}


# Reviewed frozen trace digests; not an automatic ingestion policy.
TRACE_DIGESTS={'astra/evidence/ecosys-30c83ba1805542b4a41c6d4f.json': '8353ae5f3294229d99abc1c87a3696ac4186bdca3c136743103c73ba1c0d6094', 'astra/evidence/ecosys-4416ea1de50c49c5886168bb.json': '720547d3e445a59224bb9b2e4d3cf71922a16ca31fbf0ff81e8a02b1d11b3647', 'astra/evidence/ecosys-7916693c16fd4ca490acf209.json': '4badee650c304dfbd71966e27abb7bdf1312a6ad622cfef73c1dc97f4ab38263', 'astra/evidence/ecosys-a9db38c23c5046cb9ba9a2f3.json': 'f12952b96827cf21cf6e4832495a84a9568cefdf3dc6059ea567072313680457', 'astra/evidence/ecosys-f60d8eceb8e34aed9aabd879.json': '654282f3397fbfb92900c1906ab1d54abf8951ec928107a30d4efa4bb3128f9f', 'routing/evidence/ecosys-6393b52ad7f047b58676ea83.json': '9b2cea4306331fe1338db39b6ecece1df3953978c3d9a65161538e6eff31d750', 'routing/evidence/ecosys-af540767db794d73a38a1558.json': '6b84a514b2a71c14d414a6fe9e907483da0ea11a46150c6db8af2d96f9b700a8', 'routing/evidence/ecosys-e6738120c0864af68d1c2dab.json': 'e90a09bebc0d13d372b41c728080c47f0f747bc51cbf590b80b16f0ee9940ebc', 'routing/evidence/ecosys-f3840a170a7f40ed8e82ce49.json': 'a6607289a47f1cba3d5518ff614f6e61382025bb17a7696cadbc63c5bfd018d5'}
NATIVE_PROBES={('ssm', 'DescribeParameters'), ('rds', 'DescribeDBInstances'), ('bedrock', 'ListFoundationModels'), ('dynamodb', 'ListTables'), ('ec2', 'DescribeVpcs'), ('sqs', 'ListQueues'), ('cloudformation', 'ListStacks'), ('ecr', 'DescribeRepositories'), ('secretsmanager', 'ListSecrets'), ('s3', 'ListBuckets'), ('lambda', 'ListFunctions'), ('stepfunctions', 'ListStateMachines'), ('logs', 'DescribeLogGroups'), ('sts', 'GetCallerIdentity'), ('apigateway', 'GetRestApis'), ('iam', 'ListRoles'), ('sns', 'ListTopics'), ('ecs', 'ListClusters'), ('events', 'ListEventBuses'), ('kms', 'ListKeys')}

class RegistryError(ValueError):
    pass

def require(ok,msg):
    if not ok:raise RegistryError(msg)

def sha(raw):return hashlib.sha256(raw).hexdigest()

def same(a,b):
    # JSON canonical equality is type-sensitive (false != 0, true != 1).
    return json.dumps(a,sort_keys=True,separators=(",",":"))==json.dumps(b,sort_keys=True,separators=(",",":"))

def load(root):
    raw=safe.read_regular(root,"manifest.json")
    require(sha(raw)==MANIFEST_SHA256,"snapshot manifest digest mismatch")
    manifest=safe.parse_json(raw)
    require(manifest["baseCommit"]==BASE and manifest["emulatorVersion"]==VERSION and manifest["sdkVersion"]==SDK,"snapshot identity mismatch")
    files={}
    for name,digest in manifest["files"].items():
        data=safe.read_regular(root,name)
        require(sha(data)==digest,"archive digest mismatch: "+name)
        files[name]=data
    # Disclose no implicit ingestion. Extra JSON reports are rejected.
    for folder in ("astra/evidence","routing/evidence","native"):
        expected={Path(n).name for n in files if str(Path(n).parent).replace("\\","/")==folder and n.endswith(".json")}
        actual={p.name for p in safe.checked_directory(root/folder).iterdir() if p.suffix.lower()==".json"}
        require(actual==expected,"unlisted or missing report in "+folder)
    with gzip.GzipFile(fileobj=io.BytesIO(files["astra/registry/models.json.gz"])) as stream:
        model_raw=stream.read(8*1024*1024+1)
    require(len(model_raw)<=8*1024*1024,"inventory exceeds decompression budget")
    model=safe.parse_json(model_raw)
    require(model["schemaVersion"]=="1.0.0" and model["botocore"]==SDK,"inventory version mismatch")
    services={}
    for row in model["services"]:
        name=row["id"];ops=row["operations"]
        require(name not in services and re.fullmatch(r"[a-z0-9-]+",name),"invalid or duplicate service")
        require(isinstance(ops,list) and len(ops)==len(set(ops)) and ops==sorted(ops),"invalid operation inventory: "+name)
        require(re.fullmatch(r"[0-9a-f]{64}",row["modelSha256"]),"invalid model hash")
        services[name]=row
    require(len(services)==456 and sum(len(x["operations"]) for x in services.values())==20786,"inventory count mismatch")
    docs={n:safe.parse_json(d) for n,d in files.items() if n.endswith(".json")}
    sources={sha(d):n for n,d in files.items() if n.endswith(".py")}
    for name,report in docs.items():
        require(report["sourceSha256"] in sources,"unmatched source: "+name)
        for key in ("workloadSha256","diagnosticSha256","observerSha256"):
            if key in report:require(report[key] in sources,"unmatched auxiliary source: "+name)
        if name.startswith(("astra/","routing/")):
            require(report["baseCommit"]==BASE and report["sdk"]==SDK and report["origin"]==ORIGIN and report["parity"]=="unmeasured","run identity mismatch: "+name)
            require(Path(name).stem==report["run"],"run filename mismatch")
            require(report["result"] in ("pass","review","blocked"),"unknown run verdict")
            if report["result"]!="blocked":
                require(report["account"]==ACCOUNT,"unverified account")
            if "host" in report:require(report["host"]["build"][0]==VERSION,"emulator version mismatch")
        else:
            require(report["account"]==ACCOUNT and report["endpoint"]==ORIGIN and report["sdkVersion"]==SDK and report["emulatorVersion"]==VERSION,"native report identity mismatch")
    return services,docs,files

def check_case(report,case_id,expected,resources):
    rows=[c for c in report["cases"] if c["id"]==case_id]
    require(len(rows)==1,"missing or duplicate case: "+case_id)
    c=rows[0]
    require(c["behavior"]=="pass" and "error" not in c,"case did not pass: "+case_id)
    checks=c["checks"]
    require(len(checks)==len(expected) and {r["name"] for r in checks}==set(expected),"assertion set mismatch: "+case_id)
    for row in checks:
        require(same(row["expected"],expected[row["name"]]) and same(row["observed"],expected[row["name"]]),"assertion mismatch: "+row["name"])
    cleanup=c["cleanup"]
    require(len(cleanup)==len(resources) and {x["resource"] for x in cleanup}==set(resources),"cleanup scope mismatch: "+case_id)
    require(all(x["absence"]=="verified" and "deleteError" not in x and "verifyError" not in x for x in cleanup),"cleanup failure: "+case_id)
    return len(checks),len(cleanup)

def verified_workloads(docs,files):
    final=docs[FINAL];run=final["run"]
    for name in (FINAL,"astra/evidence/ecosys-f60d8eceb8e34aed9aabd879.json"):
        require(sha(json.dumps(docs[name]["probes"],sort_keys=True,separators=(",",":")).encode())=="b44caef11a861f8a20352bbbba6d8a6dcc09ff4727c344764ca07dfc512ee024","frozen Astra probe summary mismatch")
    require(final["result"]=="pass","Astra final run did not pass")
    require(len(final["cases"])==4,"unexpected Astra final cases")
    queue=f"arn:aws:sqs:us-east-1:{ACCOUNT}:{run}"
    topic=f"arn:aws:sns:us-east-1:{ACCOUNT}:{run}"
    bus=f"arn:aws:events:us-east-1:{ACCOUNT}:event-bus/{run}"
    sub=[x["resource"] for c in final["cases"] if c["id"]=="topic_delivery" for x in c["cleanup"] if re.fullmatch(re.escape(topic)+":[0-9a-f-]{36}",x["resource"])]
    require(len(sub)==1,"subscription identity mismatch")
    # Corroborating read-only observer binds both original report hashes.
    observer=docs[OBSERVER];require(observer["result"]=="pass","cleanup observer did not pass")
    require(len(observer["observations"])==2 and {x["run"] for x in observer["observations"]}=={"ecosys-f60d8eceb8e34aed9aabd879","ecosys-a9db38c23c5046cb9ba9a2f3"},"observer coverage mismatch")
    for o in observer["observations"]:
        path="astra/evidence/"+o["run"]+".json"
        require(path in files and o["reportSha256"]==sha(files[path]),"observer report hash mismatch")
        require(len(o["checks"])==6 and all(x["absence"]=="verified" for x in o["checks"]),"observer cleanup incomplete")
        require({(x["service"],x["operation"]) for x in o["checks"]}=={("ssm","GetParameter"),("logs","DescribeLogStreams"),("events","DescribeEventBus"),("sns","GetSubscriptionAttributes"),("sns","GetTopicAttributes"),("sqs","GetQueueUrl")},"observer scope mismatch")
    require(run in {x["run"] for x in observer["observations"]},"final run missing independent cleanup")
    specs=[
        ("parameter",["ssm"],"stateful",{"rejection preserved revision":["draft",1],"published revision":["approved",2]},["/"+run+"/revision"],"Synthetic String revisions; not SecureString or IAM."),
        ("audit_log",["logs"],"stateful",{"one accepted event":[run]},["/"+run],"Synthetic log persistence; not delivery latency or retention fidelity."),
        ("event_bus",["events"],"stateful",{"bus identity":bus,"pattern approved":True,"pattern draft":False},[run],"Pattern evaluation with Z timestamps; +00:00 rejected in diagnostic."),
        ("topic_delivery",["sns","sqs"],"cross_service",{"queue identity":queue,"topic identity":topic,"only published marker in observation window":[run]},[run,topic,sub[0]],"Bounded delivery observation, not exactly-once or IAM enforcement."),
    ]
    rows=[]
    for case,services,tier,checks,resources,limits in specs:
        a,c=check_case(final,case,checks,resources)
        rows.append(dict(id=case,services=services,tier=tier,assertions=a,cleanupChecks=c,report=FINAL,cleanupObserver=OBSERVER,limits=limits))
    route=docs[ROUTE];run=route["run"]
    require(route["result"]=="pass" and len(route["cases"])==1,"routing report did not pass")
    queue=f"arn:aws:sqs:us-east-1:{ACCOUNT}:{run}"
    bus=f"arn:aws:events:us-east-1:{ACCOUNT}:event-bus/{run}"
    rule=f"arn:aws:events:us-east-1:{ACCOUNT}:rule/{run}/approved-only"
    checks={"queue identity":queue,"bus identity":bus,"rule identity":rule,
        "stored pattern":{"source":["mission.routing"],"detail-type":["Review"],"detail":{"decision":["approved"]}},
        "target registration accepted":0,"target persisted":[["synthetic-queue",queue]],
        "event accepted draft":0,"event accepted approved":0,
        "only approved event delivered in bounded window":[["mission.routing","Review",run+"-approved","approved"]]}
    a,c=check_case(route,"routing",checks,[run+" "+s for s in ("target","rule","bus","queue")])
    rows.append(dict(id="eventbridge_routing",services=["events","sqs"],tier="cross_service",assertions=a,cleanupChecks=c,report=ROUTE,limits="Approved-only delivery within five receive calls; no IAM enforcement or exactly-once guarantee."))
    # Native prototype reports contain boolean checks, not operation traces.
    native=docs[STATEFUL]
    expected={"configuration-lifecycle":("ssm",{"read_original","duplicate_rejected","update_persisted"},"stateful"),
        "observability-roundtrip":("logs",{"log_persisted","missing_stream_rejected"},"stateful"),
        "event-bus-acknowledgement":("events",{"bus_persisted","event_accepted"},"stateful"),
        "workflow-execution":("stepfunctions",{"definition_persisted","accepted_execution","rejected_execution"},"workflow_runtime")}
    require(len(native["cases"])==4 and {x["case"] for x in native["cases"]}==set(expected),"native case set mismatch")
    for c in native["cases"]:
        service,keys,tier=expected[c["case"]]
        require(c["service"]==service and c["status"]=="PASS" and c["cleanup"]=="verified_absent" and set(c) <= {"case","service","resourceName","checks","cleanup","status","note"},"native case failed")
        require(set(c["checks"])==keys and all(x is True for x in c["checks"].values()),"native check set mismatch")
        rows.append(dict(id=c["case"],services=[service],tier=tier,assertions=len(keys),cleanupChecks=1,report=STATEFUL,evidenceKind="recorded_boolean_checks",limits=c.get("note","Synthetic lifecycle; no raw per-operation call trace.")))
    return rows

def build(root=ROOT):
    services,docs,files=load(root)
    workloads=verified_workloads(docs,files)
    observations=defaultdict(list)
    review_observations=defaultdict(list)
    histories=[]
    def record(service,op,status,http,report,phase,code=None,review=None):
        require(service in services and op in services[service]["operations"],"unmodeled observed operation: "+service+"."+op)
        require(status in ("responded","api_error","unsupported","client_or_transport_failure"),"unknown call status")
        if status=="responded":
            require(type(http) is int and 200<=http<300 and code is None,"invalid successful HTTP observation")
        elif status in ("api_error","unsupported"):
            require(type(http) is int and 400<=http<600 and isinstance(code,str) and bool(code),"invalid error observation")
        row=dict(report=report,phase=phase,status=status,httpStatus=http,errorCode=code)
        if review is not None:
            row.update(workloadOutcome=review["outcome"],runServiceExecution=review["serviceExecution"],runCleanupOutcome=review["cleanup"],runBusinessInvariant=review.get("businessInvariant","NOT_ESTABLISHED"),promotionEligible=False)
            review_observations[(service,op)].append(row)
        else:observations[(service,op)].append(row)
    for name,doc in sorted(docs.items()):
        if name.startswith(("astra/","routing/")):
            require(name in TRACE_DIGESTS and sha(json.dumps(doc["calls"],sort_keys=True,separators=(",",":")).encode())==TRACE_DIGESTS[name],"frozen trace mismatch: "+name)
            histories.append(dict(report=name,run=doc["run"],status=doc["result"],cases=[dict(id=c["id"],status=c["behavior"]) for c in doc["cases"]]))
            # The inline URL diagnostic lacks an independently preserved diagnostic
            # script. Keep its report visible, but do not promote its calls.
            if "observedQueueUrl" in doc:continue
            for call in doc["calls"]:
                if call["result"]=="responded" and doc.get("account")!=ACCOUNT:
                    require(False,"response without local identity")
                record(call["service"],call["operation"],call["result"],call.get("http"),name,call["phase"],call.get("code"))
    native=docs[NATIVE]
    require(native["modeledServiceCount"]==len(services) and set(native["modeledServiceIds"])==set(services),"native SDK inventory mismatch")
    require(len(native["results"])==native["totalProbes"]==20 and {(x["service"],x["operation"]) for x in native["results"]}==NATIVE_PROBES,"native probe count or identity mismatch")
    require(native["successfulProbes"]==sum(x["status"]=="responded" for x in native["results"]),"native success count mismatch")
    for row in native["results"]:
        status={"not_implemented":"unsupported","error":"client_or_transport_failure"}.get(row["status"],row["status"])
        record(row["service"],row["operation"],status,row.get("httpStatus"),NATIVE,"read_only",row.get("errorCode"))
    pattern=docs[PATTERN]
    require(pattern["result"]=="review" and len(pattern["samples"])==8,"timestamp diagnostic missing")
    stamps=("2026-12-08T09:00:00.123456+00:00","2026-12-08T09:00:00.123456Z","2026-12-08T09:00:00Z","2026-12-08T09:00:00+00:00")
    required={(stamp,decision) for stamp in stamps for decision in ("approved","draft")}
    require({(x["time"],x["decision"]) for x in pattern["samples"]}==required,"timestamp input matrix changed")
    for x in pattern["samples"]:
        expect=x["decision"]=="approved"
        require(x["expected"] is expect,"timestamp decision mismatch")
        if x["time"].endswith("Z"):
            require(x.get("result") is expect and "code" not in x,"timestamp observations changed")
        else:
            require(x.get("code")=="ValidationException" and "Invalid time" in x.get("reason","") and "result" not in x,"timestamp observations changed")
    cleanup=docs["routing/evidence/ecosys-f3840a170a7f40ed8e82ce49.json"]
    blocked="routing/evidence/"+cleanup["originalRun"]+".json"
    require(cleanup["result"]=="pass" and cleanup["absence"]=="verified" and cleanup["originalReportSha256"]==sha(files[blocked]),"blocked routing cleanup not corroborated")
    caveats=[dict(service="events",operation="TestEventPattern",status="input_subset_limitation",report=PATTERN,
                 detail="Four UTC Z inputs matched expected decisions; four equivalent +00:00 inputs returned ValidationException. AWS parity not tested."),
             dict(service="sqs",operation="CreateQueue",status="client_assumption_corrected",report=blocked,
                  detail="Queue URL can be AWS-shaped; actual SDK HTTPS destination remained pinned to local emulator. Original queue cleanup subsequently verified.")]
    more,reports=infra.load(root.parent/"infrastructure-lab",files["astra/tools/native_contracts.py"])
    workloads.extend(more)
    for ref,doc in reports:
        histories.append(dict(report=ref,run=doc["run"],status=doc["result"],cases=[dict(id=c["id"],status=c["behavior"]) for c in doc["cases"]]))
        for call in doc["calls"]:
            record(call["service"],call["operation"],call["result"],call.get("http"),ref,call["phase"],call.get("code"))
    workload,attempts,limitations=serverless.load(root.parent/"serverless-lab",files["astra/tools/native_contracts.py"],safe.read_regular(root.parent/"infrastructure-lab","isolated_lab.py"))
    workloads.append(workload)
    caveats.extend(limitations)
    for ref,doc in attempts:
        histories.append(dict(report=ref,run=doc["run"],status=doc["result"],
            cases=[dict(id=c["id"],status=c["behavior"],error=c.get("error"),failedCheck=c.get("failedCheck"),cleanup=c["cleanup"]) for c in doc["cases"]],
            functionFailure=doc.get("functionFailure"),executionResults=doc.get("executionResults"),teardown=doc["teardown"]))
        # Index REVIEW call attempts separately. HTTP success is not a
        # successful business execution. Never count these as positive proof.
        review=None
        if doc["result"]!="pass":
            c=doc["cases"][0]
            execution="UNVERIFIED"
            if doc.get("functionFailure"):execution="FUNCTION_ERROR_RECORDED"
            elif doc.get("executionResults"):execution="WORKFLOW_FAILURE_RECORDED"
            elif c["behavior"]=="pass":execution="SCOPED_BEHAVIOR_PASSED"
            review={"outcome":"REVIEW","serviceExecution":execution,
                    "cleanup":"VERIFIED_SCOPED" if c["cleanup"] and all(x["absence"]=="verified" and "deleteError" not in x for x in c["cleanup"]) else "INCOMPLETE"}
        for call in doc["calls"]:
            record(call["service"],call["operation"],call["result"],call.get("http"),ref,call["phase"],call.get("code"),review)
    adapter,doc=adaptive.load(root.parent/"adaptive-lab",files["astra/tools/native_contracts.py"],
        safe.read_regular(root.parent/"infrastructure-lab","isolated_lab.py"),
        safe.read_regular(root.parent/"serverless-lab","orchestration_lab.py"),
        safe.read_regular(root.parent/"serverless-lab","compute_handler.py"))
    workloads.append(adapter)
    histories.append(dict(report=adaptive.REF,run=doc["run"],status=doc["result"],cases=[dict(id=c["id"],status=c["behavior"]) for c in doc["cases"]],architecture=doc["architecture"],teardown=doc["teardown"]))
    for call in doc["calls"]:
        record(call["service"],call["operation"],call["result"],call.get("http"),adaptive.REF,call["phase"],call.get("code"))
    additional,reports,limits=domain.load(root.parent/"domain-lab",files["astra/tools/native_contracts.py"],safe.read_regular(root.parent/"infrastructure-lab","isolated_lab.py"))
    workloads.extend(additional)
    caveats.extend(limits)
    for ref,doc in reports:
        c=doc["cases"][0]
        histories.append(dict(report=ref,run=doc["run"],status=doc["result"],cases=[dict(id=c["id"],status=c["behavior"],cleanup=c["cleanup"])],keyClosure=doc.get("keyClosure"),teardown=doc["teardown"]))
        review=None if doc["result"]=="pass" else dict(outcome="REVIEW",serviceExecution="SCOPED_BEHAVIOR_PASSED",cleanup="KEY_PENDING_DELETION",businessInvariant="SCOPED_BEHAVIOR_PASSED")
        for call in doc["calls"]:
            record(call["service"],call["operation"],call["result"],call.get("http"),ref,call["phase"],call.get("code"),review)
    additional,reports,limits=analytics.load(root.parent/"analytics-lab",files["astra/tools/native_contracts.py"],safe.read_regular(root.parent/"infrastructure-lab","isolated_lab.py"))
    workloads.extend(additional)
    caveats.extend(limits)
    for ref,doc in reports:
        histories.append(dict(report=ref,run=doc["run"],status=doc["result"],
            cases=[dict(id=c["id"],status=c["behavior"],cleanup=c["cleanup"]) for c in doc["cases"]],
            error=doc.get("error"),queryFailure=doc.get("queryFailure"),architecture=doc.get("architecture"),teardown=doc["teardown"]))
        if doc["result"]=="blocked":continue
        review=None if doc["result"]=="pass" else dict(outcome="REVIEW",serviceExecution="QUERY_SUBMISSION_FAILED",cleanup="VERIFIED_SCOPED",businessInvariant="NOT_ESTABLISHED")
        for call in doc["calls"]:
            record(call["service"],call["operation"],call["result"],call.get("http"),ref,call["phase"],call.get("code"),review)
    return dict(services=services,observations=observations,reviewObservations=review_observations,workloads=workloads,history=histories,caveats=caveats)

def operation(reg,service,op):
    require(service in reg["services"],"unknown modeled service: "+service)
    require(op in reg["services"][service]["operations"],"unknown modeled operation: "+op)
    rows=reg["observations"].get((service,op),[])
    review=reg["reviewObservations"].get((service,op),[])
    counts=Counter(x["status"] for x in rows)
    responded=counts["responded"]>0
    status=("mixed_observations" if responded and len(counts)>1 else "observed_response" if responded
            else "observed_non_success" if rows else "observed_in_review" if review else "modeled_unprobed")
    return dict(operation=op,status=status,counts=dict(counts),observations=rows,reviewCounts=dict(Counter(x["status"] for x in review)),reviewObservations=review,
                scope="API transport outcomes only; inspect scoped workload evidence for business behavior.",
                caveats=[x for x in reg["caveats"] if x["service"]==service and x["operation"]==op],
                productionParity="UNVERIFIED")

def service_row(reg,service,include_operations=True):
    require(service in reg["services"],"unknown modeled service: "+service)
    model=reg["services"][service]
    observed=[operation(reg,service,op) for op in model["operations"] if (service,op) in reg["observations"] or (service,op) in reg["reviewObservations"]]
    row=dict(id=service,name=model["name"],apiVersion=model["apiVersion"],modelSha256=model["modelSha256"],
        domain=DOMAIN.get(service,"uncategorized"),modeledOperations=len(model["operations"]),
        observedOperations=len(observed),operationsWithResponse=sum(x["counts"].get("responded",0)>0 for x in observed),
        operationsWithReviewAttempts=sum(bool(x["reviewObservations"]) for x in observed),
        unprobedOperations=len(model["operations"])-len(observed),
        workloads=[x["id"] for x in reg["workloads"] if service in x["services"]],
        productionParity="UNVERIFIED")
    if include_operations:row.update(modeledOperationNames=model["operations"],observed=observed,unlistedOperationStatus="modeled_unprobed")
    return row

def summary(reg):
    total=sum(len(s["operations"]) for s in reg["services"].values())
    keys=reg["observations"]
    review=reg["reviewObservations"]
    attempted=set(keys)|set(review)
    responded={key for key,rows in keys.items() if any(r["status"]=="responded" for r in rows)}
    return dict(schemaVersion=6,snapshotManifests={"ecosystem":MANIFEST_SHA256,"infrastructure":infra.MANIFEST_SHA256,"serverless":serverless.MANIFEST_SHA256,"adaptive":adaptive.MANIFEST_SHA256,"domain":domain.MANIFEST_SHA256,"analytics":analytics.MANIFEST_SHA256},emulatorVersion=VERSION,sdkVersion=SDK,modeledServices=len(reg["services"]),
        modeledOperations=total,operationsWithRecordedCalls=len(attempted),operationsWithPrimaryTrace=len(keys),operationsWithResponse=len(responded),
        operationsWithReviewAttempts=len(review),reviewCallRecords=sum(len(x) for x in review.values()),
        servicesWithResponse=len({s for s,_ in responded}),unprobedOperations=total-len(attempted),
        recordedWorkloads=len(reg["workloads"]),workloadsByTier=dict(Counter(x["tier"] for x in reg["workloads"])),
        assertions=sum(x["assertions"] for x in reg["workloads"]),cleanupChecks=sum(x["cleanupChecks"] for x in reg["workloads"]),
        rawRunHistory=reg["history"],caveats=reg["caveats"],scope="historical recorded operation observations and scoped workload consistency; not authenticated execution or service-wide support",
        executionAuthenticity="UNVERIFIED",productionParity="UNVERIFIED")

def discover(reg,service=None,query="",offset=0,limit=50):
    require(type(offset) is int and offset>=0 and type(limit) is int and 1<=limit<=100,"invalid pagination")
    require(isinstance(query,str) and len(query)<=128,"invalid search query")
    q=query.casefold()
    if service is None:
        keys=[k for k in sorted(reg["services"]) if q in k.casefold() or q in reg["services"][k]["name"].casefold()]
        rows=[service_row(reg,k,False) for k in keys[offset:offset+limit]]
    else:
        require(service in reg["services"],"unknown modeled service: "+service)
        keys=[k for k in reg["services"][service]["operations"] if q in k.casefold()]
        rows=[]
        for key in keys[offset:offset+limit]:
            op=operation(reg,service,key)
            rows.append(dict(operation=key,status=op["status"],counts=op["counts"],reviewCounts=op["reviewCounts"]))
    return dict(service=service,query=query,offset=offset,limit=limit,totalMatches=len(keys),
                nextOffset=offset+len(rows) if offset+len(rows)<len(keys) else None,
                results=rows,productionParity="UNVERIFIED")

def main():
    p=argparse.ArgumentParser(description=__doc__)
    subs=p.add_subparsers(dest="command",required=True)
    for cmd in ("summary","catalog","workloads"):subs.add_parser(cmd)
    d=subs.add_parser("discover");d.add_argument("--service");d.add_argument("--query",default="");d.add_argument("--offset",type=int,default=0);d.add_argument("--limit",type=int,default=50)
    s=subs.add_parser("service");s.add_argument("id")
    o=subs.add_parser("operation");o.add_argument("id");o.add_argument("name")
    args=p.parse_args()
    try:
        reg=build()
        if args.command=="summary":result=summary(reg)
        elif args.command=="catalog":result=dict(summary=summary(reg),services=[service_row(reg,k,False) for k in sorted(reg["services"])])
        elif args.command=="workloads":result=dict(workloads=reg["workloads"],productionParity="UNVERIFIED")
        elif args.command=="discover":result=discover(reg,args.service,args.query,args.offset,args.limit)
        elif args.command=="service":result=service_row(reg,args.id)
        else:result=operation(reg,args.id,args.name)
    except (OSError,ValueError,TypeError,KeyError,AttributeError,RuntimeError) as exc:
        print(json.dumps(dict(status="FAIL",error=str(exc))));return 1
    print(json.dumps(result,indent=2,ensure_ascii=True));return 0

if __name__=="__main__":
    sys.exit(main())

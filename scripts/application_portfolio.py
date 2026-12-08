"""Business-level portfolio of reviewed synthetic applications; read-only."""
import copy,hashlib,json
from pathlib import Path
import verify_app_evidence as safe
import architecture_planner as planner
ROOT=Path(__file__).resolve().parents[1]
LIMITS={"executionAuthority":"NONE","repairAuthority":"NONE","currentHealth":"NOT_CHECKED",
        "executionAuthenticity":"UNVERIFIED","productionParity":"UNVERIFIED"}
REQUIREMENTS={
 "shipment_state_progression":"Three serial shipment transitions finish DELIVERED.",
 "shipment_duplicate_stale_rejection":"Tested duplicate and stale shipment events do not regress state or add a delivery.",
 "tenant_document_readback":"Two synthetic tenants retrieve their exact document bytes.",
 "tenant_scoped_index":"Application-level document index is tenant-scoped.",
 "unknown_tenant_no_document":"Unknown synthetic tenant retrieves no document in the tested fixture.",
 "worker_exit_after_commit":"Controlled worker exit after durable effect and before acknowledgement.",
 "forced_retry_idempotency":"Explicit visibility reset and retry of the same message preserve one effect.",
 "order_input_validation":"Invalid synthetic order is rejected without a storage change.",
 "conditional_order_persistence":"Two sequential accepted orders persist exact quantities and totals.",
 "duplicate_order_rejection":"Duplicate order ID rejected and original state retained.",
 "order_table_lifecycle":"CloudFormation provisions and removes the tested table.",
 "gateway_test_invocation":"API Gateway TestInvokeMethod invokes the Lambda handler.",
 "stream_sales_aggregation":"Five sequential events produce four unique sales and exact regional totals.",
 "identical_sales_replay":"Identical duplicate and repeated batch retain the same sales.",
 "local_sql_rollback":"Tested invalid batch leaves prior SQLite rows unchanged.",
 "catalog_schema_readback":"Glue metadata and S3 CSV schema/location match.",
 "concurrent_execution":"Overlapping competing writers with verified durable effects.",
 "iam_authorization":"Independent allow/deny under distinct scoped AWS identities.",
 "natural_redelivery":"Retry through natural queue visibility expiry, not explicit reset.",
 "deployed_http_route":"Actual deployed HTTP stage invocation.",
 "native_relational_transaction":"Actual RDS/native relational transaction, not host SQLite.",
 "native_athena_query":"Athena executes SQL over S3 and returns exact results.",
 "distributed_atomicity":"Atomic cross-service business effect under partial failure.",
 "automatic_repair":"Live diagnosis-driven authorized repair and independent verification.",
}
GAPS={
 "concurrent_execution":"Exercise truly overlapping clients, contention, final state and failure outcomes.",
 "iam_authorization":"Use distinct scoped principals, allow/deny controls and independent no-side-effect checks.",
 "natural_redelivery":"Wait for natural visibility expiry and observe the same message and durable effect.",
 "deployed_http_route":"Invoke a deployed stage via HTTP; test positive and negative responses and cleanup.",
 "native_relational_transaction":"Prove actual relational runtime commit/rollback and independent readback.",
 "native_athena_query":"Resolve recorded Athena SerializationException, then verify exact query results.",
 "distributed_atomicity":"Inject failures at each service boundary; verify recovery and atomic business invariants.",
 "automatic_repair":"No live diagnostic-driven repair evidence; require separately approved new validation.",
}
BENCH={
 "shipment-tracking":("logistics-final.json","a79b8841be993faa039b2b9826ab6cb481d01b204e208e20d4a390ea21f9c14a","logistics"),
 "tenant-documents":("saas-documents-final.json","fdb8600276db8ef4a963eb5c919e6271b03b15bd2c29376393b8b97c85703bd8","saas-documents"),
 "worker-recovery":("crash-after-commit.json","05f597a545e202608200730bf3b34c9dcc142b9dd72d5ee5769f84948bc4b7e3","crash-after-commit"),
}
CROSS={
 "order-intake":("host_order_adapter","examples/adaptive-lab/evidence/ecosys-07c409cf06ef4847bd71f0c2.json","0363f87e34cc2b039719e7a013cd70f93879200984174956012ae59f2652f43b"),
 "sales-analytics":("host_analytics","examples/analytics-lab/evidence/ecosys-0bfc1922cf8044c3b4da6898.json","fea977c18d3ea0f9e3d529fadea578da7289d55ba81bc5583b4e2bf95d56f8df"),
}
# Explicit links to exact assertion names, never inferred from API counts.
PROFILES={
 "shipment-tracking":{
 "title":"Shipment tracking","domain":"Logistics","services":["sqs","dynamodb"],"mode":"trusted_host_sdk",
 "claims":{"shipment_state_progression":["state","sequence","transitions","deliveries"],
 "shipment_duplicate_stale_rejection":["state","sequence","transitions","deliveries"]},
 "limits":"Serial adversarial events only. Immediate receive is not queue-wide absence; no concurrent critical-section proof.",
 "nextRequirements":["concurrent_execution","natural_redelivery","iam_authorization"]},
 "tenant-documents":{
 "title":"Tenant document storage","domain":"SaaS","services":["s3","dynamodb"],"mode":"trusted_host_sdk",
 "claims":{"tenant_document_readback":["tenant-a-read","tenant-a-sha256","tenant-b-read","tenant-b-sha256"],
 "tenant_scoped_index":["tenant-a-index","tenant-b-index","unscoped-index"],
 "unknown_tenant_no_document":["unknown-tenant-read"]},
 "limits":"Two synthetic tenants; application scoping, not authentication or IAM enforcement. Defective index leaks a document.",
 "nextRequirements":["iam_authorization","concurrent_execution"]},
 "worker-recovery":{
 "title":"Crash-after-commit worker recovery","domain":"Reliability","services":["sqs","dynamodb"],"mode":"trusted_host_sdk",
 "claims":{"worker_exit_after_commit":["initial-effect","crash-exit","effect-after-crash"],
 "forced_retry_idempotency":["retry-exit","same-message","same-body","effect-after-retry"]},
 "limits":"Controlled exit 73 and deliberate visibility reset; no natural redelivery, queue-wide absence, or universal exactly-once guarantee.",
 "nextRequirements":["natural_redelivery","concurrent_execution","distributed_atomicity"]},
 "order-intake":{
 "title":"Order intake","domain":"Commerce","services":["apigateway","lambda","dynamodb","cloudformation","iam"],"mode":"trusted_host_coordinator",
 "claims":{"order_input_validation":["handler rejection payload","invalid rejected by handler","invalid no effect complete","invalid no effect"],
 "conditional_order_persistence":["first order committed","first exact state complete","first exact state","second order committed","final exact state complete","final exact state"],
 "duplicate_order_rejection":["duplicate rejected by storage","duplicate preserved original complete","duplicate preserved original"],
 "order_table_lifecycle":["stack ready","stack table identity","table active"],
 "gateway_test_invocation":["gateway proxy configured","handler accepted order-1 2","handler business result order-1 2"]},
 "limits":"Host writes storage outside Lambda; TestInvokeMethod only, not deployed HTTP or IAM enforcement. Sequential orders only.",
 "nextRequirements":["deployed_http_route","concurrent_execution","iam_authorization","distributed_atomicity"]},
 "sales-analytics":{
 "title":"Streaming sales analytics","domain":"Analytics","services":["kinesis","s3","glue"],"mode":"trusted_host_coordinator",
 "claims":{"stream_sales_aggregation":["stream payloads exact","durable unique sales","SQL grouped totals","published analytics exact"],
 "identical_sales_replay":["durable unique sales","replay unchanged"],
 "local_sql_rollback":["invalid batch rejected","transaction rollback exact"],
 "catalog_schema_readback":["lake bytes exact","catalog database","catalog source location","catalog source schema","CSV header matches catalog"]},
 "limits":"Local SQLite, not native Athena/RDS/Glue ETL. Identical duplicate only. Historical rollback test does not isolate which insert failed; no crash or distributed atomicity proof.",
 "nextRequirements":["native_athena_query","native_relational_transaction","distributed_atomicity","automatic_repair"]},
}
def need(ok,msg):
    if not ok:raise ValueError(msg)
def sha(b):return hashlib.sha256(b).hexdigest()
def canon(x):return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False).encode()
def read_pinned(path,digest):
    raw=safe.read_regular(ROOT,path)
    need(sha(raw)==digest,"portfolio report digest mismatch: "+path)
    return safe.parse_json(raw)

def build(reg):
    evidence_dir=ROOT/"examples/app-benchmark/evidence"
    benchmark=safe.verify_bundle(ROOT,evidence_dir)
    need(benchmark["status"]=="PASS","benchmark verification failed")
    stats={r["scenario"]:r for r in benchmark["scenarios"]}
    need(len(stats)==3,"benchmark scenario inventory")
    by_id={w["id"]:w for w in reg["workloads"]}
    need(len(by_id)==len(reg["workloads"]),"duplicate workload IDs")
    records={}
    for id,p in PROFILES.items():
        if id in BENCH:
            filename,digest,scenario=BENCH[id]
            path="examples/app-benchmark/evidence/"+filename
            d=read_pinned(path,digest)
            c=d if scenario=="crash-after-commit" else d["cases"][0]
            checks={r["id"]:r["observed"] for r in c["positive"]["assertions"]}
            defects=[{"assertion":r["id"],"expected":r["expected"],"observed":r["observed"]} for r in c["negative"]["assertions"] if r["passed"] is False]
            s=stats[scenario]
            need(len(checks)==s["positiveAssertions"] and len(defects)==s["detectedViolations"],"benchmark counts")
            row={"run":d["runId"],"report":path,"reportSha256":digest,"positiveAssertions":s["positiveAssertions"],
                 "cleanupChecks":s["cleanupChecks"],"detectedDefectViolations":len(defects),
                 "defectCounterexamples":defects,"negativeControlKind":"known_bad_application_mutation",
                 "sourceScope":d["isolation"],"emulatorVersion":d["emulatorVersion"],"sdk":d["sdk"]}
        else:
            workload,path,digest=CROSS[id]
            w=by_id[workload]
            need(sha(canon(w))==planner.WORKLOAD_DIGESTS[workload],"portfolio workload binding mismatch")
            d=read_pinned(path,digest);c=d["cases"][0]
            checks={r["name"]:r["observed"] for r in c["checks"]}
            need(len(checks)==w["assertions"] and len(c["cleanup"])==w["cleanupChecks"],"cross-service counts")
            neg=("duplicate rejected by storage","invalid rejected by handler") if id=="order-intake" else ("invalid batch rejected","transaction rollback exact")
            row={"run":d["run"],"report":path,"reportSha256":digest,"positiveAssertions":w["assertions"],
                 "cleanupChecks":w["cleanupChecks"],"detectedDefectViolations":None,"defectCounterexamples":[],
                 "negativeControlKind":"negative_input_or_replay_assertions",
                 "negativeControlObservations":{k:checks[k] for k in neg},"sourceScope":w["isolation"],
                 "emulatorVersion":d["host"]["build"][0],"sdk":{"boto3":d["sdk"],"botocore":d["sdk"]}}
        bindings={claim:{k:checks[k] for k in keys} for claim,keys in p["claims"].items()}
        records[id]={**copy.deepcopy(p),**row,"id":id,"claimEvidence":bindings,"historicalConsistency":"PASS",**LIMITS}
    return records

def catalog(records):
    return {"schemaVersion":1,"applications":[{k:copy.deepcopy(p[k]) for k in ("id","title","domain","services","mode","claims","limits","nextRequirements","report","reportSha256","positiveAssertions","cleanupChecks","detectedDefectViolations")} for p in records.values()],
        "requirements":dict(REQUIREMENTS),"hostAllowedDefault":False,
        "scope":"Historical fit to one reviewed synthetic application; no implicit composition.",**LIMITS}

def evidence(records,application_id):
    need(type(application_id) is str and application_id in records,"unknown application ID; inspect application_catalog")
    return copy.deepcopy(records[application_id])

def assess(records,requirements,allow_host=False,target="local",application_id=None):
    need(type(requirements) is str and 1<=len(requirements)<=512,"requirements must be a comma-separated string of 1-512 characters")
    wanted=[x.strip() for x in requirements.split(",")]
    need(1<=len(wanted)<=8 and len(wanted)==len(set(wanted)) and all(x in REQUIREMENTS for x in wanted),"one to eight unique catalog requirement IDs required")
    need(type(allow_host) is bool,"allow_host must be boolean")
    need(type(target) is str and target in ("local","production"),"target must be local or production")
    if application_id is not None:evidence(records,application_id)
    candidates=[]
    for id,p in records.items():
        if application_id is not None and application_id!=id:continue
        matched=[k for k in wanted if k in p["claims"]]
        missing=[k for k in wanted if k not in p["claims"]]
        candidates.append({"id":id,"title":p["title"],"mode":p["mode"],"matched":matched,"missing":missing,
            "status":"PARTIAL_MATCH" if missing else "RECORDED_LOCAL_FIT" if allow_host else "REQUIRES_HOST_APPROVAL",
            "evidence":{k:copy.deepcopy(p[k]) for k in ("report","reportSha256","limits","positiveAssertions","cleanupChecks")},
            "nextTests":[{"requirement":k,"test":GAPS.get(k,"Exercise this business invariant in this exact application; do not compose independent historical reports.")} for k in missing]})
    candidates.sort(key=lambda x:(len(x["missing"]),x["id"]))
    full=[x for x in candidates if not x["missing"]]
    selected=None
    if target=="production":verdict="PRODUCTION_PARITY_UNVERIFIED"
    elif not full:verdict="NO_SINGLE_APPLICATION"
    elif not allow_host:verdict="REQUIRES_HOST_APPROVAL"
    elif len(full)>1:verdict="MULTIPLE_HISTORICAL_MATCHES"
    else:verdict="RECORDED_LOCAL_FIT";selected=full[0]["id"]
    return {"schemaVersion":1,"requirements":wanted,"target":target,"allowHost":allow_host,
        "verdict":verdict,"selectedApplication":selected,"candidates":candidates,
        "nextTests":([{"requirement":"production_parity","test":"Authorized independent real-AWS staging verification for the exact application and its security/runtime dependencies."}] if target=="production" else []),
        "scope":"Historical single-application fit; host approval is a planning input, not execution authorization.",**LIMITS}

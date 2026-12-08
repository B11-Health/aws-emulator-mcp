"""Deterministic, read-only architecture planner over reviewed workload recipes.

This is not a generic architecture synthesizer or an execution authorization
mechanism. No service-wide inference, implicit composition or substitution.
"""
import argparse
import json
import sys
import ecosystem_registry as registry

REQUIREMENTS={
 "lambda_compute":"Fixed synthetic Lambda arithmetic, including invalid input.",
 "gateway_lambda_test":"API Gateway TestInvokeMethod AWS_PROXY to real Lambda handler.",
 "order_validation":"Tested order validation and price calculation.",
 "order_persistence":"Persist two valid synthetic order IDs, read back exact state.",
 "duplicate_rejection":"Conditional duplicate order ID rejected; original preserved.",
 "invalid_no_write":"Invalid synthetic order leaves storage unchanged.",
 "cfn_order_table":"CloudFormation creates/deletes the tested DynamoDB order table.",
 "event_filter_delivery":"EventBridge routes approved but not draft marker to SQS, bounded window.",
 "sns_queue_delivery":"SNS marker delivered to SQS in bounded window.",
 "configuration_revision":"SSM String configuration revision and overwrite control.",
 "log_roundtrip":"CloudWatch Logs synthetic event persistence.",
 "workflow_choice":"Step Functions Choice/Pass/Fail computation without service tasks.",
 "cfn_queue_topic":"CloudFormation queue/topic creation, update, and deletion.",
 "gateway_mock_test":"API Gateway MOCK TestInvokeMethod only.",
 "lambda_direct_tls":"Lambda itself writes to DynamoDB over verified HTTPS.",
 "workflow_lambda_task":"Step Functions invokes Lambda service task.",
 "workflow_dynamodb_task":"Step Functions invokes DynamoDB putItem service task.",
 "public_http_stage":"Deployed HTTP API stage routing (not TestInvokeMethod).",
 "iam_enforcement":"Allow/deny behavior under scoped identity policies.",
 "crash_recovery":"Order flow recovery after process failure/ambiguous commit.",
 "concurrent_orders":"Order flow under simultaneous competing requests.",
 "bedrock_inference":"Actual Bedrock model inference output, not catalog listing.",
 "relational_transaction":"Actual relational data-plane transaction.",
 "container_execution":"Actual ECS task/container execution.",
 "secret_version_lifecycle":"Synthetic secret current and previous versions, explicit rotation and deletion.",
 "vpc_config_lifecycle":"VPC, subnet and security group configuration, not traffic enforcement.",
 "container_control_plane":"ECR empty repository and ECS cluster metadata lifecycle.",
 "kms_context_crypto":"KMS encrypt/decrypt with context, tamper and disabled-key negative controls, full lifecycle closure required.",
}
TESTS={
 "lambda_direct_tls":"Supply a supported TLS-capable runtime without weakening certificate validation; exercise actual write and independent readback.",
 "workflow_lambda_task":"Resolve task failure, invoke fixed Lambda with distinct inputs, verify execution results and exact error control.",
 "workflow_dynamodb_task":"Resolve task failure; verify conditional write and duplicate rejection using independent DynamoDB reads.",
 "public_http_stage":"Create deployment and stage; invoke its HTTP route, validate positive and negative responses, remove all resources.",
 "iam_enforcement":"Use two scoped synthetic principals; verify allowed and denied requests plus no unauthorized side effects.",
 "crash_recovery":"Inject failures before and after commit; replay and verify exactly one durable business effect.",
 "concurrent_orders":"Overlap bounded clients; verify outcomes, exact records, and no unintended overwrite.",
 "bedrock_inference":"Use an available local inference backend and prove model output and error semantics.",
 "relational_transaction":"Prove actual SQL commit, rollback and independent readback.",
 "container_execution":"Prove container code executes and produces observable result; metadata alone is insufficient.",
 "kms_context_crypto":"Review explicit scheduled-deletion policy or verify permanent deletion; preserve cryptographic negative controls and test authorization separately.",
}
def recipe(id,mode,capabilities,workload=None,blockers=(),notes=""):
    return dict(id=id,mode=mode,capabilities=tuple(capabilities.split()),workload=workload,blockers=tuple(blockers),notes=notes)

RECIPES=(
 recipe("gateway_order_compute","aws_native","gateway_lambda_test order_validation","gateway_lambda_proxy",notes="TestInvokeMethod, no deployed stage or storage."),
 recipe("host_order_persistence","host_mediated","gateway_lambda_test order_validation order_persistence duplicate_rejection invalid_no_write cfn_order_table","host_order_adapter",notes="Requires an explicit trusted host coordinator. The database write is outside Lambda."),
 recipe("native_lambda_order_persistence","aws_native","gateway_lambda_test order_validation order_persistence duplicate_rejection invalid_no_write lambda_direct_tls",blockers=(("lambda","Invoke","runtime_dependency_limitation"),),notes="Proposed composition; direct network-capable handler failed import."),
 recipe("native_workflow_order_persistence","aws_native","order_validation order_persistence duplicate_rejection invalid_no_write cfn_order_table workflow_lambda_task workflow_dynamodb_task",blockers=(("stepfunctions","StartExecution","workflow_service_integration_failed"),),notes="Proposed composition; both kinds of service task failed."),
 recipe("lambda_quote","aws_native","lambda_compute","lambda_compute"),
 recipe("event_approval","aws_native","event_filter_delivery","eventbridge_routing"),
 recipe("sns_to_queue","aws_native","sns_queue_delivery","topic_delivery"),
 recipe("ssm_revision","aws_native","configuration_revision","parameter"),
 recipe("audit_log","aws_native","log_roundtrip","audit_log"),
 recipe("simple_workflow","aws_native","workflow_choice","workflow-execution"),
 recipe("queue_topic_stack","aws_native","cfn_queue_topic","cloudformation_stack"),
 recipe("gateway_mock","aws_native","gateway_mock_test","gateway_mock"),
 recipe("bedrock_runtime","aws_native","bedrock_inference"),
 recipe("rds_transaction","aws_native","relational_transaction"),
 recipe("ecs_runtime","aws_native","container_execution"),
 recipe("secret_versioning","aws_native","secret_version_lifecycle","secrets_lifecycle"),
 recipe("vpc_configuration","aws_native","vpc_config_lifecycle","network_topology"),
 recipe("container_configuration","aws_native","container_control_plane","container_metadata"),
 recipe("kms_context_lifecycle","aws_native","kms_context_crypto",blockers=(("kms","ScheduleKeyDeletion","pending_key_deletion_review"),),notes="Crypto behavior passed; permanent key absence not established. Explicit lifecycle review required."),
)

# Each positive mapping is scoped to a particular reviewed workload, not
# inferred from API response counts. Pin its evidence identity and scope.
BINDINGS={
 "gateway_lambda_proxy":("cross_service","examples/serverless-lab/evidence/ecosys-5d9268e6d012470f90e927ab.json",10,3),
 "host_order_adapter":("host_mediated_cross_service","examples/adaptive-lab/evidence/ecosys-07c409cf06ef4847bd71f0c2.json",31,5),
 "lambda_compute":("compute_runtime","examples/infrastructure-lab/evidence/ecosys-d98d148498244d3c83acdb57.json",11,2),
 "eventbridge_routing":("cross_service","routing/evidence/ecosys-af540767db794d73a38a1558.json",9,4),
 "topic_delivery":("cross_service","astra/evidence/ecosys-a9db38c23c5046cb9ba9a2f3.json",3,3),
 "parameter":("stateful","astra/evidence/ecosys-a9db38c23c5046cb9ba9a2f3.json",2,1),
 "audit_log":("stateful","astra/evidence/ecosys-a9db38c23c5046cb9ba9a2f3.json",1,1),
 "workflow-execution":("workflow_runtime","native/stateful-coverage.json",3,1),
 "cloudformation_stack":("infrastructure_lifecycle","examples/infrastructure-lab/evidence/ecosys-3beffe658fe748e7a1bdc88c.json",8,3),
 "gateway_mock":("mock_runtime","examples/infrastructure-lab/evidence/ecosys-d24bff1647b3419e9462db28.json",7,1),
 "secrets_lifecycle":("stateful","examples/domain-lab/evidence/ecosys-bf88a2c9ef4a4d07afc9e8ef.json",6,1),
 "network_topology":("control_plane_lifecycle","examples/domain-lab/evidence/ecosys-1283d189aa2a4be3b62eb0af.json",8,3),
 "container_metadata":("control_plane_lifecycle","examples/domain-lab/evidence/ecosys-9a2463ec273e4294b5399453.json",6,2),
}
class InvalidPlan(ValueError):pass
def require(ok,message):
    if not ok:raise InvalidPlan(message)

def catalog():
    return {"requirements":dict(REQUIREMENTS),"recipes":[dict(r) for r in RECIPES],
            "targetOptions":["local","production"],"hostAllowedDefault":False,
            "scope":"Reviewed synthetic contracts only; no arbitrary architecture synthesis."}

def plan(reg,requirements,allow_host=False,target="local"):
    require(type(requirements) is str and 1<=len(requirements)<=512,"requirements must be a comma-separated string of 1-512 characters")
    wanted=[x.strip() for x in requirements.split(",")]
    require(1<=len(wanted)<=8 and len(wanted)==len(set(wanted)),"one to eight unique requirements required")
    require(all(x in REQUIREMENTS for x in wanted),"unknown or empty requirement; inspect architecture_catalog")
    require(type(allow_host) is bool,"allow_host must be boolean")
    require(type(target) is str and target in ("local","production"),"target must be local or production")
    workloads=reg["workloads"]
    require(len({w["id"] for w in workloads})==len(workloads),"duplicate workload identity")
    by_id={w["id"]:w for w in workloads}
    candidates=[]
    for r in RECIPES:
        matched=[k for k in wanted if k in r["capabilities"]]
        if not matched:continue
        missing=[k for k in wanted if k not in r["capabilities"]]
        evidence=None
        if r["workload"]:
            w=by_id.get(r["workload"])
            require(w is not None,"missing recipe evidence")
            require((w["tier"],w["report"],w["assertions"],w["cleanupChecks"])==BINDINGS[r["workload"]],"recipe evidence binding mismatch")
            evidence={k:w[k] for k in ("id","tier","report","assertions","cleanupChecks","limits")}
        blockers=[dict(c) for c in reg["caveats"] if (c["service"],c["operation"],c["status"]) in r["blockers"]]
        if r["blockers"]:
            require({(c["service"],c["operation"],c["status"]) for c in blockers}==set(r["blockers"]),"missing recorded blocker")
        permission=r["mode"]!="host_mediated" or allow_host
        if missing:status="PARTIAL_MATCH"
        elif blockers and all(b["status"]=="pending_key_deletion_review" for b in blockers):status="REQUIRES_LIFECYCLE_REVIEW"
        elif blockers:status="BLOCKED_BY_RECORDED_FAILURE"
        elif not evidence:status="REQUIRES_TESTING"
        elif not permission:status="REQUIRES_HOST_APPROVAL"
        else:status="RECORDED_LOCAL_FIT"
        candidates.append(dict(id=r["id"],mode=r["mode"],status=status,matched=matched,missing=missing,
            evidence=evidence,blockers=blockers,hostAllowed=permission,notes=r["notes"]))
    priority={"RECORDED_LOCAL_FIT":0,"REQUIRES_HOST_APPROVAL":1,"BLOCKED_BY_RECORDED_FAILURE":2,"REQUIRES_LIFECYCLE_REVIEW":3,"REQUIRES_TESTING":4,"PARTIAL_MATCH":5}
    candidates.sort(key=lambda r:(len(r["missing"]),priority[r["status"]],len(next(x["capabilities"] for x in RECIPES if x["id"]==r["id"])),r["id"]))
    local=next((c for c in candidates if c["status"]=="RECORDED_LOCAL_FIT"),None)
    top=candidates[0] if candidates and not candidates[0]["missing"] else None
    verdict="RECORDED_LOCAL_FIT" if local else top["status"] if top else "NO_SINGLE_RECIPE"
    if target=="production":verdict="PRODUCTION_PARITY_UNVERIFIED"
    gaps=[k for k in wanted if not local or k not in local["matched"]]
    tests=[{"requirement":k,"test":TESTS.get(k,"Exercise this requirement in the exact combined application; verify behavior, negative controls, durable effects and cleanup.")} for k in gaps]
    if target=="production":
        tests.append({"requirement":"production_parity","test":"Independent authorized real-AWS staging validation for the exact architecture, dependencies and security policies; no deployment is authorized by this result."})
    return dict(schemaVersion=1,target=target,requirements=wanted,allowHost=allow_host,
        verdict=verdict,selectedRecipe=local["id"] if local and target=="local" else None,
        localCandidate=local["id"] if local else None,candidates=candidates,unmetLocalRequirements=gaps,
        nextTests=tests,snapshotManifests=registry.summary(reg)["snapshotManifests"],
        executionAuthenticity="UNVERIFIED",productionParity="UNVERIFIED",
        scope="Historical fit to a single reviewed synthetic recipe. No execution, deployment, current readiness or implicit composition authorized.")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("requirements",nargs="?")
    parser.add_argument("--allow-host",action="store_true")
    parser.add_argument("--target",choices=("local","production"),default="local")
    parser.add_argument("--catalog",action="store_true")
    args=parser.parse_args()
    try:
        result=catalog() if args.catalog else plan(registry.build(),args.requirements,args.allow_host,args.target)
        print(json.dumps(result,indent=2))
        return 0
    except (ValueError,OSError,KeyError) as exc:
        print(json.dumps({"error":str(exc)}))
        return 2
if __name__=="__main__":sys.exit(main())

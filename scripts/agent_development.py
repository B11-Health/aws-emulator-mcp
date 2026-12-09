"""Generic local-first development guidance; planning is not execution evidence."""
import copy
import re

GATES=[
 {"id":"requirements","artifact":"Business invariants, inputs, failures, authorization and nonfunctional requirements","accept":"Every mandatory requirement has at least one named acceptance test."},
 {"id":"architecture","artifact":"Service and operation inventory, data ownership, consistency model, cost assumptions","accept":"Unknown or failing operations remain explicit gaps. Do not silently substitute services."},
 {"id":"environment","artifact":"Local emulator identity, tool inventory, endpoint, SDK version and owned namespace","accept":"Local account 000000000000 and trusted local runtime. No real AWS credentials or endpoints."},
 {"id":"build","artifact":"Portable application source, infrastructure as code and dependency lock","accept":"Use normal AWS SDK interfaces, inject configuration, separate production runtime from test harness."},
 {"id":"verify","artifact":"Fresh source-bound test report and independent state readback","accept":"Business invariants, negative inputs, replay, contention and recovery tested where applicable. Preserve failures."},
 {"id":"cleanup","artifact":"Exact owned resources and final absence checks","accept":"Verify absence. Resource creation success is not readiness; timeout is not absence."},
 {"id":"release","artifact":"Immutable candidate, evidence inventory and outstanding parity tests","accept":"Cloud-specific behavior, IAM, quotas, latency, resilience and security require separately authorized validation."}
]
def guide():
    return {"method":"AGENT_NATIVE_AWS_DEVELOPMENT_V1","interface":"AI client is primary; observer UI optional",
      "phases":copy.deepcopy(GATES),
      "toolMap":{"historicalDiscovery":["ecosystem_discover","ecosystem_operation","application_assess","development_pattern"],
                 "liveLocalPreflight":["emulator_doctor","emulator_identity"],
                 "modelInspection":["aws_sdk_discover","aws_sdk_preview"],
                 "localExecution":["aws_sdk_invoke","lab_run"],
                 "applicationRuntime":"Trusted coding host and standard SDK using documented sdk-run or isolated local lab."},
      "availability":"Discover tools in the connected client. Broad SDK invocation is available only in the reviewed isolated Docker lab; native adapter has a smaller tool set.",
      "reviewedPatternIds":["atomic-resource-allocation","transactional-event-outbox"],
      "rules":["Do not confuse modeled operations with implemented behavior.","Do not treat historical reports as current execution.",
               "Do not run code against real AWS or use production credentials during local engineering.",
               "Require explicit user authorization for deployment and external actions.",
               "Never claim a complete app, security certification or AWS parity from a scoped passing experiment."],
      "productionParity":"UNVERIFIED","executionAuthority":"NONE","deployment":"HOLD"}

def check_plan(reg,manifest):
    """Validate proposed requirements and operation pairs; never assert test success."""
    def need(ok,msg):
        if not ok:raise ValueError(msg)
    def exact(obj,keys):need(type(obj) is dict and set(obj)==set(keys),"Invalid plan fields")
    def label(s,limit=160):return type(s) is str and 1<=len(s)<=limit and s.strip()==s and s.isprintable()
    exact(manifest,("application","requirements","operations"))
    need(label(manifest["application"]),"Invalid application name")
    req=manifest["requirements"];ops=manifest["operations"]
    need(type(req) is list and 1<=len(req)<=16,"One to sixteen requirements")
    need(type(ops) is list and 1<=len(ops)<=32,"One to thirty-two operation pairs")
    ids=set()
    for r in req:
        exact(r,("id","invariant","acceptanceTest"))
        need(type(r["id"]) is str and re.fullmatch("[a-z][a-z0-9_-]{0,47}",r["id"]) and r["id"] not in ids,"Invalid or duplicate requirement ID")
        need(label(r["invariant"],300) and label(r["acceptanceTest"],500),"Invalid invariant or acceptance test")
        ids.add(r["id"])
    covered=set();seen=set();results=[]
    import ecosystem_registry as registry
    for op in ops:
        exact(op,("service","operation","requirements"))
        need(label(op["service"],100) and label(op["operation"],128),"Invalid operation")
        key=op["service"],op["operation"];need(key not in seen,"Duplicate operation pair");seen.add(key)
        links=op["requirements"]
        need(type(links) is list and links and all(type(x) is str and x in ids for x in links) and len(set(links))==len(links),"Invalid operation requirement binding")
        covered.update(links)
        try:
            row=registry.operation(reg,*key)
        except (ValueError,RuntimeError,KeyError):
            results.append({**op,"historicalStatus":"NOT_IN_REVIEWED_MODEL","next":"Inspect SDK model and confirm exact operation; do not invent support."})
            continue
        results.append({**op,"historicalStatus":row["status"],"next":"Run a fresh scoped positive and negative contract; historical status is not current support."})
    return {"application":manifest["application"],"requirements":[{**r,"testStatus":"NOT_RUN"} for r in req],
       "operationReview":results,"requirementsWithoutOperationBinding":sorted(ids-covered),
       "verdict":"PLAN_REVIEW_ONLY","productionParity":"UNVERIFIED","executionAuthority":"NONE","deployment":"HOLD"}

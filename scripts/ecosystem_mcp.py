"""Read-only MCP companion for the versioned historical capability registry.

Uses the existing MCP protocol dispatcher in a dedicated process, replacing
its tool catalog and dispatch map completely. Never executes an AWS operation.
"""
import json
from pathlib import Path
import sys

import ecosystem_registry as registry
import architecture_planner as planner
import diagnostic_registry as diagnostic
import application_portfolio as portfolio
import agent_development as development
import development_patterns as patterns

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))

def serve():
    # Deny common Python networking/process actions in this offline companion.
    # This is defense in depth, not an OS-level sandbox.
    def guard(event,args):
        if event.startswith("socket.") or event in ("subprocess.Popen","os.system","os.exec","os.posix_spawn","os.spawn"):
            raise RuntimeError("offline registry: network/process action denied")
    sys.addaudithook(guard)
    sys.stdout.reconfigure(encoding="utf-8",errors="strict")
    from aws_emulator_mcp import server
    reg=registry.build()
    diagnoses=diagnostic.build()
    applications=portfolio.build(reg)
    def find(service=None,query="",offset=0,limit=50):
        return registry.discover(reg,service,query,offset,limit)
    def service(service):
        return registry.service_row(reg,service,False)
    def operation(service,operation):
        return registry.operation(reg,service,operation)
    def workloads(service=None):
        if service is not None:
            registry.require(service in reg["services"],"unknown modeled service")
        return {"workloads":[x for x in reg["workloads"] if service is None or service in x["services"]],
                "executionAuthenticity":"UNVERIFIED","productionParity":"UNVERIFIED"}
    def plan(requirements,allow_host=False,target="local"):
        return planner.plan(reg,requirements,allow_host,target)
    def review(plan_json):
        result=development.check_plan(reg,registry.safe.parse_json(plan_json.encode("utf-8")))
        available=patterns.catalog()
        for row in result["operationReview"]:
            related=[]
            for pattern in available:
                if (row["service"],row["operation"]) in {(x["service"],x["operation"]) for x in pattern["operationPairs"]}:
                    related.append({"pattern":pattern["id"],"run":pattern["evidence"]["run"],"status":"RECORDED_LOCAL_EXPERIMENT","limits":pattern["limits"]})
            if related:
                row["additionalScopedEvidence"]=related[0]
                row["relatedScopedEvidence"]=related
        return result
    string={"type":"string"}
    tools=[
        server.spec("development_pattern","Inspect atomic-resource-allocation or transactional-event-outbox, pinned local evidence, and explicit gaps. No execution authority.",{"pattern_id":string},("pattern_id",)),
        server.spec("development_guide","Read the agent-native AWS engineering workflow, local tool map, evidence requirements and release boundary."),
        server.spec("development_review","Review any proposed application plan as JSON with application, requirements and operations. Returns historical operation observations and NOT_RUN acceptance tests, not implementation approval.",{"plan_json":string},("plan_json",)),
        server.spec("ecosystem_summary","Summarize pinned historical AWS operation observations and workload checks; no live AWS calls."),
        server.spec("ecosystem_discover","Page through modeled SDK services or operations and their recorded status. Modeled is not implemented.",
                    {"service":string,"query":string,"offset":{"type":"integer","minimum":0,"maximum":30000},"limit":{"type":"integer","minimum":1,"maximum":100}}),
        server.spec("ecosystem_service","Inspect a service's recorded coverage and workload references, not a service-wide support verdict.",{"service":string},("service",)),
        server.spec("ecosystem_operation","Inspect exact operation observations, errors, evidence references and limitations.",{"service":string,"operation":string},("service","operation")),
        server.spec("ecosystem_workloads","List recorded scoped integration scenarios and their explicit limitations.",{"service":string}),
        server.spec("architecture_catalog","List exact requirement IDs and reviewed architecture recipes; no live execution."),
        server.spec("architecture_plan","Select a single historical recipe for mandatory comma-separated requirement IDs; allow_host defaults false; target local or production. Never authorizes execution or deployment.",{"requirements":string,"allow_host":{"type":"boolean"},"target":string},("requirements",)),
        server.spec("diagnostic_catalog","Discover pinned historical diagnostic cases and advisory policy. No current health or mutation authority."),
        server.spec("diagnostic_review","Review a pinned archived run by exact run_id. Historical decisions only; no execution, signature verification, ledger acceptance or repair authorization.",{"run_id":string},("run_id",)),
        server.spec("application_catalog","List reviewed business application profiles, exact requirement IDs, evidence and gaps; no current readiness or execution authority."),
        server.spec("application_evidence","Return historical business assertions, defect counterexamples and limitations for one exact application_id.",{"application_id":string},("application_id",)),
        server.spec("application_assess","Match one to eight mandatory comma-separated business requirement IDs to a single recorded application; explicit host permission required for local fit; never authorizes execution or deployment.",{"requirements":string,"allow_host":{"type":"boolean"},"target":string,"application_id":string},("requirements",)),
    ]
    for tool in tools:
        tool["annotations"]={"readOnlyHint":True,"destructiveHint":False,"idempotentHint":True,"openWorldHint":False}
    server.TOOLS=tools
    server.FUNCTIONS={"development_pattern":patterns.get,"development_guide":development.guide,"development_review":review,"ecosystem_summary":lambda:registry.summary(reg),"ecosystem_discover":find,
                      "ecosystem_service":service,"ecosystem_operation":operation,"ecosystem_workloads":workloads,
                      "architecture_catalog":planner.catalog,"architecture_plan":plan,
                      "diagnostic_catalog":lambda:diagnostic.catalog(diagnoses),
                      "diagnostic_review":lambda run_id:diagnostic.review(diagnoses,run_id),
                      "application_catalog":lambda:portfolio.catalog(applications),
                      "application_evidence":lambda application_id:portfolio.evidence(applications,application_id),
                      "application_assess":lambda requirements,allow_host=False,target="local",application_id=None:portfolio.assess(applications,requirements,allow_host,target,application_id)}
    server.SERVER_INFO={"name":"aws-emulator-ecosystem-registry","version":"0.11.0"}
    original_arguments_ok=server._tool_arguments_ok
    def bounded_arguments(name,args):
        if not isinstance(args,dict):return False
        for k,v in args.items():
            if name=="development_review" and k=="plan_json":
                if type(v) is not str or not 1<=len(v.encode("utf-8"))<=16384:return False
                continue
            if isinstance(v,str) and (len(v)>(512 if name in ("architecture_plan","application_assess") and k=="requirements" else 128) or len(v.encode("utf-8"))>512):
                return False
        check=dict(args)
        if name=="ecosystem_discover" and check.get("query")=="":
            del check["query"]
        return original_arguments_ok(name,check)
    server._tool_arguments_ok=bounded_arguments
    def parse_line(raw):
        if len(raw)>server.MAX_LINE_BYTES:
            return server._rpc_error(None,-32600,"Request exceeds input size limit")
        try:
            message=registry.safe.parse_json(raw)
            # Reject nonfinite numeric values, lone surrogates and overlong IDs
            # before they can reach the inherited dispatcher or stdout.
            json.dumps(message,ensure_ascii=False,allow_nan=False).encode("utf-8")
            if isinstance(message,dict) and isinstance(message.get("id"),str) and len(message["id"])>256:
                return server._rpc_error(None,-32600,"Invalid Request")
        except (ValueError,RuntimeError,UnicodeError):
            return server._rpc_error(None,-32700,"Parse error")
        return server.handle(message)
    server.parse_line=parse_line
    server.main()

if __name__=="__main__":
    serve()

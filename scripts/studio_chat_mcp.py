"""One narrow MCP surface for desktop clients or an explicitly configured private tunnel.

By default it cannot queue work. No live AWS, shell, file paths, advisor tokens,
or deployment tools. Project output is private local data: only connect to a
trusted client and authorized workspace.
"""
import argparse,json,sys
from pathlib import Path
from studio_operator_mcp import StudioClient
import ecosystem_registry as registry
import application_portfolio as portfolio
import verify_app_evidence as safe
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))

def serve(port,allow_queue=False):
    from aws_emulator_mcp import server
    c=StudioClient(port)
    apps=portfolio.build(registry.build())
    string={"type":"string"}
    tools=[
        server.spec("application_catalog","List reviewed synthetic application profiles and limits; historical evidence only."),
        server.spec("application_evidence","Inspect one exact reviewed application ID, historical assertions and limitations.",{"application_id":string},("application_id",)),
        server.spec("application_assess","Assess mandatory comma-separated requirement IDs for a single recorded application. No deployment or execution authority.",{"requirements":string,"allow_host":{"type":"boolean"},"target":string,"application_id":string},("requirements",)),
        server.spec("studio_lab_runs","Inspect locally imported native stream test reports, exact assertions and cleanup. Not live execution or current health."),
        server.spec("studio_status","Read private local Studio project and worker status. Not live AWS health."),
        server.spec("studio_task_output","Read one exact verified local task result. Recorded review only.",{"task_id":string},("task_id",))]
    functions={"application_catalog":lambda:portfolio.catalog(apps),
        "application_evidence":lambda application_id:portfolio.evidence(apps,application_id),
        "application_assess":lambda requirements,allow_host=False,target="local",application_id=None:portfolio.assess(apps,requirements,allow_host,target,application_id),
        "studio_lab_runs":lambda:c.request("/api/action","lab_runs",{})["result"],
        "studio_status":c.status,"studio_task_output":c.output}
    if allow_queue:
        tools.append(server.spec("studio_queue_review","Only with explicit user consent, queue a fixed reviewed synthetic application. This creates a local project, not an AWS deployment.",{"title":string,"application_id":string,"allow_host":{"type":"boolean"}},("title","application_id")))
        functions["studio_queue_review"]=c.queue
    for t in tools:
        read=t["name"]!="studio_queue_review"
        t["annotations"]={"readOnlyHint":read,"destructiveHint":False,"idempotentHint":read,"openWorldHint":False}
    server.TOOLS=tools;server.FUNCTIONS=functions
    server.SERVER_INFO={"name":"aws-studio-chat","version":"0.2.0"}
    original=server._tool_arguments_ok
    def validate(name,args):
        if not isinstance(args,dict):return False
        for k,v in args.items():
            if isinstance(v,str) and (len(v)>(512 if k=="requirements" else 128) or len(v.encode("utf-8"))>2048):return False
        return original(name,args)
    server._tool_arguments_ok=validate
    def parse(raw):
        try:
            msg=safe.parse_json(raw)
            json.dumps(msg,allow_nan=False,ensure_ascii=False).encode("utf-8")
        except (ValueError,RuntimeError,UnicodeError):return server._rpc_error(None,-32700,"Parse error")
        return server.handle(msg)
    sys.stdout.reconfigure(encoding="utf-8",errors="strict")
    server.parse_line=parse;server.main()
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port",type=int,default=8790)
    p.add_argument("--allow-queue",action="store_true",help="Explicit operator opt-in to local fixed review creation")
    a=p.parse_args();serve(a.port,a.allow_queue)

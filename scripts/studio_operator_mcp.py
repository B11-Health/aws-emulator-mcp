"""Local MCP controls for the trusted desktop operator, not a cloud executor."""
import argparse,json,re,sys,urllib.request
from pathlib import Path
from studio_advisor_client import NoRedirect
import verify_app_evidence as safe
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))

class StudioClient:
    def __init__(self,port):
        if not 1024<=port<=65535:raise ValueError("Invalid port")
        self.base=f"http://127.0.0.1:{port}"
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    def request(self,path,action=None,args=None):
        try:
            if action is None:
                with self.opener.open(self.base+path,timeout=8) as r:return r.read(2000001)
            with self.opener.open(self.base+"/",timeout=8) as r:
                html=r.read(100000)
            token=re.search(rb'name="studio-token" content="([A-Za-z0-9_-]{43})"',html)
            if token is None:raise ValueError("Studio session unavailable")
            req=urllib.request.Request(self.base+path,data=json.dumps({"action":action,"args":args},allow_nan=False).encode(),
                headers={"Origin":self.base,"X-Studio-Token":token.group(1).decode(),"Content-Type":"application/json"})
            with self.opener.open(req,timeout=8) as r:raw=r.read(2000001)
            if len(raw)>2000000:raise ValueError("Response exceeds local bridge limit")
            return safe.parse_json(raw)
        except OSError as exc:raise ValueError("Studio unavailable or request refused; check the local dashboard") from exc
    def status(self):
        data=safe.parse_json(self.request("/api/snapshot"))
        control=self.request("/api/control","snapshot",{})
        return {"studioVersion":data["version"],"dashboard":self.base,"workers":control["agents"],
                "projects":control["projects"],"release":"HOLD","scope":"Recorded local review only"}
    def queue(self,title,application_id,allow_host=False):
        return self.request("/api/control","create",{"title":title,"app":application_id,"target":"local","allow_host":allow_host})
    def output(self,task_id):
        return self.request("/api/control","output",{"task":task_id})
    def advisors(self):
        d=self.request("/api/desk","snapshot",{})
        return {"advisors":d["advisors"],"projects":d["projects"],"requests":d["requests"],"scope":d["scope"]}
    def assign(self,project_id,advisor_id,question):
        return self.request("/api/desk","create",{"project":project_id,"advisor":advisor_id,"question":question,"parent":None})

def serve(port):
    from aws_emulator_mcp import server
    c=StudioClient(port);s={"type":"string"};b={"type":"boolean"}
    server.TOOLS=[
        server.spec("studio_status","Inspect real local worker and project status; historical evidence, no AWS calls."),
        server.spec("studio_queue_review","With user consent, queue a fixed local application review. application_id from application_catalog; allow_host is planning preference only. No execution or deployment.",{"title":s,"application_id":s,"allow_host":b},("title","application_id")),
        server.spec("studio_task_output","Retrieve a completed reviewed task by exact task_id.",{"task_id":s},("task_id",)),
        server.spec("studio_advisors","List registered advisory sessions and their assignment status."),
        server.spec("studio_assign_advice","With user consent, assign a question to an existing advisor about a completed or held project; no model calls are started.",{"project_id":s,"advisor_id":s,"question":s},("project_id","advisor_id","question"))]
    writes={"studio_queue_review","studio_assign_advice"}
    for t in server.TOOLS:
        t["annotations"]={"readOnlyHint":t["name"] not in writes,"destructiveHint":False,"idempotentHint":t["name"] not in writes,"openWorldHint":False}
    server.FUNCTIONS={"studio_status":c.status,"studio_queue_review":c.queue,"studio_task_output":c.output,"studio_advisors":c.advisors,"studio_assign_advice":c.assign}
    server.SERVER_INFO={"name":"studio-local-operator","version":"0.1.0"}
    sys.stdout.reconfigure(encoding="utf-8",errors="strict")
    def parse(raw):
        try:
            msg=safe.parse_json(raw)
            json.dumps(msg,allow_nan=False,ensure_ascii=False).encode("utf-8")
        except (ValueError,RuntimeError,UnicodeError):return server._rpc_error(None,-32700,"Parse error")
        return server.handle(msg)
    server.parse_line=parse;server.main()

if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--port",type=int,default=8790)
    serve(p.parse_args().port)

"""Local-only AWS Emulator Studio: evidence-backed planning, not an executor."""
import argparse,hashlib,json,secrets,sys,time
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import ecosystem_registry as registry
import architecture_planner as planner
import application_portfolio as portfolio
import diagnostic_registry as diagnostic
import build_portable_order as blueprint
from studio_control import Control,MAX_RESULT
from studio_advice import Desk
import studio_lab as lab
from studio_lab_requests import Requests

ROOT=Path(__file__).resolve().parents[1]
UI=ROOT/"examples/studio"
LIMITS={"executionAuthority":"NONE","repairAuthority":"NONE","productionParity":"UNVERIFIED",
        "currentHealth":"NOT_CHECKED","agentConnection":"NOT_CONFIGURED"}
def need(ok,msg):
    if not ok:raise ValueError(msg)
def exact(a,required,optional=()):
    need(type(a) is dict and set(required)<=set(a)<=set(required)|set(optional),"Invalid action arguments")
def stamp():return time.strftime("%Y-%m-%dT%H:%M:%SZ",time.gmtime())

class Studio:
    def __init__(self,state=None):
        self.reg=registry.build()
        self.apps=portfolio.build(self.reg)
        self.diag=diagnostic.build()
        self.loaded=stamp()
        self.control=Control(state,self) if state is not None else None
        self.desk=Desk(self.control) if self.control is not None else None
        self.lab_requests=Requests(self.control) if self.control is not None else None
    def snapshot(self):
        s=registry.summary(self.reg)
        keys=("modeledServices","modeledOperations","operationsWithRecordedCalls","operationsWithResponse","servicesWithResponse","unprobedOperations","recordedWorkloads","assertions","cleanupChecks","emulatorVersion","sdkVersion")
        return {"version":"0.6.0","labRequestsEnabled":self.lab_requests is not None,"commandCenterEnabled":self.control is not None,"agentDeskEnabled":self.desk is not None,"loadedAt":self.loaded,"summary":{k:s[k] for k in keys},
            "portfolio":portfolio.catalog(self.apps),"architecture":planner.catalog(),
            "diagnostics":diagnostic.catalog(self.diag),"history":s["rawRunHistory"],"limits":dict(LIMITS)}
    def lab_inventory(self):
        data=lab.inventory(self.control.path.parent/"lab-runs")
        runs,invalid=self.lab_requests.reports()
        rows={r["run"]:r for r in data["runs"]}
        bad={r["run"]:r for r in data["invalid"]+invalid}
        for r in runs:
            old=rows.get(r["run"])
            if old and old["reportSha256"]!=r["reportSha256"]:
                bad[r["run"]]={"run":r["run"],"status":"HOLD_CONFLICTING_REPORT"}
            else:rows[r["run"]]=r
        data["runs"]=sorted((r for k,r in rows.items() if k not in bad),key=lambda r:r["finished"],reverse=True)
        data["invalid"]=list(bad.values())
        data["scope"]="Imported or locally requested native reports; not current health or execution proof"
        return data
    def action(self,name,args):
        events=[]
        def stage(role,label,fn):
            t=time.perf_counter()
            result=fn()
            events.append({"role":role,"label":label,"durationMs":round((time.perf_counter()-t)*1000,2),"at":stamp(),"status":"complete"})
            return result
        if name=="assess":
            exact(args,("requirements",),("allow_host","target","application_id"))
            result=stage("Architecture","Assess business requirements",lambda:portfolio.assess(self.apps,**args))
        elif name=="plan":
            exact(args,("requirements",),("allow_host","target"))
            result=stage("Architecture","Select reviewed architecture",lambda:planner.plan(self.reg,**args))
        elif name=="evidence":
            exact(args,("application_id",))
            result=stage("Evidence","Retrieve reviewed application",lambda:portfolio.evidence(self.apps,**args))
        elif name=="diagnose":
            exact(args,("run_id",))
            result=stage("QA","Replay pinned failure evidence",lambda:diagnostic.review(self.diag,**args))
        elif name=="discover":
            exact(args,(),("query","service","offset","limit"))
            result=stage("Discovery","Search modeled capabilities",lambda:registry.discover(self.reg,**args))
        elif name=="candidate":
            exact(args,())
            result=stage("Build","Validate source package and template",lambda:json.loads(blueprint.candidate()["manifest.json"]))
        elif name=="lab_runs":
            exact(args,())
            need(self.control is not None,"Lab inventory needs external Studio state")
            result=stage("Evidence","Inspect imported native emulator run reports",self.lab_inventory)
        else:raise ValueError("Unknown read-only action")
        events.append({"role":"Release gate","label":"Execution and deployment not authorized","durationMs":0,"at":stamp(),"status":"hold"})
        return {"action":name,"result":result,"activity":events,"limits":dict(LIMITS),"at":stamp()}

def create_server(studio,port=0):
    token=secrets.token_urlsafe(32)
    assets={p:(UI/p).read_bytes() for p in ("index.html","studio.css","studio.js")}
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def setup(self):
            super().setup();self.connection.settimeout(5)
        def send_bytes(self,status,data,kind):
            self.send_response(status);self.send_header("Content-Type",kind)
            self.send_header("Content-Length",str(len(data)));self.send_header("Cache-Control","no-store")
            self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("Content-Security-Policy","default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; img-src 'self' data:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
            self.send_header("Connection","close");self.end_headers();self.wfile.write(data)
        def reply(self,status,obj):self.send_bytes(status,json.dumps(obj,ensure_ascii=True,allow_nan=False).encode(),"application/json; charset=utf-8")
        def trusted(self):
            return self.headers.get_all("Host")==[f"127.0.0.1:{self.server.server_port}"]
        def do_GET(self):
            if not self.trusted():return self.reply(403,{"error":"Invalid Host"})
            if self.path=="/":
                return self.send_bytes(200,assets["index.html"].replace(b"__STUDIO_TOKEN__",token.encode()),"text/html; charset=utf-8")
            if self.path=="/studio.css":return self.send_bytes(200,assets["studio.css"],"text/css; charset=utf-8")
            if self.path=="/studio.js":return self.send_bytes(200,assets["studio.js"],"text/javascript; charset=utf-8")
            if self.path=="/api/snapshot":return self.reply(200,studio.snapshot())
            self.reply(404,{"error":"Unknown route"})
        def do_POST(self):
            if not self.trusted():return self.reply(403,{"error":"Invalid Host"})
            if self.path not in ("/api/action","/api/control","/api/worker","/api/desk","/api/advisor","/api/lab"):return self.reply(404,{"error":"Unknown route"})
            worker=self.path in ("/api/worker","/api/advisor")
            if worker:
                auth=self.headers.get_all("Authorization") or []
                if self.headers.get_all("Origin") or len(auth)!=1 or not auth[0].startswith("Bearer "):
                    return self.reply(403,{"error":"Invalid worker session"})
                credential=auth[0][7:]
            elif self.headers.get_all("Origin")!=[f"http://127.0.0.1:{self.server.server_port}"] or self.headers.get_all("X-Studio-Token")!=[token]:
                return self.reply(403,{"error":"Invalid local session"})
            lengths=self.headers.get_all("Content-Length") or []
            bound=MAX_RESULT+8192 if worker else 8192
            if self.headers.get_all("Transfer-Encoding") or len(lengths)!=1 or not lengths[0].isascii() or not lengths[0].isdecimal() or len(lengths[0])>6 or not 1<=int(lengths[0])<=bound:
                return self.reply(400,{"error":"Invalid request frame"})
            try:
                remaining=int(lengths[0]);chunks=[];deadline=time.monotonic()+5
                while remaining:
                    left=deadline-time.monotonic()
                    if left<=0:raise TimeoutError("Request body timeout")
                    self.connection.settimeout(left)
                    part=self.rfile.read1(min(remaining,65536))
                    if not part:raise ValueError("Incomplete body")
                    chunks.append(part);remaining-=len(part)
                self.connection.settimeout(5)
                need(self.headers.get_all("Content-Type")==["application/json"],"Expected JSON")
                data=blueprint.safe.parse_json(b"".join(chunks))
                exact(data,("action","args"))
                name,args=data["action"],data["args"]
                need(type(name) is str,"Invalid action")
                if self.path=="/api/action":out=studio.action(name,args)
                elif studio.control is None:raise ValueError("Command Center not configured")
                elif self.path=="/api/lab":out=studio.lab_requests.api(name,args)
                elif self.path=="/api/advisor":out=studio.desk.advisor(credential,name,args)
                elif self.path=="/api/desk":out=studio.desk.operator(name,args)
                elif worker:out=studio.control.worker(credential,name,args)
                elif name=="output":out=studio.control.output(args)
                else:out=studio.control.control(name,args)
                self.reply(200,out)
            except (ValueError,TypeError,KeyError,OSError,RuntimeError,OverflowError) as e:
                self.reply(400,{"error":("Worker request refused" if worker else str(e)[:300]),"limits":dict(LIMITS)})
    server=ThreadingHTTPServer(("127.0.0.1",port),Handler)
    server.daemon_threads=True
    return server

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port",type=int,default=8788)
    ap.add_argument("--state",type=Path,help="External SQLite state file for Command Center")
    a=ap.parse_args()
    need(1024<=a.port<=65535,"Use a non-privileged port")
    with create_server(Studio(a.state),a.port) as server:
        print(f"Studio: http://127.0.0.1:{server.server_port} (local read-only workspace)",flush=True)
        try:server.serve_forever(poll_interval=.2)
        except KeyboardInterrupt:pass
if __name__=="__main__":main()

"""Persistent, bounded read-only task coordination; trusted local OS only."""
import argparse,hashlib,json,os,re,secrets,sqlite3,time
from pathlib import Path
from contextlib import contextmanager

ROLES={"Architecture":"assess","Evidence":"evidence","Build":"candidate","QA":"diagnose"}
LEASE_SECONDS=60
MAX_PROJECTS=100
MAX_AGENTS=32
MAX_RESULT=200000
ROOT=Path(__file__).resolve().parents[1]
def need(ok,msg):
    if not ok:raise ValueError(msg)
def canon(x):return json.dumps(x,sort_keys=True,separators=(",",":"),allow_nan=False)
def now():return int(time.time())
def uid():return secrets.token_hex(12)
def external(p):
    p=Path(p).resolve()
    need(not p.is_relative_to(ROOT),"state must be outside checkout")
    return p
def shape(a,keys):need(type(a) is dict and set(a)==set(keys),"invalid arguments")

class Control:
    def __init__(self,path,engine=None):
        self.path=external(path)
        self.engine=engine
        need(self.path.parent.is_dir(),"state directory missing")
        with self.tx() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS agents(
              id TEXT PRIMARY KEY, label TEXT NOT NULL, role TEXT NOT NULL,
              token_hash TEXT NOT NULL UNIQUE, seen INTEGER, revoked INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS projects(
              id TEXT PRIMARY KEY, title TEXT NOT NULL, app TEXT NOT NULL,
              target TEXT NOT NULL, host INTEGER NOT NULL, state TEXT NOT NULL, created INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS tasks(
              id TEXT PRIMARY KEY, project TEXT NOT NULL REFERENCES projects(id),
              position INTEGER NOT NULL, role TEXT NOT NULL, action TEXT NOT NULL,
              args TEXT NOT NULL, state TEXT NOT NULL, agent TEXT REFERENCES agents(id),
              lease TEXT, expires INTEGER, result TEXT, started INTEGER, finished INTEGER,
              UNIQUE(project,position));
            CREATE TABLE IF NOT EXISTS events(
              id INTEGER PRIMARY KEY AUTOINCREMENT, project TEXT NOT NULL REFERENCES projects(id),
              task TEXT, agent TEXT, kind TEXT NOT NULL, message TEXT NOT NULL, at INTEGER NOT NULL);
            """)
        if os.name=="posix":os.chmod(self.path,0o600)
    @contextmanager
    def tx(self):
        db=sqlite3.connect(self.path,timeout=5,isolation_level=None)
        db.row_factory=sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        try:
            yield db
            if db.in_transaction:db.commit()
        except BaseException:
            if db.in_transaction:db.rollback()
            raise
        finally:db.close()
    def register(self,label,role,credential):
        need(role in ROLES and type(label) is str and re.fullmatch(r"[A-Za-z0-9 _-]{1,48}",label),"invalid agent identity")
        credential=external(credential)
        need(credential.parent.is_dir() and credential!=self.path,"invalid credential path")
        agent,token=uid(),secrets.token_urlsafe(32)
        with self.tx() as db:
            need(db.execute("SELECT COUNT(*) FROM agents").fetchone()[0]<MAX_AGENTS,"agent limit")
            db.execute("INSERT INTO agents(id,label,role,token_hash) VALUES(?,?,?,?)",
                (agent,label,role,hashlib.sha256(token.encode()).hexdigest()))
            fd=os.open(credential,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,"w",encoding="utf-8") as f:f.write(canon({"id":agent,"token":token,"role":role}))
        return {"id":agent,"label":label,"role":role,"credential":str(credential)}
    def event(self,db,project,kind,msg,task=None,agent=None):
        db.execute("INSERT INTO events(project,task,agent,kind,message,at) VALUES(?,?,?,?,?,?)",(project,task,agent,kind,msg,now()))
    def project(self,db,id):
        need(type(id) is str and re.fullmatch(r"[a-f0-9]{24}",id),"invalid project ID")
        p=db.execute("SELECT * FROM projects WHERE id=?",(id,)).fetchone()
        need(p is not None,"unknown project")
        return p
    def stop(self,db,id,state,reason):
        db.execute("UPDATE projects SET state=? WHERE id=?",(state,id))
        db.execute("UPDATE tasks SET state='skipped',finished=? WHERE project=? AND state='queued'",(now(),id))
        self.event(db,id,state,reason)
    def expire(self,db):
        for t in db.execute("SELECT * FROM tasks WHERE state='running' AND expires<=?",(now(),)).fetchall():
            db.execute("UPDATE tasks SET state='expired',finished=?,lease=NULL WHERE id=?",(now(),t["id"]))
            self.event(db,t["project"],"expired","Worker lease expired; no automatic retry",t["id"],t["agent"])
            self.stop(db,t["project"],"hold","Expired worker lease")
    def create(self,db,args):
        shape(args,("title","app","target","allow_host"))
        title,app,target,host=(args[k] for k in ("title","app","target","allow_host"))
        need(type(title) is str and 1<=len(title.strip())<=80 and title.isprintable(),"invalid project title")
        need(type(app) is str and app in self.engine.apps,"unknown application")
        need(type(target) is str and target in ("local","production") and type(host) is bool,"invalid planning preference")
        need(db.execute("SELECT COUNT(*) FROM projects").fetchone()[0]<MAX_PROJECTS,"project limit")
        id=uid()
        db.execute("INSERT INTO projects VALUES(?,?,?,?,?,?,?)",(id,title.strip(),app,target,int(host),"queued",now()))
        tasks=[("Architecture","assess",{"requirements":",".join(self.engine.apps[app]["claims"]),"application_id":app,"target":target,"allow_host":host}),
            ("Evidence","evidence",{"application_id":app})]
        if app=="order-intake":tasks.append(("Build","candidate",{}))
        if app=="sales-analytics":
            run=next(k for k,v in self.engine.diag.items() if v["evidenceKind"]=="closed_loop_report_only")
            tasks.append(("QA","diagnose",{"run_id":run}))
        for pos,(role,action,a) in enumerate(tasks):
            db.execute("INSERT INTO tasks(id,project,position,role,action,args,state) VALUES(?,?,?,?,?,?,'queued')",(uid(),id,pos,role,action,canon(a)))
        self.event(db,id,"created","Project queued by local operator; read-only review")
        return {"project":id}
    def control(self,action,args):
        need(self.engine is not None,"coordinator not configured")
        with self.tx() as db:
            self.expire(db)
            if action=="snapshot":
                shape(args,());return self.snapshot(db)
            if action=="create":return self.create(db,args)
            if action=="revoke":
                shape(args,("agent",))
                need(type(args["agent"]) is str,"invalid worker ID")
                a=db.execute("SELECT id FROM agents WHERE id=? AND revoked=0",(args["agent"],)).fetchone()
                need(a is not None,"unknown or revoked worker")
                db.execute("UPDATE agents SET revoked=1 WHERE id=?",(a["id"],))
                for t in db.execute("SELECT * FROM tasks WHERE agent=? AND state='running'",(a["id"],)).fetchall():
                    db.execute("UPDATE tasks SET state='canceled',lease=NULL,finished=? WHERE id=?",(now(),t["id"]))
                    self.event(db,t["project"],"revoked","Worker credential revoked; late result refused",t["id"],a["id"])
                    self.stop(db,t["project"],"hold","Assigned worker revoked")
                return {"status":"REVOKED","agent":a["id"]}
            shape(args,("project",));p=self.project(db,args["project"]);id=p["id"]
            if action=="pause":
                need(p["state"]=="queued","project not active")
                db.execute("UPDATE projects SET state='paused' WHERE id=?",(id,))
                self.event(db,id,"paused","Paused between tasks; active read-only call may finish")
            elif action=="resume":
                need(p["state"]=="paused","project not paused")
                db.execute("UPDATE projects SET state='queued' WHERE id=?",(id,))
                self.event(db,id,"resumed","Operator resumed review")
            elif action=="cancel":
                need(p["state"] in ("queued","paused"),"project already terminal")
                db.execute("UPDATE tasks SET state='canceled',lease=NULL,finished=? WHERE project=? AND state IN ('queued','running')",(now(),id))
                self.stop(db,id,"canceled","Operator canceled; late results refused")
            else:raise ValueError("unknown control action")
            return {"project":id,"state":self.project(db,id)["state"]}
    def snapshot(self,db):
        agents=[dict(r) for r in db.execute("SELECT id,label,role,seen FROM agents WHERE revoked=0 ORDER BY label,id")]
        for a in agents:
            a["online"]=a["seen"] is not None and 0<=now()-a["seen"]<=8
        projects=[]
        for p in db.execute("SELECT * FROM projects ORDER BY created DESC,id").fetchall():
            row=dict(p);row["host"]=bool(row["host"])
            row["tasks"]=[]
            for t in db.execute("SELECT id,position,role,action,state,agent,result,started,finished FROM tasks WHERE project=? ORDER BY position",(p["id"],)):
                d=dict(t)
                # Summaries only; exact output is retrieved on demand.
                result=d.pop("result")
                d["hasResult"]=result is not None
                row["tasks"].append(d)
            projects.append(row)
        events=[dict(r) for r in db.execute("SELECT * FROM events ORDER BY id DESC LIMIT 100")]
        return {"agents":agents,"projects":projects,"events":events,"scope":"Persistent local read-only reviews; agent identity is a registered worker credential, not independently authenticated AI.","deployment":"HOLD"}
    def output(self,args):
        shape(args,("task",))
        need(type(args["task"]) is str,"invalid task ID")
        with self.tx() as db:
            row=db.execute("SELECT result FROM tasks WHERE id=?",(args["task"],)).fetchone()
            need(row is not None and row["result"] is not None,"no verified task result")
            return json.loads(row["result"])
    def auth(self,db,token):
        need(type(token) is str and re.fullmatch(r"[A-Za-z0-9_-]{43}",token),"invalid worker credential")
        row=db.execute("SELECT * FROM agents WHERE token_hash=? AND revoked=0",(hashlib.sha256(token.encode()).hexdigest(),)).fetchone()
        need(row is not None,"invalid worker credential")
        db.execute("UPDATE agents SET seen=? WHERE id=?",(now(),row["id"]))
        return row
    def claim(self,db,a):
        if db.execute("SELECT 1 FROM tasks WHERE agent=? AND state='running'",(a["id"],)).fetchone():return {"task":None}
        t=db.execute("""SELECT t.* FROM tasks t JOIN projects p ON p.id=t.project
          WHERE p.state='queued' AND t.state='queued' AND t.role=?
          AND NOT EXISTS(SELECT 1 FROM tasks previous WHERE previous.project=t.project AND previous.position<t.position AND previous.state!='complete')
          ORDER BY p.created,p.id,t.position LIMIT 1""",(a["role"],)).fetchone()
        if t is None:return {"task":None}
        lease=secrets.token_urlsafe(24);expires=now()+LEASE_SECONDS
        db.execute("UPDATE tasks SET state='running',agent=?,lease=?,expires=?,started=? WHERE id=?",(a["id"],lease,expires,now(),t["id"]))
        self.event(db,t["project"],"claimed",a["label"]+" claimed "+t["action"],t["id"],a["id"])
        return {"task":{"id":t["id"],"project":t["project"],"role":t["role"],"action":t["action"],"args":json.loads(t["args"]),"lease":lease,"expires":expires}}
    def worker(self,token,action,args):
        need(self.engine is not None,"coordinator not configured")
        with self.tx() as db:
            self.expire(db);a=self.auth(db,token)
            if action=="claim":
                shape(args,());return self.claim(db,a)
            if action=="heartbeat":
                shape(args,());return {"status":"ONLINE","role":a["role"]}
            need(action in ("complete","fail"),"unknown worker action")
            shape(args,("task","lease","result") if action=="complete" else ("task","lease"))
            need(type(args["task"]) is str and type(args["lease"]) is str,"invalid task identity")
            t=db.execute("SELECT * FROM tasks WHERE id=?",(args["task"],)).fetchone()
            need(t is not None and t["state"]=="running" and t["agent"]==a["id"] and t["role"]==a["role"]
                 and secrets.compare_digest(t["lease"],args["lease"]) and t["expires"]>now(),"invalid, expired or consumed lease")
            p=self.project(db,t["project"]);need(p["state"] in ("queued","paused"),"project terminal")
            hold=action=="fail"
            raw=None
            if action=="complete":
                raw=canon(args["result"])
                need(len(raw.encode())<=MAX_RESULT,"result too large")
                # Separate worker's returned output must match fresh local
                # trusted recomputation; never accept a self-reported PASS.
                expected=self.engine.action(t["action"],json.loads(t["args"]))["result"]
                if raw!=canon(expected):hold=True;raw=None
            if hold:
                db.execute("UPDATE tasks SET state='failed',lease=NULL,finished=? WHERE id=?",(now(),t["id"]))
                self.event(db,p["id"],"failed","Worker failed or result differed from local verification",t["id"],a["id"])
                self.stop(db,p["id"],"hold","Task failed verification")
                return {"status":"HOLD"}
            blocked=t["action"]=="assess" and expected["verdict"]!="RECORDED_LOCAL_FIT"
            db.execute("UPDATE tasks SET state=?,result=?,finished=?,lease=NULL WHERE id=?",("blocked" if blocked else "complete",raw,now(),t["id"]))
            self.event(db,p["id"],"verified","Result matched local recomputation",t["id"],a["id"])
            if blocked:self.stop(db,p["id"],"hold","Assessment did not establish recorded local fit")
            elif not db.execute("SELECT 1 FROM tasks WHERE project=? AND state!='complete'",(p["id"],)).fetchone():
                self.stop(db,p["id"],"complete","Review complete; deployment remains HOLD")
            return {"status":"HOLD" if blocked else "VERIFIED_READ_ONLY_RESULT"}
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--db",type=Path,required=True)
    commands=p.add_subparsers(dest="command",required=True)
    commands.add_parser("init")
    r=commands.add_parser("register")
    r.add_argument("--label",required=True);r.add_argument("--role",choices=ROLES,required=True)
    r.add_argument("--credential",type=Path,required=True)
    a=p.parse_args();c=Control(a.db)
    if a.command=="register":print(json.dumps(c.register(a.label,a.role,a.credential)))
    else:print(json.dumps({"status":"READY","db":str(c.path)}))
if __name__=="__main__":main()

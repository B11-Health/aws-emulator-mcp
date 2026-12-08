"""Persistent advisory lane. Model messages are untrusted text, never commands."""
import argparse,hashlib,json,os,re,secrets
from pathlib import Path
from studio_control import Control,external,shape,canon,uid,now,need
LEASE=900
MAX_REQUESTS=100
MAX_ADVISORS=16
MAX_CONTEXT=160000
SCOPE={"kind":"MODEL_ADVISORY_ONLY","executionAuthority":"NONE","repairAuthority":"NONE",
       "deployment":"HOLD","factualVerification":"NOT_PERFORMED","identityAssurance":"LOCAL_CREDENTIAL_ONLY"}
def digest(value):return hashlib.sha256(canon(value).encode()).hexdigest()
def string(value,maxlen):
    need(type(value) is str and 1<=len(value.strip())<=maxlen and all(c.isprintable() or c in "\n\t\r" for c in value),"invalid text")
    return value.strip()
class Desk:
    def __init__(self,control):
        self.c=control
        with self.c.tx() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS advisors(
              id TEXT PRIMARY KEY,label TEXT NOT NULL,token_hash TEXT NOT NULL UNIQUE,
              seen INTEGER,revoked INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE IF NOT EXISTS advice(
              id TEXT PRIMARY KEY,project TEXT NOT NULL REFERENCES projects(id),
              advisor TEXT NOT NULL REFERENCES advisors(id),parent TEXT REFERENCES advice(id),
              question TEXT NOT NULL,context TEXT NOT NULL,context_hash TEXT NOT NULL,
              state TEXT NOT NULL,created INTEGER NOT NULL,claimed INTEGER,expires INTEGER,
              lease TEXT,response TEXT,finished INTEGER,reviewed INTEGER);
            """)
    def register(self,label,credential):
        need(type(label) is str and re.fullmatch(r"[A-Za-z0-9 _-]{1,48}",label),"invalid advisor label")
        path=external(credential)
        need(path.parent.is_dir() and path!=self.c.path,"invalid credential path")
        id,token=uid(),secrets.token_urlsafe(32)
        with self.c.tx() as db:
            need(db.execute("SELECT COUNT(*) FROM advisors").fetchone()[0]<MAX_ADVISORS,"advisor limit")
            db.execute("INSERT INTO advisors(id,label,token_hash) VALUES(?,?,?)",(id,label,hashlib.sha256(token.encode()).hexdigest()))
            with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"w",encoding="utf-8") as f:
                f.write(canon({"id":id,"token":token,"kind":"advisor"}))
        return {"id":id,"label":label,"credential":str(path),"scope":SCOPE}
    def expire(self,db):
        for row in db.execute("SELECT id,project FROM advice WHERE state='claimed' AND expires<=?",(now(),)).fetchall():
            db.execute("UPDATE advice SET state='expired',lease=NULL,finished=? WHERE id=?",(now(),row["id"]))
            self.c.event(db,row["project"],"advice_expired","Advisory lease expired; no automatic retry")
    def get(self,db,id):
        need(type(id) is str and re.fullmatch(r"[a-f0-9]{24}",id),"invalid request ID")
        row=db.execute("SELECT * FROM advice WHERE id=?",(id,)).fetchone()
        need(row is not None,"unknown advisory request")
        return row
    def create(self,db,args):
        shape(args,("project","advisor","question","parent"))
        project=self.c.project(db,args["project"])
        need(project["state"] in ("complete","hold"),"review project must be complete or held")
        need(type(args["advisor"]) is str,"invalid advisor ID")
        a=db.execute("SELECT * FROM advisors WHERE id=? AND revoked=0",(args["advisor"],)).fetchone()
        need(a is not None,"unknown or revoked advisor")
        question=string(args["question"],2000)
        need(db.execute("SELECT COUNT(*) FROM advice").fetchone()[0]<MAX_REQUESTS,"advisory request limit")
        tasks=[]
        for t in db.execute("SELECT id,role,action,state,result FROM tasks WHERE project=? ORDER BY position",(project["id"],)):
            tasks.append({"id":t["id"],"role":t["role"],"action":t["action"],"state":t["state"],
                          "verifiedResult":json.loads(t["result"]) if t["result"] else None})
        parent=None
        if args["parent"] is not None:
            prev=self.get(db,args["parent"])
            need(prev["project"]==project["id"] and prev["advisor"]==a["id"] and prev["state"] in ("submitted","noted","rejected"),"invalid follow-up scope")
            parent={"id":prev["id"],"question":prev["question"],"response":json.loads(prev["response"]),"reviewState":prev["state"]}
        ctx={"schemaVersion":1,"project":{k:project[k] for k in ("id","title","app","target","state")},
             "tasks":tasks,"previousAdvice":parent,"question":question,"scope":SCOPE}
        raw=canon(ctx)
        need(len(raw.encode())<=MAX_CONTEXT,"context too large")
        id=uid()
        db.execute("INSERT INTO advice(id,project,advisor,parent,question,context,context_hash,state,created) VALUES(?,?,?,?,?,?,?,'queued',?)",
                   (id,project["id"],a["id"],args["parent"],question,raw,digest(ctx),now()))
        self.c.event(db,project["id"],"advice_queued","Operator queued an advisory review")
        return {"request":id,"contextSha256":digest(ctx),"scope":SCOPE}
    def operator(self,action,args):
        with self.c.tx() as db:
            self.expire(db)
            if action=="snapshot":
                shape(args,())
                advisors=[dict(a) for a in db.execute("SELECT id,label,seen FROM advisors WHERE revoked=0 ORDER BY label,id")]
                requests=[dict(a) for a in db.execute("""SELECT id,project,advisor,parent,question,context_hash,state,created,claimed,finished,reviewed
                    FROM advice ORDER BY created DESC,id""")]
                projects=[dict(a) for a in db.execute("SELECT id,title,app,state FROM projects WHERE state IN ('complete','hold') ORDER BY created DESC,id")]
                return {"advisors":advisors,"requests":requests,"projects":projects,"scope":SCOPE}
            if action=="create":return self.create(db,args)
            if action=="revoke":
                shape(args,("advisor",))
                need(type(args["advisor"]) is str,"invalid advisor ID")
                need(db.execute("UPDATE advisors SET revoked=1 WHERE id=? AND revoked=0",(args["advisor"],)).rowcount==1,"unknown advisor")
                for r in db.execute("SELECT id,project FROM advice WHERE advisor=? AND state IN ('queued','claimed')",(args["advisor"],)).fetchall():
                    db.execute("UPDATE advice SET state='canceled',lease=NULL,finished=? WHERE id=?",(now(),r["id"]))
                    self.c.event(db,r["project"],"advice_canceled","Advisor credential revoked")
                return {"status":"REVOKED","scope":SCOPE}
            if action in ("detail","cancel"):
                shape(args,("request",));r=self.get(db,args["request"])
                if action=="detail":
                    return {**{k:r[k] for k in ("id","project","advisor","parent","question","context_hash","state","created","finished","reviewed")},
                            "context":json.loads(r["context"]),"response":json.loads(r["response"]) if r["response"] else None,"scope":SCOPE}
                need(r["state"] in ("queued","claimed"),"request not cancelable")
                db.execute("UPDATE advice SET state='canceled',lease=NULL,finished=? WHERE id=?",(now(),r["id"]))
                self.c.event(db,r["project"],"advice_canceled","Operator canceled advisory request")
                return {"state":"canceled","scope":SCOPE}
            if action=="review":
                shape(args,("request","decision"));r=self.get(db,args["request"])
                need(r["state"]=="submitted" and args["decision"] in ("noted","rejected"),"invalid review")
                db.execute("UPDATE advice SET state=?,reviewed=? WHERE id=?",(args["decision"],now(),r["id"]))
                self.c.event(db,r["project"],"advice_reviewed","Operator "+args["decision"]+" advisory text; no release authority")
                return {"state":args["decision"],"scope":SCOPE}
            raise ValueError("unknown advisory operator action")
    def auth(self,db,token):
        need(type(token) is str and re.fullmatch(r"[A-Za-z0-9_-]{43}",token),"invalid advisory credential")
        a=db.execute("SELECT * FROM advisors WHERE token_hash=? AND revoked=0",(hashlib.sha256(token.encode()).hexdigest(),)).fetchone()
        need(a is not None,"invalid advisory credential")
        db.execute("UPDATE advisors SET seen=? WHERE id=?",(now(),a["id"]))
        return a
    def advisor(self,token,action,args):
        with self.c.tx() as db:
            self.expire(db);a=self.auth(db,token)
            if action=="status":
                shape(args,())
                return {"label":a["label"],"queued":db.execute("SELECT COUNT(*) FROM advice WHERE advisor=? AND state='queued'",(a["id"],)).fetchone()[0],"scope":SCOPE}
            if action=="claim":
                shape(args,())
                if db.execute("SELECT 1 FROM advice WHERE advisor=? AND state='claimed'",(a["id"],)).fetchone():return {"request":None,"scope":SCOPE}
                r=db.execute("SELECT * FROM advice WHERE advisor=? AND state='queued' ORDER BY created,id LIMIT 1",(a["id"],)).fetchone()
                if r is None:return {"request":None,"scope":SCOPE}
                context=json.loads(r["context"]);need(digest(context)==r["context_hash"],"context changed")
                lease=secrets.token_urlsafe(24);expires=now()+LEASE
                db.execute("UPDATE advice SET state='claimed',claimed=?,lease=?,expires=? WHERE id=?",(now(),lease,expires,r["id"]))
                self.c.event(db,r["project"],"advice_claimed",a["label"]+" claimed advisory request")
                return {"request":{"id":r["id"],"lease":lease,"expires":expires,"contextSha256":r["context_hash"],"context":context},"scope":SCOPE}
            if action=="submit":
                shape(args,("request","lease","contextSha256","message","references","limitations"))
                r=self.get(db,args["request"])
                need(r["advisor"]==a["id"] and r["state"]=="claimed" and type(args["lease"]) is str and secrets.compare_digest(r["lease"],args["lease"]) and r["expires"]>now(),"invalid or expired advisory lease")
                context=json.loads(r["context"])
                need(digest(context)==r["context_hash"]==args["contextSha256"],"context digest mismatch")
                refs=args["references"]
                available={t["id"] for t in context["tasks"] if t["verifiedResult"] is not None}
                need(type(refs) is list and len(refs)<=len(available) and all(type(x) is str and x in available for x in refs) and len(refs)==len(set(refs)),"unknown or duplicate evidence reference")
                response={"message":string(args["message"],5000),"references":refs,"limitations":string(args["limitations"],1000),"scope":SCOPE}
                db.execute("UPDATE advice SET state='submitted',response=?,lease=NULL,finished=? WHERE id=?",(canon(response),now(),r["id"]))
                self.c.event(db,r["project"],"advice_submitted",a["label"]+" submitted unverified advisory text")
                return {"state":"submitted","scope":SCOPE}
            raise ValueError("unknown advisory action")
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--db",type=Path,required=True)
    p.add_argument("--label",required=True);p.add_argument("--credential",type=Path,required=True)
    a=p.parse_args();print(json.dumps(Desk(Control(a.db)).register(a.label,a.credential)))
if __name__=="__main__":main()

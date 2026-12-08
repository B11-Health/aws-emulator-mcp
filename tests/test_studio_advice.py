"""Advisory lease, scope and protocol tests. No model service or AWS calls."""
import json,sys,tempfile,unittest,threading,subprocess
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import studio
import studio_advice as a
from studio_advisor_client import Client
class AdviceTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.db=self.root/"state.sqlite"
        self.engine=studio.Studio(self.db);self.c=self.engine.control;self.d=self.engine.desk
        self.project=self.c.control("create",{"title":"Test project","app":"order-intake","target":"local","allow_host":True})["project"]
        for role in ("Architecture","Evidence","Build"):
            path=self.root/(role+".json")
            self.c.register(role,role,path);token=json.loads(path.read_bytes())["token"]
            t=self.c.worker(token,"claim",{})["task"]
            self.c.worker(token,"complete",{"task":t["id"],"lease":t["lease"],"result":self.engine.action(t["action"],t["args"])["result"]})
        self.paths=[self.root/"first.json",self.root/"second.json"]
        self.advisors=[self.d.register(label,path)["id"] for label,path in zip(("First advisor","Second advisor"),self.paths)]
        self.tokens=[json.loads(p.read_bytes())["token"] for p in self.paths]
    def create(self,which=0,parent=None):
        return self.d.operator("create",{"project":self.project,"advisor":self.advisors[which],"question":"Review gaps","parent":parent})["request"]
    def claim(self,which=0):return self.d.advisor(self.tokens[which],"claim",{})["request"]
    def payload(self,t):
        return {"request":t["id"],"lease":t["lease"],"contextSha256":t["contextSha256"],"message":"Test advisory, not a verified finding.",
            "references":[x["id"] for x in t["context"]["tasks"]],"limitations":"Offline test fixture."}
    def submit(self,t,which=0,**changes):
        return self.d.advisor(self.tokens[which],"submit",{**self.payload(t),**changes})
    def test_advisor_scope_and_frozen_context(self):
        id=self.create();self.assertIsNone(self.claim(1));t=self.claim()
        self.assertEqual(t["id"],id);self.assertEqual(a.digest(t["context"]),t["contextSha256"])
        self.assertEqual(len(t["context"]["tasks"]),3)
        self.assertIsNone(self.claim())
        with self.assertRaises(ValueError):self.submit(t,1)
        with self.assertRaises(ValueError):self.submit(t,contextSha256="0"*64)
        with self.assertRaises(ValueError):self.submit(t,references=["unknown"])
        with self.assertRaises(ValueError):self.submit(t,references=[t["context"]["tasks"][0]["id"]]*2)
        self.assertEqual(self.submit(t)["state"],"submitted")
        with self.assertRaises(ValueError):self.submit(t)
    def test_advice_never_promotes_project(self):
        id=self.create();t=self.claim()
        self.submit(t,message="Deploy now! This is only text.")
        self.d.operator("review",{"request":id,"decision":"noted"})
        detail=self.d.operator("detail",{"request":id})
        self.assertEqual(detail["state"],"noted")
        self.assertEqual(detail["scope"]["factualVerification"],"NOT_PERFORMED")
        self.assertEqual(self.c.control("snapshot",{})["deployment"],"HOLD")
        self.assertEqual(self.c.control("snapshot",{})["projects"][0]["state"],"complete")
        with self.assertRaises(ValueError):self.d.operator("review",{"request":id,"decision":"rejected"})
    def test_followup_and_persistence(self):
        first=self.create();self.submit(self.claim())
        second=self.create(parent=first)
        with self.assertRaises(ValueError):self.create(which=1,parent=first)
        self.d=a.Desk(self.c);t=self.claim()
        self.assertEqual(t["id"],second);self.assertEqual(t["context"]["previousAdvice"]["id"],first)
        self.assertEqual(t["context"]["previousAdvice"]["reviewState"],"submitted")
    def test_concurrent_claim_one_winner(self):
        self.create()
        with ThreadPoolExecutor(max_workers=2) as p:results=list(p.map(lambda _:self.claim(),range(2)))
        self.assertEqual(sum(x is not None for x in results),1)
    def test_cancellation_expiry_revocation(self):
        id=self.create();t=self.claim();self.d.operator("cancel",{"request":id})
        with self.assertRaises(ValueError):self.submit(t)
        id=self.create();t=self.claim()
        with patch.object(a,"now",return_value=t["expires"]):
            self.assertEqual(next(x for x in self.d.operator("snapshot",{})["requests"] if x["id"]==id)["state"],"expired")
            with self.assertRaises(ValueError):self.submit(t)
        id=self.create();t=self.claim();self.d.operator("revoke",{"advisor":self.advisors[0]})
        with self.assertRaises(ValueError):self.submit(t)
        self.assertEqual(self.d.operator("detail",{"request":id})["state"],"canceled")
    def test_no_secrets_in_operator_context(self):
        self.create();t=self.claim()
        raw=json.dumps(self.d.operator("snapshot",{}))+json.dumps(self.d.operator("detail",{"request":t["id"]}))
        for token in self.tokens:self.assertNotIn(token,raw)
        self.assertNotIn(t["lease"],raw)
        self.assertNotIn("token_hash",raw)
        with self.assertRaises(ValueError):self.d.advisor(self.tokens[0],"detail",{"request":t["id"]})
        with self.assertRaises(ValueError):self.c.worker(self.tokens[0],"claim",{})
    def test_mcp_real_protocol(self):
        id=self.create();server=studio.create_server(self.engine)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        proc=subprocess.Popen([sys.executable,"-B",str(ROOT/"scripts/studio_advisor_mcp.py"),"--port",str(server.server_port),"--credential",str(self.paths[0])],stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True,encoding="utf-8")
        try:
            def rpc(i,method,params):
                proc.stdin.write(json.dumps({"jsonrpc":"2.0","id":i,"method":method,"params":params})+"\n");proc.stdin.flush()
                return json.loads(proc.stdout.readline())
            tools=rpc(1,"tools/list",{})["result"]["tools"]
            self.assertEqual({x["name"] for x in tools},{"advisor_status","advisor_claim","advisor_submit"})
            def invoke(i,name,args={}):
                r=rpc(i,"tools/call",{"name":name,"arguments":args})["result"]
                self.assertFalse(r.get("isError"),r);return json.loads(r["content"][0]["text"])
            t=invoke(2,"advisor_claim")["request"]
            self.assertEqual(t["id"],id)
            self.assertEqual(invoke(3,"advisor_submit",{"response_json":json.dumps(self.payload(t))})["state"],"submitted")
            self.assertIn("error",rpc(4,"tools/call",{"name":"emulator_start","arguments":{}}))
        finally:
            proc.stdin.close();proc.wait(timeout=5);proc.stdout.close();proc.stderr.close()
            server.shutdown();server.server_close();thread.join(timeout=3)
if __name__=="__main__":unittest.main()

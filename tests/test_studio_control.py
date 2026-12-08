"""Persistent command center tests. Real SQLite, local HTTP and worker process."""
import json,sys,tempfile,unittest,threading,subprocess,urllib.request,re
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import studio
import studio_control as c
class ControlTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):cls.engine=studio.Studio()
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.db=self.root/"control.sqlite";self.control=c.Control(self.db,self.engine)
        self.creds={}
        for role in c.ROLES:
            path=self.root/(role+".json")
            self.control.register(role+" worker",role,path)
            self.creds[role]=json.loads(path.read_bytes())["token"]
    def create(self,host=True,target="local",app="order-intake"):
        return self.control.control("create",{"title":"Test project","app":app,"target":target,"allow_host":host})["project"]
    def snap(self):return self.control.control("snapshot",{})
    def claim(self,role):return self.control.worker(self.creds[role],"claim",{})["task"]
    def finish(self,role,t,result=None):
        if result is None:result=self.engine.action(t["action"],t["args"])["result"]
        return self.control.worker(self.creds[role],"complete",{"task":t["id"],"lease":t["lease"],"result":result})
    def test_sequential_verified_project_persists(self):
        id=self.create()
        self.assertIsNone(self.claim("Evidence"))
        for role in ("Architecture","Evidence","Build"):
            t=self.claim(role);self.assertEqual(t["project"],id);self.assertEqual(self.finish(role,t)["status"],"VERIFIED_READ_ONLY_RESULT")
        self.control=c.Control(self.db,self.engine)
        p=self.snap()["projects"][0];self.assertEqual(p["state"],"complete")
        self.assertEqual([t["state"] for t in p["tasks"]],["complete"]*3)
        self.assertEqual(self.control.output({"task":p["tasks"][-1]["id"]})["status"],"HOLD_DEPLOYMENT")
        self.assertEqual(self.snap()["deployment"],"HOLD")
    def test_production_and_no_host_hold(self):
        for host,target in ((False,"local"),(True,"production")):
            id=self.create(host,target)
            self.assertEqual(self.finish("Architecture",self.claim("Architecture"))["status"],"HOLD")
            p=next(p for p in self.snap()["projects"] if p["id"]==id)
            self.assertEqual([t["state"] for t in p["tasks"]],["blocked","skipped","skipped"])
            self.assertIsNone(self.claim("Evidence"))
    def test_concurrent_claim_single_winner(self):
        self.create()
        path=self.root/"other.json";self.control.register("Second architect","Architecture",path)
        tokens=[self.creds["Architecture"],json.loads(path.read_bytes())["token"]]
        with ThreadPoolExecutor(max_workers=2) as pool:
            results=list(pool.map(lambda token:self.control.worker(token,"claim",{})["task"],tokens))
        self.assertEqual(sum(t is not None for t in results),1)
    def test_lease_identity_replay_and_role_scope(self):
        self.create();t=self.claim("Architecture")
        with self.assertRaises(ValueError):self.finish("Evidence",t)
        with self.assertRaises(ValueError):self.finish("Architecture",{**t,"lease":"wrong"})
        self.finish("Architecture",t)
        with self.assertRaises(ValueError):self.finish("Architecture",t)
    def test_forged_result_holds(self):
        self.create();t=self.claim("Architecture")
        self.assertEqual(self.finish("Architecture",t,{"verdict":"RECORDED_LOCAL_FIT"})["status"],"HOLD")
        p=self.snap()["projects"][0]
        self.assertEqual(p["state"],"hold");self.assertFalse(p["tasks"][0]["hasResult"])
        self.assertIsNone(self.claim("Evidence"))
    def test_pause_resume_and_cancel(self):
        id=self.create();t=self.claim("Architecture")
        self.control.control("pause",{"project":id})
        self.finish("Architecture",t)
        self.assertIsNone(self.claim("Evidence"))
        self.control.control("resume",{"project":id});t=self.claim("Evidence")
        self.control.control("cancel",{"project":id})
        with self.assertRaises(ValueError):self.finish("Evidence",t)
        self.assertEqual(self.snap()["projects"][0]["state"],"canceled")
        self.assertIsNone(self.claim("Build"))
    def test_expired_lease_no_retry(self):
        self.create();t=self.claim("Architecture")
        with patch.object(c,"now",return_value=t["expires"]):
            p=self.snap()["projects"][0]
            self.assertEqual((p["state"],p["tasks"][0]["state"]),("hold","expired"))
            self.assertIsNone(self.claim("Architecture"))
            with self.assertRaises(ValueError):self.finish("Architecture",t)
    def test_credential_not_exposed(self):
        self.create();self.claim("Architecture");raw=json.dumps(self.snap())
        for token in self.creds.values():self.assertNotIn(token,raw)
        for key in ("token_hash","lease","expires"):self.assertNotIn('"'+key+'"',raw)
        with self.assertRaises(ValueError):self.control.worker("x"*43,"claim",{})
    def test_arbitrary_actions_rejected(self):
        for action,args in (("execute",{}),("create",{"title":"x","app":"../","target":"local","allow_host":True}),("create",{"title":"x","app":"order-intake","target":"local","allow_host":"true"})):
            with self.assertRaises(ValueError):self.control.control(action,args)
        with self.assertRaises(ValueError):self.control.worker(self.creds["Architecture"],"execute",{})

    def test_revocation_holds_running_task(self):
        self.create();t=self.claim("Architecture")
        a=next(a for a in self.snap()["agents"] if a["role"]=="Architecture")
        self.assertEqual(self.control.control("revoke",{"agent":a["id"]})["status"],"REVOKED")
        with self.assertRaises(ValueError):self.finish("Architecture",t)
        self.assertEqual(self.snap()["projects"][0]["state"],"hold")
        self.assertFalse(any(a["role"]=="Architecture" for a in self.snap()["agents"]))
        self.assertIsNone(self.claim("Evidence"))
    def test_real_worker_subprocess_and_http(self):
        # Worker credentials stored in a temporary external test directory.
        self.create()
        e=studio.Studio(self.db);server=studio.create_server(e)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        try:
            for role in ("Architecture","Evidence","Build"):
                r=subprocess.run([sys.executable,"-B",str(ROOT/"scripts/studio_worker.py"),"--port",str(server.server_port),"--credential",str(self.root/(role+".json")),"--once"],capture_output=True,text=True,timeout=12)
                self.assertEqual(r.returncode,0,r.stdout+r.stderr)
                self.assertIn("VERIFIED_READ_ONLY_RESULT",r.stdout)
            self.assertEqual(self.snap()["projects"][0]["state"],"complete")
            base=f"http://127.0.0.1:{server.server_port}"
            page=urllib.request.urlopen(base+"/",timeout=3).read()
            token=re.search(rb'name="studio-token" content="([a-zA-Z0-9_-]{43})"',page).group(1).decode()
            req=urllib.request.Request(base+"/api/control",data=b'{"action":"snapshot","args":{}}',headers={"Content-Type":"application/json","Origin":base,"X-Studio-Token":token})
            with urllib.request.urlopen(req,timeout=3) as res:out=json.load(res)
            self.assertEqual(out["projects"][0]["state"],"complete")
            self.assertEqual(sum(a["online"] for a in out["agents"]),3)
        finally:server.shutdown();server.server_close();thread.join(timeout=5)
if __name__=="__main__":unittest.main()

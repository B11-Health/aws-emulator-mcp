"""Test the fresh local install and assistant-to-Studio workflow."""
import json,os,sys,tempfile,threading,time,unittest,subprocess,socket
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import studio_quickstart as q
import studio_operator_mcp as op
from studio import create_server

class FirstRunTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.dir=Path(self.tmp.name)/"studio home"
    def test_first_setup_and_repeat_preserve_credentials(self):
        d=q.prepare(self.dir)
        files={p.name:p.read_bytes() for p in d.glob("*.json")}
        self.assertEqual(len(files),6)
        self.assertEqual(q.prepare(d),d)
        self.assertEqual(files,{p.name:p.read_bytes() for p in d.glob("*.json")})
        cfg=q.config(d,8790)
        self.assertEqual(set(cfg["mcpServers"]),{"aws-ecosystem","aws-studio","aws-advisor"})
        for p in d.glob("*.json"):
            token=json.loads(p.read_bytes()).get("token")
            if token:self.assertNotIn(token,json.dumps(cfg))
    def test_no_overwrite_existing_directory(self):
        self.dir.mkdir()
        marker=self.dir/"notes.txt";marker.write_text("keep me")
        with self.assertRaises(ValueError):q.prepare(self.dir)
        self.assertEqual(list(self.dir.iterdir()),[marker])
    def test_invalid_credential_refused(self):
        d=q.prepare(self.dir)
        f=d/"architecture.json";raw=json.loads(f.read_bytes());raw["token"]="invalid"
        f.write_text(json.dumps(raw))
        with self.assertRaises(ValueError):q.prepare(d)
        self.assertEqual(json.loads(f.read_bytes())["token"],"invalid")
    def test_actual_launcher_workers_and_assistant(self):
        d=q.prepare(self.dir)
        original=create_server
        check=[]
        def hooked(engine,port):
            s=original(engine,port);serve=s.serve_forever
            def verify_run(poll_interval=.2):
                thread=threading.Thread(target=serve,daemon=True);thread.start()
                try:
                    c=op.StudioClient(s.server_port)
                    end=time.monotonic()+12
                    while time.monotonic()<end:
                        if sum(a["online"] for a in c.status()["workers"])==4:break
                        time.sleep(.2)
                    else:self.fail("Four workers did not connect")
                    args=q.config(d,s.server_port)["mcpServers"]["aws-studio"]
                    def rpc(name,arguments):
                        req={"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":name,"arguments":arguments}}
                        r=subprocess.run([args["command"],*args["args"]],input=json.dumps(req)+"\n",capture_output=True,text=True,encoding="utf-8",timeout=10)
                        self.assertEqual(r.returncode,0,r.stderr)
                        result=json.loads(r.stdout)["result"]
                        self.assertFalse(result.get("isError"),result)
                        return json.loads(result["content"][0]["text"])
                    self.assertEqual(len(rpc("studio_status",{})["workers"]),4)
                    id=rpc("studio_queue_review",{"title":"Fresh assistant review","application_id":"order-intake","allow_host":True})["project"]
                    end=time.monotonic()+12
                    while time.monotonic()<end:
                        p=next(x for x in c.status()["projects"] if x["id"]==id)
                        if p["state"]=="complete":break
                        time.sleep(.2)
                    else:self.fail("Review did not complete")
                    self.assertEqual(len(p["tasks"]),3)
                    self.assertEqual(rpc("studio_task_output",{"task_id":p["tasks"][-1]["id"]})["status"],"HOLD_DEPLOYMENT")
                    adv=rpc("studio_advisors",{})["advisors"][0]
                    r=rpc("studio_assign_advice",{"project_id":id,"advisor_id":adv["id"],"question":"What is still unverified?"})
                    self.assertIn("request",r)
                    self.assertEqual(c.status()["release"],"HOLD")
                    check.append("PASS")
                finally:s.shutdown();thread.join(timeout=5)
            s.serve_forever=verify_run
            return s
        with patch.object(q,"create_server",side_effect=hooked):
            q.run(d,0,False)
        self.assertEqual(check,["PASS"])
        self.assertEqual(q.prepare(d),d)
if __name__=="__main__":unittest.main()

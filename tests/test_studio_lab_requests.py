"""Local request lifecycle and stdio boundaries; fixtures are not execution evidence."""
import datetime as dt,json,sys,tempfile,threading,unittest,subprocess
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import studio_lab_requests as q
import studio_lab as lab
import studio
from studio_control import Control
class RequestTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.db=self.root/"state.sqlite"
        self.q=q.Requests(Control(self.db))
    def create(self):return self.q.api("create",{})
    def current(self,r):
        return next(x for x in self.q.api("snapshot",{})["requests"] if x["id"]==r["id"])
    def clock(self,r):
        t=self.current(r)["claimed"]
        sample={"hostBefore":t,"runner":t,"hostAfter":t}
        return {"before":dict(sample),"after":dict(sample)}
    def fixture(self,r):
        d=json.loads((ROOT/lab.REFERENCE).read_bytes())
        d["run"]="ecosys-"+"a"*24
        d["cases"][0]["cleanup"][0]["resource"]=d["run"]+" stream"
        t=dt.datetime.fromtimestamp(self.current(r)["claimed"],dt.timezone.utc)
        d["started"]=d["finished"]=t.isoformat()
        return json.dumps(d).encode()
    def test_pending_no_executor_or_path(self):
        r=self.create()
        self.assertEqual(r["state"],"pending");self.assertEqual(r["contract"]["maxRunnerSeconds"],35)
        self.assertEqual(q.digest(r["contract"]),r["digest"])
        for action,args in [("approve",{"request":r["id"]}),("run",{}),("create",{"command":"anything"}),("create",{"path":"outside"})]:
            with self.assertRaises(ValueError):self.q.api(action,args)
        with patch.object(q.subprocess,"run") as launch:
            with self.assertRaises(ValueError):q.execute(self.q,r["id"],"0"*64)
            launch.assert_not_called()
        self.assertEqual(self.current(r)["state"],"pending")
    def test_atomic_one_claim_and_single_running(self):
        r=self.create()
        def claim(_):
            try:self.q.claim(r["id"],r["digest"]);return True
            except ValueError:return False
        with ThreadPoolExecutor(max_workers=2) as p:self.assertEqual(sum(p.map(claim,range(2))),1)
        other=self.create()
        with self.assertRaises(ValueError):self.q.claim(other["id"],other["digest"])
        self.q.fail(r["id"]);self.assertEqual(self.current(r)["state"],"hold")
        with self.assertRaises(ValueError):self.q.claim(r["id"],r["digest"])
    def test_expiry_cancel_and_contract_tampering(self):
        r=self.create()
        with patch.object(q,"now",return_value=r["expires"]):
            self.assertEqual(self.current(r)["state"],"expired")
            with self.assertRaises(ValueError):self.q.claim(r["id"],r["digest"])
        r=self.create();self.q.api("cancel",{"request":r["id"]})
        with self.assertRaises(ValueError):self.q.claim(r["id"],r["digest"])
        r=self.create()
        with self.q.c.tx() as db:db.execute("UPDATE lab_requests SET contract='{}' WHERE id=?",(r["id"],))
        with self.assertRaises(ValueError):self.q.claim(r["id"],r["digest"])
    def test_stale_report_refused_and_completion_persisted(self):
        r=self.create();self.q.claim(r["id"],r["digest"])
        with self.assertRaises(ValueError):self.q.finish(r["id"],(ROOT/lab.REFERENCE).read_bytes(),self.clock(r))
        raw=self.fixture(r);done=self.q.finish(r["id"],raw,self.clock(r))
        self.assertEqual(done["state"],"complete");self.assertEqual(done["report_hash"],lab.sha(raw))
        with self.assertRaises(ValueError):self.q.finish(r["id"],raw,self.clock(r))
        other=self.create();self.q.claim(other["id"],other["digest"])
        with self.assertRaises(ValueError):self.q.finish(other["id"],self.fixture(other),self.clock(other))
        self.q.fail(other["id"])
        result=studio.Studio(self.db).action("lab_runs",{})["result"]
        self.assertEqual(result["runs"][0]["requestId"],r["id"])
        self.assertEqual(result["deployment"],"HOLD")
        with self.q.c.tx() as db:db.execute("UPDATE lab_requests SET clock='{}' WHERE id=?",(r["id"],))
        result=studio.Studio(self.db).action("lab_runs",{})["result"]
        self.assertFalse(result["runs"]);self.assertEqual(len(result["invalid"]),1)
        with self.q.c.tx() as db:db.execute("UPDATE lab_requests SET clock='{}' WHERE id=?",(r["id"],))
        result=studio.Studio(self.db).action("lab_runs",{})["result"]
        self.assertFalse(result["runs"]);self.assertEqual(len(result["invalid"]),1)
        with self.q.c.tx() as db:db.execute("UPDATE lab_requests SET clock='{}' WHERE id=?",(r["id"],))
        result=studio.Studio(self.db).action("lab_runs",{})["result"]
        self.assertFalse(result["runs"]);self.assertEqual(len(result["invalid"]),1)
        with self.q.c.tx() as db:db.execute("UPDATE lab_requests SET clock='{}' WHERE id=?",(r["id"],))
        result=studio.Studio(self.db).action("lab_runs",{})["result"]
        self.assertFalse(result["runs"]);self.assertEqual(len(result["invalid"]),1)
    def test_expired_running_no_late_result(self):
        r=self.create();self.q.claim(r["id"],r["digest"]);raw=self.fixture(r)
        with patch.object(q,"now",return_value=self.current(r)["claimed"]+q.RUN_WINDOW):
            self.assertEqual(self.current(r)["state"],"hold")
            with self.assertRaises(ValueError):self.q.finish(r["id"],raw,self.clock(r))
    def test_measured_clock_domains(self):
        claimed=100;deadline=190
        clock={"before":{"hostBefore":103,"runner":105.5,"hostAfter":104},
               "after":{"hostBefore":108,"runner":110.5,"hostAfter":109}}
        with patch.object(q.time,"time",return_value=110):
            q.check_clock(clock,claimed,deadline,106,110)
            for start,end in ((105.49,110),(106,110.51),(1,2)):
                with self.assertRaises(ValueError):q.check_clock(clock,claimed,deadline,start,end)
            bad=json.loads(json.dumps(clock));bad["after"]["runner"]=150
            with self.assertRaises(ValueError):q.check_clock(bad,claimed,deadline,106,110)
            bad=json.loads(json.dumps(clock));bad["before"]["runner"]=99
            with self.assertRaises(ValueError):q.check_clock(bad,claimed,deadline,106,110)
    def test_local_preflight_failure_consumes_ticket(self):
        r=self.create()
        with patch.object(q,"binary_check",side_effect=ValueError("no pinned binary")),patch.object(q,"host_prefix",return_value=[]),patch.object(q.subprocess,"run") as launch:
            with self.assertRaises(ValueError):q.execute(self.q,r["id"],r["digest"])
            launch.assert_not_called()
        self.assertEqual(self.current(r)["state"],"hold")
    def test_actual_mcp_default_and_optin(self):
        s=studio.create_server(studio.Studio(self.db))
        thread=threading.Thread(target=s.serve_forever,daemon=True);thread.start()
        try:
            def rpc(method,params,opt=False):
                cmd=[sys.executable,"-B",str(ROOT/"scripts/studio_chat_mcp.py"),"--port",str(s.server_port)]
                if opt:cmd.append("--allow-lab-requests")
                r=subprocess.run(cmd,input=json.dumps({"jsonrpc":"2.0","id":1,"method":method,"params":params})+"\n",capture_output=True,text=True,encoding="utf-8",timeout=10)
                self.assertEqual(r.returncode,0,r.stderr);return json.loads(r.stdout)
            self.assertNotIn("studio_request_lab",{x["name"] for x in rpc("tools/list",{})["result"]["tools"]})
            self.assertIn("error",rpc("tools/call",{"name":"studio_request_lab","arguments":{}}))
            r=rpc("tools/call",{"name":"studio_request_lab","arguments":{}},True)["result"]
            self.assertFalse(r.get("isError"),r)
            row=json.loads(r["content"][0]["text"]);self.assertEqual(row["state"],"pending")
            self.assertIn("error",rpc("tools/call",{"name":"studio_approve_lab","arguments":{}},True))
            self.assertEqual(self.current(row)["state"],"pending")
        finally:s.shutdown();s.server_close();thread.join(timeout=5)
if __name__=="__main__":unittest.main()

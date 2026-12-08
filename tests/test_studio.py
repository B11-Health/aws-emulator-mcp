"""Offline Studio actions and real loopback HTTP regression tests."""
import json,re,sys,threading,unittest,http.client
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import studio

class StudioTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.engine=studio.Studio()
        cls.server=studio.create_server(cls.engine)
        cls.thread=threading.Thread(target=cls.server.serve_forever,daemon=True);cls.thread.start()
        cls.origin="http://127.0.0.1:"+str(cls.server.server_port)
        status,headers,body=cls.request("GET","/")
        assert status==200
        cls.token=re.search(rb'name="studio-token" content="([a-zA-Z0-9_-]{43})"',body).group(1).decode()
    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown();cls.server.server_close();cls.thread.join(timeout=5)
    @classmethod
    def request(cls,method,path,body=None,headers=None):
        conn=http.client.HTTPConnection("127.0.0.1",cls.server.server_port,timeout=8)
        try:
            conn.request(method,path,body=body,headers=headers or {})
            r=conn.getresponse()
            return r.status,dict(r.getheaders()),r.read()
        finally:conn.close()
    def post(self,name,args,override=None):
        headers={"Content-Type":"application/json","Origin":self.origin,"X-Studio-Token":self.token}
        headers.update(override or {})
        status,_,raw=self.request("POST","/api/action",json.dumps({"action":name,"args":args}),headers)
        return status,json.loads(raw)
    def action(self,name,args):
        status,result=self.post(name,args)
        self.assertEqual(status,200,result)
        self.assertEqual(result["limits"],studio.LIMITS)
        self.assertEqual(result["activity"][-1]["status"],"hold")
        self.assertEqual(len(result["activity"]),2)
        self.assertGreaterEqual(result["activity"][0]["durationMs"],0)
        return result["result"]
    def test_real_snapshot(self):
        status,headers,raw=self.request("GET","/api/snapshot")
        self.assertEqual(status,200)
        d=json.loads(raw)
        self.assertEqual(d["summary"]["modeledServices"],456)
        self.assertEqual(d["summary"]["operationsWithResponse"],122)
        self.assertEqual(len(d["portfolio"]["applications"]),5)
        self.assertEqual(len(d["diagnostics"]["cases"]),3)
        self.assertEqual(d["limits"]["agentConnection"],"NOT_CONFIGURED")
        self.assertEqual(d["limits"]["currentHealth"],"NOT_CHECKED")
        self.assertEqual(headers["Cache-Control"],"no-store")
    def test_local_host_permission_and_production_hold(self):
        req="forced_retry_idempotency"
        self.assertEqual(self.action("assess",{"requirements":req})["verdict"],"REQUIRES_HOST_APPROVAL")
        fit=self.action("assess",{"requirements":req,"allow_host":True})
        self.assertEqual(fit["selectedApplication"],"worker-recovery")
        prod=self.action("assess",{"requirements":req,"allow_host":True,"target":"production"})
        self.assertEqual(prod["verdict"],"PRODUCTION_PARITY_UNVERIFIED")
        self.assertIsNone(prod["selectedApplication"])
    def test_architecture_recorded_failure(self):
        d=self.action("plan",{"requirements":"lambda_direct_tls"})
        self.assertEqual(d["verdict"],"BLOCKED_BY_RECORDED_FAILURE")
        self.assertIn("_ssl",d["candidates"][0]["blockers"][0]["detail"])
    def test_evidence_and_diagnostic_actions(self):
        e=self.action("evidence",{"application_id":"worker-recovery"})
        self.assertEqual(e["claimEvidence"]["forced_retry_idempotency"]["effect-after-retry"],1)
        d=self.action("diagnose",{"run_id":next(iter(self.engine.diag))})
        self.assertEqual([x["decision"] for x in d["decisions"]],["HEALTHY","REPAIR","HEALTHY"])
        self.assertEqual(d["repairAuthority"],"NONE")
    def test_search_and_pagination(self):
        d=self.action("discover",{"query":"dynamodb","limit":1})
        self.assertEqual(len(d["results"]),1)
        self.assertEqual(d["nextOffset"],1)
        e=self.action("discover",{"query":"dynamodb","limit":1,"offset":1})
        self.assertNotEqual(e["results"][0]["id"],d["results"][0]["id"])
    def test_source_preview_never_deploys(self):
        d=self.action("candidate",{})
        self.assertEqual(d["status"],"HOLD_DEPLOYMENT")
        self.assertFalse(d["dependenciesPackaged"])
        self.assertEqual(d["templateStructure"]["resources"],9)
    def test_unknown_action_and_arguments(self):
        for name,args in (("execute",{}),("repair",{}),("candidate",{"path":"outside"}),("evidence",{"application_id":"../private.pem"}),("assess",{"requirements":"order_input_validation","allow_host":"true"})):
            status,d=self.post(name,args)
            self.assertEqual(status,400,d)
            self.assertIn("error",d)
    def test_origin_token_and_host(self):
        for override in ({"Origin":"https://example.invalid"},{"X-Studio-Token":"wrong"},{"Host":"example.invalid"}):
            status,_=self.post("candidate",{},override)
            self.assertEqual(status,403)
    def test_static_allowlist_and_csp(self):
        for path in ("/","/studio.css","/studio.js"):
            status,headers,raw=self.request("GET",path)
            self.assertEqual(status,200)
            self.assertIn("frame-ancestors 'none'",headers["Content-Security-Policy"])
            self.assertEqual(headers["X-Content-Type-Options"],"nosniff")
            self.assertTrue(raw)
        for path in ("/../scripts/studio.py","/favicon.ico","/api/action","/studio.js?other"):
            self.assertEqual(self.request("GET",path)[0],404)
    def test_duplicate_json_and_wrong_content_type(self):
        headers={"Content-Type":"application/json","Origin":self.origin,"X-Studio-Token":self.token}
        raw=b'{"action":"candidate","action":"execute","args":{}}'
        self.assertEqual(self.request("POST","/api/action",raw,headers)[0],400)
        self.assertEqual(self.post("candidate",{},{"Content-Type":"text/plain"})[0],400)
if __name__=="__main__":unittest.main()

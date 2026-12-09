"""Real subprocess tests and actual offline companion integration."""
import asyncio,json,os,shutil,subprocess,sys,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import unified_mcp as u
FIXTURE='''import json,sys,time
names=json.loads(sys.argv[1]) if len(sys.argv)>1 else ["development_guide"]
for line in sys.stdin:
 m=json.loads(line)
 if "id" not in m:continue
 rid=m["id"];method=m["method"];p=m.get("params",{})
 if method=="initialize":r={"protocolVersion":"2025-11-25"}
 elif method=="tools/list":r={"tools":[{"name":n,"inputSchema":{"type":"object"}} for n in names]}
 elif method=="tools/call":
  args=p["arguments"]
  if args.get("timeout"):time.sleep(2)
  if args.get("bad_id"):rid+=1
  if args.get("rpc_error"):
   print(json.dumps({"jsonrpc":"2.0","id":rid,"error":{"code":-32602,"message":"child refusal"}}),flush=True);continue
  r={"content":[{"type":"text","text":p["name"]}],"isError":bool(args.get("failure"))}
 else:r={}
 print(json.dumps({"jsonrpc":"2.0","id":rid,"result":r}),flush=True)
'''
def call(name,args=None,rid=1,meta=None):
    p={"name":name,"arguments":args or {}}
    if meta:p["_meta"]=meta
    return {"jsonrpc":"2.0","id":rid,"method":"tools/call","params":p}
class GatewayTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.f=Path(self.tmp.name)/"fixture.py";self.f.write_text(FIXTURE)
        self.g=u.Gateway([self.child(["development_guide"]),self.child(["lab_run"])])
        self.addAsyncCleanup(self.g.close);await self.g.start()
    def child(self,names,native=False):
        return u.Backend("fixture",[sys.executable,"-B",str(self.f),json.dumps(names)],native=native)
    async def test_route_and_errors(self):
        r=await self.g.handle({"jsonrpc":"2.0","id":1,"method":"tools/list"})
        self.assertEqual([x["name"] for x in r["result"]["tools"]],["development_guide","lab_run"])
        for n in ("development_guide","lab_run"):
            r=await self.g.handle(call(n,rid="client"))
            self.assertEqual(r["id"],"client");self.assertEqual(r["result"]["content"][0]["text"],n)
        self.assertTrue((await self.g.handle(call("lab_run",{"failure":True})))["result"]["isError"])
        self.assertEqual((await self.g.handle(call("lab_run",{"rpc_error":True})))["error"]["message"],"child refusal")
    async def test_unknown_notification_never_dispatched(self):
        before=[b.sequence for b in self.g.backends]
        self.assertIn("error",await self.g.handle(call("arbitrary_shell")))
        x=call("lab_run");del x["id"]
        self.assertIsNone(await self.g.handle(x))
        self.assertEqual(before,[b.sequence for b in self.g.backends])
    async def test_overlap(self):
        g=u.Gateway([self.child(["same"]),self.child(["same"])])
        try:
            with self.assertRaises(u.BackendFailure):await g.start()
        finally:await g.close()
    async def test_native_exact_inventory(self):
        good=self.child(sorted(u.NATIVE_REQUIRED),True)
        try:self.assertEqual({x["name"] for x in await good.start()},u.NATIVE_TOOLS)
        finally:await good.close()
        bad=self.child(sorted(u.NATIVE_REQUIRED|{"aws_sdk_invoke"}),True)
        try:
            with self.assertRaises(u.BackendFailure):await bad.start()
        finally:await bad.close()
    async def test_no_retry_after_bad_id(self):
        b=self.g.backends[1];before=b.sequence
        r=await self.g.handle(call("lab_run",{"bad_id":True}))
        self.assertIn("outcome unknown",r["error"]["message"])
        self.assertIn("error",await self.g.handle(call("lab_run")))
        self.assertEqual(b.sequence,before+1)
        self.assertIn("result",await self.g.handle(call("development_guide")))
    async def test_timeout(self):
        b=self.g.backends[1];before=b.sequence
        with self.assertRaisesRegex(u.BackendFailure,"outcome unknown"):
            await b.call("tools/call",{"name":"lab_run","arguments":{"timeout":True}},timeout=.05)
        with self.assertRaisesRegex(u.BackendFailure,"unavailable"):await b.call("tools/list",{})
        self.assertEqual(b.sequence,before+1)
    async def test_protocol(self):
        r=await self.g.handle({"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18"}})
        self.assertEqual(r["result"]["protocolVersion"],"2025-06-18")
        meta={u.META_VERSION:u.VERSIONS[0],u.META_CAPS:{}}
        r=await self.g.handle(call("development_guide",meta=meta))
        self.assertEqual(r["result"]["resultType"],"complete")
        self.assertEqual(r["result"]["_meta"][u.META_SERVER],u.INFO)
        meta.pop(u.META_CAPS);self.assertIn("error",await self.g.handle(call("development_guide",meta=meta)))
    async def test_shutdown(self):
        await self.g.close();self.assertTrue(all(b.process.returncode is not None for b in self.g.backends))
class IntegrationTests(unittest.TestCase):
    def test_strict_json(self):
        for raw in (b'{"id":1,"id":2}',b'{"x":NaN}',b'{"x":1e999}',b'{"x":"\\ud800"}'):
            with self.assertRaises((ValueError,UnicodeError)):u.parse(raw)
    def test_profiles_and_environment(self):
        with patch.dict(os.environ,{"AWS_ACCESS_KEY_ID":"fixture","AWS_EMULATOR_MCP_ISOLATED_LAB":"1","AWS_ENDPOINT_URL":"fixture"}):
            self.assertEqual(len(u.commands()),1)
            self.assertNotIn("AWS_ACCESS_KEY_ID",u.commands()[0].env)
            self.assertNotIn("AWS_EMULATOR_MCP_ISOLATED_LAB",u.commands()[0].env)
            with patch.object(u.shutil,"which",return_value="/fixture/node"):
                b=u.commands(live=True);self.assertEqual(len(b),2);self.assertEqual(b[1].command[-1],"mcp")
            with patch.object(u.sys,"platform","linux"):
                b=u.commands(native=True);self.assertTrue(b[1].native)
                self.assertNotIn("AWS_EMULATOR_MCP_ISOLATED_LAB",b[1].env)
        with self.assertRaises(ValueError):u.commands(True,True)
    def test_actual_offline_stdio_and_frame_limits(self):
        launcher=[sys.executable,"-B",str(ROOT/"scripts/unified_mcp.py")]
        r=subprocess.run(launcher+["--config"],capture_output=True,check=True,timeout=8)
        cfg=json.loads(r.stdout)["mcpServers"]["aws-agent-local"]
        self.assertNotIn("--live",cfg["args"]);self.assertNotIn("--native",cfg["args"])
        raw=b'{"jsonrpc":"2.0","id":1,"method":"tools/list"}\n'+b'x'*(u.INPUT_LIMIT+8)+b'\n'+b'{"id":1,"id":2}\n'+u.encode(call("development_pattern",{"pattern_id":"transactional-event-outbox"}))+b'\n'
        r=subprocess.run(launcher,input=raw,capture_output=True,check=True,timeout=20)
        a,b,c,d=[json.loads(x) for x in r.stdout.splitlines()]
        self.assertEqual(len(a["result"]["tools"]),15)
        self.assertEqual(b["error"]["code"],-32600);self.assertEqual(c["error"]["code"],-32700)
        p=json.loads(d["result"]["content"][0]["text"])
        self.assertEqual(len(p["evidence"]["assertions"]),31)
        self.assertEqual(p["productionParity"],"UNVERIFIED")
if __name__=="__main__":unittest.main()

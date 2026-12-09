"""Single local stdio MCP entry point. Backends remain separate processes.

Offline by default. --native uses the existing native Linux/WSL adapter;
--live uses the existing isolated Docker launcher. No model-callable
backend switch, arbitrary command, or new execution authority.
"""
import argparse
import asyncio
import json
import os
import re
import shutil
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
INFO={"name":"aws-emulator-agent","version":"0.2.0"}
VERSIONS=("2026-07-28","2025-11-25","2025-06-18","2025-03-26")
CAPS={"tools":{"listChanged":False}}
META_VERSION="io.modelcontextprotocol/protocolVersion"
META_CAPS="io.modelcontextprotocol/clientCapabilities"
META_SERVER="io.modelcontextprotocol/serverInfo"
INPUT_LIMIT=262144
OUTPUT_LIMIT=8*1024*1024
INSTRUCTIONS=("Use development_guide first. Historical results are not live evidence. "
    "Use the actual connected tools and verify local emulator identity. No real AWS, "
    "deployment, arbitrary host execution, or production parity is authorized.")
NATIVE_TOOLS=frozenset("""emulator_status emulator_doctor emulator_health emulator_identity
s3_create_bucket s3_list_buckets s3_list_objects s3_put_object s3_get_object
s3_delete_object s3_delete_bucket dynamodb_create_table dynamodb_put_item
dynamodb_list_tables dynamodb_describe_table dynamodb_get_item dynamodb_delete_table
sqs_create_queue sqs_list_queues sqs_send_message sqs_receive_messages sqs_delete_message
sqs_delete_queue emulator_self_test emulator_order_demo lab_catalog lab_run""".split())
NATIVE_REQUIRED=NATIVE_TOOLS|{"emulator_start","emulator_stop"}

def encode(v):
    return json.dumps(v,ensure_ascii=False,allow_nan=False,separators=(",",":")).encode("utf-8")
def parse(raw):
    def pairs(items):
        d={}
        for k,v in items:
            if k in d:raise ValueError("duplicate key")
            d[k]=v
        return d
    def invalid(_):raise ValueError("nonfinite")
    d=json.loads(raw,object_pairs_hook=pairs,parse_constant=invalid)
    encode(d)
    return d
def error(rid,code,message):
    return {"jsonrpc":"2.0","id":rid,"error":{"code":code,"message":message}}
def ok(rid,result):
    return {"jsonrpc":"2.0","id":rid,"result":result}

class BackendFailure(Exception):pass
class Backend:
    def __init__(self,label,command,env=None,native=False):
        self.label,self.command,self.env,self.native=label,command,env,native
        self.process=None
        self.failed=False
        self.sequence=0
    async def start(self):
        self.process=await asyncio.create_subprocess_exec(*self.command,
            stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,
            stderr=None,cwd=ROOT,limit=OUTPUT_LIMIT,env=self.env)
        r=(await self.call("initialize",{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":INFO},timeout=180)).get("result",{})
        if r.get("protocolVersion") not in VERSIONS[1:]:raise BackendFailure("backend handshake refused")
        self.process.stdin.write(encode({"jsonrpc":"2.0","method":"notifications/initialized"})+b"\n")
        await asyncio.wait_for(self.process.stdin.drain(),5)
        r=(await self.call("tools/list",{})).get("result",{})
        tools=r.get("tools")
        if type(tools) is not list or not tools or len(tools)>256 or r.get("nextCursor"):
            raise BackendFailure("invalid or paginated backend catalog")
        if self.native:
            names=[t.get("name") for t in tools if type(t) is dict]
            if len(names)!=len(tools) or len(names)!=len(set(names)) or set(names)!=NATIVE_REQUIRED:
                raise BackendFailure("unexpected native tool inventory")
            tools=[t for t in tools if t["name"] in NATIVE_TOOLS]
        return tools
    async def call(self,method,params,timeout=120):
        if self.failed or self.process is None or self.process.returncode is not None:
            raise BackendFailure("backend unavailable; restart locally after inspection")
        self.sequence+=1
        rid=self.sequence
        data=encode({"jsonrpc":"2.0","id":rid,"method":method,"params":params})+b"\n"
        if len(data)>INPUT_LIMIT:raise BackendFailure("forwarded request too large")
        async def exchange():
            self.process.stdin.write(data)
            await self.process.stdin.drain()
            raw=await self.process.stdout.readline()
            if not raw or len(raw)>OUTPUT_LIMIT or not raw.endswith(b"\n"):raise ValueError("invalid response frame")
            msg=parse(raw)
            if (type(msg) is not dict or msg.get("jsonrpc")!="2.0" or type(msg.get("id")) is not int
                or msg["id"]!=rid or ("result" in msg)==("error" in msg)
                or type(msg.get("result",msg.get("error"))) is not dict):
                raise ValueError("invalid backend response")
            return msg
        try:return await asyncio.wait_for(exchange(),timeout)
        except (OSError,ValueError,RuntimeError,asyncio.TimeoutError,RecursionError):
            self.failed=True
            raise BackendFailure("backend response interrupted; operation outcome unknown; inspect before retrying") from None
    async def close(self):
        p=self.process
        if p is None or p.returncode is not None:return
        p.stdin.close()
        async def drain():
            while await p.stdout.read(65536):pass
        reader=asyncio.create_task(drain())
        try:
            for action,seconds in ((None,5),("terminate",5),("kill",3)):
                if p.returncode is not None:break
                if action:
                    try:getattr(p,action)()
                    except ProcessLookupError:break
                try:await asyncio.wait_for(p.wait(),seconds);break
                except asyncio.TimeoutError:pass
            if p.returncode is None:print("Backend shutdown unconfirmed; inspect its local process/container.",file=sys.stderr)
        finally:
            reader.cancel()
            await asyncio.gather(reader,return_exceptions=True)

class Gateway:
    def __init__(self,backends):
        self.backends=backends;self.routes={};self.tools=[]
    async def start(self):
        for backend in self.backends:
            for t in await backend.start():
                if (type(t) is not dict or type(t.get("name")) is not str
                    or not re.fullmatch("[A-Za-z0-9_.-]{1,128}",t["name"])
                    or type(t.get("inputSchema")) is not dict or t["name"] in self.routes):
                    raise BackendFailure("invalid tool or overlapping catalogs")
                self.routes[t["name"]]=backend;self.tools.append(t)
    async def close(self):
        results=await asyncio.gather(*(b.close() for b in reversed(self.backends)),return_exceptions=True)
        if any(isinstance(x,BaseException) for x in results):
            print("Backend shutdown not confirmed",file=sys.stderr)
    async def handle(self,msg):
        if type(msg) is not dict or msg.get("jsonrpc")!="2.0":return error(None,-32600,"Invalid Request")
        rid,method=msg.get("id"),msg.get("method")
        if (type(rid) not in (int,str,type(None)) or (type(rid) is str and len(rid)>256)
            or type(method) is not str or not method):
            return error(None,-32600,"Invalid Request")
        if "id" not in msg:return None
        params=msg.get("params",{})
        if type(params) is not dict or type(params.get("_meta",{})) is not dict:
            return error(rid,-32602,"Invalid params")
        meta=params.get("_meta",{});requested=meta.get(META_VERSION)
        if requested is not None and requested not in VERSIONS:return error(rid,-32022,"Unsupported protocol version")
        modern=requested==VERSIONS[0]
        if modern and type(meta.get(META_CAPS)) is not dict:return error(rid,-32602,"Missing client capabilities")
        if method=="server/discover":
            return ok(rid,{"resultType":"complete","supportedVersions":list(VERSIONS),"capabilities":CAPS,
                "instructions":INSTRUCTIONS,"_meta":{META_SERVER:INFO}})
        if method=="initialize" and not modern:
            v=params.get("protocolVersion")
            return ok(rid,{"protocolVersion":v if v in VERSIONS[1:] else VERSIONS[1],
                "capabilities":CAPS,"serverInfo":INFO,"instructions":INSTRUCTIONS})
        if method=="ping" and not modern:return ok(rid,{})
        if method=="tools/list":
            if params.get("cursor"):return error(rid,-32602,"Invalid cursor")
            result={"tools":self.tools}
        elif method=="tools/call":
            name,args=params.get("name"),params.get("arguments",{})
            if type(name) is not str or name not in self.routes or type(args) is not dict:
                return error(rid,-32602,"Unknown tool or invalid arguments")
            try:r=await self.routes[name].call("tools/call",{"name":name,"arguments":args})
            except BackendFailure as e:return error(rid,-32000,str(e))
            if "error" in r:return {**r,"id":rid}
            result=r["result"]
        else:return error(rid,-32601,"Method not found")
        if modern:result={**result,"resultType":"complete","_meta":{META_SERVER:INFO}}
        return ok(rid,result)

def commands(live=False,native=False):
    if live and native:raise ValueError("choose exactly one live backend")
    env={k:v for k,v in os.environ.items() if not k.upper().startswith("AWS_")}
    for key in ("PYTHONPATH","PYTHONHOME"):env.pop(key,None)
    backends=[Backend("historical",[sys.executable,"-B",str(ROOT/"scripts/ecosystem_mcp.py")],env)]
    if live:
        node=shutil.which("node")
        if not node:raise ValueError("Node.js 20+ required")
        backends.append(Backend("local Docker",[node,str(ROOT/"bin/aws-emulator-mcp.mjs"),"mcp"],env))
    if native:
        if sys.platform!="linux":raise ValueError("Run native mode inside Linux or WSL")
        if "AWS_EMULATOR_PORT" in os.environ:env={**env,"AWS_EMULATOR_PORT":os.environ["AWS_EMULATOR_PORT"]}
        backends.append(Backend("local native",[sys.executable,"-I","-B",str(ROOT/"src/aws_emulator_mcp/server.py")],env,native=True))
    return backends

async def serve(live=False,native=False):
    g=Gateway(commands(live,native))
    try:
        await g.start()
        stream=sys.stdin.buffer
        while True:
            raw=await asyncio.to_thread(stream.readline,INPUT_LIMIT+1)
            if not raw:break
            if len(raw)>INPUT_LIMIT:
                while raw and not raw.endswith(b"\n"):raw=await asyncio.to_thread(stream.readline,65536)
                reply=error(None,-32600,"Request exceeds input size limit")
            elif not raw.strip():continue
            else:
                try:msg=parse(raw)
                except (ValueError,UnicodeError,RecursionError):reply=error(None,-32700,"Parse error")
                else:reply=await g.handle(msg)
            if reply is not None:
                data=encode(reply)+b"\n"
                if len(data)>OUTPUT_LIMIT:data=encode(error(reply.get("id"),-32000,"Response too large; inspect operation outcome"))+b"\n"
                sys.stdout.buffer.write(data);sys.stdout.buffer.flush()
    finally:await g.close()

def main():
    p=argparse.ArgumentParser(description=__doc__)
    m=p.add_mutually_exclusive_group()
    m.add_argument("--live",action="store_true",help="Existing isolated Docker backend; may build/download image")
    m.add_argument("--native",action="store_true",help="Existing native Linux/WSL emulator; no lifecycle controls")
    p.add_argument("--config",action="store_true",help="Print local client configuration, no startup")
    a=p.parse_args()
    if a.native and sys.platform!="linux":
        print("Run --native inside Linux/WSL; see unified MCP guide.",file=sys.stderr);return 2
    if a.config:
        args=["-B",str(Path(__file__).resolve())]+(["--live"] if a.live else ["--native"] if a.native else [])
        print(json.dumps({"mcpServers":{"aws-agent-local":{"type":"stdio","command":sys.executable,"args":args}}},indent=2));return 0
    try:asyncio.run(serve(a.live,a.native));return 0
    except (BackendFailure,ValueError,OSError,asyncio.TimeoutError) as exc:
        print("Unified MCP stopped: "+str(exc)[:240]+". No automatic retry.",file=sys.stderr);return 2
    except KeyboardInterrupt:return 130
if __name__=="__main__":raise SystemExit(main())

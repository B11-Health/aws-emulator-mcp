"""Exercise the extracted distribution with real local workers and stdio MCP."""
import argparse,json,subprocess,sys,tempfile,threading,time,zipfile
from pathlib import Path
from unittest.mock import patch
import build_studio_distribution as build

def test(path):
    verified=build.verify(path)
    checks=[]
    with tempfile.TemporaryDirectory(prefix="studio-package-") as tmp:
        root=Path(tmp)/"extracted preview"
        root.mkdir()
        with zipfile.ZipFile(path) as z:z.extractall(root)
        assert not (root/".git").exists()
        sys.path.insert(0,str(root/"scripts"))
        import studio_quickstart as q
        import studio_operator_mcp as op
        assert Path(q.__file__).resolve().is_relative_to(root)
        manifest=json.loads((root/"plugin.json").read_bytes())
        entry=json.loads((root/"mcp.json").read_bytes())["mcpServers"]["aws-studio"]
        assert manifest["name"]=="aws-emulator-studio" and entry["type"]=="stdio"
        assert entry["args"]==["-B","${PLUGIN_ROOT}/scripts/studio_chat_mcp.py"]
        checks.append("portable manifest and extracted source")
        state=q.prepare(Path(tmp)/"private state")
        checks.append("new private state initialized")
        original=q.create_server
        def hooked(engine,port):
            s=original(engine,port);serve=s.serve_forever
            def run(poll_interval=.2):
                thread=threading.Thread(target=serve,daemon=True);thread.start()
                try:
                    client=op.StudioClient(s.server_port)
                    deadline=time.monotonic()+12
                    while time.monotonic()<deadline:
                        if sum(a["online"] for a in client.status()["workers"])==4:break
                        time.sleep(.2)
                    else:raise AssertionError("Workers did not connect")
                    checks.append("four actual worker processes")
                    def rpc(method,params,write=False):
                        command=[sys.executable,*[x.replace("${PLUGIN_ROOT}",str(root)) for x in entry["args"]],"--port",str(s.server_port)]
                        if write:command.append("--allow-queue")
                        req={"jsonrpc":"2.0","id":1,"method":method,"params":params}
                        p=subprocess.run(command,input=json.dumps(req)+"\n",capture_output=True,text=True,encoding="utf-8",timeout=12,cwd=root)
                        assert p.returncode==0,p.stderr
                        return json.loads(p.stdout)
                    names={t["name"] for t in rpc("tools/list",{})["result"]["tools"]}
                    assert names=={"application_catalog","application_evidence","application_assess","studio_status","studio_task_output"}
                    assert "error" in rpc("tools/call",{"name":"studio_queue_review","arguments":{"title":"Rejected","application_id":"order-intake"}})
                    checks.append("five read-only tools; queue refused by default")
                    def call(name,args={},write=False):
                        out=rpc("tools/call",{"name":name,"arguments":args},write)["result"]
                        assert not out.get("isError"),out
                        return json.loads(out["content"][0]["text"])
                    assert len(call("application_catalog")["applications"])==5
                    assert call("studio_status")["release"]=="HOLD"
                    checks.append("actual chat MCP catalog and status")
                    id=call("studio_queue_review",{"title":"Extracted package test","application_id":"order-intake","allow_host":True},True)["project"]
                    deadline=time.monotonic()+12
                    while time.monotonic()<deadline:
                        project=next(x for x in client.status()["projects"] if x["id"]==id)
                        if project["state"]=="complete":break
                        time.sleep(.2)
                    else:raise AssertionError("Project did not complete")
                    assert len(project["tasks"])==3 and all(t["state"]=="complete" for t in project["tasks"])
                    assert call("studio_task_output",{"task_id":project["tasks"][-1]["id"]})["status"]=="HOLD_DEPLOYMENT"
                    checks.append("explicit queue opt-in; three verified tasks; deployment HOLD")
                finally:s.shutdown();thread.join(timeout=5)
            s.serve_forever=run;return s
        with patch.object(q,"create_server",side_effect=hooked):q.run(state,0,False)
        assert q.prepare(state)==state
        checks.append("state persists; launcher cleans up owned workers")
    return {"status":"PASS","archive":verified,"checks":checks,"scope":"Extracted package and local stdio MCP; no ChatGPT client install, tunnel, or AWS execution"}
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--file",type=Path,required=True);a=p.parse_args()
    print(json.dumps(test(a.file),indent=2))

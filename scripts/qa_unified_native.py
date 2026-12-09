"""Fixed host-specific isolated acceptance test of the real unified native MCP."""
import hashlib,importlib.util,json,os,subprocess,sys,tempfile,time
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
HELPER=ROOT/"examples/infrastructure-lab/isolated_lab.py"
PIN="8dd760486668930f1bc859b3fcd8953355a32213aea030c0c1e4b6713df9a1eb"
BIN_PIN="d22feccbf8fe522ea9c90ce4cb4e4c197f8dcfdd1c3e83e0420a9fd2e5dd7462"
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def need(ok,msg):
    if not ok:raise RuntimeError(msg)
def rpc(i,name,args=None):
    return {"jsonrpc":"2.0","id":i,"method":"tools/call","params":{"name":name,"arguments":args or {}}}
def run(out):
    need(sha(HELPER)==PIN,"helper changed")
    spec=importlib.util.spec_from_file_location("isolated_lab",HELPER)
    lab=importlib.util.module_from_spec(spec);spec.loader.exec_module(lab)
    iso=lab.namespace()
    need(sha(lab.BINARY)==BIN_PIN,"emulator binary changed")
    version=subprocess.check_output([str(lab.BINARY),"-v"],text=True,timeout=4).strip().splitlines()
    need(version[0]==lab.PINNED_VERSION and version[-1]==lab.PINNED_COMMIT,"unexpected emulator")
    report={"scope":"Actual isolated native unified MCP experiment; no production parity claim","isolation":iso,"emulator":version,"binarySha256":BIN_PIN,
        "sourceSha256":{str(p.relative_to(ROOT)):sha(p) for p in (ROOT/"scripts/unified_mcp.py",ROOT/"src/aws_emulator_mcp/server.py",ROOT/"src/aws_emulator_mcp/labs.py",HELPER)},"passed":False}
    with tempfile.TemporaryDirectory(prefix="unified-native-home-") as d:
        env={"HOME":d,"PATH":"/usr/bin:/bin","LANG":"C.UTF-8","AWS_EC2_METADATA_DISABLED":"true"}
        proc=subprocess.Popen([str(lab.BINARY),"--bind","127.0.0.1","--port","9297","--telemetry","off","--auth","on","--idle-timeout","20"],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            lab.wait_ready(proc,Path(d))
            rows=[{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25"}},
                {"jsonrpc":"2.0","id":2,"method":"tools/list"},rpc(3,"development_guide"),
                rpc(4,"development_pattern",{"pattern_id":"transactional-event-outbox"}),rpc(5,"emulator_identity"),
                rpc(6,"lab_run",{"experiment":"s3-recovery"}),rpc(7,"s3_list_buckets"),rpc(8,"emulator_start"),rpc(9,"aws_sdk_invoke")]
            r=subprocess.run([sys.executable,"-B",str(ROOT/"scripts/unified_mcp.py"),"--native"],env=env,cwd=ROOT,
                input="\n".join(map(json.dumps,rows))+"\n",capture_output=True,text=True,encoding="utf-8",timeout=35)
            need(r.returncode==0,"gateway exited unsuccessfully")
            result={x["id"]:x for x in map(json.loads,r.stdout.splitlines())}
            need(set(result)==set(range(1,10)),"response inventory mismatch")
            def val(i):
                rr=result[i]["result"]
                need(not rr.get("isError"),"tool returned error: "+str(i))
                return json.loads(rr["content"][0]["text"])
            report["tools"]=[t["name"] for t in result[2]["result"]["tools"]]
            need(len(report["tools"])==42 and len(set(report["tools"]))==42,"tool inventory")
            report["guidePhases"]=len(val(3)["phases"])
            report["historicalOutboxAssertions"]=len(val(4)["evidence"]["assertions"])
            report["account"]=val(5)["Account"]
            need(report["account"]=="000000000000","unexpected account")
            report["lab"]=json.loads(result[6]["result"]["content"][0]["text"])
            report["remainingBuckets"]=val(7)["buckets"]
            report["refusedTools"]=[rows[i-1]["params"]["name"] for i in (8,9) if result[i].get("error",{}).get("code")==-32602]
            need(report["refusedTools"]==["emulator_start","aws_sdk_invoke"],"forbidden catalog leak")
            need(report["lab"].get("passed") is True and not result[6]["result"].get("isError"),"S3 lab failed")
            need(not report["remainingBuckets"],"bucket cleanup not empty")
            report["passed"]=True
        except Exception as exc:
            report["error"]=type(exc).__name__+": "+str(exc)[:200]
        finally:
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(timeout=3)
                except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=3)
            report["ownedEmulatorExited"]=proc.poll() is not None
            report["exitCode"]=proc.returncode
            report["passed"]=report["passed"] and proc.returncode==0
            with out.open("x",encoding="utf-8") as f:json.dump(report,f,indent=2);f.write("\n")
    print(json.dumps({"passed":report["passed"],"tools":len(report.get("tools",[])),"lab":report.get("lab"),"error":report.get("error"),"exitCode":report["exitCode"]}))
    return int(not report["passed"])
if __name__=="__main__":
    if len(sys.argv)!=2:raise SystemExit("usage: qa_unified_native.py NEW_REPORT_PATH (inside documented isolated namespace)")
    raise SystemExit(run(Path(sys.argv[1]).resolve()))

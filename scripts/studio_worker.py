"""Registered local read-only worker. No AI model, shell or AWS execution."""
import argparse,json,time,urllib.request,urllib.error
from pathlib import Path
from studio import Studio
from studio_control import ROLES,external,need

def request(base,token,action,args):
    raw=json.dumps({"action":action,"args":args},allow_nan=False).encode()
    req=urllib.request.Request(base+"/api/worker",data=raw,
        headers={"Content-Type":"application/json","Authorization":"Bearer "+token})
    # No proxies or redirects, no credentials sent to any other destination.
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,*args,**kwargs):return None
    with urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect()).open(req,timeout=8) as r:
        return json.load(r)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port",type=int,required=True)
    p.add_argument("--credential",type=Path,required=True)
    p.add_argument("--once",action="store_true",help="Claim at most one task and exit")
    a=p.parse_args()
    need(1024<=a.port<=65535,"invalid port")
    cred=json.loads(external(a.credential).read_bytes())
    need(set(cred)=={"id","token","role"} and cred["role"] in ROLES,"invalid credential")
    engine=Studio();base=f"http://127.0.0.1:{a.port}"
    print("Local worker ready: "+cred["role"],flush=True)
    while True:
        try:r=request(base,cred["token"],"claim",{})
        except urllib.error.HTTPError as exc:
            if exc.code in (400,403):
                print("Worker credential or request refused; stopped",flush=True);return 2
            if a.once:return 2
            time.sleep(2);continue
        except (OSError,ValueError):
            if a.once:return 2
            time.sleep(2);continue
        task=r["task"]
        if task is not None:
            need(task["role"]==cred["role"] and task["action"]==ROLES[cred["role"]],"role mismatch")
            args={"task":task["id"],"lease":task["lease"]}
            try:
                result=engine.action(task["action"],task["args"])["result"]
                reply=request(base,cred["token"],"complete",{**args,"result":result})
                print(task["id"]+" "+reply["status"],flush=True)
            except (ValueError,KeyError,OSError,RuntimeError):
                # A lost acknowledgement is not grounds to retry the task.
                # The server owns lease expiry and result acceptance.
                try:request(base,cred["token"],"fail",args)
                except (OSError,ValueError):pass
                print(task["id"]+" stopped; check coordinator",flush=True)
                if a.once:return 2
        if a.once:return 0
        time.sleep(1)
if __name__=="__main__":raise SystemExit(main())

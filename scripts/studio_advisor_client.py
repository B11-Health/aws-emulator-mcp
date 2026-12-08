"""Fixed loopback client for an explicitly registered advisory session."""
import argparse,json,urllib.request
from pathlib import Path
from studio_control import external,need

class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self,*args,**kwargs):return None
class Client:
    def __init__(self,port,credential):
        need(type(port) is int and 1024<=port<=65535,"invalid port")
        self.url=f"http://127.0.0.1:{port}/api/advisor"
        self.cred=json.loads(external(credential).read_bytes())
        need(set(self.cred)=={"id","token","kind"} and self.cred["kind"]=="advisor","invalid advisor credential")
        self.opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    def call(self,action,args):
        need(action in ("status","claim","submit"),"unsupported advisory action")
        request=urllib.request.Request(self.url,data=json.dumps({"action":action,"args":args},allow_nan=False).encode(),
            headers={"Content-Type":"application/json","Authorization":"Bearer "+self.cred["token"]})
        with self.opener.open(request,timeout=10) as r:return json.load(r)
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--port",type=int,default=8790);p.add_argument("--credential",type=Path,required=True)
    s=p.add_subparsers(dest="action",required=True)
    s.add_parser("status");s.add_parser("claim")
    submit=s.add_parser("submit");submit.add_argument("--response",type=Path,required=True)
    a=p.parse_args();c=Client(a.port,a.credential)
    args=json.loads(external(a.response).read_bytes()) if a.action=="submit" else {}
    print(json.dumps(c.call(a.action,args),indent=2))
if __name__=="__main__":main()

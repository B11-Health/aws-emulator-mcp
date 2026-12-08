"""Start Studio and its four local review workers with one command.

No downloads, package installs, model calls, cloud access, client config
edits or background service registration. Stop with Ctrl+C.
"""
import argparse,hashlib,json,os,subprocess,sys,webbrowser
from pathlib import Path
from studio import Studio,create_server
from studio_control import Control,ROLES,external,need
from studio_advice import Desk

ROOT=Path(__file__).resolve().parents[1]
DEFAULT=Path.home()/".aws-emulator-studio"
def prepare(directory):
    original=Path(directory).expanduser().absolute()
    need(not original.is_symlink(),"State directory must not be a symlink")
    d=external(original)
    need(d.parent.is_dir(),"Create the parent directory first")
    fresh=not d.exists()
    if fresh:d.mkdir(mode=0o700)
    need(d.is_dir(),"State directory required")
    if os.name=="posix":
        st=d.stat()
        need(st.st_uid==os.getuid() and not st.st_mode&0o077,"State directory must be private (chmod 700)")
    db=d/"command.sqlite"
    names=[r.lower()+".json" for r in ROLES]+["advisor.json"]
    marker=d/"setup.json"
    if fresh:
        c=Control(db);desk=Desk(c)
        for r in ROLES:c.register(r+" worker",r,d/(r.lower()+".json"))
        desk.register("Local AI advisor",d/"advisor.json")
        with marker.open("x",encoding="utf-8") as f:json.dump({"schemaVersion":1,"kind":"studio-quickstart"},f)
    else:
        need(marker.is_file() and not marker.is_symlink() and json.loads(marker.read_bytes())=={"schemaVersion":1,"kind":"studio-quickstart"},"Existing state is not a completed quickstart installation; do not overwrite")
        need(db.is_file() and not db.is_symlink(),"Missing state database")
        c=Control(db);Desk(c)
    # Validate existing credentials rather than silently reset or reregister.
    with c.tx() as conn:
        for name in names:
            path=d/name
            need(path.is_file() and not path.is_symlink(),"Missing or unsafe credential file")
            if os.name=="posix":need(not path.stat().st_mode&0o077,"Credential permissions are not private")
            data=json.loads(path.read_bytes())
            kind=name=="advisor.json"
            table="advisors" if kind else "agents"
            key="kind" if kind else "role"
            expected="advisor" if kind else next(r for r in ROLES if r.lower()+".json"==name)
            need(set(data)=={"id","token",key} and data[key]==expected and type(data["token"]) is str,"Credential format mismatch")
            row=conn.execute(f"SELECT * FROM {table} WHERE id=? AND revoked=0 AND token_hash=?",(data["id"],hashlib.sha256(data["token"].encode()).hexdigest())).fetchone()
            need(row is not None and (kind or row["role"]==expected),"Credential is invalid or revoked; preserve state and register manually")
    return d

def config(d,port):
    def entry(script,*args):
        return {"command":sys.executable,"args":["-B",str(ROOT/"scripts"/script),*map(str,args)]}
    return {"mcpServers":{
        "aws-ecosystem":entry("ecosystem_mcp.py"),
        "aws-studio":entry("studio_operator_mcp.py","--port",port),
        "aws-advisor":entry("studio_advisor_mcp.py","--port",port,"--credential",d/"advisor.json")}}

def run(d,port,open_browser=True):
    engine=Studio(d/"command.sqlite")
    workers=[]
    with create_server(engine,port) as server:
        try:
            for role in ROLES:
                workers.append(subprocess.Popen([sys.executable,"-B",str(ROOT/"scripts/studio_worker.py"),"--port",str(server.server_port),"--credential",str(d/(role.lower()+".json"))],cwd=ROOT,stdin=subprocess.DEVNULL))
            url=f"http://127.0.0.1:{server.server_port}"
            print("Studio: "+url+" | Local review workers; no live AWS | Ctrl+C to stop",flush=True)
            print("For AI connection, run studio_quickstart.py config in another terminal with the same state directory and port "+str(server.server_port)+".",flush=True)
            if open_browser:webbrowser.open(url)
            server.serve_forever(poll_interval=.2)
        except KeyboardInterrupt:pass
        finally:
            for p in workers:
                if p.poll() is None:p.terminate()
            for p in workers:
                try:p.wait(timeout=5)
                except subprocess.TimeoutExpired:p.kill();p.wait(timeout=3)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--state-dir",type=Path,default=DEFAULT)
    p.add_argument("--port",type=int,default=8790)
    p.add_argument("--no-browser",action="store_true")
    p.add_argument("action",nargs="?",choices=("run","setup","config"),default="run")
    a=p.parse_args()
    try:
        need(1024<=a.port<=65535,"Use a nonprivileged port")
        d=prepare(a.state_dir)
        if a.action=="config":print(json.dumps(config(d,a.port),indent=2))
        elif a.action=="setup":print(json.dumps({"status":"READY","stateDir":str(d),"cloudExecution":"NOT_INSTALLED_BY_QUICKSTART","release":"HOLD"}))
        else:run(d,a.port,not a.no_browser)
        return 0
    except (ValueError,OSError,RuntimeError) as exc:
        print("Studio setup stopped: "+str(exc),file=sys.stderr);return 2
if __name__=="__main__":raise SystemExit(main())

"""Optional isolated browser regression for Studio Command Center."""
import argparse,json,subprocess,tempfile,time,threading,urllib.request
from pathlib import Path
import websocket
import studio

def run(chrome):
    checks=[]
    with tempfile.TemporaryDirectory(prefix="studio-browser-") as tmp:
        root=Path(tmp);profile=root/"profile"
        engine=studio.Studio(root/"control.sqlite");server=studio.create_server(engine)
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        base=f"http://127.0.0.1:{server.server_port}"
        proc=subprocess.Popen([str(chrome),"--headless=new","--disable-gpu","--disable-background-networking","--disable-component-update","--disable-sync","--no-first-run","--remote-debugging-port=0","--remote-debugging-address=127.0.0.1","--user-data-dir="+str(profile),"about:blank"],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        w=None
        try:
            end=time.monotonic()+12
            while not (profile/"DevToolsActivePort").exists() and time.monotonic()<end:time.sleep(.1)
            port=int((profile/"DevToolsActivePort").read_text().splitlines()[0])
            tab=next(x for x in json.load(urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list",timeout=4)) if x["type"]=="page")
            w=websocket.create_connection(tab["webSocketDebuggerUrl"],timeout=6,suppress_origin=True)
            seq=0
            def call(m,a=None):
                nonlocal seq
                seq+=1;w.send(json.dumps({"id":seq,"method":m,"params":a or {}}))
                while True:
                    r=json.loads(w.recv())
                    if r.get("id")==seq:
                        if "error" in r:raise RuntimeError(r["error"])
                        return r.get("result",{})
            def ev(e):
                r=call("Runtime.evaluate",{"expression":e,"returnByValue":True})
                if "exceptionDetails" in r:raise RuntimeError(r["exceptionDetails"])
                return r["result"].get("value")
            def wait(label,e):
                end=time.monotonic()+8
                while time.monotonic()<end:
                    if ev(e):checks.append(label);return
                    time.sleep(.1)
                raise RuntimeError(label+" failed: "+str(ev("document.querySelector('#control-projects').innerText+' DESK '+document.querySelector('#desk-requests').innerText+' ERROR '+document.querySelector('#error').innerText")))
            def nav(pg):ev("document.querySelector('[data-page="+pg+"]').click()")
            def viewport(width,height):call("Emulation.setDeviceMetricsOverride",{"width":width,"height":height,"deviceScaleFactor":1,"mobile":width<800})
            def click(label):
                assert ev("(()=>{let b=[...document.querySelectorAll('.project-controls button')].find(x=>x.innerText==="+json.dumps(label)+");if(!b||b.disabled)return false;b.click();return true})()"),label
            call("Page.enable");viewport(1440,1000);call("Page.navigate",{"url":base})
            wait("overview loaded","document.querySelector('#overview')&&!document.querySelector('#overview').hidden")
            nav("command");wait("coordinator loaded","!document.querySelector('#control-content').hidden")
            ev("document.querySelector('#project-title').value='Browser QA';document.querySelector('#project-host').checked=true;document.querySelector('#project-create').click()")
            wait("UI create","document.querySelector('.project-card .panel-head .pill')?.textContent==='Queued'")
            click("Pause");wait("UI pause","document.querySelector('.project-card .panel-head .pill')?.textContent==='Paused'")
            click("Resume");wait("UI resume","document.querySelector('.project-card .panel-head .pill')?.textContent==='Queued'")
            click("Cancel");wait("UI cancel","document.querySelector('.project-card .panel-head .pill')?.textContent==='Canceled'")
            project=engine.control.control("create",{"title":"Advisory browser fixture","app":"order-intake","target":"local","allow_host":True})["project"]
            for role in ("Architecture","Evidence","Build"):
                path=root/(role+".json");engine.control.register(role,role,path)
                credential=json.loads(path.read_bytes())["token"]
                task=engine.control.worker(credential,"claim",{})["task"]
                engine.control.worker(credential,"complete",{"task":task["id"],"lease":task["lease"],"result":engine.action(task["action"],task["args"])["result"]})
            path=root/"advisor.json";engine.desk.register("Browser test advisor",path)
            credential=json.loads(path.read_bytes())["token"]
            nav("desk");wait("advisory desk loaded","!document.querySelector('#desk-content').hidden")
            ev("document.querySelector('#desk-question').value='Review fixture gaps';document.querySelector('#desk-create').click()")
            wait("UI advisory assignment","document.querySelector('#desk-requests').innerText.includes('Queued')")
            t=engine.desk.advisor(credential,"claim",{})["request"]
            assert t["context"]["project"]["id"]==project
            engine.desk.advisor(credential,"submit",{"request":t["id"],"lease":t["lease"],"contextSha256":t["contextSha256"],"message":"Fixture only <img src=x onerror=alert(1)>","references":[x["id"] for x in t["context"]["tasks"]],"limitations":"Synthetic browser test response."})
            ev("document.querySelector('#desk-refresh').click()")
            wait("advice awaits review","document.querySelector('#desk-requests').innerText.includes('Awaiting review')")
            ev("document.querySelector('#desk-requests button').click()")
            wait("advice rendered as text","document.querySelector('#desk-detail-body').innerText.includes('<img src=x onerror=alert(1)>')&&!document.querySelector('#desk-detail-body img')")
            ev("[...document.querySelectorAll('#desk-detail-body button')].find(x=>x.innerText==='Ask follow-up').click()")
            wait("follow-up selected","!document.querySelector('#desk-parent').hidden&&document.querySelector('#desk-project').disabled")
            ev("document.querySelector('#desk-question').value='What is the next test?';document.querySelector('#desk-create').click()")
            wait("follow-up queued","document.querySelector('#desk-requests').innerText.includes('Follow-up assignment')")
            ev("[...document.querySelectorAll('#desk-requests .advice-card')].find(x=>x.innerText.includes('Review fixture gaps')).querySelector('button').click()")
            wait("original response reopened","!document.querySelector('#desk-detail').hidden&&document.querySelector('#desk-detail-body').innerText.includes('Review fixture gaps')")
            ev("[...document.querySelectorAll('#desk-detail-body button')].find(x=>x.innerText==='Mark noted').click()")
            wait("advice noted","document.querySelector('#desk-requests').innerText.includes('Reviewed')&&document.querySelector('#desk-requests').innerText.includes('noted')")
            assert engine.control.control("snapshot",{})["deployment"]=="HOLD"
            for width,height in [(1440,1000),(1024,768),(768,1024),(390,844),(320,720)]:
                viewport(width,height)
                for pg in ("overview","command","desk","mission","plan","apps","diagnostics","build","capabilities","activity"):
                    nav(pg);time.sleep(.1)
                    d=ev("({client:document.documentElement.clientWidth,scroll:document.documentElement.scrollWidth,visual:visualViewport.width,shell:document.querySelector('.shell').getBoundingClientRect().width})")
                    assert width-20<=d["client"]<=width and d["scroll"]<=d["client"]+1 and d["shell"]<=d["client"]+1,(width,pg,d)
                checks.append(f"ten pages fit actual {width}px viewport")
        finally:
            if w:w.close()
            proc.terminate()
            try:proc.wait(timeout=5)
            except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=3)
            server.shutdown();server.server_close();thread.join(timeout=3)
    return {"schemaVersion":1,"scope":"isolated Chrome and disposable persistent project; actual clientWidth checks","checks":checks,"result":"PASS"}
if __name__=="__main__":
    p=argparse.ArgumentParser();p.add_argument("--chrome",type=Path,required=True);a=p.parse_args()
    print(json.dumps(run(a.chrome),indent=2))

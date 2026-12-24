"""Manual independent PC HTTPS + Edge owner-console acceptance, local synthetic fixtures only.

Run python -B -X utf8 -m tests.manual_pc_admin200_edge. Requires Edge/OpenSSL and local test-only
websocket-client (not an application dependency). No real accounts, remote hosts or production data.
"""
import base64, hashlib, json, os, subprocess, tempfile, time, urllib.request
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4
from tests.manual_admin192_edge import isolated_edge_fixture
from amadeus.web_pc_admin import open_pc_admin_preview
from research.clients.web_host_smoke import make_certificate
from research.clients.web_tls_fixture import _openssl_bin
from tests.test_web_transport import _serve


def main():
    import websocket
    edge=next((Path(os.getenv(k,""))/"Microsoft/Edge/Application/msedge.exe" for k in
               ("ProgramFiles(x86)","ProgramFiles") if (Path(os.getenv(k,""))/"Microsoft/Edge/Application/msedge.exe").is_file()),None)
    if not edge:raise SystemExit("Edge unavailable")
    with isolated_edge_fixture(prefix="amadeus-pc-admin200-") as directory:
        root=Path(directory).resolve();openssl=_openssl_bin();cert,key=make_certificate(openssl,root)
        pub=subprocess.check_output([openssl,"x509","-in",str(cert),"-noout","-pubkey"])
        der=subprocess.check_output([openssl,"pkey","-pubin","-outform","DER"],input=pub)
        pin=base64.b64encode(hashlib.sha256(der).digest()).decode("ascii")
        pw="synthetic-admin-"+str(uuid4())
        with open_pc_admin_preview(root,pw,cert,key) as (s,_), _serve(s):
            prof=root/"edge"
            args=[str(edge),"--user-data-dir="+str(prof),"--headless=new","--remote-debugging-port=0",
                  "--no-first-run","--no-default-browser-check","--disable-sync","--disable-extensions",
                  "--disable-background-networking","--disable-component-update","--no-proxy-server","--mute-audio",
                  "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1","--ignore-certificate-errors-spki-list="+pin,"about:blank"]
            proc=subprocess.Popen(args,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0),stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            ws=None
            try:
                deadline=time.monotonic()+20
                while time.monotonic()<deadline:
                    try:
                        port=int((prof/"DevToolsActivePort").read_text().splitlines()[0])
                        with urllib.request.urlopen("http://127.0.0.1:"+str(port)+"/json/list",timeout=1) as f: tabs=json.load(f)
                        url=next(t["webSocketDebuggerUrl"] for t in tabs if t["type"]=="page" and t["url"]=="about:blank")
                        assert urlparse(url).hostname=="127.0.0.1" and urlparse(url).port==port
                        ws=websocket.create_connection(url,timeout=8,suppress_origin=True);break
                    except (StopIteration,ValueError,OSError,IndexError):time.sleep(.1)
                assert ws,"Edge startup"
                seq=0;bad=[]
                def cmd(method,params=None):
                    nonlocal seq
                    seq+=1;ws.send(json.dumps({"id":seq,"method":method,"params":params or {}}))
                    while True:
                        m=json.loads(ws.recv())
                        if m.get("id")==seq:
                            if "error" in m:raise RuntimeError(str(m["error"]))
                            return m.get("result",{})
                        if m.get("method")=="Runtime.exceptionThrown":bad.append("js exception")
                        if m.get("method")=="Network.requestWillBeSent":
                            path=m["params"]["request"]["url"]
                            if path.startswith(("http:","https:")) and not path.startswith(s.origin+"/"): bad.append("external request")
                def js(code):
                    result=cmd("Runtime.evaluate",{"expression":code,"awaitPromise":True,"returnByValue":True})
                    if "exceptionDetails" in result:raise RuntimeError(result["exceptionDetails"]["text"])
                    return result["result"].get("value")
                def wait(code):
                    deadline=time.monotonic()+10
                    while time.monotonic()<deadline:
                        if js(code):return
                        time.sleep(.05)
                    raise AssertionError(code)
                for service in ("Network","Page","Runtime"):cmd(service+".enable")
                cmd("Page.navigate",{"url":s.origin+"/"});wait("location.pathname==='/' && document.readyState==='complete'")
                auth={"device_name":"Synthetic Admin","password":pw}
                assert js("fetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:"+json.dumps(json.dumps(auth))+"}).then(r=>r.status)") == 200
                cmd("Page.navigate",{"url":s.origin+"/admin"})
                wait("Boolean(document.querySelector('#content .hero'))")
                js("document.querySelector('[data-open=memory]').click()")
                wait("document.getElementById('content')?.textContent.includes('合成电脑研究日程')")
                js("Array.from(document.querySelectorAll('button')).find(x=>x.textContent==='核对完整原文').click()")
                wait("document.querySelector('#content').textContent.includes('分かった。｜知道了。')")
                js("document.querySelector('[data-view=rag]').click()");wait("document.querySelector('#content').textContent.includes('读书笔记')")
                js("document.querySelector('[data-view=persona]').click()");wait("document.querySelector('#content').textContent.includes('版本记录')")
                js("document.querySelector('#pw').value="+json.dumps(pw)+";document.querySelector('#unlock').requestSubmit()")
                wait("document.querySelector('#notice').textContent.includes('写入已解锁')&&document.querySelector('#pw').value===''")
                js("document.querySelector('#content textarea').value='PC fixture style'; Array.from(document.querySelectorAll('button')).find(x=>x.textContent==='保存为新版本').click()")
                wait("document.querySelector('#content').textContent.includes('当前版本 1')")
                js("document.querySelector('[data-view=tools]').click()");wait("document.querySelector('#content').textContent.includes('memory.lookup')")
                js("document.querySelector('[data-view=stickers]').click()");wait("document.querySelector('#notice').textContent.includes('未连接私人表情目录')")
                cmd("Emulation.setDeviceMetricsOverride",{"width":390,"height":844,"deviceScaleFactor":1,"mobile":True})
                assert js("document.documentElement.scrollWidth <= 392")
                assert not bad,bad
                print("PASS: isolated real PC HTTPS admin + Edge, five tabs, exact PC source, review list, step-up, save local persona, unavailable stickers, mobile width; no external request/JS exception")
            finally:
                if ws:
                    try:ws.send(json.dumps({"id":99999,"method":"Browser.close"}));ws.close()
                    except OSError:pass
                try:proc.wait(timeout=6)
                except subprocess.TimeoutExpired:proc.terminate();proc.wait(timeout=3)

if __name__=="__main__":main()

"""Manual Windows integration: isolated Edge profile + real synthetic admin TLS fixture.

Run python -B -X utf8 -m tests.manual_admin192_edge. Requires Edge/OpenSSL and local test-only
websocket-client (not an application dependency). No real accounts, remote hosts or production data.
"""
import base64, hashlib, json, os, subprocess, tempfile, time, urllib.request
from pathlib import Path
from urllib.parse import urlparse
from uuid import uuid4
from amadeus.web_admin_preview import open_admin_preview
from research.clients.web_host_smoke import make_certificate
from research.clients.web_tls_fixture import _openssl_bin
from tests.test_web_transport import _serve



from contextlib import contextmanager


@contextmanager
def isolated_edge_fixture(prefix):
    # Chromium's cache journal can remain open briefly after Browser.close on NTFS.
    # Retry cleanup of this exact freshly-created test fixture only, never user profiles.
    tmp=tempfile.TemporaryDirectory(prefix=prefix)
    try:
        yield tmp.name
    finally:
        for i in range(30):
            try:
                tmp.cleanup()
                break
            except OSError as err:
                if getattr(err,"winerror",None) not in (5,32,145) or i==29:raise
                time.sleep(.25)

def main():
    import websocket
    edge=next((Path(os.getenv(k,""))/"Microsoft/Edge/Application/msedge.exe" for k in
               ("ProgramFiles(x86)","ProgramFiles") if (Path(os.getenv(k,""))/"Microsoft/Edge/Application/msedge.exe").is_file()),None)
    if not edge:raise SystemExit("Edge unavailable")
    with isolated_edge_fixture(prefix="amadeus-admin192-") as directory:
        root=Path(directory).resolve();openssl=_openssl_bin();cert,key=make_certificate(openssl,root)
        pub=subprocess.check_output([openssl,"x509","-in",str(cert),"-noout","-pubkey"])
        der=subprocess.check_output([openssl,"pkey","-pubin","-outform","DER"],input=pub)
        pin=base64.b64encode(hashlib.sha256(der).digest()).decode("ascii")
        pw="synthetic-admin-"+str(uuid4())
        with open_admin_preview(root,pw,cert,key) as (s,_), _serve(s):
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
                wait("document.querySelector('#content .hero') && document.querySelector('#sessionChip').classList.contains('valid')")
                def size(w,h,mobile):
                    cmd("Emulation.setDeviceMetricsOverride",{"width":w,"height":h,"deviceScaleFactor":1,"mobile":mobile})
                    wait("window.innerWidth==="+str(w))
                def capture(name):
                    if os.environ.get("AMADEUS_208_SCREENSHOTS") == "1":
                        dest=Path(__file__).resolve().parents[1]/"build"/"admin208-design"
                        dest.mkdir(parents=True,exist_ok=True)
                        # Dedicated synthetic workspace, before password entry. No device/account captures.
                        assert js("!document.querySelector('#pw').value && !document.querySelector('#accessBox:not([hidden])')")
                        data=cmd("Page.captureScreenshot",{"format":"png","fromSurface":True})["data"]
                        (dest/(name+".png")).write_bytes(base64.b64decode(data,validate=True))
                        print(str(dest/(name+".png")),flush=True)
                size(1440,900,False)
                wait("document.querySelector('#sidebar').getBoundingClientRect().width >= 230 && document.querySelector('.tile-icon use').getBBox().width > 0")
                capture("desktop-overview")
                size(390,844,True)
                wait("document.querySelector('#sidebar').inert && !document.querySelector('#workspace').inert")
                assert js("document.documentElement.scrollWidth===390 && document.querySelector('#menuToggle').getBoundingClientRect().width>=36")
                wait("getComputedStyle(document.querySelector('#sidebar')).visibility==='hidden' && document.querySelector('#sidebar').getBoundingClientRect().right<1")
                capture("mobile-overview")
                js("document.querySelector('#menuToggle').click()")
                wait("document.querySelector('#workspace').inert && document.activeElement.matches('#sidebar .active')")
                time.sleep(.22)
                capture("mobile-navigation")
                js("document.querySelector('.tab[data-view=memory]').click()")
                wait("!document.querySelector('#workspace').inert && document.getElementById('content')?.textContent.includes('合成研究回顾')")
                assert js("document.documentElement.scrollWidth===390")
                size(1440,900,False)
                capture("desktop-memory")

                js("Array.from(document.querySelectorAll('button')).find(x=>x.textContent==='核对完整原文').click()")
                wait("document.querySelector('#content').textContent.includes('来源版本：')")
                js("document.querySelector('[data-view=rag]').click()");wait("document.querySelector('#content').textContent.includes('红茶')")
                js("document.querySelector('#content textarea').value='红茶';Array.from(document.querySelectorAll('button')).find(x=>x.textContent==='检索').click()")
                wait("document.querySelector('#content').textContent.includes('历史原话')")
                js("document.querySelector('[data-view=persona]').click()");wait("document.querySelector('#content').textContent.includes('版本记录')")
                js("document.querySelector('#content textarea').value='合成风格'; Array.from(document.querySelectorAll('button')).find(x=>x.textContent==='保存为新版本').click()")
                wait("document.querySelector('#notice').textContent.includes('先在上方')")
                js("document.querySelector('#pw').value="+json.dumps(pw)+";document.querySelector('#unlock').requestSubmit()")
                wait("document.querySelector('#notice').textContent.includes('写入已解锁')&&document.querySelector('#pw').value===''")
                js("Array.from(document.querySelectorAll('button')).find(x=>x.textContent==='保存为新版本').click()")
                wait("document.querySelector('#content').textContent.includes('当前版本 1')")
                js("document.querySelector('[data-view=tools]').click()");wait("document.querySelector('#content').textContent.includes('memory.lookup')")
                js("window.__oldConfirm=window.confirm;window.confirm=()=>true;Array.from(document.querySelectorAll('button')).find(x=>x.textContent==='开启规划器').click()")
                wait("Array.from(document.querySelectorAll('button')).some(x=>x.textContent==='关闭规划器')")
                js("Array.from(document.querySelectorAll('button')).find(x=>x.textContent==='关闭规划器').click()")
                wait("Array.from(document.querySelectorAll('button')).some(x=>x.textContent==='开启规划器')")
                js("window.confirm=window.__oldConfirm;delete window.__oldConfirm")
                js("document.querySelector('[data-view=stickers]').click()");wait("document.querySelector('#content').textContent.includes('新增私人表情包')")
                from tests.test_qq_catalog179 import png
                source=root/"synthetic-sticker.png";source.write_bytes(png())
                js("Array.from(document.querySelectorAll('summary')).find(x=>x.textContent==='新增私人表情包').click()")
                js("(()=>{const p=Array.from(document.querySelectorAll('details')).find(x=>x.textContent.includes('新增私人表情包'));const a=p.querySelectorAll('input[type=text]');a[0].value='syntheticsmile';a[1].value='合成测试表情';})()")
                root_node=cmd("DOM.getDocument")["root"]["nodeId"]
                file_node=cmd("DOM.querySelector",{"nodeId":root_node,"selector":"#content input[type=file]"})["nodeId"]
                cmd("DOM.setFileInputFiles",{"nodeId":file_node,"files":[str(source)]})
                js("Array.from(document.querySelectorAll('button')).find(x=>x.textContent==='加入草稿').click()")
                wait("document.querySelector('#content').textContent.includes('合成测试表情')")
                js("Array.from(document.querySelectorAll('button')).find(x=>x.textContent==='预览').click()")
                wait("document.querySelector('#content img.preview')?.complete&&document.querySelector('#content img.preview')?.naturalWidth===2")
                assert s.admin_controller.stickers.handle({"action":"list"})["active"]==[]
                js("Array.from(document.querySelectorAll('button')).find(x=>x.textContent==='生成发布审阅计划').click()")
                wait("document.querySelector('#content').textContent.includes('审阅摘要：')")
                js("Array.from(document.querySelectorAll('button')).find(x=>x.textContent==='复核计划仍有效').click()")
                wait("document.querySelector('#notice').textContent.includes('尚未发布')")


                cmd("Emulation.setDeviceMetricsOverride",{"width":390,"height":844,"deviceScaleFactor":1,"mobile":True})
                assert js("document.documentElement.scrollWidth <= 392")
                assert not bad,bad
                print("PASS: authenticated Edge, overview + 5 tabs, mobile drawer navigation, exact original, proposals, unlock+save revision, sticker upload & preview without active mutation, RAG hits, 390px layout; zero external requests/JS exceptions")
            finally:
                if ws:
                    try:ws.send(json.dumps({"id":99999,"method":"Browser.close"}));ws.close()
                    except OSError:pass
                try:proc.wait(timeout=6)
                except subprocess.TimeoutExpired:proc.terminate();proc.wait(timeout=3)

if __name__=="__main__":main()

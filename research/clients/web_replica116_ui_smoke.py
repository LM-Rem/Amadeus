"""Render the actual PC replica page in an isolated Edge profile with an in-memory fixture transport.

No app/network/credentials are required. The complementary HTTPS/mTLS suite exercises
real cookie auth and independent stores. This smoke specifically covers browser DOM behavior.
"""
import os
from pathlib import Path
import subprocess
import tempfile
import time

SOURCE = Path(__file__).resolve().parents[2]/"clients"/"replica116"
_FIXTURE = r"""
let row=null, signed=false, ver=0, pause=false;
const answer=(x,s=200)=>new Response(JSON.stringify(x),{status:s});
window.fetch=async (url,opts={})=>{
  const data=opts.body?JSON.parse(opts.body):{};
  const route=url.split("/").at(-1), sync={status:pause?"paused":"synced",pending:0};
  if(route==="login"){signed=true;return answer({csrf:"synthetic",replica_link:true})}
  if(!signed) return answer({},401);
  if(route==="session") return answer({csrf:"synthetic",replica_link:true});
  if(route==="logout"){signed=false;return answer({})}
  if(route==="state") return answer({revision:ver,sync,agenda:row?[row]:[],messages:[]});
  if(route==="status") return answer({revision:ver,sync});
  if(route==="sync"){pause=data.action==="pause";return answer({sync})}
  if(route==="history") return answer({history:[{...row,current:true,node:"pc"}]});
  if(route==="agenda"){row={id:"synthetic",title:data.title,date:data.date};++ver;return answer({})}
  throw Error("unexpected fixture route");
};
"""
_DRIVER = r"""
(async()=>{
const by=id=>document.getElementById(id);
const until=async(f,label)=>{for(let i=0;i<200;i++){if(f())return;await new Promise(r=>setTimeout(r,30))}throw Error(label)};
const check=(c,l)=>{if(!c)throw Error(l)};
try{
 await until(()=>by("notice").textContent.includes("请登录"),"initial");
 by("password").value="synthetic";by("login").requestSubmit();
 await until(()=>!by("workspace").hidden,"login");check(!by("pause").hidden,"paired");
 by("title").value="样例 <b>正文</b>";by("day").value="2034-01-02";by("editor").requestSubmit();
 await until(()=>by("agendas").textContent.includes("2034-01-02"),"new");
 check(!by("agendas").querySelector("b"),"escape");
 by("agendas").querySelector("button").click();by("day").value="2034-02-03";by("editor").requestSubmit();
 await until(()=>by("agendas").textContent.includes("2034-02-03"),"edit");
 by("agendas").querySelectorAll("button")[1].click();await until(()=>by("history").textContent.includes("2034-02-03"),"history");
 by("pause").click();await until(()=>by("pause").textContent.includes("恢复"),"pause");
 by("agendas").querySelector("button").click();row=null;++ver;
 await until(()=>!by("agendas").textContent && !by("history").textContent && !by("title").value,"remote withdrawal");
 by("logout").click();await until(()=>by("workspace").hidden,"logout");
 by("outcome").textContent="PASS";
}catch(e){by("outcome").textContent="FAIL "+e.message}
})();
"""


class _EdgeTemp(tempfile.TemporaryDirectory):
    """Windows may close the utility process a moment after Browser.close/primary exit."""
    def cleanup(self):
        target=Path(self.name)
        if target.resolve()!=target or target.parent!=Path(tempfile.gettempdir()).resolve() or not target.name.startswith("amadeus-pc116-dom-"):
            raise RuntimeError("unexpected disposable profile")
        for n in range(24):
            try:
                return super().cleanup()
            except OSError:
                if n==23: raise
                time.sleep(.2)


def main():
    edge=next((p for key in ("ProgramFiles(x86)","ProgramFiles") if os.environ.get(key)
               for p in [Path(os.environ[key])/"Microsoft/Edge/Application/msedge.exe"] if p.is_file()),None)
    if not edge:
        raise SystemExit("Installed Windows Edge required for this optional DOM smoke")
    html=(SOURCE/"index.html").read_text(encoding="utf-8").replace(
        '<link rel="stylesheet" href="/style.css">',"").replace('<script src="/app.js" defer></script>',"")
    script=(SOURCE/"replica.js").read_text(encoding="utf-8")
    html=html.replace("</body>",'<output id="outcome">WAIT</output><script>'+_FIXTURE+"</script><script>"+
                      script+"</script><script>"+_DRIVER+"</script></body>")
    with _EdgeTemp(prefix="amadeus-pc116-dom-") as temp:
        root=Path(temp).resolve()
        p=root/"fixture.html";p.write_text(html,encoding="utf-8")
        profile=root/"edge"
        edgeproc=subprocess.Popen([str(edge),"--headless=new","--no-first-run","--no-default-browser-check",
            "--disable-sync","--mute-audio","--disable-extensions","--disable-background-networking",
            "--disable-component-update","--no-proxy-server","--host-resolver-rules=MAP * ~NOTFOUND",
            "--remote-debugging-port=0",f"--user-data-dir={profile}",p.as_uri()],
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        # Attach only to the exact disposable page in the new private profile. No browser trust changes.
        probe=r"""
const fs=require('node:fs'),[file,url]=process.argv.slice(1),start=Date.now();
const sleep=n=>new Promise(r=>setTimeout(r,n));(async()=>{
 let ws,step='startup';try{
   while(!ws && Date.now()-start<18000){try{
     const port=Number(fs.readFileSync(file,'utf8').split(/\r?\n/)[0]);if(!Number.isInteger(port))throw Error();
     const tabs=await(await fetch('http://127.0.0.1:'+port+'/json/list',{signal:AbortSignal.timeout(900)})).json();
     const tab=tabs.find(v=>v.type==='page' && v.url===url);if(!tab)throw Error();
     const s=new WebSocket(tab.webSocketDebuggerUrl);await new Promise((ok,bad)=>{s.onopen=ok;s.onerror=bad});ws=s;
   }catch{await sleep(100)}}
   if(!ws)throw Error('no disposable tab');
   let id=0;
   while(Date.now()-start<28000){const n=++id;const value=await new Promise((ok,bad)=>{
     const timer=setTimeout(()=>bad(Error('CDP timeout')),1800);
     ws.onmessage=e=>{const m=JSON.parse(e.data);if(m.id===n){clearTimeout(timer);ok(m.result?.result?.value)}};
     ws.send(JSON.stringify({id:n,method:'Runtime.evaluate',params:{expression:"document.querySelector('#outcome')?.textContent",returnByValue:true}}));
   });step=value||'loading';if(step==='PASS')return;if(step.startsWith('FAIL'))break;await sleep(100)}
   throw Error(step)
 }catch(e){process.stderr.write('Replica DOM: '+e.message);process.exitCode=1}
 finally{if(ws){ws.send(JSON.stringify({id:999,method:'Browser.close'}));await sleep(250);ws.close()}}
})();
"""
        try:
            run=subprocess.run(["node","-e",probe,str(profile/"DevToolsActivePort"),p.as_uri()],
                               capture_output=True,timeout=35,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            if run.returncode:
                raise RuntimeError(run.stderr.decode(errors="replace")[:160])
        finally:
            try: edgeproc.wait(timeout=3)
            except subprocess.TimeoutExpired:
                edgeproc.terminate();edgeproc.wait(timeout=5)
    print("PC replica isolated Edge DOM PASS: login/add/edit/history/pause/withdrawal/logout; synthetic transport")


if __name__=="__main__":
    main()


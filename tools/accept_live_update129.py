"""Strict external digest first, then offline clean-slot functional startup. No service installed."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from tools.build_live_update129 import verify

_PROBE=r"""
import json, runpy, socket, ssl, sys, threading, time
from contextlib import closing, contextmanager
from datetime import datetime, timedelta, timezone
from http.client import HTTPSConnection
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from uuid import uuid4

slot=Path(sys.argv[1]).resolve();scratch=Path(sys.argv[2]).resolve()
sys.path.insert(0,str(slot))
def need(ok,code):
    if not ok:raise RuntimeError(code)
ports=set()
def audit(evt,args):
    if evt=="socket.connect":
        addr=args[1]
        if not isinstance(addr,tuple) or addr[0]!="127.0.0.1" or addr[1] not in ports:
            raise PermissionError("unowned_destination_blocked")
    if evt=="socket.getaddrinfo" and args[0] not in (None,"127.0.0.1"):
        raise PermissionError("external_resolution_blocked")
sys.addaudithook(audit)
from amadeus import web_daily_live as live, web_live_preview as preview, web_live_replication as replica
from amadeus import web_live_recovery, web_preview_guard, web_replica_dialogue, web_live_vision_scope
from amadeus import web_compute, web_live_reflection, persona, episodes, self_view, timeline
need(live._live_ui_root()==slot/"clients"/"live_ui","wrong_ui_root")
edge=runpy.run_path(str(slot/"deploy/https-edge/ip_edge.py"))
edge_txt=edge["render_ip"]("127.0.0.1",28443,18779,loopback_rehearsal=True)
need(all(v in edge_txt for v in ("/reflection127[.]js","/visual128[.]js","/api/live/reflection","/api/live/vision/clear")),"new_edge_routes_missing")
need("/api/pc-dialogue" not in edge_txt and "/_private/replica" not in edge_txt,"pc_route_in_public_template")
need(all(persona.load_card(v) for v in persona.CARDS),"missing_persona")
ca,cert,key=preview._make_ca_and_leaf(scratch)
sslctx=ssl.create_default_context(cafile=str(ca))
pw="local-synthetic-fixture-"+uuid4().hex

@contextmanager
def serving(s):
    port=s.server_port;ports.add(port)
    t=threading.Thread(target=s.serve_forever,kwargs={"poll_interval":.04},daemon=True);t.start()
    try:yield
    finally:s.shutdown();t.join(4);ports.discard(port);need(not t.is_alive(),"owned_thread_not_stopped")
class Browser:
    def __init__(self,s):self.s=s;self.cookie="";self.csrf=""
    def call(self,path,data=None):
        headers={"Connection":"close"}
        if self.cookie:headers["Cookie"]=self.cookie
        if data is not None:
            headers.update({"Origin":self.s.origin,"Content-Type":"application/json"})
            if self.csrf:headers["X-CSRF-Token"]=self.csrf
        with closing(HTTPSConnection("127.0.0.1",self.s.server_port,context=sslctx,timeout=5)) as c:
            c.request("GET" if data is None else "POST",path,None if data is None else json.dumps(data).encode(),headers)
            with c.getresponse() as r:
                raw=r.read(2_000_001)
                need(len(raw)<=2_000_000,"unbounded_response")
                if path=="/api/login" and r.status==200:
                    jar=SimpleCookie();jar.load(r.getheader("Set-Cookie"));cok,=jar.values()
                    self.cookie=cok.key+"="+cok.value;self.csrf=json.loads(raw)["csrf"]
                return r.status,raw
    def api(self,path,data=None):
        st,raw=self.call("/api/"+path,data)
        need(st==200,"unexpected_api_status_"+path.replace("/","_")+"_"+str(st))
        return json.loads(raw)
    def login(self):
        need(self.call("/api/session")[0]==401,"no_anonymous_session")
        self.api("login",{"password":pw,"device_name":"synthetic code-slot check"})
    def logout(self):
        self.api("logout",{});need(self.call("/api/session")[0]==401,"logout_failed")

with preview.open_preview(scratch/"cloud",pw,cert,key,avatar_pack=scratch/"absent",synthetic_asr=False) as (s,avatar),serving(s):
    need(not avatar,"unexpected_role")
    b=Browser(s);b.login()
    st,page=b.call("/");need(st==200 and b"speech-prefetch-optin" in page,"speech_switch_missing")
    for fname in ("reflection127.js","visual128.js","live.js"):
        st,raw=b.call("/"+fname);need(st==200 and raw==(slot/"clients"/"live_ui"/fname).read_bytes() and fname.encode() in page,"ui_file_missing")
    st,raw=b.call("/live-stage-frame");need(st==200 and b"__SCRIPT__" not in raw,"stage_compose_failed")
    b.api("agenda",{"op_id":str(uuid4()),"title":"fixture129","date":"2033-12-23"})
    need("fixture129" in str(b.api("live/memory/query",{"query":"fixture129"})),"memory_query")
    day=datetime.now(timezone(timedelta(hours=8))).date().isoformat()
    payload={"action":"review","start":day,"end":day,"mode":"normal"}
    need(b.api("live/reflection",payload)["days"][0]["day"]==day,"normal_review")
    need(b.api("live/reflection",{**payload,"mode":"private"})["days"]==[],"private_review")
    b.logout()

class Model(BaseHTTPRequestHandler):
    def log_message(self,*a):pass
    def result(self,v):
        blob=json.dumps(v).encode();self.send_response(200);self.send_header("Content-Length",str(len(blob)));self.end_headers();self.wfile.write(blob)
    def do_GET(self):
        need(self.path in ("/api/tags","/api/ps"),"unknown_model_route")
        self.result({"models":[{"name":"fixture129:local","digest":"synthetic-digest"}]})
    def do_POST(self):
        body=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path=="/api/show":self.result({"capabilities":["completion"]});return
        need(self.path=="/api/chat","unknown_model_post")
        self.server.requests+=1
        self.result({"model":body["model"],"done":True,"message":{"role":"assistant","content":json.dumps({"ja":"こんにちは。","zh":"你好。"})}})
with ThreadingHTTPServer(("127.0.0.1",0),Model) as model,serving(model):
    model.requests=0;web_compute._OLLAMA_PORT=model.server_port # owned synthetic HTTP only
    replica.init_pc(scratch/"pc")
    with replica.open_pc(scratch/"pc",pw,cert,key,ollama_models=("fixture129:local",)) as ps,serving(ps):
        need(not ps.linked,"unexpected_pair");p=Browser(ps);p.login()
        need(p.api("pc-dialogue/models")["models"]==["fixture129:local"],"local_catalog")
        for mode in ("ordinary","private"):
            p.api("pc-dialogue/mode",{"mode":mode})
            req={"mode":mode,"op_id":str(uuid4())}
            p.api("pc-dialogue/start",{**req,"model":"fixture129:local","text":"slot129-"+mode})
            for _ in range(100):
                st=p.api("pc-dialogue/show",req)["status"]
                if st!="running":break
                time.sleep(.025)
            need(st=="done","local_generation")
        p.api("pc-dialogue/mode",{"mode":"ordinary"})
        msgs=p.api("state")["messages"]
        need(len(msgs)==2 and "slot129-private" not in str(msgs),"private_not_isolated")
        need(model.requests==2,"extra_model_calls");p.logout()
for n,m in sys.modules.copy().items():
    if n=="amadeus" or n.startswith("amadeus."):need(Path(m.__file__).resolve().is_relative_to(slot),"mixed_runtime_slot")
print(json.dumps(dict(slotIsolated=True,moduleOriginsInside=True,cloudHttps=True,stageComposed=True,
 speechControlPresent=True,visualScriptServed=True,ipEdgeRenderedOffline=True,pcDialogueAbsentFromEdge=True,reflectionScriptServed=True,normalAndPrivateReflection=True,
 localPCOrdinaryAndPrivate=True,pcUnpaired=True,syntheticModelCalls=2,realProviderCalls=0,roleLoaded=False)))
"""


def accept(path,expected):
    with tempfile.TemporaryDirectory(prefix="amadeus-slot129-") as folder:
        root=Path(folder).resolve();slot=root/"slot";scratch=root/"scratch";scratch.mkdir(mode=0o700)
        verified=verify(path,expected,extract=slot)
        env={k:v for k,v in os.environ.items() if k.upper() in {
            "PATH","PATHEXT","SYSTEMROOT","WINDIR","COMSPEC","PROGRAMFILES","PROGRAMFILES(X86)","NUMBER_OF_PROCESSORS"}}
        env.update({k:str(scratch) for k in ("TMP","TEMP","TMPDIR","HOME","USERPROFILE","LOCALAPPDATA")})
        run=subprocess.run([sys.executable,"-I","-S","-B","-X","utf8","-c",_PROBE,str(slot),str(scratch)],
            cwd=scratch,env=env,capture_output=True,timeout=90,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if run.returncode:
            code=run.stderr.decode(errors="replace").splitlines()[-1:] or ["probe_failed"]
            raise RuntimeError("isolated product candidate: "+code[0][:180])
        return {**verified,**json.loads(run.stdout.decode("utf-8").splitlines()[-1])}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("zip");p.add_argument("--sha256",required=True)
    args=p.parse_args();print(json.dumps(accept(args.zip,args.sha256),ensure_ascii=False))
if __name__=="__main__":main()


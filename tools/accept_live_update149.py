"""Strict external digest first, then offline clean-slot functional startup. No service installed."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from tools.build_live_update149 import verify

_PROBE=r"""
import base64, io, json, runpy, socket, ssl, sys, threading, time, wave
from unittest.mock import patch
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
from amadeus import web_replica_asr, web_pc_bridge, web_pc_tls_setup, web_lan, web_chat_withdrawal, web_chat_migration
need(live._live_ui_root()==slot/"clients"/"live_ui","wrong_ui_root")
edge=runpy.run_path(str(slot/"deploy/https-edge/ip_edge.py"))
edge_txt=edge["render_ip"]("127.0.0.1",28443,18779,loopback_rehearsal=True)
need(all(v in edge_txt for v in ("/reflection127[.]js","/visual128[.]js","/api/live/reflection","/api/live/vision/clear")),"new_edge_routes_missing")
need("/api/pc-dialogue" not in edge_txt and "/api/pc-asr" not in edge_txt and "/_private/replica" not in edge_txt,"pc_route_in_public_template")
need(all(persona.load_card(v) for v in persona.CARDS),"missing_persona")
ca,cert,key=preview._make_ca_and_leaf(scratch)
sslctx=ssl.create_default_context(cafile=str(ca))
pw="local-synthetic-fixture-"+uuid4().hex
kit=web_pc_tls_setup.prepare(scratch/"synthetic-lan-tls",address="192.168.254.27",days=7)
need(not kit["trustInstalled"] and {p.name for p in (scratch/"synthetic-lan-tls").iterdir()}=={"server-ca.pem","server.pem","server.key"},"tls_kit_scope")
policy=web_lan.replica_admission("192.168.254.27",allow_lan=True,allowed_clients=["192.168.254.28"])
need(policy.is_lan and policy.admits("192.168.254.28") and not policy.admits("192.168.254.27") and not policy.admits("127.0.0.1") and not policy.admits("192.168.254.29"),"lan_exact_admission")
local=web_lan.replica_admission();need(not local.is_lan and local.admits("127.0.0.1") and not local.admits("192.168.254.28"),"default_loopback_admission")
ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);ctx.load_cert_chain(kit["cert"],kit["key"])
web_lan.verify_replica_identity(ctx,kit["cert"],policy.address)
try:web_lan.verify_replica_identity(ctx,kit["cert"],"192.168.254.29")
except ValueError:pass
else:raise RuntimeError("lan_wrong_ip_certificate_not_refused")


@contextmanager
def serving(s):
    port=s.server_port;ports.add(port)
    t=threading.Thread(target=s.serve_forever,kwargs={"poll_interval":.04},daemon=True);t.start()
    try:yield
    finally:s.shutdown();t.join(4);ports.discard(port);need(not t.is_alive(),"owned_thread_not_stopped")
class Browser:
    def __init__(self,s):self.s=s;self.cookie="";self.csrf=""
    def call(self,path,data=None,*,raw=None,extra=None):
        headers={"Connection":"close"}
        if self.cookie:headers["Cookie"]=self.cookie
        if data is not None or raw is not None:
            headers.update({"Origin":self.s.origin,"Content-Type":"application/json"})
            if self.csrf:headers["X-CSRF-Token"]=self.csrf
        if extra: headers.update(extra)
        with closing(HTTPSConnection("127.0.0.1",self.s.server_port,context=sslctx,timeout=5)) as c:
            c.request("GET" if data is None and raw is None else "POST",path,raw if raw is not None else (None if data is None else json.dumps(data).encode()),headers)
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
    st,page=b.call("/");need(st==200 and b"speech-prefetch-optin" in page and b"btn-screen" in page and b"btn-file141" in page and b"btn-video147" in page,"speech_screen_or_file_switch_missing")
    for fname in ("reflection127.js","visual128.js","live.js"):
        st,raw=b.call("/"+fname);need(st==200 and raw==(slot/"clients"/"live_ui"/fname).read_bytes() and fname.encode() in page,"ui_file_missing")
    st,raw=b.call("/live-stage-frame");need(st==200 and b"__SCRIPT__" not in raw,"stage_compose_failed")
    b.api("agenda",{"op_id":str(uuid4()),"title":"fixture149","date":"2033-12-23"})
    need("fixture149" in str(b.api("live/memory/query",{"query":"fixture149"})),"memory_query")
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
        self.result({"models":[{"name":"fixture149:local","digest":"synthetic-digest"}]})
    def do_POST(self):
        body=json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path=="/api/show":self.result({"capabilities":["completion"]});return
        need(self.path=="/api/chat","unknown_model_post")
        self.server.requests+=1
        self.result({"model":body["model"],"done":True,"message":{"role":"assistant","content":json.dumps({"ja":"こんにちは。","zh":"你好。","face":"shy","motion":"shy"})}})
with ThreadingHTTPServer(("127.0.0.1",0),Model) as model,serving(model):
    model.requests=0;web_compute._OLLAMA_PORT=model.server_port # owned synthetic HTTP only
    replica.init_pc(scratch/"pc")
    from amadeus import web_voice
    voice_calls=[];asr_calls=[]
    def synth(self,voice,ja,cancel):
        need(voice=="F1" and ja=="こんにちは。" and not cancel.is_set(),"local_voice_scope")
        voice_calls.append(ja);return web_voice._wav(24000,bytes(960))
    def transcribe(self,pcm,lang,cancel):
        need(pcm==bytes(3200) and lang=="auto" and not cancel.is_set(),"local_asr_scope")
        asr_calls.append(len(pcm));return "fixture-disabled-autosend"
    with replica.open_pc(scratch/"pc",pw,cert,key,ollama_models=("fixture149:local",)) as disabled,serving(disabled):
        b=Browser(disabled);b.login(); sess=b.api("session")
        need(sess.get("pc_voices")==[] and not sess.get("pc_asr"),"local_media_default_off")
        need(b.call("/api/pc-dialogue/speak",{})[0]==404,"voice_default_route")
        need(b.call("/api/pc-dialogue/asr/reserve",{})[0]==404,"asr_default_route")
        b.logout()
    with patch.object(web_pc_bridge.LocalPCExecutor,"run_tts",synth), patch.object(web_pc_bridge.LocalPCExecutor,"run_asr",transcribe), replica.open_pc(scratch/"pc",pw,cert,key,ollama_models=("fixture149:local",),tts_voices=("F1",),local_asr=True) as ps,serving(ps):
        need(not ps.linked,"unexpected_pair");p=Browser(ps)
        need(p.call("/pc-stage-frame")[0]==401,"anonymous_stage")
        p.login(); session=p.api("session")
        need(session.get("pc_voices")==["F1"] and session.get("pc_asr") is True,"media_opt_in")
        st,html=p.call("/");need(st==200 and b"pc-ahead139" in html and b"pc-work148" in html,"pc_entry_prefetch_missing")
        for route,member in (("/pc-stage.js","pc_stage133.js"),("/pc-followup.js","pc_followup148.js"),("/asr134.js","asr134.js")):
            st,raw=p.call(route);need(st==200 and raw==(slot/"clients"/"replica116"/member).read_bytes() and route.encode() in (html if route!="/asr134.js" else (slot/"clients"/"replica116"/"replica.js").read_bytes()),"pc_media_script")
        st,html=p.call("/pc-stage-frame");need(st==200 and b"__SCRIPT__" not in html,"pc_stage_composed")
        follow={"mode":"normal"}
        need(p.api("pc-followup",{**follow,"action":"status"})["enabled"] is False,"pc_followup_default_off")
        need(p.api("pc-followup",{**follow,"action":"next"})["card"] is None,"pc_automatic_default_off")
        need(p.call("/api/pc-followup",{**follow,"action":"paused"})[0]==409,"pc_followup_paused_default")
        need(p.api("pc-followup",{**follow,"action":"enable"})["enabled"] is True,"pc_followup_explicit_enable")
        day=datetime.now(timezone(timedelta(hours=8))).date().isoformat()
        p.api("agenda",{"op_id":str(uuid4()),"title":"fixture149-work-followup","date":day})
        need("fixture149-work-followup" in str(p.api("pc-followup",{**follow,"action":"diary"})["entries"]),"pc_followup_same_store")
        call_source=(slot/"clients"/"replica116"/"asr134.js").read_bytes()
        need(b'controls.call=elem("button","call"' in call_source and b'call.setAttribute("aria-pressed","false")' in call_source,"pc_call_control")

        cap=str(uuid4()); ticket=p.api("pc-dialogue/asr/reserve",{"capture":cap,"mode":"ordinary","consent":"transcribe-reviewed-pcm-only"})["ticket"]
        hdr={"Content-Type":"application/octet-stream","X-Amadeus-Capture":cap,"X-Amadeus-ASR-Ticket":ticket,"X-Amadeus-Mode":"ordinary"}
        st,raw=p.call("/api/pc-dialogue/asr/transcribe",raw=bytes(3200),extra=hdr)
        need(st==200 and json.loads(raw)["draft"]=="fixture-disabled-autosend","local_asr_draft")
        need(p.api("state")["messages"]==[] and model.requests==0,"asr_autosend_forbidden")
        need(p.call("/api/pc-dialogue/asr/transcribe",raw=bytes(3200),extra=hdr)[0]!=200,"asr_ticket_replay")
        need(p.api("pc-dialogue/models")["models"]==["fixture149:local"],"local_catalog")
        for mode in ("ordinary","private"):
            p.api("pc-dialogue/mode",{"mode":mode})
            if mode=="private":need(p.call("/api/pc-followup",{**follow,"action":"status"})[0]==409,"private_followup_refused")
            req={"mode":mode,"op_id":str(uuid4())}
            p.api("pc-dialogue/start",{**req,"model":"fixture149:local","text":"slot149-"+mode})
            for _ in range(100):
                result=p.api("pc-dialogue/show",req);st=result["status"]
                if st!="running":break
                time.sleep(.025)
            need(st=="done","local_generation")
            need(result["parts"]==[{"ja":"こんにちは。","zh":"你好。"}] and result["face"]=="shy" and result["motion"]=="shy","pc_reply_stage_intent")
            speak={**req,"voice":"F1","index":0}
            st,wav=p.call("/api/pc-dialogue/speak",speak)
            need(st==200,"local_voice_response")
            with wave.open(io.BytesIO(wav),"rb") as w:need(w.getframerate()==24000 and w.getnframes()==480,"local_voice_bad_pcm")
            need(p.call("/api/pc-dialogue/speak",speak)[0]!=200,"speech_replay")
        p.api("pc-dialogue/mode",{"mode":"ordinary"})
        need(p.api("pc-followup",{**follow,"action":"status"})["enabled"] is False,"pc_followup_private_resets")
        msgs=p.api("state")["messages"]
        need(len(msgs)==2 and "slot149-private" not in str(msgs),"private_not_isolated")
        need(model.requests==2 and len(voice_calls)==2 and len(asr_calls)==1,"extra_model_calls");p.logout();need(p.call("/pc-stage-frame")[0]==401,"logout_stage")
# Explicit v2 candidate separate from the default AMF1 HTTP service, never auto migrated.
separate=scratch/"isolated-chat-v2"
with_candidate=web_chat_withdrawal.init_candidate(separate,"cloud")
try:
    secret="fixture149-explicit-withdrawal"
    operation=str(uuid4())
    with_candidate.finish(with_candidate.prepare(secret),operation,"テスト。｜临时合成回答。")
    need(secret in str(with_candidate.state()["messages"]),"amf2_input_missing")
    with_candidate.withdraw(str(uuid4()),operation)
    need(secret not in str(with_candidate.state()["messages"]),"amf2_withdrawal_missing")
finally:with_candidate.stop()
need(all(secret.encode() not in f.read_bytes() for f in separate.iterdir() if f.is_file()),"amf2_body_still_present")
for n,m in sys.modules.copy().items():
    if n=="amadeus" or n.startswith("amadeus."):need(Path(m.__file__).resolve().is_relative_to(slot),"mixed_runtime_slot")
print(json.dumps(dict(slotIsolated=True,moduleOriginsInside=True,cloudHttps=True,stageComposed=True,
 speechControlPresent=True,visualScriptServed=True,ipEdgeRenderedOffline=True,pcDialogueAbsentFromEdge=True,reflectionScriptServed=True,normalAndPrivateReflection=True,
 localPCOrdinaryAndPrivate=True,pcUnpaired=True,syntheticModelCalls=2,syntheticVoiceCalls=2,syntheticASRCalls=1,pcMediaDefaultOff=True,pcStageComposed=True,pcASRDraftOnly=True,lanExactAdmission=True,lanCertMemoryPreflight=True,pcPrefetchControl=True,webFileControl=True,videoFrameControl=True,pcCallControl=True,pcFollowupDefaultOffAndPrivate=True,isolatedAMF2Withdrawal=True,realProviderCalls=0,roleLoaded=False)))
"""


def accept(path,expected):
    with tempfile.TemporaryDirectory(prefix="amadeus-slot149-") as folder:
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


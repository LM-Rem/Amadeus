"""Local-only next-generation daily rehearsal. Existing data is accepted for stopped verification only."""
import argparse
import base64
from contextlib import ExitStack,contextmanager
from datetime import date
import hashlib
from http.client import HTTPSConnection
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import secrets
import sqlite3
import ssl
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory,gettempdir
from threading import Thread
import time
from unittest.mock import patch
from uuid import uuid4

from . import daily99_snapshot as snap,web_provider_service as gate,web_successor_current as ui
from . import web_qwen38_text as txt,web_qwen_audio31 as tts,web_daily_avatar as avatar,web_successor_read99 as read
from . import web_soft_budget as old,web_successor_budget as money
from .web_cloud_budget import RequestBudget
from .web_successor_text import SuccessorText
from .web_successor_voice import FixtureVoice,PROFILE
from .web_successor_loopback import LoopbackTLS,ORIGIN
from research.clients.web_tls_fixture import make_test_pair,_openssl_bin

def need(ok):
    if not ok:raise ValueError("daily99_fixture_or_check_refused")

def canonical(q):return json.dumps(q,ensure_ascii=False,separators=(",",":")).encode("utf-8")

def serving(stack,server):
    th=Thread(target=server.serve_forever,kwargs={"poll_interval":.1},daemon=True);th.start()
    stack.callback(th.join,4);stack.callback(server.shutdown)

def save(path,raw):
    with os.fdopen(os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb") as f:f.write(raw)
    return hashlib.sha256(raw).hexdigest()

def seed(state,operator):
    # Only called for a directory we just made; never migrate an existing person's data or infer an opening balance.
    need(not any(state.iterdir()));pair=gate._Pair(state/"cloud.db","cloud");pair.stop()
    RequestBudget.create(state/"budget.sqlite3",daily=24,monthly=80)
    donor=old.SoftBudget.create(state/"cost-soft.sqlite3",yuan=5,origin=ORIGIN,consent=old.CONSENT,
                    opening_nano=0,previous_text=0,previous_tts=0)
    donor.review_bill(period=donor.status()["period"],through_ticket=0,total_nano=0,text_count=0,tts_count=0,
                    complete=True,window_input_tokens=0,window_output_tokens=0,window_tts_chars=0)
    for p in state.iterdir():p.chmod(0o600)
    donors={name:snap._read(state/name,64*1024*1024) for name in ("cost-soft.sqlite3","budget.sqlite3")}
    original=operator/"synthetic-initial-donors.json";original_hash=save(original,canonical(donors))
    raw=snap._read(original,8192,payload=True);need(hashlib.sha256(raw).hexdigest()==original_hash)
    money.SuccessorLedger.migrate(state/money.NAME,origin=ORIGIN,yuan=5,consent=money.CONSENT,
        anchors=json.loads(raw),old_routes_disabled=True,provider_reconciled=True,supplier_month_nano=0,
        known_unbilled_nano=0,previous_month_text=0,previous_month_tts=0,previous_day_text=0,previous_day_tts=0)
    state.joinpath(money.NAME).chmod(0o600)
    anchor=operator/"latest99.json";digest=save(anchor,snap._capture_stopped(state))
    snap.inspect(state,anchor=anchor,expected=digest,for_start=True)
    floor=json.loads(snap._read(anchor,16384,payload=True))["floor"]
    return money.SuccessorLedger.open_checked(state/money.NAME,floor=floor,origin=ORIGIN,yuan=5)

def wave_sse(chars,pcm):
    usage={"input_tokens":12,"output_tokens":90,"total_tokens":102,"characters":chars}
    msgs=[]
    for kind,data in (("sentence-begin",""),("sentence-synthesis",pcm),("sentence-end","")):
        m={"request_id":"fixture","output":{"type":kind,"finish_reason":"null","sentence":{"index":0},"audio":{"data":data}}}
        if kind=="sentence-end":m["usage"]=usage
        msgs.append(m)
    msgs.append({"request_id":"fixture","output":{"finish_reason":"stop"},"usage":usage})
    return b"".join(b"event:result\ndata:"+canonical(m)+b"\n\n" for m in msgs)

def peer_for(ledger):
    # Deliberately NOT a neural voice; multiple nonzero envelopes exercise browser playback/visemes.
    tone=b"".join(struct.pack("<h",int(12500*math.sin(2*math.pi*210*i/24000)*
              (.3+.7*math.sin(math.pi*i/4800)**2))) for i in range(32400))
    pcm=base64.b64encode(tone).decode("ascii")
    class Peer(BaseHTTPRequestHandler):
        def log_message(self,*a):pass
        def do_POST(self):
            try:
                n=int(self.headers.get("Content-Length","0"))
                need(0<n<12000 and not self.headers.get("Authorization") and self.headers.get("Content-Type")=="application/json")
                raw=self.rfile.read(n);q=json.loads(raw)
                need(ledger.status()["unresolved"]==1)
                if self.path==txt.PATH:
                    req=txt.prepare(workspace="ws-fixture",model=txt.MODEL,region=txt.REGION,
                                current_text=q["messages"][-1]["content"],consent=txt.CONSENT)
                    need(raw==req.body)
                    a={"ja":"確認しました。紙を見ます。テストです。","zh":"确认了。看看纸。是测试。"}
                    body=canonical({"model":txt.MODEL,"choices":[{"finish_reason":"stop","message":{"role":"assistant",
                        "content":json.dumps(a,ensure_ascii=False)}}],"usage":{"prompt_tokens":54,"completion_tokens":24,"total_tokens":78}})
                    mime="application/json"
                elif self.path==tts.PATH:
                    words=q["input"]["text"];need(tts.build_request("ws-fixture",words).body==raw)
                    body=wave_sse(len(words),pcm);mime="text/event-stream"
                else:raise ValueError()
                self.send_response(200);self.send_header("Content-Type",mime);self.send_header("Content-Length",str(len(body)))
                self.end_headers();self.wfile.write(body)
            except (ValueError,TypeError,KeyError,IndexError,OSError,sqlite3.Error):self.close_connection=True
    return Peer

@contextmanager
def fresh(password):
    need(type(password) is str and 16<=len(password)<=128 and password.isprintable() and password.strip()==password)
    with ExitStack() as stack:
        root=Path(stack.enter_context(TemporaryDirectory(prefix="amadeus99-"))).resolve()
        need(root.parent==Path(gettempdir()).resolve());root.chmod(0o700)
        state,operator,test,tlsdir=[root/n for n in ("state","operator","ui-compat","tls")]
        for d in (state,operator,test,tlsdir):d.mkdir(mode=0o700)
        # This disposable process simulates the documented trial-price date, never an operational billing clock.
        for c in ("amadeus.web_cost_reservation._today","amadeus.web_successor_budget._today"):
            stack.enter_context(patch(c,return_value=date(2026,12,22)))
        ledger=seed(state,operator)
        compat=RequestBudget.create(test/"mock-voice98.sqlite3",daily=24,monthly=80)
        cert,_=make_test_pair(tlsdir);leaf=cert["cert"];ca=cert["ca"].read_text("ascii")
        peer=stack.enter_context(ThreadingHTTPServer(("127.0.0.1",0),peer_for(ledger)))
        tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.minimum_version=ssl.TLSVersion.TLSv1_2;tls.load_cert_chain(leaf,cert["key"])
        peer.socket=tls.wrap_socket(peer.socket,server_side=True);serving(stack,peer)
        route=LoopbackTLS(peer.server_port,ca)
        text=SuccessorText(ledger=ledger,transport=route,workspace="ws-fixture",region=txt.REGION,model=txt.MODEL)
        voice=FixtureVoice(profile=PROFILE,ledger=ledger,transport=route)
        pair=gate._Pair(state/"cloud.db","cloud");stack.callback(pair.stop)
        server=stack.enter_context(ui.profile(pair,password,leaf,cert["key"],text=text,mock_voice_count=compat))
        server.successor98_text=text
        stack.enter_context(avatar.mount(server));stack.enter_context(read.mount(server,voice=voice,ledger=ledger))
        serving(stack,server)
        yield server,ledger,ca,leaf,root
        need(compat.usage()["day_tts"]==0)

def counts(ledger):
    s=ledger.status()
    return {"acceptedText":s["textAttempts"],"acceptedTts":s["ttsAttempts"],"unresolved":s["unresolved"],
            "held":s["auditHold"],"providerRequests":0,"synthetic":True}

def smoke(server,ledger,password,ca):
    ctx=ssl.create_default_context(cadata=ca);cookie="";csrf=""
    def call(path,body=None,expect=200):
        h={"Accept":"application/json"}
        if cookie:h["Cookie"]=cookie
        if body is not None:h.update({"Content-Type":"application/json","Origin":server.origin,"X-CSRF-Token":csrf})
        c=HTTPSConnection("127.0.0.1",server.server_port,context=ctx,timeout=8)
        try:
            c.request("GET" if body is None else "POST",path,None if body is None else canonical(body),headers=h)
            r=c.getresponse();raw=r.read(2000000);need(r.status==expect)
            return (json.loads(raw) if r.getheader("Content-Type","").startswith("application/json") else raw,r.getheader("Set-Cookie",""))
        finally:c.close()
    call("/api/session",expect=401)
    s,h=call("/api/login",{"password":password,"device_name":"daily99-smoke"});jar=SimpleCookie();jar.load(h)
    eligible=[v for v in jar.values() if v["secure"] and v["httponly"]];need(len(eligible)==1)
    csrf=s["csrf"];cookie=eligible[0].key+"="+eligible[0].value
    page=call("/current76")[0];need(all(k in page for k in (b"speech101",b"start95",b"avatar86")))
    turn=call("/api/current76/new",{"op_id":str(uuid4()),"text":"合成的纸条是什么？","confirm_current_text":True,
                "successor_text_consent":txt.CONSENT})[0]["turn"]
    for _ in range(65):
        result=call("/api/current76/show",{"turn":turn})[0]
        if result["status"]=="done":break
        time.sleep(.08)
    need(result["status"]=="done" and result["mode"]==read.MODE and len(result["parts"])==3)
    p={"turn":turn,"index":1,"planYuan":result["planYuan"],"estimateNano":result["parts"][1]["estimateNano"],"consent":read.ONE}
    wav=call("/api/current76/speak",p)[0];need(wav.startswith(b"RIFF") and len(wav)>48000)
    call("/api/current76/speak",p,409);call("/api/logout",{});call("/api/session",expect=401)
    s=counts(ledger);need((s["acceptedText"],s["acceptedTts"],s["unresolved"])==(1,1,0))
    return {"ok":True,"secureLogin":True,"currentTurnParts":3,"syntheticWav":True,"duplicateDenied":True,"logout":True,**s}

def preview_browser(root,leaf,url):
    if os.name!="nt":return None
    paths=[Path(os.environ[k])/"Microsoft/Edge/Application/msedge.exe" for k in ("ProgramFiles(x86)","ProgramFiles") if os.environ.get(k)]
    exe=next((p for p in paths if p.is_file()),None)
    if exe is None:return None
    sslbin=_openssl_bin(None)
    pub=subprocess.run([sslbin,"x509","-in",str(leaf),"-pubkey","-noout"],check=True,capture_output=True,timeout=6).stdout
    der=subprocess.run([sslbin,"pkey","-pubin","-outform","DER"],input=pub,check=True,capture_output=True,timeout=6).stdout
    pin=base64.b64encode(hashlib.sha256(der).digest()).decode()
    return subprocess.Popen([str(exe),"--user-data-dir="+str(root/"disposable-edge"),"--no-first-run","--disable-sync",
        "--disable-background-networking","--no-proxy-server","--ignore-certificate-errors-spki-list="+pin,
        "--host-resolver-rules=MAP * ~NOTFOUND, EXCLUDE 127.0.0.1",url],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)

def main():
    p=argparse.ArgumentParser(description=__doc__);g=p.add_mutually_exclusive_group(required=True)
    for name in ("preview","harness","self-check","inspect","check-state"):g.add_argument("--"+name,action="store_true")
    for name in ("state","anchor","expected-sha"):p.add_argument("--"+name)
    a=p.parse_args()
    paths=(a.state,a.anchor,a.expected_sha)
    if a.inspect or a.check_state:
        need(all(paths));print(json.dumps(snap.inspect(a.state,anchor=a.anchor,expected=a.expected_sha,for_start=a.check_state)));return
    need(not any(paths))
    pw=sys.stdin.readline(260).rstrip("\r\n") if a.harness else secrets.token_urlsafe(24)
    with fresh(pw) as (server,ledger,ca,leaf,root):
        if a.self_check:print(json.dumps(smoke(server,ledger,pw,ca)),flush=True);return
        if a.harness:
            print(json.dumps({"origin":server.origin,"leafPem":leaf.read_text("ascii"),"caPem":ca,"synthetic":True}),flush=True)
            need(sys.stdin.readline(12).strip()=="STOP")
        else:
            print("仅本机离线演练：固定示例回答、合成测试音，不访问模型服务；请勿输入私人内容。",flush=True)
            print("网址："+server.origin+"/\n本次临时口令："+pw,flush=True)
            edge=preview_browser(root,leaf,server.origin+"/")
            if edge is None:print("没有启动仅本次信任测试证书的独立 Edge。可改用 --self-check；勿更改系统信任。",flush=True)
            try:input("请先关闭此演练专用浏览器，再按 Enter 停止。")
            finally:
                if edge is not None and edge.poll() is None:edge.terminate();edge.wait(timeout=8)
        print(json.dumps(counts(ledger)),flush=True)

if __name__=="__main__":
    try:main()
    except (ValueError,KeyError,TypeError,sqlite3.Error,OSError,subprocess.SubprocessError,EOFError):
        sys.exit("Daily99 refused: use a fresh isolated rehearsal, or verify the independent stopped-state checkpoint.")

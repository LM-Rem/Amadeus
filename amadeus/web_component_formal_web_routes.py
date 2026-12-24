"""Separate owner grant for s5 Web compute. Does not enable any ordinary startup.

All inputs named access are constructed by an authenticated host, never a browser.
Only fixed reviewed PC or current-turn text can be used. No QQ, cloud TTS or fallback.
"""
from contextlib import closing,contextmanager
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime,timedelta,timezone
from hashlib import sha256
from hmac import compare_digest
from http.client import HTTPSConnection
from pathlib import Path
from threading import Event,Lock,RLock
from time import monotonic
from uuid import uuid4
import os,re,sqlite3,ssl,stat
from . import web_component_formal_activation as a,web_component_formal_dual as dual
from .web_component_web_current_cloud import WebRoute,WebCurrentAccess,_file,_PATH
from .web_component_current_cloud import _decode
from .web_component_capacity_gate import ComponentCapacityGate
from .web_memory_plan import local_model
from .web_component_speech import (ComponentVoiceHub,ComponentPresentedBridgeModel,ComponentPCVoice,
                                  ComponentSpeech,_VOICES,_scope,_token)
from .web_component_evidence_reply import ComponentEvidenceReply
from .web_amf2_runtime import LocalAccess
from .web_store import _text,_uuid
FMT="amadeus-enrolled-web-route-v1"
PC="ordinary-web-to-owner-pc"
CLOUD="ordinary-web-current-only-paid-text"
ZONE=timezone(timedelta(hours=8))
def need(x,c):
    if not x:raise ValueError(c)
def raw(p):return b"Amadeus/enrolled-web-route/v1\0"+a._json(p).encode("ascii")
def hash_bytes(b):return sha256(b).hexdigest()
def review(p):return hash_bytes(raw(p))
def shape(p):
    a._obj(p,("format","boot_binding","pair","epoch","owner","scope","route","from_ms","until_ms"))
    need(p["format"]==FMT and type(p["scope"]) is str and p["scope"] in (PC,CLOUD),"web_route_scope")
    a._hex(p["boot_binding"]);a._uuid(p["pair"]);a._uuid(p["epoch"]);a._uuid(p["owner"])
    need(a._n(p["from_ms"])<a._n(p["until_ms"]),"web_route_window")
    r=p["route"]
    if p["scope"]==PC:
        a._obj(r,("token_sha256","worker","weights","model","voice"))
        a._hex(r["token_sha256"]);a._hex(r["weights"])
        need(local_model(r["model"]) and type(r["worker"]) is str and (r["worker"]=="pin-first-authenticated-session" or re.fullmatch(r"[a-f0-9]{32}",r["worker"]))
             and (r["voice"] is None or r["voice"] in _VOICES),"web_pc_worker_or_voice")
    else:
        a._obj(r,("host","model","budget","path_sha256","credential_sha256","daily","monthly","review"))
        WebRoute(r["model"],r["host"]);a._uuid(r["budget"]);a._hex(r["path_sha256"]);a._hex(r["credential_sha256"])
        need(type(r["daily"]) is int and type(r["monthly"]) is int and 1<=r["daily"]<=r["monthly"]<=100000
             and r["review"] in ("each-current-turn","each-current-turn-when-unavailable") ,"web_paid_budget_policy")
    return p
def verify(gate,env,scope):
    need(type(gate) is dual.FormalDualGate and gate.node=="cloud","web_formal_cloud_host_required")
    p=deepcopy(a._envelope(env));shape(p)
    need((p["boot_binding"],p["pair"],p["epoch"],p["owner"],p["scope"])==
         (gate.binding,gate.store.pair,gate.e["epoch"],gate.e["roles"]["owner"]["authority"],scope)
         and gate._grant["from_ms"]<=p["from_ms"]<p["until_ms"]<=gate._grant["until_ms"],"web_formal_grant_binding")
    dual._window(p,gate.clock());gate.crypto.verify(gate.e["roles"]["owner"]["key"],raw(p),env["signature"])
    return p

class FormalPCChannel:
    """One authenticated owner session, one registered outbound worker, no other transport."""
    def __init__(self,gate,grant,*,owner,access,session):
        _scope(access);need(access.channel=="web","web_ordinary_required")
        self._access=access;self._session=_token(session);self._gate=gate;self._p=verify(gate,grant,PC)
        need(owner==self._p["owner"],"web_owner_mismatch")
        self._closed=False;self._lock=RLock();self._seq=-1;self._worker=None
        r=self._p["route"];self._hub=ComponentVoiceHub()
        self._model=ComponentPresentedBridgeModel(self._hub,r["model"])
        self._runtime=ComponentEvidenceReply(gate.store,self._model,enabled=True)
        self._speech=ComponentSpeech(gate.store,ComponentPCVoice(self._hub,r["voice"]) if r["voice"] else None,enabled=bool(r["voice"]))
        self._access2=LocalAccess("web",self.guard,mode="normal",route="pc_local")
    @contextmanager
    def guard(self):
        with self._access.guard(),self._gate.admitted(),self._lock:
            need(not self._closed,"web_channel_closed");dual._window(self._p,self._gate.clock());yield
    def exchange(self,bearer,packet):
        # bearer is the authenticated HTTPS Authorization header, never a body field.
        r=self._p["route"]
        need(type(bearer) is str and len(bearer)<=512 and bearer.startswith("Bearer ") and len(bearer)>=39
             and bearer.isascii() and compare_digest(hash_bytes(bearer[7:].encode("ascii")),r["token_sha256"]),"web_pc_credential")
        need(type(packet) is dict and type(packet.get("instance")) is str and re.fullmatch(r"[a-f0-9]{32}",packet["instance"]),"web_pc_worker")
        expected=r["worker"]
        with self.guard():
            n=packet.get("seq");need(type(n) is int and n>self._seq,"web_pc_sequence")
            # Never advertise unapproved services to the model runtime or issue
            # any unreviewed queued job; this is an isolated, session-local hub.
            pkt=deepcopy(packet);m=r["model"]
            present=m in pkt.get("llm_models",[]) and m in pkt.get("memory_plan_models",[]) and m in pkt.get("history_window_models",[]) and pkt.get("history_window_weights",{}).get(m)==r["weights"]
            if expected=="pin-first-authenticated-session":
                need(self._worker==pkt["instance"] or self._worker is None and present,"web_pc_worker")
            else:need(pkt["instance"]==expected,"web_pc_worker")
            pkt.update(llm_models=[m] if present else [],history_window_models=[m] if present else [],memory_plan_models=[m] if present else [],
                       history_window_weights={m:r["weights"]} if present else {},tts_voices=[r["voice"]] if r["voice"] and r["voice"] in pkt.get("tts_voices",[]) else [],
                       asr_models=[],llm_vision_models=[])
            out=self._hub.exchange(pkt);self._seq=n;self._worker=pkt["instance"];return out
    @contextmanager
    def exchange_for_delivery(self,bearer,packet):
        # The registered HTTP handler uses this form around a short bounded
        # TLS response write; logout or privacy changes cannot race the claim.
        with self.guard():yield self.exchange(bearer,packet)
    def generate(self,*,op_id,prompt,cancel=None):
        with self.guard(): need(self._worker is not None and self._model.weights()==(self._worker,self._p["route"]["weights"]),"web_pc_unavailable")
        with self._model.presentation.turn(op_id):
            saved=self._runtime.generate(self._access2,op_id=op_id,prompt=prompt,cancel=cancel or Event())
            with self.guard():
                ref=saved["answer"]
                try:pose=self._model.presentation.take(self._gate.store,ref)
                except ValueError:pose=("neutral","none")
                handle=uuid4().hex;bound=False
                if self._p["route"]["voice"]:
                    try:
                        self._speech.bind(self._session,handle,ref,self._access2,face=pose[0],motion=pose[1]);bound=True
                    except ValueError:pass  # valid committed text must not be regenerated for a failed optional voice bind
                return {"answer":ref,"turn":handle,"voice_bound":bound,"pose":pose}
    def speak(self,turn,index,consent):return self._speech.speak(self._session,turn,index,consent,self._access2)
    def stop(self,turn):
        with self.guard():return self._speech.stop(self._session,turn)
    def close(self):
        with self._lock:self._closed=True
        self._speech.clear()

class WebTextLedger:
    """Independent new request-count ledger. No QQ, no old Web backend, no implicit creation."""
    APP=0x46573238
    @classmethod
    def provision(cls,path,gate,grant):
        p=verify(gate,grant,CLOUD);cls._create_new(path,p)
        return cls(path,gate,grant)
    @classmethod
    def provision_offline(cls,path,profile,env,confirm_sha256):
        need(type(profile) is dual.FormalDualProfile,"web_formal_profile_required")
        e,g,b=profile.validate();p=shape(deepcopy(a._envelope(env)))
        need((p["scope"],p["boot_binding"],p["pair"],p["epoch"],p["owner"])==(CLOUD,b,e["pair"],e["epoch"],e["roles"]["owner"]["authority"])
             and g["from_ms"]<=p["from_ms"]<p["until_ms"]<=g["until_ms"] and review(p)==confirm_sha256,"web_formal_grant_binding")
        dual._window(p,dual._now());profile.crypto.verify(e["roles"]["owner"]["key"],raw(p),env["signature"])
        cls._create_new(path,p)
    @classmethod
    def _create_new(cls,path,p):
        path=Path(path)
        cls._binding(path,p);need(not path.exists(),"web_budget_new_only")
        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd);_file(path)
        with closing(sqlite3.connect(path)) as db,db:
            db.execute("PRAGMA application_id="+str(cls.APP));db.execute("PRAGMA user_version=1")
            db.execute("CREATE TABLE policy(binding TEXT NOT NULL)")
            db.execute("INSERT INTO policy VALUES(?)",(cls._binding(path,p),))
            db.execute("CREATE TABLE spends(k TEXT PRIMARY KEY, day TEXT NOT NULL) WITHOUT ROWID")
            db.execute("CREATE INDEX spending_day ON spends(day)")
    @staticmethod
    def _binding(path,p):
        path=Path(path);r=p["route"]
        need(path.is_absolute() and path.resolve()==path and path.parent.is_dir() and
             r["path_sha256"]==hash_bytes(str(path).encode("utf8")) and (os.name!="posix" or not path.parent.stat().st_mode&0o077),"web_budget_path")
        return a.digest({"scope":CLOUD,"pair":p["pair"],"owner":p["owner"],"route":r})
    def __init__(self,path,gate,grant):
        self.p=verify(gate,grant,CLOUD);self.path=Path(path);self._identity=_file(self.path)
        self.binding=self._binding(self.path,self.p)
        with self._tx():pass
    @contextmanager
    def _tx(self):
        need(_file(self.path)==self._identity,"web_budget_replaced")
        with closing(sqlite3.connect(self.path.as_uri()+"?mode=rw",uri=True,isolation_level=None,timeout=2)) as db:
            db.execute("PRAGMA trusted_schema=OFF");db.execute("PRAGMA synchronous=FULL");db.execute("BEGIN IMMEDIATE")
            need(db.execute("PRAGMA application_id").fetchone()==(self.APP,) and db.execute("PRAGMA user_version").fetchone()==(1,)
               and db.execute("SELECT binding FROM policy").fetchall()==[(self.binding,)],"web_budget_wrong_ledger")
            yield db;db.commit()
    def spend(self,op):
        k=a.digest({"web":self.p["pair"],"op":_uuid(op,"invalid_op")});day=datetime.now(ZONE).date().isoformat();r=self.p["route"]
        with self._tx() as db:
            need(not db.execute("SELECT 1 FROM spends WHERE k=?",(k,)).fetchone(),"web_attempt_spent")
            mx=db.execute("SELECT MAX(day) FROM spends").fetchone()[0]
            need(mx is None or mx<=day,"web_budget_clock_regressed")
            need(db.execute("SELECT count(*) FROM spends WHERE day=?",(day,)).fetchone()[0]<r["daily"] and
                 db.execute("SELECT count(*) FROM spends WHERE day BETWEEN ? AND ?",(day[:7]+"-01",day)).fetchone()[0]<r["monthly"],"web_budget_exhausted")
            db.execute("INSERT INTO spends VALUES(?,?)",(k,day))
    def check(self,op):
        with self._tx() as db:need(db.execute("SELECT 1 FROM spends WHERE k=?",(a.digest({"web":self.p["pair"],"op":op}),)).fetchone()==(1,),"web_budget_lost")

@dataclass(frozen=True,repr=False)
class PaidReview:
    id:str
    operation:str
    host:str
    model:str
    current_text:str
    body_sha256:str

class FormalPaidText:
    """Explicit per-turn charge only; on failure never retry or fall back."""
    def __init__(self,gate,grant,*,ledger,access,secret):
        self._p=verify(gate,grant,CLOUD);r=self._p["route"]
        need(type(ledger) is WebTextLedger and ledger.binding==ledger._binding(ledger.path,self._p),"web_new_budget_required")
        need(type(access) is WebCurrentAccess and access.owner==self._p["owner"] and type(access.session) is str and 1<=len(access.session)<=128
             and (access.channel,access.mode)==("web","normal") and access.reason in ("explicit_pc_offline","explicit_pc_unavailable")
             and (access.reason!="explicit_pc_unavailable" or r["review"]=="each-current-turn-when-unavailable") and callable(secret),"web_ordinary_offline_required")
        self._gate=gate;self._access=access;self._secret=secret;self._ledger=ledger;self._route=WebRoute(r["model"],r["host"])
        self._lock=RLock();self._slot=Lock();self._review=None;self._closed=False;self._capacity=ComponentCapacityGate(gate.store)
    @contextmanager
    def _guard(self,stamp=None):
        x=self._access
        with x.guard(),self._gate.admitted(),self._lock:
            now=x.permission_stamp(x.owner)
            pc=x.pc_online();unavailable=pc is False or (pc is None and x.reason=="explicit_pc_unavailable")
            need(not self._closed and unavailable and (type(now) is int and now>=0 or type(now) is str and 0<len(now)<=128) and
                 (stamp is None or stamp==now),"web_no_paid_permission")
            dual._window(self._p,self._gate.clock());yield now
    def close(self):
        with self._lock:self._closed=True;self._review=None
    def _revision(self,op):
        with self._gate.store._tx() as (db,state):
            need(not db.execute("SELECT 1 FROM components WHERE op=? UNION ALL SELECT 1 FROM dead WHERE op=? LIMIT 1",(op,op)).fetchone(),"web_op_used")
            return state["revision"]
    def prepare(self,operation,current_text):
        op=_uuid(operation,"invalid_web_operation");words=_text(current_text,2000,"text",multiline=True)
        with self._guard() as stamp:
            need(not self._slot.locked(),"web_paid_busy");body=self._route.text_body(words)
            v=PaidReview(uuid4().hex,op,self._route.host,self._route.model,words,hash_bytes(body))
            self._capacity.preflight(allowed=True,edges=1);self._review=(v,body,self._revision(op),stamp,monotonic()+90);return v
    def execute(self,view):
        need(self._slot.acquire(False),"web_paid_busy")
        snap=None
        try:
            with self._guard() as now:
                item=self._review;self._review=None
                need(item and type(view) is PaidReview and view is item[0],"web_current_review_required")
                _,body,rev,stamp,until=item;op=view.operation
                def check():
                    need(monotonic()<until and now==stamp and self._access.confirmed(view) is True and self._revision(op)==rev and
                         hash_bytes(body)==view.body_sha256,"web_current_review_required")
                check();self._capacity.preflight(allowed=True,edges=1)
                snap=self._gate.store.freeze([],mode="normal",revision=rev);self._ledger.spend(op)
            # Standard CA/hostname checks, fixed provider/model, no redirect/proxy/retry.
            ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT);ctx.load_default_certs()
            with closing(HTTPSConnection(self._route.host,443,context=ctx,timeout=10)) as c:
                c.set_debuglevel(0);c.connect()
                with self._guard(stamp):
                    check();self._ledger.check(op);key=self._secret()
                    need(type(key) is str and 8<=len(key)<=1024 and all("!"<=z<="~" for z in key),"web_secret_unavailable")
                    need(compare_digest(hash_bytes(key.encode("ascii")),self._p["route"]["credential_sha256"]),"web_paid_key_mismatch")
                    c.sock.settimeout(2)  # bounded short request write under authorization guard
                    c.request("POST",_PATH,body=body,headers={"Authorization":"Bearer "+key,"Content-Type":"application/json","Accept-Encoding":"identity"})
                c.sock.settimeout(10)
                with c.getresponse() as reply:
                    need(reply.status==200 and reply.getheader("Content-Encoding","identity").lower()=="identity" and
                         reply.getheader("Content-Type","").split(";",1)[0].strip().lower()=="application/json","web_bad_response")
                    data=reply.read(65537);need(len(data)<=65536,"web_bad_response")
            answer=_decode(self._route.model,data)
            with self._guard(stamp):
                check();self._ledger.check(op)
                with self._capacity.commit(allowed=True,events=2,refs=2,edges=1):
                    u,v=self._gate.store.append_turn(op,view.current_text,answer,context=snap,mode="normal");snap=None
                return {"user":u,"answer":v,"history":0}
        finally:
            if snap is not None:
                with self._gate.store._lock:self._gate.store._tickets.pop(snap.ticket,None)
            self._slot.release()

class FormalRouteMount:
    """Optional attachment for the existing #282 operator HTTPS server only.

    Host-side factory: grants are owner signatures, not body/config booleans.
    Browser POSTs retain the original cookie/Origin/CSRF/ordinary-lane gate.
    A PC process uses its separate outbound bearer, never a browser cookie.
    """
    BASE="/api/formal-web/"
    WORKER="/api/live/pc-bridge/exchange"
    def __init__(self,gate,*,pc_grant=None,paid_grant=None,ledger=None,confirmed_pc_offline=None,secret=None):
        need(type(gate) is dual.FormalDualGate and (pc_grant is not None or paid_grant is not None),"web_route_grant_required")
        self.gate=gate;self._owner=gate.e["roles"]["owner"]["authority"];self.pc_grant=deepcopy(pc_grant);self.paid_grant=deepcopy(paid_grant)
        if pc_grant is not None:verify(gate,pc_grant,PC)
        if paid_grant is not None:
            p=verify(gate,paid_grant,CLOUD)
            need(type(ledger) is WebTextLedger and ledger.binding==ledger._binding(ledger.path,p) and callable(secret),"web_new_budget_required")
        self._ledger=ledger;self._secret=secret;self._pc_state=confirmed_pc_offline
        need(confirmed_pc_offline is None or callable(confirmed_pc_offline),"web_pc_state_callback")
        self._server=None;self._pc=None;self._paid=None;self._token=None;self._epoch=None;self._pending=None;self._confirmed=None;self._seen=None
    def _clear(self):
        for ch in (self._pc,self._paid):
            if ch is not None:ch.close()
        self._pc=self._paid=self._token=self._epoch=self._pending=self._confirmed=self._seen=None
    def close(self):
        s=self._server
        if s is not None:
            with s.gate:self._clear();self._server=None
    def _online(self):
        if self._pc_state is not None:return self._pc_state() # tri-state from trusted existing host, not a browser
        if self._seen is False:return False  # explicit authenticated worker shutdown
        if self._seen is True and self._pc and self._pc._hub.catalog()["online"]:return True
        return None # silence, never seen, replacement or timeout is not positive offline evidence
    def _bind(self,h,*,replace=False):
        token,lane=h._owner();need(not lane["private"],"web_ordinary_required")
        s=h.server;g=self.gate;access=s.daily.access(s,token,lane)
        if self._server is not s:raise ValueError("web_mount_closed")
        if token!=self._token or lane["epoch"]!=self._epoch:
            need(replace,"web_session_not_open")
            self._clear();self._token=token;self._epoch=lane["epoch"]
            if self.pc_grant:self._pc=FormalPCChannel(g,self.pc_grant,owner=self._owner,access=access,session=token)
            if self.paid_grant:
                x=WebCurrentAccess(self._owner,token,access.guard,lambda _:lane["epoch"],self._online,lambda v:v is self._confirmed)
                self._paid=FormalPaidText(g,self.paid_grant,ledger=self._ledger,access=x,secret=self._secret)
        return token,access
    def attach(self,server,base):
        from .web_component_operator_entry import AuthorizedDaily
        from . import web
        need(self._server is None and type(server.daily) is AuthorizedDaily and server.daily.admission is self.gate and
             server.daily.store is self.gate.store and server.node=="cloud" and server.server_address[0]=="127.0.0.1","web_operator_mount_required")
        self._server=server;m=self
        class Mounted(base):
            def send_header(h,key,value):
                if key=="Content-Security-Policy" and h.path=="/formal-web":
                    value="default-src 'none'; script-src 'self'; style-src 'self'; connect-src 'self'; media-src blob:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
                return super().send_header(key,value)
            def _get(h):
                if h.path not in ("/formal-web","/formal-web.js"):return super()._get()
                h._guard()
                with h.server.gate:
                    _,_,lane=h._session_data();need(not lane["private"] and m._server is h.server,"web_ordinary_required")
                    text,kind=(_PANEL,"text/html; charset=utf-8") if h.path=="/formal-web" else (_PANEL_JS,"text/javascript; charset=utf-8")
                    return h._reply(200,text.encode("utf8"),kind)
            def _post(h):
                s=h.server
                if h.path==m.WORKER:
                    h._guard()
                    need(not any(h.headers.get_all(k) for k in ("Origin","Cookie","Referer","X-CSRF-Token","Forwarded","X-Forwarded-For","X-Forwarded-Host","X-Forwarded-Proto","Sec-Fetch-Site"))
                         and len(h.headers.get_all("Authorization",[]))==1,"web_worker_headers")
                    with s.gate:
                        ch=m._pc
                        need(ch is not None and m._server is s,"web_pc_not_open")
                        header=h.headers["Authorization"]
                        need(type(header) is str and header.startswith("Bearer ") and header.isascii() and len(header)<=512 and
                             compare_digest(hash_bytes(header[7:].encode("ascii")),ch._p["route"]["token_sha256"]),"web_pc_credential")
                    body=h._body(limit=4*1024*1024)
                    with ch.exchange_for_delivery(header,body) as response:
                        # Only a well-formed closing packet accepted by the native hub counts as explicitly offline.
                        closing=body["pull"] is False and body["active"] is None and not any(body.get(k) for k in ("llm_models","tts_voices","asr_models"))
                        m._seen=False if closing else True
                        return h._json(200,response)
                if not h.path.startswith(m.BASE):return super()._post()
                h._guard();action=h.path[len(m.BASE):]
                fields={"open":(),"close":(),"text":("op_id","text"),"speech":("turn","index","consent"),"stop":("turn",),
                        "paid/review":("op_id","text"),"paid/send":("ticket","body_sha256","confirm_current_charge")}
                need(action in fields and not h.headers.get_all("Authorization"),"web_route_closed")
                with s.gate:owner,_=h._owner()
                body=h._body(limit=16384);a._obj(body,fields[action])
                with s.gate:
                    t,access=m._bind(h,replace=action=="open");need(owner==t,"web_session_changed");pc,paid=m._pc,m._paid
                    if action=="open":return h._json(200,{"pc":pc is not None,"paid_text":paid is not None,"cloud_tts":False})
                    if action=="close":m._clear();return h._json(200,{"closed":True})
                if action in ("text","speech","stop"):
                    need(pc is not None,"web_pc_not_open")
                    if action=="text":
                        out=pc.generate(op_id=body["op_id"],prompt=body["text"])
                        with access.guard():
                            from .web_voice import prepare as segments
                            text=m.gate.store.describe(out["answer"],mode="normal").text
                            return h._json(200,{"text":text,"turn":out["turn"],"segments":len(segments(text)),
                                                 "voice_bound":out["voice_bound"],"pose":out["pose"]})
                    if action=="stop":return h._json(200,pc.stop(body["turn"]))
                    wav=pc.speak(body["turn"],body["index"],body["consent"])
                    with access.guard():
                        pc._speech.show(t,body["turn"],pc._access2)
                        return h._reply(200,wav,"audio/wav")
                need(paid is not None,"web_paid_not_open")
                if action=="paid/review":
                    with access.guard():
                        v=paid.prepare(body["op_id"],body["text"]);m._pending=v
                        return h._json(200,{"ticket":v.id,"body_sha256":v.body_sha256,"host":v.host,"model":v.model,
                                         "current_text":v.current_text,"history":0,"scope":"one-paid-text-request"})
                with access.guard():
                    v=m._pending
                    need(v and body["ticket"]==v.id and body["body_sha256"]==v.body_sha256 and body["confirm_current_charge"] is True,
                         "web_current_review_required")
                    m._confirmed=v;m._pending=None
                try:
                    out=paid.execute(v)
                    with access.guard():return h._json(200,{"text":m.gate.store.describe(out["answer"],mode="normal").text,"history":0})
                finally:
                    with s.gate:
                        if m._confirmed is v:m._confirmed=None
        return Mounted

def installed_mount(gate):
    """Call ONLY for explicit run-internal-web-routes from the installed bootstrap.
    No probing on standard run-internal; no user supplied control-directory override.
    Manifest and grant files are OS administrator-owned and fixed beneath that root.
    """
    from tools import component_control_boot282 as boot
    root=boot._root();manifest=boot.strict(root/"web-routes-286.json");boot.admin_owned(manifest)
    doc=boot.json_bytes(boot.read(manifest,16384))
    a._obj(doc,("format","pc_grant_sha256","paid_grant_sha256","budget_path","secret_path"))
    need(doc["format"]=="amadeus-formal-web-mount-v1","web_install_manifest")
    def get(name,key):
        target=doc[key]
        if target is None:return None
        a._hex(target);p=boot.strict(root/name);boot.admin_owned(p);b=boot.read(p,32768)
        need(hash_bytes(b)==target,"web_installed_grant_drift");return boot.json_bytes(b)
    pc=get("web-pc-grant-286.json","pc_grant_sha256");paid=get("web-paid-grant-286.json","paid_grant_sha256")
    ledger=secret=None
    if paid is None:need(doc["budget_path"] is None and doc["secret_path"] is None,"web_paid_not_configured")
    else:
        verify(gate,paid,CLOUD);ledger=WebTextLedger(Path(doc["budget_path"]),gate,paid);keypath=Path(doc["secret_path"])
        need(os.name=="posix" and keypath.is_absolute() and keypath.resolve()==keypath,"web_private_posix_credential_required")
        def secret():
            _file(keypath)
            with keypath.open("rb") as fp:contents=fp.read(1026)
            need(len(contents)<=1025,"web_secret_unavailable")
            return contents.rstrip(b"\n").decode("ascii")
    return FormalRouteMount(gate,pc_grant=pc,paid_grant=paid,ledger=ledger,secret=secret)

_PANEL='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Amadeus · 已授权通道</title><link rel="stylesheet" href="/live.css"><main><h1>Amadeus · 已授权通道</h1><p>此页复用当前登录。电脑使用配对的本地算力；云端只接收你这次输入，不会因为电脑超时自动收费。</p><button id="open">开启本次会话</button> <button id="close">关闭本次会话</button><p id="status" role="status"></p><label for="words">当前消息</label><textarea id="words" maxlength="2000"></textarea><p><button id="pc" disabled>用电脑回复</button> <button id="review" disabled>核对单次云请求</button></p><section id="approval" hidden><h2>请核对本次费用授权</h2><pre id="detail"></pre><button id="charge">确认发送并计一次云文字请求</button></section><h2>回复</h2><pre id="answer" aria-live="polite"></pre><button id="speech" disabled>朗读下一句</button> <button id="stop" disabled>停止朗读 (Esc)</button><audio id="audio" controls></audio></main><script src="/formal-web.js" defer></script></html>'
_PANEL_JS='"use strict";\nconst el=id=>document.getElementById(id);let csrf="",pc=false,paid=false,review=null,turn=null,next=0,count=0,url=null,round=0,busy=false;\nfunction status(s){el("status").textContent=s;}\nfunction sound(){el("audio").pause();el("audio").removeAttribute("src");if(url)URL.revokeObjectURL(url);url=null;}\nfunction buttons(){el("pc").disabled=busy||!pc;el("review").disabled=busy||!paid;el("speech").disabled=busy||!turn||next>=count;el("stop").disabled=!turn;el("charge").disabled=busy||!review;}\nfunction unreview(){review=null;el("approval").hidden=true;el("detail").textContent="";}\nfunction clear(){round++;sound();pc=paid=false;turn=null;count=next=0;unreview();el("words").value=el("answer").textContent="";buttons();}\nasync function post(path,body,audio=false){const r=await fetch("/api/formal-web/"+path,{method:"POST",credentials:"same-origin",cache:"no-store",headers:{"X-CSRF-Token":csrf,"Content-Type":"application/json"},body:JSON.stringify(body)});if(!r.ok){if(r.status===401||r.status===403){clear();csrf="";}throw Error("此操作未获准、设备未就绪或会话已失效（HTTP "+r.status+"）。");}return audio?r.blob():r.json();}\nasync function act(fn){if(busy)return;busy=true;buttons();try{await fn();}catch(e){status(e.message);}finally{busy=false;buttons();}}\nel("open").onclick=()=>act(async()=>{clear();const r=await fetch("/api/session",{cache:"no-store",credentials:"same-origin"});if(!r.ok)throw Error("请先在 Amadeus 首页登录。");const s=await r.json();if(s.private_mode)throw Error("私密模式不能开启通道。");csrf=s.csrf;const out=await post("open",{});pc=out.pc;paid=out.paid_text;status("已开启："+[pc&&"配对电脑",paid&&"逐次云文字"].filter(Boolean).join("、"));});\nel("close").onclick=async()=>{try{await post("close",{});}catch(_){}clear();status("本页已关闭。");};\nel("words").oninput=()=>{unreview();buttons();};\nel("pc").onclick=()=>act(async()=>{const n=++round;sound();turn=null;unreview();const out=await post("text",{op_id:crypto.randomUUID(),text:el("words").value});if(n!==round)return;el("answer").textContent=out.text;turn=out.voice_bound?out.turn:null;count=out.segments;next=0;status("电脑已回复。");});\nel("review").onclick=()=>act(async()=>{const n=++round;sound();turn=null;unreview();const v=await post("paid/review",{op_id:crypto.randomUUID(),text:el("words").value});if(n!==round)return;review=v;el("detail").textContent=v.model+" @ "+v.host+"\\n仅当前消息（历史 0 条）：\\n"+v.current_text;el("approval").hidden=false;status("尚未向供应商发出请求。");});\nel("charge").onclick=()=>act(async()=>{const n=round,v=review;unreview();const out=await post("paid/send",{ticket:v.ticket,body_sha256:v.body_sha256,confirm_current_charge:true});if(n===round){el("answer").textContent=out.text;status("本次云文字请求已完成。");}});\nel("speech").onclick=()=>act(async()=>{const n=round,h=turn;const blob=await post("speech",{turn:h,index:next,consent:"send-reviewed-japanese-segment-once"},true);if(n!==round||turn!==h)return;next++;sound();url=URL.createObjectURL(blob);el("audio").src=url;await el("audio").play();});\nasync function stop(){const h=turn;round++;turn=null;sound();buttons();if(h){try{await post("stop",{turn:h});}catch(_){}status("已停止。");}}\nel("stop").onclick=stop;document.addEventListener("keydown",e=>{if(e.key==="Escape")stop();});\naddEventListener("pagehide",()=>{clear();csrf="";});document.addEventListener("visibilitychange",()=>{if(document.hidden){clear();status("请重新开启本次会话。");}});\n'

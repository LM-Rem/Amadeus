"""Explicit per-current-answer, per-Japanese-segment consent. CLI stays synthetic; explicit daily server wiring may admit strict Beijing TTS."""
import argparse
import contextlib
from dataclasses import dataclass, field
import hmac
import json
import re
import os
from pathlib import Path
import secrets
import sqlite3
from threading import Event, Lock
import time
from uuid import NAMESPACE_URL, uuid5

from . import web, web_provider_service as base, web_unified as unified, web_voice
from .web_cloud_budget import RequestBudget
from .web_store import _uuid, _text
from .web_cost_reservation import CostLedger, quote
from .web_dashscope_tts import DashScopeTTSBackend
from .web_cloud_tts import CloudTTSBackend

ROOT = web._ROOT.parent / "current76"
PAGES = {"/current76": ("current.html", "text/html"), "/current76.js": ("current.js", "text/javascript")}
API = "/api/current76/"
ACTIONS = ("new", "show", "speak", "stop")
TTL = 180
CONSENT = "send-reviewed-japanese-segment-once"
PAID_CONSENT = "send-this-japanese-segment-once-to-beijing-maia-with-reservation"
DAILY_MODE = "beijing-strict"
SOFT_MODE = "beijing-soft"
DAILY_AUTHORITY = re.compile(r"(?:ws|llm)-[a-z0-9]+(?:-[a-z0-9]+)*")
TTS_PATH = "/api/v1/services/aigc/multimodal-generation/generation"


class _DailySpeech(DashScopeTTSBackend):
    """Final bytes and pinned destination priced before any resolver/socket operation."""
    def __init__(self, *, workspace, api_key, cost_ledger, enabled,preflight):
        if (enabled is not True or type(cost_ledger) is not CostLedger or
                (preflight is not None and not callable(preflight)) or
                type(workspace) is not str or len(workspace)>63 or not DAILY_AUTHORITY.fullmatch(workspace)):
            raise ValueError("daily_speech_policy_required")
        cost_ledger.status()  # missing, stale, unreconciled or unknown policy must fail before serving.
        super().__init__(workspace=workspace, model="qwen3-tts-flash", voice="Maia", api_key=api_key,
                         enabled=True, max_requests=2, timeout=16.)
        self._preflight=preflight
        self._ledger=cost_ledger
        self._authority=workspace+".cn-beijing.maas.aliyuncs.com"

    @property
    def target(self):
        return "https://"+self._authority+TTS_PATH

    @staticmethod
    def _approved_bytes(ja):
        obj={"model":"qwen3-tts-flash","input":{"text":ja,"voice":"Maia","language_type":"Japanese"}}
        return json.dumps(obj,ensure_ascii=False).encode("utf-8")

    def quote_fen(self, ja):
        return quote(self.target,self._approved_bytes(ja)).fen

    def _admit_payload(self,host,port,path,payload,ja):
        if (host,port,path)!=(self._authority,443,TTS_PATH) or payload!=self._approved_bytes(ja):
            raise ValueError("unpriced_voice_destination")
        if self._preflight is not None and self._preflight() is not True:
            raise ValueError("operator_approval_expired")
        self._ledger.reserve(self.target,payload)


def build_daily_speech(*, workspace, api_key, cost_ledger, enabled=False,preflight=None):
    """Only a trusted service shell can call this; construction reads no env and sends nothing."""
    return _DailySpeech(workspace=workspace,api_key=api_key,cost_ledger=cost_ledger,enabled=enabled,preflight=preflight)


@dataclass(repr=False)
class Turn:
    owner: str
    op: str
    deadline: float
    key: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    spent: set = field(default_factory=set)
    parts: tuple = ()
    cancel: Event = field(default_factory=Event)


class Current:
    def __init__(self, server, budget, speech, mode):
        self.server, self.budget, self.speech, self.mode = server, budget, speech, mode
        self.by_owner, self.slot = {}, Lock()

    def drop(self, owner):
        t = self.by_owner.pop(owner, None)
        if t:
            t.cancel.set()
            running = self.server.compute.turns.get(t.op)
            if running and running.owner == owner and running.status in ("running", "queued"):
                self.server.compute.cancel(running)

    def sweep(self):
        alive = {s.id for s in self.server.sessions.values()}
        for owner, t in list(self.by_owner.items()):
            if owner not in alive or time.monotonic() >= t.deadline:
                self.drop(owner)

    def new(self, owner, data):
        if set(data) != {"op_id","text","confirm_current_text"} or data["confirm_current_text"] is not True:
            raise web._Problem(400,"invalid_payload")
        op, words = _uuid(data["op_id"], "invalid_op_id"), _text(data["text"], 2000, "text")
        model = "qwen-flash" if self.server.provider_enabled else "fixture-b"
        # Reject persisted IDs and all already running/seen jobs. A previous reply must not become
        # 'current' after refresh/restart; a second request must not duplicate paid generation.
        try:
            old = self.server.store.compute_committed(op, self.server.store.compute_key(model, words))
        except (ValueError, FileExistsError):
            raise web._Problem(409,"previous_turn") from None
        if old or op in self.server.compute.turns:
            raise web._Problem(409,"previous_turn")
        self.drop(owner)
        self.server.compute.command("compute/start", {"op_id":op, "text":words, "model":model},owner)
        t = self.by_owner[owner] = Turn(owner, op, time.monotonic()+TTL)
        return {"turn":t.key}

    def get(self, owner, key):
        self.sweep()
        t = self.by_owner.get(owner)
        if not t or type(key) is not str or key != t.key:
            raise web._Problem(404,"not_current")
        return t

    def source(self, t):
        mid = str(uuid5(NAMESPACE_URL,"amadeus:w6:"+t.op+":assistant"))
        messages = self.server.replica.state()["messages"]
        if not messages or messages[-1]["id"] != mid or messages[-1]["role"] != "assistant":
            self.drop(t.owner)
            raise web._Problem(409,"not_current")
        try:
            parts = web_voice.prepare(messages[-1]["text"])
        except ValueError:
            # The target can still have an independently retained question while its
            # answer is withdrawn. Never preserve its old playback authorization.
            self.drop(t.owner)
            raise web._Problem(409,"not_current") from None
        if t.parts and parts != t.parts:
            self.drop(t.owner)
            raise web._Problem(409,"not_current")
        return parts

    def show(self, t):
        status = self.server.compute.command("compute/status", {"op_id":t.op},t.owner)["status"]
        if status != "done":
            if status not in ("queued","running"): self.drop(t.owner)
            return {"status":status}
        t.parts = self.source(t)
        rows=[]
        for i,p in enumerate(t.parts):
            row={"ja":p.ja,"zh":p.zh,"used":i in t.spent}
            if self.mode==DAILY_MODE:
                try: row["reserveFen"]=self.speech.quote_fen(p.ja)
                except ValueError: row["reserveFen"]=None  # unsupported segment stays visible and silent
            if self.mode==SOFT_MODE:
                try: row["estimateNano"]=self.speech.estimate(p.ja)
                except ValueError: row["estimateNano"]=None
            rows.append(row)
        return {"status":"done","mode":self.mode,"parts":rows,**({"planYuan":self.speech.yuan} if self.mode==SOFT_MODE else {})}

    def take(self,t,index,consent,fen=None,tier=None,nano=None):
        if type(index) is not int or not 0<=index<len(t.parts) or index in t.spent:
            raise web._Problem(409,"segment_not_available")
        self.source(t)
        if self.mode==DAILY_MODE:
            if (consent!=PAID_CONSENT or type(fen) is not int or
                    fen!=self.speech.quote_fen(t.parts[index].ja)):
                raise web._Problem(403,"segment_consent_required")
        elif self.mode==SOFT_MODE:
            from .web_metered_speech import SEGMENT_CONSENT
            if (consent!=SEGMENT_CONSENT or type(tier) is not int or tier!=self.speech.yuan or
                    type(nano) is not int or nano!=self.speech.estimate(t.parts[index].ja)):
                raise web._Problem(403,"segment_consent_required")
        elif consent!=CONSENT:
            raise web._Problem(403,"segment_consent_required")
        if not self.slot.acquire(False):
            raise web._Problem(429,"voice_busy")
        try:
            t.spent.add(index)  # fail closed even on unknown local budget/storage errors
            self.budget.reserve("tts")
            return t.parts[index].ja
        except BaseException:
            self.slot.release()
            raise


class _Handler(base._Handler):
    def _headers_ok(self):
        if self.path not in PAGES and self.path not in {API+x for x in ACTIONS}:
            return super()._headers_ok()
        web._Handler._headers_ok(self)
        if (self.client_address[0]!="127.0.0.1" or self.server.server_address[0]!="127.0.0.1" or
                any(k.lower()=="forwarded" or k.lower().startswith("x-forwarded-") for k in self.headers)):
            raise web._Problem(403,"direct_loopback_required")
        if self.command=="GET" and self.path in PAGES: return
        if self.command=="POST" and self.path.startswith(API):
            if self.headers.get_all("Origin",[]) != [self.server.origin]:
                raise web._Problem(403,"invalid_origin")
            return
        raise web._Problem(404,"not_found")

    def _get(self):
        if self.path=="/":
            html=(web._ROOT/"index.html").read_bytes()
            mark=b'<form id="chat-form"'
            if html.count(mark)!=1: raise web._Problem(500,"static_unavailable")
            link='<p class="memory-jump"><a id="current76-open" href="/current76">当前回答 · 逐段确认朗读</a><small>先看日语原文，不自动生成声音</small></p>'
            if self.server.provider_enabled:
                link += '<p class="memory-jump"><a href="/provider73">只发送本次文字给北京百炼</a></p>'
            return self._reply(200,html.replace(mark,link.encode()+mark),"text/html; charset=utf-8")
        if self.path not in PAGES: return super()._get()
        with self.server.gate:
            self.server.prune(time.monotonic())
            self._session()
        name,kind=PAGES[self.path]
        raw=(ROOT/name).read_bytes()
        if self.path=="/current76":
            raw=raw.replace(b"__TEXT_ROUTE__",("北京百炼：仅提交本次输入，可能计费" if self.server.provider_enabled else "离线模拟：不会发送给供应商").encode())
            decorate=getattr(self.server,"current76_page",None)
            if decorate is not None: raw=decorate(raw)
        self._reply(200,raw,kind+"; charset=utf-8")

    def _owner(self):
        self.server.prune(time.monotonic())
        _,s=self._session()
        fields=self.headers.get_all("X-CSRF-Token",[])
        if len(fields)!=1 or not web._TOKEN.fullmatch(fields[0]) or not hmac.compare_digest(fields[0],s.csrf):
            raise web._Problem(403,"invalid_csrf")
        return s.id

    def _post(self):
        c=self.server.current76
        if not self.path.startswith(API):
            # Starting another turn via the ordinary page retires this session's grant.
            if self.path in ("/api/compute/start","/api/chat"):
                with self.server.gate:
                    c.drop(self._owner())
            try: return super()._post()
            finally:
                with self.server.gate: c.sweep()
        with self.server.gate: owner=self._owner()
        data=self._body(limit=16384)
        act=self.path[len(API):]
        with self.server.gate:
            if self._owner()!=owner: raise web._Problem(401,"unauthorized")
            try:
                if act=="new": reply=c.new(owner,data)
                elif act=="stop" and set(data)=={"op_id"}:
                    pending=c.by_owner.get(owner)
                    if pending and pending.op==_uuid(data["op_id"],"invalid_op_id"): c.drop(owner)
                    reply={"stopped":True}
                else:
                    t=c.get(owner,data.get("turn"))
                    if act=="speak":
                        fields={"turn","index","consent"}
                        if c.mode==DAILY_MODE: fields.add("reserveFen")
                        elif c.mode==SOFT_MODE: fields.update(("planYuan","estimateNano"))
                        if set(data)!=fields: raise web._Problem(403,"segment_consent_required")
                        words=c.take(t,data["index"],data["consent"],data.get("reserveFen"),
                                     data.get("planYuan"),data.get("estimateNano"))
                    elif set(data)!={"turn"}: raise web._Problem(400,"invalid_payload")
                    elif act=="show": reply=c.show(t)
                    else:
                        c.drop(owner); reply={"stopped":True}
            except (ValueError, sqlite3.Error):
                raise web._Problem(409,"current_unavailable") from None
        if act!="speak": return self._json(200,reply)
        try:
            if t.cancel.is_set(): raise web._Problem(409,"not_current")
            wav=web_voice._checked_wav(c.speech.synthesize(words,t.cancel))
            with self.server.gate:
                if self._owner()!=owner or c.get(owner,t.key) is not t: raise web._Problem(409,"not_current")
                c.source(t)
            self._reply(200,wav,"audio/wav")
        except (ValueError,RuntimeError,OSError):
            if c.mode==SOFT_MODE:
                try:
                    if c.speech.ledger.status()["unresolved"]: raise web._Problem(409,"usage_needs_review")
                except (ValueError,sqlite3.Error,OSError): pass
            raise web._Problem(409,"voice_unavailable") from None
        finally: c.slot.release()


@contextlib.contextmanager
def mount(server,budget,*,speech_backend=None):
    """No provider by default; strict speech requires mock text, soft paid text must share the AMS1 instance."""
    if (server.server_address[0]!="127.0.0.1" or not server.origin.startswith("https://127.0.0.1:")
            or not isinstance(budget,RequestBudget) or server.memory_sources or server.sync_controls
            or server.RequestHandlerClass is not base._Handler):
        raise ValueError("isolated_profile_required")
    from .web_metered_speech import _MeteredSpeech
    original,actions=server.RequestHandlerClass,server.service_actions
    backend=web_voice.MockVoiceBackend() if speech_backend is None else speech_backend
    if not callable(getattr(backend,"synthesize",None)): raise ValueError("invalid_speech_backend")
    mode="mock"
    if type(backend) is _DailySpeech:
        usage=budget.usage()
        if server.provider_enabled or usage["daily_limit"]>2 or usage["monthly_limit"]>5:
            raise ValueError("daily_speech_policy_required")
        mode=DAILY_MODE
    elif type(backend) is _MeteredSpeech:
        if server.provider_enabled and getattr(server,"soft_text89_budget",None) is not backend.ledger:
            raise ValueError("shared_text_and_speech_soft_ledger_required")
        mode=SOFT_MODE
    elif speech_backend is not None:
        # Synthetic injection exists for the explicit isolated AMV6 fixture, never production AMF1.
        if isinstance(backend,CloudTTSBackend) or type(server.store) is not _FixtureStore:
            raise ValueError("unreviewed_speech_backend")
        mode="external"
    c=server.current76=Current(server,budget,backend,mode)
    def tick():
        actions()
        with server.gate: c.sweep()
    server.service_actions,server.RequestHandlerClass=tick,_Handler
    try: yield server
    finally:
        with server.gate:
            for owner in list(c.by_owner): c.drop(owner)
        server.service_actions,server.RequestHandlerClass=actions,original


class _FixtureStore(unified._UnifiedStore):
    _application_id=0x414D5636  # AMV6, separate from AMF1/AMU1 etc.


class _FixturePair(unified.UnifiedPair):
    _store_type=_FixtureStore


@contextlib.contextmanager
def fixture(db,password,cert,key,ledger,*,port=0,speech_backend=None):
    b=RequestBudget(ledger)
    p=_FixturePair(db,"cloud")
    try:
        with unified.make_browser(p,password,cert,key,port,local_memory=False) as server:
            server.RequestHandlerClass=base._Handler
            server.cookie_name="__Host-amadeus_current76_"+str(server.server_port)
            server.provider_enabled=False
            with mount(server,b,speech_backend=speech_backend):
                yield server
    finally:p.stop()


def main(argv=None):
    p=argparse.ArgumentParser(description="仅本机 HTTPS、模拟文字与模拟语音；不检测或使用任何云凭据。")
    for arg in ("db","cert","key","ledger"): p.add_argument("--"+arg,required=True)
    p.add_argument("--port",type=int,default=0)
    a=p.parse_args(argv)
    try:
        with fixture(a.db,os.environ.get("AMADEUS_CURRENT76_PASSWORD"),a.cert,a.key,a.ledger,port=a.port) as server:
            print(server.origin+"/",flush=True)
            try:server.serve_forever()
            except KeyboardInterrupt:pass
    except (OSError,ValueError,RuntimeError,sqlite3.Error):
        p.exit(2,"候选未启动：需要独立口令、可信回环证书和预建的模拟次数账本。\n")


if __name__=="__main__":main()

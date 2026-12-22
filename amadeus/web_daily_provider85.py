"""Integrated AMF1 service using one explicit reviewed profile. Has no network/config discovery."""
from contextlib import contextmanager,ExitStack
import json
import os
import sqlite3

from . import web,web_unified as unified,web_provider_service as gate,web_current_speech as current
from . import web_provider_profile85 as profile,web_cloud_text
from .web_cost_reservation import CostLedger
from .web_dashscope_text import DashScopeTextBackend
from .web_soft_budget import SoftBudget

PORT=18779
STRICT_DB="cost-strict.sqlite3"
SOFT_DB="cost-soft.sqlite3"


def _open_ledger(state,p):
    name=STRICT_DB if p.mode==profile.STRICT else SOFT_DB
    if os.path.lexists(state/(SOFT_DB if name==STRICT_DB else STRICT_DB)):profile.denied()
    f=state/name;gate.file_info(f)
    b=CostLedger(f) if p.mode==profile.STRICT else SoftBudget(f)
    status=b.status()
    if p.mode==profile.STRICT:
        if status["capFen"]!=p.cap_fen:profile.denied()
    else:
        if status["yuan"]*100!=p.cap_fen:profile.denied()
        b.check_policy(yuan=p.cap_fen//100,origin="https://"+p.host)
    return b


def status(state,creds):
    gate.startup_state(state)
    p=profile.read_profile(creds)
    if p:
        profile.verify_resolver(p);_open_ledger(state,p)
    return {"profile":p.mode if p else "mock","currentText":"qwen-flash" if p and p.mode in (profile.SOFT,profile.BOTH) else "mock",
            "currentSegment":"beijing-qwen3-tts-flash-Maia" if p and p.mode in (profile.STRICT,profile.BOTH) else "mock",
            "automaticProviderCall":False,"providerBillingHardStopVerified":False,"offlineCheckOnly":True}


class _SoftText(DashScopeTextBackend):
    def __init__(self,p,ledger,api_key):
        if type(ledger) is not SoftBudget or p.mode not in (profile.SOFT,profile.BOTH):profile.denied()
        self.profile,self.money=p,ledger
        super().__init__(endpoint="https://"+p.host+"/compatible-mode/v1/chat/completions",
                model="qwen-flash",api_key=api_key,enabled=True,max_requests=gate.PROCESS,max_tokens=128,
                timeout=12.,transport=self._guarded)

    def _guarded(self,host,path,body,token,guard):
        p=self.profile
        if host!=p.host or path!="/compatible-mode/v1/chat/completions" or type(body) is not bytes:
            profile.denied()
        profile.live(p);guard.left()
        ticket=self.money.admit("https://"+host+path,body)
        try:
            guard.left();profile.live(p)
            raw=web_cloud_text._https_post(host,path,body,token,guard)
            guard.left()
            if type(raw) is not bytes or not 0<len(raw)<=65536:raise ValueError("bad_reply")
            reply=json.loads(raw,object_pairs_hook=gate.unique)
            self._answer(raw)
            self.money.settle(ticket,reply.get("usage"))
            return raw
        except Exception:
            try:self.money.fail(ticket)
            except (ValueError,OSError,sqlite3.Error):pass  # unresolved/persistence problems never enable a retry
            raise ValueError("daily_text_receipt_incomplete") from None


@contextmanager
def open_service(statedir,credentialdir,*,port=PORT,local_avatar=False):
    if type(local_avatar) is not bool:profile.denied()
    state,creds=gate.protected_dir(statedir,state=True),gate.protected_dir(credentialdir)
    if state==creds or state in creds.parents or creds in state.parents:profile.denied()
    import fcntl
    fd=os.open(state,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        counts=gate.startup_state(state);p=profile.read_profile(creds)
        text=speech=None
        password=gate.secret(creds,"password")
        if p:
            profile.live(p);profile.verify_resolver(p)
            ledger=_open_ledger(state,p)
            key=gate.secret(creds,"dashscope.key")
            if key==password:profile.denied()
            if p.mode==profile.STRICT:
                speech=current.build_daily_speech(workspace=p.workspace,api_key=key,cost_ledger=ledger,enabled=True,
                                                  preflight=lambda:profile.live(p))
            elif p.mode in (profile.SOFT,profile.BOTH):
                text=_SoftText(p,ledger,key)
                if p.mode==profile.BOTH:
                    from .web_metered_speech import build_metered_speech
                    from .web_soft_budget import CONSENT
                    speech=build_metered_speech(workspace=p.workspace,api_key=key,soft_ledger=ledger,yuan=p.cap_fen//100,
                             enabled=True,consent=CONSENT,preflight=lambda:profile.live(p))
            else:profile.denied()
        with ExitStack() as stack:
            pair=gate._Pair(state/gate.FILES[0],"cloud");stack.callback(pair.stop)
            server=stack.enter_context(unified.make_browser(pair,password,creds/"cert.pem",creds/"key.pem",port,
                         text_api=text,budget=counts if text else None,local_memory=False))
            # /api/voice/* is never wired to a provider; the reviewed current segment has its own admission.
            server.provider_enabled=text is not None
            if p and p.mode==profile.BOTH:server.soft_text89_budget=ledger
            server.cookie_name="__Host-amadeus_daily85_"+str(server.server_port)
            server.RequestHandlerClass=gate._Handler
            stack.enter_context(current.mount(server,counts,speech_backend=speech))
            if local_avatar:
                from . import web_daily_avatar
                stack.enter_context(web_daily_avatar.mount(server))
            if text is not None:
                class Notice(server.RequestHandlerClass):
                    def _reply(self,status,body,kind,**kwargs):
                        if status==200 and self.path in ("/provider73","/current76") and kind.startswith("text/html"):
                            if body.count(b"</h1>")!=1:raise web._Problem(500,"static_unavailable")
                            msg=('<p id="budget85-note">软预算不是账单硬上限，实际费用可能超出。'
                                 '只提交这次确认的内容；回执不完整时暂停，不会自动重试。</p>').encode()
                            body=body.replace(b"</h1>",b"</h1>"+msg)
                        return super()._reply(status,body,kind,**kwargs)
                server.RequestHandlerClass=Notice
            yield server
    finally:os.close(fd)

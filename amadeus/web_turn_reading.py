"""Explicit one-turn, ordered voice grant. Local optional overlay for the existing authenticated /current76 page.

Default source CLI uses only the offline fixture. No migration, provider credentials, or deployment flags.
"""
import argparse
import contextlib
from datetime import date
from dataclasses import dataclass
import os
from pathlib import Path
import secrets
import sqlite3
import ssl
import time
from . import web, web_current_speech as current, web_voice

BASE="/api/turn95/"
ACTIONS={BASE+s for s in ("quote","approve","next","stop")}
SCRIPT="/turn95.js"
ROOT=web._ROOT.parent/"turn95"
CONSENTS={"mock":"read-this-reviewed-ordered-turn-mock-once",
          current.DAILY_MODE:"send-this-reviewed-ordered-turn-to-beijing-maia-strict-once",
          current.SOFT_MODE:"send-this-reviewed-ordered-turn-to-beijing-maia-soft-bill-may-exceed-once"}


def deny(code="turn_changed",status=409):
    raise web._Problem(status,code)


@dataclass(repr=False)
class Grant:
    offer:str
    prices:tuple
    rows:tuple
    mode:str
    tier:int
    quote_until:float
    cursor:str=""
    index:int=0
    phase:str="offered"


def reviewed(c,t):
    d=c.show(t)
    if d["status"]!="done" or c.mode not in CONSENTS:deny("unsupported_turn")
    rows=tuple((p["ja"],p["zh"]) for p in d["parts"])
    if not rows or len(rows)>web_voice.MAX_PARTS:deny()
    key={current.DAILY_MODE:"reserveFen",current.SOFT_MODE:"estimateNano"}.get(c.mode)
    prices=tuple(p[key] if key else 0 for p in d["parts"])
    if any(type(v) is not int or v<0 or key and v==0 for v in prices):deny("turn_unpriced")
    return rows,prices,d.get("planYuan",0)


def budget(c,prices,paid_check):
    n=len(prices)
    if c.budget.usage()["remaining"]<n:deny("turn_budget_insufficient")
    if c.mode=="mock":return
    if paid_check is None or paid_check() is not True:deny("provider_turn_disabled",403)
    with c.speech._budget_lock:
        if c.speech._remaining<n:deny("turn_budget_insufficient")
    if c.mode==current.DAILY_MODE:
        if type(c.speech) is not current._DailySpeech:deny("unsupported_turn")
        if c.speech._ledger.status()["remainingFen"]<sum(prices):deny("turn_budget_insufficient")
    elif c.mode==current.SOFT_MODE:
        from . import web_soft_budget as soft
        from .web_metered_speech import _MeteredSpeech
        if type(c.speech) is not _MeteredSpeech:deny("unsupported_turn")
        ledger=c.speech.ledger;s=ledger.status();today=soft._today()
        soft.strict._window(today)
        # Read aggregate counters only. The per-segment transactional admit remains authoritative.
        with ledger._db() as db:
            _,period=ledger._current(db)
            daily=db.execute("SELECT COUNT(*) FROM attempts WHERE kind='tts' AND d=?",(today.isoformat(),)).fetchone()[0]
            if (today.isoformat()<period["lastday"] or today.isoformat()[:7]!=s["period"] or
                    s["sinceReview"]+n>soft.AUDIT_CALLS or s["ttsDay"]-daily<n or
                    (today-date.fromisoformat(s["lastReview"])).days>=soft.AUDIT_DAYS):
                deny("turn_budget_insufficient")
        if s["unresolved"] or s["auditHold"]:deny("usage_needs_review")
        if (s["ttsMonth"]-s["ttsAttempts"]<n or
                max(s["lastBillNano"],s["openingNano"]+s["estimatedReserveNano"])+sum(prices)>s["thresholdNano"]):
            deny("turn_budget_insufficient")
    else:deny("unsupported_turn")


def known(g,t,c):
    rows,prices,tier=reviewed(c,t)
    if (g.rows,g.prices,g.tier,g.mode)!=(rows,prices,tier,c.mode):deny()


class _Mix:
    def _headers_ok(self):
        if self.path not in ACTIONS and self.path!=SCRIPT:return super()._headers_ok()
        web._Handler._headers_ok(self)
        if (self.client_address[0]!="127.0.0.1" or self.server.server_address[0]!="127.0.0.1" or
                not isinstance(self.connection,ssl.SSLSocket) or
                any(k.lower()=="forwarded" or k.lower().startswith("x-forwarded-") for k in self.headers)):
            deny("direct_loopback_required",403)
        if self.command=="GET" and self.path==SCRIPT:return
        if self.command=="POST" and self.path in ACTIONS and self.headers.get_all("Origin",[])==[self.server.origin]:return
        deny("invalid_origin",403)

    def _get(self):
        if self.path!=SCRIPT:return super()._get()
        with self.server.gate:
            self.server.prune(time.monotonic());self._session()
        return self._reply(200,(ROOT/"turn.js").read_bytes(),"text/javascript; charset=utf-8")

    def _reply(self,status,body,kind,**opts):
        if status==200 and self.path=="/current76.js" and kind.startswith("text/javascript"):
            # Private ephemeral bridge only in this mounted candidate; old source/asset/package unchanged.
            mark=b"paint(result);note("
            if body.count(mark)!=1:deny("turn_page_incompatible",500)
            body=body.replace(mark,b'paint(result);dispatchEvent(new CustomEvent("amadeus-turn95-ready",{detail:{turn}}));note(')
        if status==200 and self.path=="/current76" and kind.startswith("text/html"):
            if body.count(b"</audio></section>")!=1 or body.count(b"</head>")!=1:deny("turn_page_incompatible",500)
            body=body.replace(b"</head>",b'<script src="/turn95.js" defer></script></head>').replace(
                b"</audio></section>",b"</audio>"+(ROOT/"panel.html").read_bytes()+b"</section>")
        return super()._reply(status,body,kind,**opts)

    def end_headers(self):
        receipt=getattr(self,"_turn95_receipt",None)
        if receipt:self.send_header("X-Amadeus-Turn-Step",receipt)
        return super().end_headers()

    def _post(self):
        c=self.server.current76
        if self.path not in ACTIONS:
            if self.path==current.API+"speak":
                with self.server.gate:
                    t=c.by_owner.get(self._owner());g=getattr(t,"grant95",None)
                    if g and g.phase in ("granted","admitting","busy","done"):deny("whole_turn_already_active")
            return super()._post()
        with self.server.gate:owner=self._owner()
        body=self._body(limit=1024)
        act=self.path[len(BASE):]
        fields={"quote":{"turn"},"approve":{"turn","offer","consent"},"next":{"turn","cursor","index"},"stop":{"turn"}}
        if type(body) is not dict or set(body)!=fields[act]:deny("invalid_turn_payload",400)
        with self.server.gate:
            try:
                if self._owner()!=owner:deny("unauthorized",401)
                t=c.get(owner,body["turn"]);g=getattr(t,"grant95",None)
                if act=="stop":
                    if g:
                        g.phase="stopped";c.drop(owner)
                    reply={"stopped":True}
                elif act=="quote":
                    if t.spent or (g and g.phase!="offered"):deny("turn_already_used")
                    rows,prices,tier=reviewed(c,t)
                    budget(c,prices,self.server.turn95_check)
                    g=t.grant95=Grant(secrets.token_urlsafe(24),prices,rows,c.mode,tier,
                                     min(t.deadline,time.monotonic()+45))
                    reply={"offer":g.offer,"mode":g.mode,"tier":tier,"total":len(rows),"estimate":sum(prices),
                           "rows":[{"ja":ja,"zh":zh} for ja,zh in rows]}
                elif act=="approve":
                    if (not g or g.phase!="offered" or g.offer!=body["offer"] or g.quote_until<=time.monotonic()
                            or body["consent"]!=CONSENTS[g.mode] or t.spent):deny("turn_consent_required",403)
                    known(g,t,c);budget(c,g.prices,self.server.turn95_check)
                    g.phase="granted";g.cursor=secrets.token_urlsafe(24)
                    reply={"cursor":g.cursor}
                else:
                    i=body["index"]
                    if (not g or g.phase!="granted" or type(i) is not int or i!=g.index or i>=len(g.rows)
                            or body["cursor"]!=g.cursor or t.spent!=set(range(i))):deny("turn_step_refused")
                    g.phase="admitting";g.cursor=""  # consume step before terminal preflight; never replay on failure
                    known(g,t,c);budget(c,g.prices[i:],self.server.turn95_check)
                    from .web_metered_speech import SEGMENT_CONSENT
                    one=CONSENTS[g.mode]
                    if g.mode=="mock":one=current.CONSENT
                    elif g.mode==current.DAILY_MODE:one=current.PAID_CONSENT
                    elif g.mode==current.SOFT_MODE:one=SEGMENT_CONSENT
                    words=c.take(t,i,one,fen=g.prices[i],tier=g.tier,nano=g.prices[i])
                    g.phase="busy";g.cursor=""
            except (ValueError,sqlite3.Error,OSError):deny("turn_budget_or_source_unavailable")
        if act!="next":return self._json(200,reply)
        try:
            if t.cancel.is_set():deny()
            wav=web_voice._checked_wav(c.speech.synthesize(words,t.cancel))
            with self.server.gate:
                if self._owner()!=owner or c.get(owner,t.key) is not t or g.phase!="busy":deny()
                known(g,t,c)
                if g.mode==current.SOFT_MODE and c.speech.ledger.status()["unresolved"]:deny("usage_needs_review")
                g.index+=1;g.phase="done" if g.index==len(g.rows) else "granted"
                g.cursor=secrets.token_urlsafe(24);self._turn95_receipt=g.cursor
            return self._reply(200,wav,"audio/wav")
        except (ValueError,RuntimeError,OSError,sqlite3.Error):
            g.phase="failed"
            if g.mode==current.SOFT_MODE:deny("usage_or_budget_needs_review")
            deny("voice_unavailable")
        finally:c.slot.release()


@contextlib.contextmanager
def mount(server,*,paid_check=None):
    """Mount AFTER #85/#86. No paid whole-turn even on an enabled provider unless independently authorized."""
    original=server.RequestHandlerClass
    if (not issubclass(original,current._Handler) or not getattr(server,"secure_cookie",False) or
            server.server_address[0]!="127.0.0.1" or hasattr(server,"turn95_check") or
            paid_check is not None and not callable(paid_check)):raise ValueError("isolated_current_service_required")
    class Handler(_Mix,original):pass
    server.RequestHandlerClass=Handler;server.turn95_check=paid_check
    try:yield server
    finally:
        with server.gate:
            for owner,t in list(server.current76.by_owner.items()):
                if getattr(t,"grant95",None):server.current76.drop(owner)
        server.RequestHandlerClass=original;del server.turn95_check


def main(argv=None):
    p=argparse.ArgumentParser(description="整轮朗读本机 HTTPS 模拟候选，不读取供应商配置。")
    for n in ("db","ledger","cert","key"):p.add_argument("--"+n,required=True)
    p.add_argument("--port",type=int,default=0)
    p.add_argument("--local-avatar",action="store_true",help="仅在浏览器中手选本机角色资源，不上传")
    a=p.parse_args(argv)
    try:
        with contextlib.ExitStack() as stack:
            srv=stack.enter_context(current.fixture(a.db,os.environ.get("AMADEUS_CURRENT76_PASSWORD"),
                                              a.cert,a.key,a.ledger,port=a.port))
            if a.local_avatar:
                from . import web_daily_avatar
                stack.enter_context(web_daily_avatar.mount(srv))
            stack.enter_context(mount(srv))
            print(srv.origin+"/",flush=True)
            try:srv.serve_forever()
            except KeyboardInterrupt:pass
    except (OSError,ValueError,RuntimeError,sqlite3.Error):
        p.exit(2,"未启动：请核对试验口令、可信回环 TLS 与独立的预建模拟次数账本。\n")


if __name__=="__main__":main()

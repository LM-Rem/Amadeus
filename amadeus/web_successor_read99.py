"""Authenticated local-only successor voice in #98's chat, reusing #95's single-player queue and #86 media events.

Both model workers must use the SAME AMS2 and loopback TLS object. Never read secrets or use a provider network.
"""
from contextlib import contextmanager
from datetime import date
import secrets
import sqlite3
import time
from types import MethodType
from . import web, web_current_speech as current, web_turn_reading as whole, web_voice
from . import web_successor_budget as funds, web_successor_pricing as price, web_qwen_audio31 as codec
from . import web_successor_current as text_ui
from .web_successor_loopback import LoopbackTLS, ORIGIN
from .web_successor_voice import FixtureVoice, WORKSPACE
from .web_successor_text import SuccessorText

MODE="successor-token-loopback"
ONE="review-this-ja-segment-qwen-audio31-token-fixture"
ALL="review-this-ordered-turn-qwen-audio31-token-fixture"
LABEL="本机协议替身 · qwen-audio-3.1-tts-flash · longanhuan_v3.1 日语。"
NOTE="只传确认的本轮日语；按最终输入/输出 token 计量，不按字符或 PCM 秒数收费。这次回环演练不产生实际费用。"


def estimate(ja):
    r=codec.build_request(WORKSPACE,ja)
    _,model,cost=funds._shape("https://"+r.host+r.path,r.body)
    if model!=codec.MODEL:raise ValueError("unexpected_voice_shape")
    return cost


def preflight(ledger,prices):
    """Read-only quote. Final wire goes through #96 -> AMS2.admit, settle or fail, never an old ledger."""
    n=len(prices);today=funds._today();funds._card(today);d=today.isoformat()
    if not 1<=n<=web_voice.MAX_PARTS or any(type(v) is not int or v<=0 for v in prices):whole.deny("turn_unpriced")
    with ledger._tx(donors=True) as db:
        p,r=funds._current(db);t,v=funds._stats(db,r);plan=price.scenarios(p["tier"])
        if r["hold"] or t[5] or v[5]:whole.deny("usage_needs_review")
        last=funds._one(db,"SELECT coalesce(max(id),0) FROM attempts")
        if (d<r["lastday"] or d[:7]!=r["m"] or last-r["checkpoint"]+n>25 or
                (today-date.fromisoformat(r["last_review"])).days>=7):whole.deny("usage_needs_review")
        counts=dict(db.execute("SELECT model,count(*) FROM attempts WHERE d=? GROUP BY model",(d,)))
        dv=counts.get(codec.MODEL,0)+(r["day_tts"] if d==r["open_day"] else 0)
        dt=counts.get(price.TEXT_MODEL,0)+(r["day_text"] if d==r["open_day"] else 0)
        mv,mt=v[0]+r["base_tts"],t[0]+r["base_text"]
        if (dv+n>plan["suggestedTtsDay"] or mv+n>plan["suggestedTtsMonth"] or
                dt+dv+n>p["pooled_day"] or mt+mv+n>p["pooled_month"] or
                max(r["bill"],r["opening"]+t[4]+v[4])+sum(prices)>plan["softThresholdNano"]):
            whole.deny("turn_budget_insufficient")
        return p["tier"]


def _parts(c,t):
    d=c.show(t)
    if d["status"]!="done" or d["mode"]!=MODE:whole.deny()
    rows=tuple((r["ja"],r["zh"]) for r in d["parts"])
    prices=tuple(r["estimateNano"] for r in d["parts"])
    if not rows or any(type(v) is not int or v<=0 for v in prices):whole.deny("turn_unpriced")
    return rows,prices,d["planYuan"]


def _client(body,single):
    # Overlay only for this mounted profile. Fail on unrecognised reviewed assets, never silently
    # display a live-network, Maia or per-character confirmation on the new protocol.
    s=body.decode("utf8")
    if single:
        if s.count("beijing-soft")!=3 or s.count("send-this-japanese-segment-once-to-beijing-maia-soft-bill-may-exceed-v1")!=1:
            whole.deny("successor_page_incompatible",500)
        s=s.replace("beijing-soft",MODE).replace("send-this-japanese-segment-once-to-beijing-maia-soft-bill-may-exceed-v1",ONE)
        s=s.replace("北京百炼 · qwen3-tts-flash · Maia 日语。",LABEL).replace("北京百炼 Maia；本地估算",
              "本机替身 longanhuan_v3.1，按 token；本段计划估算").replace("按同一响应的用量对账，",NOTE)
    else:
        if s.count('"beijing-soft":"send-this-reviewed-ordered-turn-to-beijing-maia-soft-bill-may-exceed-once"')!=1:
            whole.deny("successor_page_incompatible",500)
        s=s.replace('"beijing-soft":"send-this-reviewed-ordered-turn-to-beijing-maia-soft-bill-may-exceed-once"',
                    '"'+MODE+'":"'+ALL+'"').replace("北京百炼 Maia；整轮估算","本机替身 longanhuan_v3.1，按 token；整轮计划估算")
    return s.replace(".toFixed(5)",".toFixed(6)").encode("utf8")


class _Read(whole._Mix):
    def _headers_ok(self):
        if self.command=="POST" and self.path.startswith("/api/voice/"):
            whole.deny("use_confirmed_successor_reading",403)
        return super()._headers_ok()

    def _reply(self,status,body,kind,**kw):
        if status==200 and self.path in ("/current76.js",whole.SCRIPT) and "javascript" in kind:
            body=_client(body,self.path=="/current76.js")
        if status==200 and self.path=="/current76" and kind.startswith("text/html"):
            marker=b"</h1>"
            if body.count(marker)!=1:whole.deny("successor_page_incompatible",500)
            body=body.replace(marker,marker+('<p id="speech101">'+LABEL+NOTE+'</p>').encode())
        return super()._reply(status,body,kind,**kw)

    def _post(self):
        single=self.path==current.API+"speak"
        if not single and self.path not in whole.ACTIONS:return super()._post()
        c=self.server.current76; voice,ledger=self.server.read101
        with self.server.gate:owner=self._owner()
        data=self._body(limit=1200)
        act="one" if single else self.path[len(whole.BASE):]
        fields={"quote":{"turn"},"approve":{"turn","offer","consent"},"stop":{"turn"},
                "next":{"turn","cursor","index"},"one":{"turn","index","consent","estimateNano","planYuan"}}
        if type(data) is not dict or set(data)!=fields[act]:whole.deny("successor_consent_required",403)
        with self.server.gate:
            try:
                if self._owner()!=owner:whole.deny("unauthorized",401)
                if act=="stop":
                    if type(data["turn"]) is not str or not data["turn"]:whole.deny("successor_consent_required",403)
                    t=c.by_owner.get(owner)
                    if t is not None and t.key==data["turn"]:
                        g=getattr(t,"grant95",None)
                        if g:g.phase="stopped"
                        c.drop(owner)
                    reply={"stopped":True}
                else:
                    t=c.get(owner,data["turn"]);g=getattr(t,"grant95",None)
                    if act=="quote":
                        if t.spent or g and g.phase!="offered":whole.deny("turn_already_used")
                        rows,prices,tier=_parts(c,t);preflight(ledger,prices)
                        g=t.grant95=whole.Grant(secrets.token_urlsafe(24),prices,rows,MODE,tier,min(t.deadline,time.monotonic()+45))
                        reply={"offer":g.offer,"rows":[{"ja":ja,"zh":zh} for ja,zh in rows],"mode":MODE,"tier":tier,
                               "total":len(rows),"estimate":sum(prices)}
                    elif act=="approve":
                        if (not g or g.phase!="offered" or g.offer!=data["offer"] or data["consent"]!=ALL or
                                time.monotonic()>=g.quote_until or t.spent):whole.deny("turn_consent_required",403)
                        if _parts(c,t)!=(g.rows,g.prices,g.tier):whole.deny()
                        preflight(ledger,g.prices);g.phase="granted";g.cursor=secrets.token_urlsafe(24)
                        reply={"cursor":g.cursor}
                    else:
                        i=data["index"]
                        if act=="one":
                            if data["consent"]!=ONE:whole.deny("successor_consent_required",403)
                            if g and g.phase!="offered":whole.deny("whole_turn_already_active")
                            if type(i) is not int or not 0<=i<len(t.parts) or i in t.spent:whole.deny("segment_not_available")
                            c.source(t);words=t.parts[i].ja;cost=estimate(words)
                            if (type(data["estimateNano"]) is not int or data["estimateNano"]!=cost or
                                    type(data["planYuan"]) is not int or data["planYuan"]!=preflight(ledger,(cost,))):
                                whole.deny("successor_consent_required",403)
                        else:
                            if (not g or g.phase!="granted" or type(i) is not int or i!=g.index or i>=len(g.rows) or
                                    data["cursor"]!=g.cursor or t.spent!=set(range(i))):whole.deny("turn_step_refused")
                            g.phase="admitting";g.cursor=""
                            if _parts(c,t)!=(g.rows,g.prices,g.tier):whole.deny()
                            preflight(ledger,g.prices[i:]);words=g.rows[i][0]
                        if not c.slot.acquire(False):whole.deny("voice_busy",429)
                        t.spent.add(i)
                        if not single:g.phase="busy"
            except (ValueError,sqlite3.Error,OSError):whole.deny("turn_budget_or_source_unavailable")
        if act not in ("next","one"):return self._json(200,reply)
        try:
            if t.cancel.is_set():whole.deny()
            wav=web_voice._checked_wav(voice.synthesize(words,t.cancel))
            with self.server.gate:
                if self._owner()!=owner or c.get(owner,t.key) is not t:whole.deny()
                c.source(t)
                st=ledger.status()
                if st["unresolved"] or st["auditHold"]:whole.deny("usage_needs_review")
                if not single:
                    if g.phase!="busy" or _parts(c,t)!=(g.rows,g.prices,g.tier):whole.deny()
                    g.index+=1;g.phase="done" if g.index==len(g.rows) else "granted"
                    g.cursor=secrets.token_urlsafe(24);self._turn95_receipt=g.cursor
            return self._reply(200,wav,"audio/wav")
        except (ValueError,RuntimeError,sqlite3.Error,OSError):
            if g and not single:g.phase="failed"
            try:
                st=ledger.status()
                if st["unresolved"] or st["auditHold"]:whole.deny("usage_needs_review")
            except (ValueError,sqlite3.Error,OSError):pass
            whole.deny("voice_unavailable")
        finally:c.slot.release()


@contextmanager
def mount(server,*,voice,ledger):
    """After #98 and optional #86; assert the actual compute worker, not a browser/mutable UI label."""
    workers=getattr(server.compute,"workers",[])
    text=workers[0].backend if len(workers)==1 else None
    c=getattr(server,"current76",None);original=server.RequestHandlerClass
    if (not issubclass(original,current._Handler) or not server.secure_cookie or server.server_address[0]!="127.0.0.1"
        or type(voice) is not FixtureVoice or type(ledger) is not funds.SuccessorLedger or type(text) is not SuccessorText
        or text.ledger is not ledger or voice._ledger is not ledger or type(text.transport) is not LoopbackTLS
        or voice._transport is not text.transport or getattr(server,"successor98_text",text) is not text
        or getattr(getattr(c,"new",None),"__func__",None) is not text_ui._new or c.mode!="mock" or c.by_owner
        or hasattr(server,"read101") or hasattr(server,"turn95_check")):
        raise ValueError("shared_successor_fixture_required")
    ledger.check_policy(origin=ORIGIN,yuan=ledger.status()["yuan"])
    before=c.show
    def show(_,t):
        result=before(t)
        if result.get("status")=="done":
            result["mode"]=MODE;result["planYuan"]=ledger.status()["yuan"]
            for row in result["parts"]:
                try:row["estimateNano"]=estimate(row["ja"])
                except ValueError:row["estimateNano"]=None
        return result
    class Handler(_Read,original):pass
    c.mode=MODE;c.show=MethodType(show,c);server.read101=(voice,ledger);server.RequestHandlerClass=Handler
    try:yield server
    finally:
        with server.gate:
            for owner in list(c.by_owner):c.drop(owner)
        c.mode="mock";c.show=before;server.RequestHandlerClass=original;del server.read101

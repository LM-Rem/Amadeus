"""Offline CNY exposure reservations. No provider, API credential, network or default service hook."""
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sqlite3

CARD = "CN-BEIJING-PAYG-CNY-20261222-v1"
VALID_FROM, VALID_UNTIL = date(2026,12,22), date(2027,1,22)  # local review window, not provider assurance
ZONE = timezone(timedelta(hours=8))
APP = 0x414D4331  # AMC1; never open as an AMB1 ledger
CAP_FEN, SAFETY_FEN = 100, 10
TEXT_ROUTE = "/compatible-mode/v1/chat/completions"
TTS_ROUTE = "/api/v1/services/aigc/multimodal-generation/generation"
_PREFIX = re.compile(r"https://((?:llm|ws)-[a-z0-9]+(?:-[a-z0-9]+)*)\.cn-beijing\.maas\.aliyuncs\.com")
_CHARS = re.compile(r"[ぁ-ゖァ-ヺー一-鿿a-zA-Z0-9 。、「」！？!?,.]+")
_VERSION = 1


@dataclass(frozen=True)
class Quote:
    kind: str
    input_upper: int
    output_upper: int
    fen: int


def _unique(items):
    obj=dict(items)
    if len(obj)!=len(items):
        raise ValueError("duplicate_key")
    return obj


def _price(target, body):
    if type(target) is not str or len(target)>256 or type(body) is not bytes or not 0<len(body)<=16384:
        raise ValueError("unpriced_request")
    m=_PREFIX.match(target)
    if not m or len(m[1])>63:
        raise ValueError("unpriced_region")
    path=target[m.end():]
    try:
        obj=json.loads(body.decode("utf8"),object_pairs_hook=_unique)
    except (ValueError,RecursionError):
        raise ValueError("unpriced_request") from None
    if type(obj) is not dict:
        raise ValueError("unpriced_request")
    if path==TTS_ROUTE and set(obj)=={"model","input"} and obj["model"]=="qwen3-tts-flash":
        a=obj["input"]
        if type(a) is dict and set(a)=={"voice","language_type","text"} and (
                a["voice"]=="Maia" and a["language_type"]=="Japanese"):
            s=a["text"]
            if type(s) is str and 0<len(s)<=120 and s.strip() and _CHARS.fullmatch(s):
                # 80 micro-CNY/unit; charge up to TWO units for every allowed BMP codepoint.
                n=2*len(s)
                return Quote("tts",n,0,(80*n+9999)//10000)
    if path==TEXT_ROUTE and set(obj)=={"model","stream","max_tokens","n","messages",
                                      "enable_search","enable_thinking","response_format"}:
        msgs=obj["messages"]
        if (obj["model"] in ("qwen-flash","qwen-flash-2025-07-28") and obj["stream"] is False and
                obj["enable_search"] is False and obj["enable_thinking"] is False and
                type(obj["n"]) is int and obj["n"]==1 and type(obj["max_tokens"]) is int and
                1<=obj["max_tokens"]<=128 and obj["response_format"]=={"type":"json_object"} and
                type(msgs) is list and len(msgs)==2 and all(type(a) is dict and set(a)=={"role","content"} and
                a["role"]==role and type(a["content"]) is str and 0<len(a["content"])<=2048
                for a,role in zip(msgs,("system","user")))):
            # Full documented input cap, but max_tokens bounds completion (thinking is OFF).
            # Worst Beijing regular tier: 1.2/12 CNY per 1M in/out, in integer tenths of micro-CNY.
            inp,out=997952,obj["max_tokens"]
            return Quote("text",inp,out,(inp*12+out*120+99999)//100000)
    raise ValueError("unpriced_request")


def _today():
    return datetime.now(ZONE).date()


def _window(d):
    if type(d) is not date or not VALID_FROM<=d<VALID_UNTIL:
        raise ValueError("price_card_review_required")


def quote(target,body):
    _window(_today())
    return _price(target,body)


def _opening(n):
    if type(n) is not int or not 0<=n<=CAP_FEN:
        raise ValueError("explicit_upper_bound_on_prior_spend_required")


class CostLedger:
    """Private trusted directory and clock. One ledger per dedicated account/key. No reset or refund."""
    def __init__(self,path):
        self.path=Path(path)
        if not self.path.is_absolute() or self.path.resolve()!=self.path or not self.path.is_file():
            raise ValueError("existing_private_cost_ledger_required")
        self._run("verify")

    @classmethod
    def create(cls,path,*,opening_fen):
        _opening(opening_fen)
        path=Path(path)
        if not path.is_absolute() or path.resolve()!=path or not path.parent.is_dir():
            raise ValueError("invalid_ledger_path")
        today=_today(); _window(today)
        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        os.close(fd)
        with closing(cls._connect(path)) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute(f"PRAGMA application_id={APP}"); db.execute(f"PRAGMA user_version={_VERSION}")
            db.execute("CREATE TABLE policy(card TEXT PRIMARY KEY, monthly INTEGER, safety INTEGER)")
            db.execute("INSERT INTO policy VALUES(?,?,?)",(CARD,CAP_FEN,SAFETY_FEN))
            db.execute("CREATE TABLE months(m TEXT PRIMARY KEY, last_day TEXT NOT NULL, opening INTEGER NOT NULL,"
                       "text_fen INTEGER NOT NULL, tts_fen INTEGER NOT NULL, text_calls INTEGER NOT NULL,"
                       "tts_calls INTEGER NOT NULL) WITHOUT ROWID")
            db.execute("INSERT INTO months VALUES(?,?,?,0,0,0,0)",(today.strftime("%Y-%m"),today.isoformat(),opening_fen))
            db.commit()
        return cls(path)

    @staticmethod
    def _connect(path):
        if path.is_symlink() or path.resolve()!=path:
            raise ValueError("private_ledger_required")
        db=sqlite3.connect(path.as_uri()+"?mode=rw",uri=True,isolation_level=None,timeout=3)
        try:
            db.execute("PRAGMA trusted_schema=OFF"); db.execute("PRAGMA synchronous=FULL")
            return db
        except BaseException:
            db.close(); raise

    def _run(self,action, *, target=None,body=None,opening=None):
        with closing(self._connect(self.path)) as db:
            db.execute("BEGIN IMMEDIATE" if action in ("reserve","month") else "BEGIN")
            if (db.execute("PRAGMA application_id").fetchone()!=(APP,) or
                db.execute("PRAGMA user_version").fetchone()!=(_VERSION,) or
                db.execute("SELECT card,monthly,safety FROM policy").fetchall()!=[(CARD,CAP_FEN,SAFETY_FEN)]):
                raise ValueError("foreign_cost_ledger")
            row=db.execute("SELECT m,last_day,opening,text_fen,tts_fen,text_calls,tts_calls FROM months "
                           "ORDER BY m DESC LIMIT 1").fetchone()
            if row is None: raise ValueError("missing_period")
            m,day,prior,text,tts,tc,sc=row
            if (any(type(v) is not int or not 0<=v<=CAP_FEN for v in row[2:]) or
                type(day) is not str or date.fromisoformat(day).strftime("%Y-%m")!=m or
                day!=date.fromisoformat(day).isoformat() or text+tts>max(0,CAP_FEN-prior-SAFETY_FEN)
                or tc>text or sc>tts or bool(tc)!=bool(text) or bool(sc)!=bool(tts)):
                raise ValueError("invalid_cost_totals")
            if action=="verify": return
            now=_today(); _window(now); current=now.strftime("%Y-%m")
            if now.isoformat()<day: raise ValueError("clock_rollback")
            if action=="month":
                _opening(opening)
                if current<=m: raise ValueError("cannot_reset_period")
                db.execute("INSERT INTO months VALUES(?,?,?,0,0,0,0)",(current,now.isoformat(),opening))
                db.commit(); return
            if m!=current: raise ValueError("new_period_requires_reconciliation")
            available=max(0,CAP_FEN-SAFETY_FEN-prior-text-tts)
            if action=="status":
                return {"card":CARD,"month":m,"capFen":CAP_FEN,"safetyFen":SAFETY_FEN,"openingFen":prior,
                        "reservedTextFen":text,"reservedTtsFen":tts,"textAttempts":tc,"ttsAttempts":sc,
                        "remainingFen":available}
            if action!="reserve": raise ValueError("invalid_action")
            q=_price(target,body)
            if q.fen>available: raise ValueError("cost_budget_exhausted")
            field="tts" if q.kind=="tts" else "text"
            db.execute(f"UPDATE months SET last_day=?,{field}_fen={field}_fen+?,{field}_calls={field}_calls+1 "
                       "WHERE m=?",(now.isoformat(),q.fen,m))
            db.commit()
            return q

    def status(self):
        return self._run("status")

    def begin_month(self,*,opening_fen):
        self._run("month",opening=opening_fen)

    def reserve(self,target,body):
        # Compute the cost from the actual immutable target and bytes; never accept a caller quotation.
        return self._run("reserve",target=target,body=body)

    def guarded_call(self,target,body,*,send):
        if not callable(send): raise ValueError("transport_required")
        self.reserve(target,body)
        return send(target,body)  # no retries or refunds; no transport is supplied by this module


def main():
    # Only synthetic, local inspection. This command does not provision a ledger or transport.
    from dataclasses import asdict
    base="https://ws-synthetic.cn-beijing.maas.aliyuncs.com"
    a={"model":"qwen-flash","stream":False,"max_tokens":128,"n":1,"messages":[
        {"role":"system","content":"固定格式。"},{"role":"user","content":"测试。"}],
        "enable_search":False,"enable_thinking":False,"response_format":{"type":"json_object"}}
    b={"model":"qwen3-tts-flash","input":{"text":"こんにちは。","voice":"Maia","language_type":"Japanese"}}
    try:
        result={k:asdict(quote(base+route,json.dumps(obj).encode())) for k,route,obj in
                (("text",TEXT_ROUTE,a),("tts",TTS_ROUTE,b))}
    except ValueError:
        result={"status":"price_card_review_required"}
    print(json.dumps({"card":CARD,"requestsSent":0,"capFen":CAP_FEN,"safetyFen":SAFETY_FEN,**result}))


if __name__=="__main__":
    main()

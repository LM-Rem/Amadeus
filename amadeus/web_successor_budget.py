"""AMS97 shared metering. Single trusted local filesystem, one committed attempt before send; no transport."""
from contextlib import closing, contextmanager
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from uuid import uuid4

from . import web_successor_pricing as price

APP=0x414D5332
RETIRED=97001
CONSENT="successor-beijing-soft-may-exceed-bill-v1"
NAME="successor-budget97.sqlite3"
DONORS={"soft":("cost-soft.sqlite3",0x414D5331), "strict":("cost-strict.sqlite3",0x414D4331),
        "count":("budget.sqlite3",0x414D4231)}
REGION=".cn-beijing.maas.aliyuncs.com"
HOST=re.compile(r"https://((?:ws|llm)-[a-z0-9]+(?:-[a-z0-9]+)*)"+re.escape(REGION))
ZONE=timezone(timedelta(hours=8))

def _today(): return datetime.now(ZONE).date()
def _need(x,err):
    if not x: raise ValueError(err)

def _n(x): return type(x) is int and 0<=x<=10**12
def _hex(v,n): return type(v) is str and len(v)==n and re.fullmatch("[0-9a-f]+",v)
def _h(b): return hashlib.sha256(b).hexdigest()
def _origin(s):
    m=HOST.fullmatch(s) if type(s) is str and len(s)<=256 else None
    _need(m and len(m[1])<=63,"invalid_dedicated_workspace")
    return _h(s.encode("ascii"))
def _day(d): return d.isoformat()
def _card(d): _need(type(d) is date and price.REVIEW_FROM<=d<price.REVIEW_UNTIL,"review_price_card")
def _json(o): return json.dumps(o,separators=(",",":"),ensure_ascii=True,allow_nan=False)
def _private(p,*,empty=False):
    _need(p.is_absolute() and p.resolve()==p and p.parent.is_dir(),"noncanonical_money_path")
    st=p.stat()
    _need(stat.S_ISREG(st.st_mode) and st.st_nlink==1 and (0 if empty else 1)<=st.st_size<=64*1024*1024,
          "invalid_private_money_file")
    if os.name=="posix": _need(st.st_mode&0o077==0 and p.parent.stat().st_mode&0o077==0,"private_directory_required")
def _connection(p):
    db=sqlite3.connect(p.as_uri()+"?mode=rw",uri=True,isolation_level=None,timeout=3)
    try:
        db.row_factory=sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA synchronous=EXTRA")
        _need(db.execute("PRAGMA journal_mode").fetchone()[0]=="delete","rollback_journals_required")
        return db
    except BaseException: db.close();raise
def _one(db,q,a=()): return db.execute(q,a).fetchone()[0]
def _shape(target,body):
    from . import web_qwen38_text as txt, web_qwen_audio31 as aud
    _need(type(target) is str and type(body) is bytes and 0<len(body)<=16384,"invalid_outbound_shape")
    try:
        q=json.loads(body)
        if target.endswith(txt.PATH):
            origin=target[:-len(txt.PATH)]; ident=_origin(origin); ws=HOST.fullmatch(origin)[1]
            m=q["messages"]
            req=txt.prepare(workspace=ws,model=txt.MODEL,region="cn-beijing",current_text=m[1]["content"],consent=txt.CONSENT)
            _need(body==req.body and target==req.target,"invalid_outbound_shape")
            return ident,txt.MODEL,price._amount(txt.MODEL,*price._PLAN[txt.MODEL])
        if target.endswith(aud.PATH):
            origin=target[:-len(aud.PATH)]; ident=_origin(origin); ws=HOST.fullmatch(origin)[1]
            segment=q["input"]["text"]
            _need(len(segment)<=120,"one_short_segment_required")
            req=aud.build_request(ws,segment)
            _need(body==req.body and target=="https://"+req.host+req.path,"invalid_outbound_shape")
            return ident,aud.MODEL,price._amount(aud.MODEL,*price._PLAN[aud.MODEL])
    except (KeyError,TypeError,IndexError,UnicodeError,ValueError,RecursionError): pass
    raise ValueError("invalid_outbound_shape")

def _digest(db):
    h=hashlib.sha256()
    for sql in ("SELECT * FROM policy ORDER BY lid","SELECT * FROM periods ORDER BY m",
                "SELECT * FROM attempts ORDER BY id"):
        for row in db.execute(sql): h.update(_json(tuple(row)).encode()+b"\n")
    return h.hexdigest()

def _head(db):
    return db.execute("SELECT rev,prev,chain FROM history ORDER BY rev DESC LIMIT 1").fetchone()
def _chain(rev,prev,state): return _h(_json([rev,prev,state]).encode())
def _append(db):
    prev=_head(db)
    rev=1 if not prev else prev["rev"]+1
    old="0"*64 if not prev else prev["chain"]
    db.execute("INSERT INTO history VALUES(?,?,?)",(rev,old,_chain(rev,old,_digest(db))))
def _current(db):
    _need(_one(db,"PRAGMA application_id")==APP and _one(db,"PRAGMA user_version")==1,"foreign_successor_ledger")
    rows=db.execute("SELECT * FROM policy").fetchall()
    head=_head(db)
    _need(len(rows)==1 and rows[0]["card"]==price.CARD and rows[0]["scope"]==CONSENT and head and
          head["chain"]==_chain(head["rev"],head["prev"],_digest(db)),"damaged_or_modified_successor_state")
    p=rows[0]
    _need(_hex(p["lid"],32) and _hex(p["origin"],64) and type(p["tier"]) is int and p["tier"] in (1,5,10),
          "invalid_successor_policy")
    r=db.execute("SELECT * FROM periods ORDER BY m DESC LIMIT 1").fetchone()
    _need(r,"missing_successor_period")
    return p,r
def _attach_retired(db,path,p):
    marks=json.loads(p["sources"])
    present={code for code,(name,_) in DONORS.items() if os.path.lexists(path.parent/name)}
    _need(present==set(marks),"donor_set_changed")
    for code,mark in marks.items():
        file=path.parent/DONORS[code][0]; _private(file)
        db.execute("ATTACH DATABASE ? AS "+code,(file.as_uri()+"?mode=ro",))
        _need(_one(db,f"PRAGMA {code}.application_id")==DONORS[code][1] and
              _one(db,f"PRAGMA {code}.user_version")==RETIRED and
              tuple(db.execute(f"SELECT * FROM {code}.successor97_retirement").fetchone() or ())
              ==(p["lid"],mark),"donor_missing_restored_or_active")

def _anchor(db,p,floor):
    head=_head(db)
    if floor is not None:
        _need(type(floor) is dict and set(floor)=={"ledgerId","revision","digest"} and
              floor["ledgerId"]==p["lid"] and _n(floor["revision"]) and floor["revision"]>0 and
              _hex(floor["digest"],64),"foreign_or_missing_floor")
        row=db.execute("SELECT chain FROM history WHERE rev=?",(floor["revision"],)).fetchone()
        _need(row and row[0]==floor["digest"],"stale_or_divergent_successor_floor")
        prev=floor["digest"];rev=floor["revision"]
        for n,old,value in db.execute("SELECT rev,prev,chain FROM history WHERE rev>? ORDER BY rev",(rev,)):
            _need(n==rev+1 and old==prev,"broken_successor_history");prev=value;rev=n
    return {"ledgerId":p["lid"],"revision":head["rev"],"digest":head["chain"]}

def inspect_checkpoint(path,*,floor=None):
    """Never opens a writable handle or performs hot recovery. Reads even sealed inspection-only copies."""
    p=Path(path); _need(p.name==NAME,"fixed_successor_path_required");_private(p)
    for name in (p.name, *(v[0] for v in DONORS.values())):
        for suffix in ("-wal","-shm","-journal"):
            _need(not os.path.lexists(p.parent/(name+suffix)),"quiet_inspection_required")
    with closing(sqlite3.connect(p.as_uri()+"?mode=ro",uri=True,isolation_level=None,timeout=3)) as db:
        db.row_factory=sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF");db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        policy,_=_current(db);_attach_retired(db,p,policy)
        return _anchor(db,policy,floor)

def _schema(db):
    # No executescript: it would commit before atomically retiring the attached donors.
    db.execute(f"PRAGMA application_id={APP}"); db.execute("PRAGMA user_version=1")
    db.execute("CREATE TABLE policy(lid TEXT PRIMARY KEY, origin TEXT, tier INTEGER, card TEXT, scope TEXT,"
               "sources TEXT, pooled_day INTEGER, pooled_month INTEGER)")
    db.execute("CREATE TABLE periods(m TEXT PRIMARY KEY,open_day TEXT,lastday TEXT,opening INTEGER,"
               "base_text INTEGER,base_tts INTEGER,day_text INTEGER,day_tts INTEGER,"
               "bill INTEGER,last_review TEXT,checkpoint INTEGER,hold INTEGER)")
    db.execute("CREATE TABLE attempts(id INTEGER PRIMARY KEY,m TEXT,d TEXT,model TEXT,reserve INTEGER,"
               "state TEXT,inp INTEGER,out INTEGER,gross INTEGER)")
    db.execute("CREATE TABLE history(rev INTEGER PRIMARY KEY,prev TEXT,chain TEXT)")
def _stats(db,r):
    rows=db.execute("SELECT model,count(*) AS n,coalesce(sum(inp),0) AS i,coalesce(sum(out),0) AS o,"
                    "coalesce(sum(gross),0) AS g, sum(max(reserve,coalesce(gross,0))) AS floor,"
                    "sum(state IN ('pending','disputed')) AS unresolved "
                    "FROM attempts WHERE m=? GROUP BY model",(r["m"],)).fetchall()
    vals={k:[0]*6 for k in (price.TEXT_MODEL,price.TTS_MODEL)}
    for row in rows: vals[row[0]]=list(row[1:])
    return vals[price.TEXT_MODEL],vals[price.TTS_MODEL]
def _fault(point): pass  # private crash-injection seam; no environment hook or operator flag

class SuccessorLedger:
    def __init__(self,path):
        self.path=Path(path)
        _need(self.path.name==NAME,"fixed_successor_path_required")
        with self._tx() as db: _current(db)

    @classmethod
    def migrate(cls,path,**kwargs):
        from .web_successor_migrate import migrate
        return migrate(cls,Path(path),**kwargs)

    @classmethod
    def open_checked(cls,path,*,floor,origin,yuan):
        """Service/restore entry point. Supply the latest independently protected anchor; never self-seed it."""
        ledger=cls(path)
        ledger.verify_floor(floor)
        ledger.check_policy(origin=origin,yuan=yuan)
        return ledger

    @contextmanager
    def _tx(self,*,donors=False):
        _private(self.path)
        _need(not os.path.lexists(self.path.parent/"INSPECTION_ONLY"),"inspection_copy_cannot_be_active")
        with closing(_connection(self.path)) as db:
            db.execute("BEGIN IMMEDIATE")
            p,_=_current(db)
            if donors: _attach_retired(db,self.path,p)
            yield db
            if db.total_changes: _append(db)
            db.commit()

    def check_policy(self,*,origin,yuan):
        with self._tx(donors=True) as db:
            p,_=_current(db);_need(type(yuan) is int and p["tier"]==yuan and p["origin"]==_origin(origin),"policy_mismatch")

    def checkpoint(self):
        with self._tx(donors=True) as db:
            p,_=_current(db);return _anchor(db,p,None)

    def verify_floor(self,floor):
        with self._tx(donors=True) as db:
            p,_=_current(db)
            _need(floor is not None,"foreign_or_missing_floor")
            _anchor(db,p,floor);return True

    def status(self):
        with self._tx() as db:
            p,r=_current(db); t,v=_stats(db,r); head=_head(db)
            return {"ledgerId":p["lid"],"revision":head["rev"],"yuan":p["tier"],"period":r["m"],
                    "textAttempts":t[0],"ttsAttempts":v[0],"unresolved":t[5]+v[5],"auditHold":bool(r["hold"]),
                    "meteredTextInputTokens":t[1],"meteredTextOutputTokens":t[2],"meteredTtsInputTokens":v[1],
                    "meteredTtsOutputTokens":v[2],"reportedUsageListPriceNano":t[3]+v[3],
                    "retainedNano":max(r["bill"],r["opening"]+t[4]+v[4]),"carriedNano":r["opening"],
                    "carriedMonthText":r["base_text"],"carriedMonthTts":r["base_tts"],"carriedDayText":r["day_text"],
                    "carriedDayTts":r["day_tts"],"latestTicket":_one(db,"SELECT coalesce(max(id),0) FROM attempts")}

    def admit(self,target,body):
        origin,model,res=_shape(target,body)
        now=_today();_card(now);d=_day(now)
        with self._tx(donors=True) as db:
            p,r=_current(db); s=price.scenarios(p["tier"]); t,v=_stats(db,r)
            _need(origin==p["origin"],"wrong_workspace")
            _need(d>=r["lastday"] and d[:7]==r["m"],"reconcile_period")
            _need(not (r["hold"] or t[5] or v[5]),"unreconciled")
            newest=_one(db,"SELECT coalesce(max(id),0) FROM attempts")
            _need(newest-r["checkpoint"]<25 and (now-date.fromisoformat(r["last_review"])).days<7,"bill_review_due")
            dt,ds=r["day_text"],r["day_tts"]
            if d!=r["open_day"]:dt=ds=0
            count=dict(db.execute("SELECT model,count(*) FROM attempts WHERE d=? GROUP BY model",(d,)).fetchall())
            dt+=count.get(price.TEXT_MODEL,0); ds+=count.get(price.TTS_MODEL,0)
            mt=r["base_text"]+t[0]; ms=r["base_tts"]+v[0]
            if model==price.TEXT_MODEL:
                ok=dt<s["suggestedTextDay"] and mt<s["suggestedTextMonth"]
            else: ok=ds<s["suggestedTtsDay"] and ms<s["suggestedTtsMonth"]
            _need(ok and dt+ds<p["pooled_day"] and mt+ms<p["pooled_month"],"hard_request_limit")
            _need(max(r["bill"],r["opening"]+t[4]+v[4])+res<=s["softThresholdNano"],"soft_threshold_stop")
            cur=db.execute("INSERT INTO attempts(m,d,model,reserve,state) VALUES(?,?,?,?,'pending')",(r["m"],d,model,res))
            db.execute("UPDATE periods SET lastday=? WHERE m=?",(d,r["m"]))
            return cur.lastrowid

    def _finish(self,ticket,usage,*,review,failed,operator=False):
        _need(_n(ticket) and ticket>0 and type(review) is bool,"invalid_ticket")
        invalid=False;pause=True
        with self._tx() as db:
            _,r=_current(db)
            a=db.execute("SELECT * FROM attempts WHERE id=? AND m=?",(ticket,r["m"])).fetchone()
            if failed and a and a["state"] in ("disputed","review"): return False
            _need(a and (a["state"]=="pending" or operator and a["state"]=="disputed"),"not_open")
            if not failed:
                try:
                    if type(usage) is price.MeterReceipt:
                        _need(usage.model==a["model"],"wrong_receipt_model")
                        i,o=usage.input_tokens,usage.output_tokens
                        u=({"prompt_tokens":i,"completion_tokens":o} if a["model"]==price.TEXT_MODEL else
                           {"input_tokens":i,"output_tokens":o})
                        u["total_tokens"]=i+o
                        met=price.meter(a["model"],u)
                        _need(type(usage.gross_nano) is int and met==usage,"invalid_meter_receipt")
                    else: met=price.meter(a["model"],usage)
                except (ValueError,TypeError,OverflowError):invalid=True
            if failed or invalid:
                db.execute("UPDATE attempts SET state='disputed' WHERE id=?",(ticket,))
            else:
                pause=review or operator or not price.within_trial_shape(met)
                db.execute("UPDATE attempts SET state=?,inp=?,out=?,gross=? WHERE id=?",
                           ("review" if pause else "settled",met.input_tokens,met.output_tokens,met.gross_nano,ticket))
                if pause:db.execute("UPDATE periods SET hold=1 WHERE m=?",(r["m"],))
        if invalid:raise ValueError("receipt_unverified")
        return not pause

    def settle(self,ticket,usage,*,review=False):
        return self._finish(ticket,usage,review=review,failed=False)
    def fail(self,ticket):
        return self._finish(ticket,None,review=True,failed=True)
    def recover_receipt(self,ticket,usage,*,operator_verified):
        _need(operator_verified is True,"matched_final_supplier_receipt_required")
        return self._finish(ticket,usage,review=True,failed=False,operator=True)

    def recover_no_charge(self,ticket,*,operator_verified,provider_counted):
        # A missing/delayed bill does not establish that the supplier never received this attempt.
        _need(_n(ticket) and ticket>0 and operator_verified is True and type(provider_counted) is bool,
              "matched_final_no_charge_evidence_required")
        with self._tx() as db:
            _,r=_current(db)
            cur=db.execute("UPDATE attempts SET state=?,inp=0,out=0,gross=0 WHERE id=? AND m=? "
                           "AND state IN ('pending','disputed')",
                           ("zero_counted" if provider_counted else "zero_uncounted",ticket,r["m"]))
            _need(cur.rowcount==1,"not_open")
            db.execute("UPDATE periods SET hold=1 WHERE m=?",(r["m"],))

    def review_bill(self,*,period,through_ticket,complete,supplier_total_nano,window_text_count,window_tts_count,
                    text_input_tokens,text_output_tokens,tts_input_tokens,tts_output_tokens):
        numbers=(through_ticket,supplier_total_nano,window_text_count,window_tts_count,text_input_tokens,
                 text_output_tokens,tts_input_tokens,tts_output_tokens)
        _need(complete is True and all(_n(x) for x in numbers),"complete_independent_statement_required")
        d=_day(_today())
        with self._tx() as db:
            _,r=_current(db); t,v=_stats(db,r)
            _need(period==r["m"] and d>=r["lastday"] and through_ticket==_one(db,"SELECT coalesce(max(id),0) FROM attempts"),
                  "stale_statement")
            uncounted=dict(db.execute("SELECT model,count(*) FROM attempts WHERE m=? AND state='zero_uncounted' "
                                      "GROUP BY model",(r["m"],)).fetchall())
            ok=(not(t[5] or v[5]) and numbers[2:]==(t[0]-uncounted.get(price.TEXT_MODEL,0),
                v[0]-uncounted.get(price.TTS_MODEL,0),t[1],t[2],v[1],v[2]) and
                r["bill"]<=supplier_total_nano<=r["opening"]+t[4]+v[4])
            db.execute("UPDATE periods SET hold=?,bill=?,lastday=?,last_review=?,checkpoint=? WHERE m=?",
                       (int(not ok),max(r["bill"],supplier_total_nano),d,d if ok else r["last_review"],
                        through_ticket if ok else r["checkpoint"],period))
        if not ok:raise ValueError("supplier_statement_mismatch")

    def begin_month(self,*,consent,previous_closed,opening_nano,previous_month_text,previous_month_tts,
                    previous_day_text,previous_day_tts):
        now=_today();_card(now); d=_day(now)
        nums=(opening_nano,previous_month_text,previous_month_tts,previous_day_text,previous_day_tts)
        _need(consent==CONSENT and previous_closed is True and all(_n(x) for x in nums) and
              previous_day_text<=previous_month_text and previous_day_tts<=previous_month_tts,
              "fresh_month_consent_and_reconciliation_required")
        with self._tx(donors=True) as db:
            _,r=_current(db); t,v=_stats(db,r); high=_one(db,"SELECT coalesce(max(id),0) FROM attempts")
            _need(d[:7]>r["m"] and r["last_review"][:7]>r["m"] and r["last_review"]<=d and
                  r["checkpoint"]==high and not(r["hold"] or t[5] or v[5]),"previous_month_not_closed")
            db.execute("INSERT INTO periods VALUES(?,?,?,?,?,?,?,?,0,?,?,0)",(d[:7],d,d,*nums,d,high))

"""Read-only inspection of ledger amounts; never loads secrets or constructs provider transports."""
from contextlib import closing
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import re
import stat

from tools import check_web_restore as gate

STRICT="cost-strict.sqlite3"
SOFT="cost-soft.sqlite3"
CARD="CN-BEIJING-PAYG-CNY-20261222-v1"
SCOPE="soft-budget-may-exceed-supplier-bill-v1"
MAX_PERIODS=240
MAX_BYTES=128*1024*1024


def need(ok, why):
    if not ok: raise ValueError(why)


def amount(n, cap=2**63-1):
    return type(n) is int and 0<=n<=cap


def day(s):
    need(type(s) is str and len(s)==10 and date.fromisoformat(s).isoformat()==s,"invalid_cost_date")
    return s


def one(db,query):
    rows=db.execute(query).fetchmany(2)
    need(len(rows)==1,"invalid_cost_policy")
    return rows[0]


def bounded(db,query):
    rows=db.execute(query).fetchmany(MAX_PERIODS+1)
    need(1<=len(rows)<=MAX_PERIODS,"invalid_period_count")
    return rows


def strict(db):
    pol=one(db,"SELECT card,monthly,safety FROM policy")
    need(pol==(CARD,100,10),"invalid_strict_policy")
    periods={}
    for m,d,o,t,v,tc,vc in bounded(db,"SELECT m,last_day,opening,text_fen,tts_fen,text_calls,tts_calls FROM months ORDER BY m"):
        need(day(d)[:7]==m and all(amount(x,100) for x in (o,t,v,tc,vc)) and
             tc<=t and vc<=v and bool(tc)==bool(t) and bool(vc)==bool(v) and t+v<=max(0,100-o-10),"invalid_strict_usage")
        periods[m]=[d,o,t,v,tc,vc]
    return {"policy":list(pol),"months":periods}


def soft(db):
    origin,card,tier,consent,lid,rev=one(db,"SELECT origin,card,tier,consent,ledger_id,revision FROM policy")
    need(type(origin) is str and re.fullmatch("[a-f0-9]{64}",origin) and card==CARD and tier in (1,5,10)
         and consent==SCOPE and type(lid) is str and re.fullmatch("[a-f0-9]{32}",lid) and amount(rev) and rev,"invalid_soft_policy")
    periods={}
    total=0
    for m,o,t,v,last,review,cp,bill,hold in bounded(db,"SELECT m,opening,base_text,base_tts,lastday,reviewed,checkpoint,bill,hold FROM periods ORDER BY m"):
        need(isinstance(m,str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}",m) and day(last)[:7]>=m and day(review)<=last and
             all(amount(x) for x in (o,t,v,cp,bill)) and hold in (0,1),"invalid_soft_period")
        n,maxid,reserve,txt,tts=db.execute("SELECT count(*),coalesce(max(id),0),coalesce(sum(reserve),0),"
            "count(CASE WHEN kind='text' THEN 1 END),count(CASE WHEN kind='tts' THEN 1 END) FROM attempts WHERE m=?",(m,)).fetchone()
        need(amount(n) and n==txt+tts and amount(maxid) and amount(reserve) and reserve>=n and
             (not n or maxid>=n),"invalid_soft_attempts")
        periods[m]=[o,t,v,last,review,cp,bill,hold,n,maxid,reserve,txt,tts]
        total+=n
    n,low,high=db.execute("SELECT count(*),coalesce(min(id),0),coalesce(max(id),0) FROM attempts").fetchone()
    need(n==total and (n==0 or low==1 and high==n) and all(r[5]<=high for r in periods.values()),"invalid_soft_cursor")
    return {"identity":lid,"revision":rev,"policy":[origin,card,tier,consent],"months":periods}


def capture(directory):
    out={}
    for filename,app,read in ((STRICT,0x414d4331,strict),(SOFT,0x414d5331,soft)):
        p=directory/filename
        gate._quiet(p)  # refuse orphan journals and WAL even if the main DB disappeared
        if not os.path.lexists(p):continue
        before=gate._file(p);mode=stat.S_IMODE(p.stat().st_mode)
        need(mode&0o077==0 and 0<before[2]<=MAX_BYTES,"private_bounded_cost_file_required")
        with closing(gate._open(p)) as db:
            need(gate._format(db)==(app,1) and db.execute("PRAGMA quick_check(1)").fetchone()==("ok",),"invalid_cost_ledger")
            data=read(db)
        data["sha256"]=gate._file_digest(p)
        gate._unchanged(p,before,sqlite=True)
        out[filename]=data
    return out


def compare(old,new,*,permit_new=False):
    need(set(old)<=set(new) and (permit_new or set(old)==set(new)), "cost_ledger_missing_or_not_checkpointed")
    for k,a in old.items():
        b=new[k]
        need(a["policy"]==b["policy"] and set(a["months"])<=set(b["months"]),"cost_policy_or_month_rollback")
        if k==SOFT:
            need(a["identity"]==b["identity"] and a["revision"]<=b["revision"] and
                 (a["revision"]!=b["revision"] or a==b),"soft_identity_revision_rollback")
        for m,r in a["months"].items():
            n=b["months"][m]
            if k==STRICT:
                need(r[1]==n[1] and all(r[i]<=n[i] for i in (0,2,3,4,5)),"strict_reservation_rollback")
            else:
                # A successful review may legitimately release hold or settle a pending ticket;
                # reservations, attempt counts, checkpoints and bills may never shrink.
                need(r[:3]==n[:3] and all(r[i]<=n[i] for i in (3,4,5,6,8,9,10,11,12)),"soft_reservation_rollback")


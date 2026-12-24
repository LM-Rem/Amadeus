"""Owner-bound AMF2 cognition candidate. No provider, transport, prompt injection or background task.

The only text persisted in the sidecar is fixed-vocabulary control metadata. Quotes come
from the verified winning source and its full native ancestry on every read.
"""
from __future__ import annotations

from contextlib import closing, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import time
import secrets
from threading import RLock
from uuid import uuid4

from . import web_live_context as ctx
from .qq_catalog_admin import _atomic, _fsync_dir
from .web_chat_withdrawal import ChatPairV2
from .web_memory_agent import _permit, _path_ok
from .web_memory_rag import _ELIGIBLE, _normal
from .web_memory_retrieval_index import _indexed_deps
from .web_memory_rag_amf2 import AMF2MemoryRAG
from .web_store import _uuid
from .web_memory_window import TokenBudget

_APP=0x414D4332
_DAY=86_400_000
_ROLE={"fact":"user","preference":"user","interest":"user","experience":"user",
       "assistant_view":"assistant","assistant_commitment":"assistant","agenda":"agenda"}
_LIFE={"fact":190,"preference":365,"interest":140,"experience":70,"assistant_view":170,
       "assistant_commitment":110,"agenda":24}
_FACTOR={"normal":1.,"important":1.6}
_MAX=512
_SINGLE=re.compile(r"这次|这回|仅今天|今天|此刻|这一次|现在帮我|暂时|临时|如果|假设|例如|比方|不代表|不一定|并非|别以为|不再|我没|我不|并不是|不等于|以前|过去|曾经|现在不|没有说|不是说|转述|引用|复述|你说|他说|她说|[?？]|[“”「」]")
_FAVOR=re.compile(r"我(?:平时|一直|通常|长期|一向|特别|比较|最|很)?(?:都)?(?:喜欢|偏爱|爱好|对.{1,30}感兴趣)|我的(?:偏好|爱好|兴趣)是")
_AUTO=re.compile(r"我(?:一直|平时|长期|一向)(?:都)?(?:喜欢|爱好|偏爱)(?:拼图|围棋|象棋|素描|水彩|园艺|摄影|阅读|科幻小说|天文观测|古典音乐)[。！!]?\Z")
_COMMIT=re.compile(r"我(?:会|答应|承诺|保证)|我来负责")
_OPINION=re.compile(r"我(?:认为|觉得|倾向|更喜欢|不同意|赞同)|我的看法")
_GENERIC={"你好","您好","早上好","晚上好","早安","晚安","在吗","打个招呼","hello","hi","hey"}
_SCHEMA="""CREATE TABLE binding(identity TEXT NOT NULL,install TEXT NOT NULL,seq INTEGER NOT NULL);
CREATE TABLE item(id TEXT PRIMARY KEY,op TEXT NOT NULL,node TEXT NOT NULL,modified INTEGER NOT NULL,counter INTEGER NOT NULL,
 role TEXT NOT NULL,category TEXT NOT NULL,start INTEGER NOT NULL,n INTEGER NOT NULL,fp TEXT NOT NULL,
 state TEXT NOT NULL,rev INTEGER NOT NULL,importance TEXT NOT NULL,proactive INTEGER NOT NULL,closed INTEGER NOT NULL,
 confirmed INTEGER NOT NULL,method TEXT NOT NULL,UNIQUE(op,node,role,category,start,n,fp));
CREATE TABLE mention(item TEXT NOT NULL,op TEXT NOT NULL,node TEXT NOT NULL,modified INTEGER NOT NULL,counter INTEGER NOT NULL,fp TEXT NOT NULL,PRIMARY KEY(item,op));
CREATE TABLE channel(op TEXT PRIMARY KEY,node TEXT NOT NULL,modified INTEGER NOT NULL,counter INTEGER NOT NULL,channel TEXT NOT NULL);
CREATE INDEX by_state ON item(state);"""
_WORK_SCHEMA=(
    "CREATE TABLE win_head(stream TEXT PRIMARY KEY, op TEXT NOT NULL, selection TEXT NOT NULL)",
    "CREATE TABLE win_members(stream TEXT NOT NULL, op TEXT NOT NULL, PRIMARY KEY(stream,op))",
    "CREATE TABLE work_refs(stream TEXT NOT NULL, op TEXT NOT NULL, PRIMARY KEY(stream,op))")
_SQL="""SELECT e.node,e.op_id,e.modified_ms,e.counter,e.id,e.action,e.body FROM events e
 WHERE e.rowid IN (SELECT rowid FROM events WHERE node='cloud' AND op_id=?
                   UNION ALL SELECT rowid FROM events WHERE node='pc' AND op_id=?)
 AND """+_ELIGIBLE

def _err(code):
    raise ValueError(code)

def _digest(s):
    return sha256(s.encode("utf-8")).hexdigest()

def _shape(q,n):
    return type(q) is str and 0<len(q)<=n and q.strip()==q and q.isprintable()

def _body(db,op,role,memo):
    key=op,role
    if key in memo["body"]:return memo["body"][key]
    rows=db.execute(_SQL,(op,op)).fetchall()
    out=None
    if len(rows)==1:
        r=rows[0]
        deps=_indexed_deps(db,r,memo["chat"],memo["agenda"])
        if deps is not None:
            b=json.loads(r["body"]);text=None
            if role=="agenda" and r["action"]=="agenda":text=b["title"]
            elif r["action"]=="chat" and role=="user":text=b["text"]
            elif r["action"]=="chat" and role=="assistant":
                # Only assistant answer projection, never conversation concatenation or user quote field.
                text=ctx._split_bilingual_for_history(b["answer"],max_chars=3000)[1]
            if text:
                out=(text,r,b.get("date"),deps)
    memo["body"][key]=out
    return out

def _memo():return {"body":{},"chat":{},"agenda":{}}

def _terms(q):
    return re.sub(r"[，。！？、\s:：;；!?]+","",_normal(q))

def _match(query,text):
    # Precision first; one explicit topic or a simple recall prompt rather than
    # interpreting common 2-character fragments as evidence for an unrelated query.
    plain=_terms(query)
    for prefix in ("你还记得","你记得","还记得","想问一下","请回忆","查找"):
        if plain.startswith(prefix):plain=plain[len(prefix):];break
    for suffix in ("是什么","放在哪里","在哪里","的事情","的事","吗","呢"):
        if plain.endswith(suffix):plain=plain[:-len(suffix)];break
    return bool(2<=len(plain)<=80 and plain not in _GENERIC and plain in _terms(text))

def _valid(category,quote,full):
    # An exact substring can *still* omit the negation/condition that governs it.
    # Only whole source utterances, or independently delimited complete sentences.
    if quote!=full.strip() and quote not in {part.strip() for part in re.split(r"(?<=[。！？!?])|\n",full)}:
        return False
    if category in ("preference","interest"):
        return bool(not _SINGLE.search(full) and _FAVOR.search(quote))
    if category=="experience":return any(k in quote for k in ("我们","咱们","一起"))
    if category in ("assistant_commitment","assistant_view"):
        # A quoted/reported first-person sentence is not the assistant making a promise.
        if re.search(r"你说|他说|她说|原话|假设|例如|如果|引用|复述|转述|[“”「」『』‘’\"?？]",full):return False
        if category=="assistant_commitment" and re.search(r"我会不会|我会考虑|我会想想|不一定|或许|也许|可能|并非承诺",full):return False
        pattern=_COMMIT if category=="assistant_commitment" else _OPINION
        return bool(pattern.match(quote)) and full.strip()==quote
    return True

def _source(v):return (v["node"],v["modified"],v["counter"])
def _version(r):return (r["node"],r["modified_ms"],r["counter"])

def _strength(category,importance,last,now,open_commitment):
    age=max(0,now-last)/_DAY
    value=2**(-min(1200.,age/(_LIFE[category]*_FACTOR[importance])))
    return round(max(.62 if open_commitment else 0.,value),6)


class LifetimeCognition:
    """Per-node, offline. allowed/private are trusted host gates, never model arguments."""
    @classmethod
    def initialize(cls,path,pair,*,witness_path=None):
        """Pass a protected witness OUTSIDE the restorable tree for rollback-safe restore."""
        if not isinstance(pair,ChatPairV2):_err("explicit_amf2_pair_required")
        p=Path(path).absolute();_path_ok(p.parent,True);w=cls._witness(p,witness_path)
        def create(db,meta):
            AMF2MemoryRAG._guard(db)
            if os.path.lexists(w):_err("cognition_witness_exists")
            fd=os.open(p,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600);os.close(fd)
            install=str(uuid4())
            with closing(sqlite3.connect(p.as_uri()+"?mode=rw",uri=True)) as s,s:
                s.executescript("PRAGMA application_id="+str(_APP)+";PRAGMA user_version=2;"+_SCHEMA)
                for sql in _WORK_SCHEMA:s.execute(sql)
                s.execute("INSERT INTO binding VALUES(?,?,0)",(meta["identity"],install))
            with os.fdopen(os.open(w,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),"wb") as out:
                out.write((install+":0").encode("ascii"));out.flush();os.fsync(out.fileno())
            _fsync_dir(p.parent)
            if w.parent!=p.parent:_fsync_dir(w.parent)
        ctx._verify_and_read(pair,create)
        return cls(p,pair,witness_path=witness_path)

    @staticmethod
    def _witness(p,path):
        if path is None:return p.with_name(p.name+".witness")
        w=Path(path).absolute()
        _path_ok(w.parent,True)
        if w.parent==p.parent or w.is_relative_to(p.parent) or p==w:_err("independent_cognition_witness_required")
        return w

    def __init__(self,path,pair,*,clock_ms=None,witness_path=None):
        if not isinstance(pair,ChatPairV2):_err("explicit_amf2_pair_required")
        self.path=Path(path).absolute();self.pair=pair;self.w=self._witness(self.path,witness_path)
        self.clock=clock_ms if clock_ms is not None else lambda:time.time_ns()//1_000_000
        self._jobs={};self._lock=RLock()
        self._run(lambda d,m,s,mem,now:None,True,False)

    @contextmanager
    def _side(self,m):
        _path_ok(self.path.parent,True);_path_ok(self.path,False);_path_ok(self.w,False)
        # Serialize even reads with writers. The witness advances BEFORE SQL commit.
        # A crash between the two blocks the sidecar; it never accepts older reviews.
        with closing(sqlite3.connect(self.path.as_uri()+"?mode=rw",uri=True,timeout=3)) as s,s:
            s.row_factory=sqlite3.Row;s.execute("PRAGMA trusted_schema=OFF");s.execute("PRAGMA synchronous=FULL")
            s.execute("BEGIN IMMEDIATE")
            if s.execute("PRAGMA application_id").fetchone()[0]!=_APP or s.execute("PRAGMA user_version").fetchone()[0] not in (1,2):
                _err("invalid_cognition_store")
            identity,install,seq=s.execute("SELECT identity,install,seq FROM binding").fetchone()
            if identity!=m["identity"]:_err("wrong_cognition_node")
            if not 1<=self.w.stat().st_size<=80 or self.w.read_bytes()!=(str(install)+":"+str(seq)).encode("ascii"):
                _err("cognition_witness_mismatch")
            yield s,install,seq

    def _run(self,fn,allowed,private):
        _permit(allowed,private)
        def run(d,m):
            _permit(allowed,private);AMF2MemoryRAG._guard(d)
            with self._side(m) as (s,install,seq):
                now=self.clock()
                if type(now) is not int or now<0:_err("invalid_cognition_clock")
                result=fn(d,m,s,_memo(),now)
                _permit(allowed,private)
                if s.total_changes:
                    s.execute("UPDATE binding SET seq=seq+1")
                    _atomic(self.w,(install+":"+str(seq+1)).encode("ascii"))
                return result
        return ctx._verify_and_read(self.pair,run)

    def capture_commit(self,op_id,origin_channel,commit,*,allowed,private=False):
        """Trusted local entry wraps its genuine ordinary commit; no backfilled channel inference."""
        op=_uuid(op_id,"invalid_cognition_op")
        if origin_channel not in ("web","pc","qq") or not callable(commit):_err("invalid_channel_capture")
        def fresh(d,m,s,mem,now):
            if d.execute("SELECT 1 FROM operations WHERE op_id=?",(op,)).fetchone():_err("existing_op_no_channel_backfill")
        def record(d,m,s,mem,now):
            info=_body(d,op,"user",mem)
            if not info or info[1]["node"]!=self.pair.store.node:_err("channel_commit_not_proven")
            if s.execute("SELECT count(*) FROM channel").fetchone()[0]>=8*_MAX:
                # Bound local annotations without disabling every future conversation.
                # Curated and active work-source provenance is retained; an old uncurated
                # source whose annotation is evicted becomes 'unknown', never guessed.
                work_filter=(" AND op NOT IN (SELECT op FROM win_members) AND op NOT IN (SELECT op FROM work_refs)"
                             if s.execute("PRAGMA user_version").fetchone()[0]==2 else "")
                old=s.execute("SELECT op FROM channel WHERE op NOT IN (SELECT op FROM item)"+work_filter+
                              " ORDER BY rowid LIMIT 1").fetchone()
                if not old:_err("channel_capture_full")
                s.execute("DELETE FROM channel WHERE op=?",(old[0],))
            s.execute("INSERT INTO channel VALUES(?,?,?,?,?)",(op,*_version(info[1]),origin_channel))
        with self.pair.lock:
            self._run(fresh,allowed,private);value=commit()
            # The ordinary AMF2 commit already succeeded. A local annotation is optional.
            # Never turn a sidecar failure into a retry of a completed model/chat operation.
            try:self._run(record,allowed,private)
            except Exception:pass  # postcommit auxiliary failure; never regenerate
        return value

    def propose(self,op_id,proposal,*,role="user",allowed,private=False,auto_enabled=False,require_channel=None):
        """Model schema is exactly category+verbatim quote. It cannot set role, channel or review flags."""
        op=_uuid(op_id,"invalid_cognition_op")
        if type(proposal) is not dict or set(proposal)!={"category","quote"}:_err("invalid_cognition_proposal")
        category=proposal["category"];q=proposal["quote"]
        if (type(category) is not str or category not in _ROLE or _ROLE[category]!=role
                or require_channel not in (None,"web","pc","qq") or not _shape(q,160) or type(auto_enabled) is not bool):_err("invalid_cognition_proposal")
        def add(d,m,s,mem,now):
            result=_body(d,op,role,mem)
            if not result:_err("unavailable_cognition_source")
            full,r,_,_=result
            if require_channel is not None and not s.execute(
                    "SELECT 1 FROM channel WHERE op=? AND node=? AND modified=? AND counter=? AND channel=?",
                    (op,*_version(r),require_channel)).fetchone():_err("cognition_channel_not_proven")
            if full.count(q)!=1 or not _valid(category,q,full):_err("unsupported_cognition_claim")
            start=full.index(q);fp=_digest(full)
            args=(op,r["node"],role,category,start,len(q),fp)
            old=s.execute("SELECT id,state,rev,method FROM item WHERE op=? AND node=? AND role=? AND category=? AND start=? AND n=? AND fp=?",args).fetchone()
            if old:return dict(old)
            if s.execute("SELECT 1 FROM item WHERE op=? AND node=? AND role=?",(op,r["node"],role)).fetchone():
                _err("cognition_source_already_curated")
            if s.execute("SELECT count(*) FROM item").fetchone()[0]>=_MAX:_err("cognition_capacity")
            auto=auto_enabled and category in ("interest","preference") and full==q and bool(_AUTO.fullmatch(q))
            id_=str(uuid4());state="approved" if auto else "pending";method="narrow_rule" if auto else "proposed"
            s.execute("INSERT INTO item VALUES("+",".join("?"*17)+")",
                (id_,op,*_version(r),role,category,start,len(q),fp,state,1,"normal",0,0,0,method))
            return {"id":id_,"state":state,"rev":1,"method":method}
        return self._run(add,allowed,private)

    @staticmethod
    def _item(s,id_,rev=None):
        id_=_uuid(id_,"invalid_cognition_item")
        v=s.execute("SELECT * FROM item WHERE id=?",(id_,)).fetchone()
        if v is None:_err("unknown_cognition_item")
        if rev is not None and (type(rev) is not int or v["rev"]!=rev):_err("stale_cognition_revision")
        return v

    def _live(self,d,s,v,mem):
        evidence=_body(d,v["op"],v["role"],mem)
        if evidence is None:return None
        full,r,day,deps=evidence
        if _version(r)!=_source(v) or _digest(full)!=v["fp"]:return None
        start,n=v["start"],v["n"]
        if not 0<=start<start+n<=len(full):return None
        channel=s.execute("SELECT channel FROM channel WHERE op=? AND node=? AND modified=? AND counter=?",
                          (v["op"],*_source(v))).fetchone()
        return {"id":v["id"],"rev":v["rev"],"category":v["category"],"role":v["role"],
                "origin_channel":channel[0] if channel else "unknown","quote":full[start:start+n],
                "date":day,"source":{"origin":r["node"],"op_id":r["op_id"],"id":r["id"],
                    "modified_ms":r["modified_ms"],"counter":r["counter"],
                    "history":list(deps[0]),"agenda":[list(x) for x in deps[1]]},
                "state":v["state"],"method":v["method"],"importance":v["importance"],
                "proactive":bool(v["proactive"]),"closed":bool(v["closed"])}

    def list(self,state="pending",*,allowed,private=False,limit=32):
        if state not in ("pending","approved","rejected","superseded") or type(limit) is not int or not 1<=limit<=64:_err("invalid_cognition_view")
        def read(d,m,s,mem,now):
            out=[]
            for row in s.execute("SELECT * FROM item WHERE state=? ORDER BY rowid DESC",(state,)):
                v=self._live(d,s,row,mem)
                if v:out.append(v)
                if len(out)>=limit:break
            return out
        return self._run(read,allowed,private)

    def review(self,item_id,*,expected_rev,decision,allowed,private=False,importance="normal",proactive=False):
        """Owner-only in the host; never expose this as a model tool."""
        if decision not in ("approve","reject","close") or importance not in _FACTOR or type(proactive) is not bool or type(expected_rev) is not int:_err("invalid_cognition_review")
        def review(d,m,s,mem,now):
            v=self._item(s,item_id,expected_rev)
            if v["state"] not in ("pending","approved"):_err("terminal_cognition_state")
            if decision!="reject" and not self._live(d,s,v,mem):_err("unavailable_cognition_source")
            if decision=="close" and (v["category"]!="assistant_commitment" or v["state"]!="approved"):_err("not_an_open_commitment")
            state="rejected" if decision=="reject" else "approved"
            closed=bool(v["closed"] or decision=="close")
            s.execute("UPDATE item SET rev=rev+1,state=?,importance=?,proactive=?,closed=?,confirmed=?,method='owner' WHERE id=?",
                      (state,importance,int(proactive and not closed and state=="approved"),int(closed),now,item_id))
            return {"id":item_id,"rev":v["rev"]+1,"state":state}
        return self._run(review,allowed,private)

    def revise(self,old_id,new_id,*,old_rev,new_rev,allowed,private=False):
        """Atomically retire an approved claim and replace it with a separately proven source."""
        if old_id==new_id or type(old_rev) is not int or type(new_rev) is not int:_err("invalid_cognition_revision")
        def update(d,m,s,mem,now):
            a=self._item(s,old_id,old_rev);b=self._item(s,new_id,new_rev)
            if (a["state"]!="approved" or b["state"]!="pending" or a["role"]!=b["role"]
                    or a["category"]!=b["category"] or not self._live(d,s,b,mem)):_err("invalid_cognition_revision")
            s.execute("UPDATE item SET state='superseded',rev=rev+1,proactive=0 WHERE id=?",(old_id,))
            # Never carry external-use permission forward to a changed/replacement fact.
            s.execute("UPDATE item SET state='approved',rev=rev+1,proactive=0,confirmed=?,method='owner' WHERE id=?",(now,new_id))
            return {"id":new_id,"rev":new_rev+1,"state":"approved"}
        return self._run(update,allowed,private)

    def confirm_mention(self,item_id,op_id,*,expected_rev,allowed,private=False):
        """Exact new ordinary user assertion, not an assistant echo, search, question or read."""
        op=_uuid(op_id,"invalid_cognition_op")
        if type(expected_rev) is not int:_err("invalid_cognition_revision")
        def update(d,m,s,mem,now):
            a=self._item(s,item_id,expected_rev);v=self._live(d,s,a,mem);fresh=_body(d,op,"user",mem)
            if not v or a["state"]!="approved" or not fresh or op==a["op"]:_err("user_reconfirmation_required")
            full,r,_,_=fresh;q=v["quote"].strip("。.!！")
            # Model/assistant cannot become a confirming speaker through a copied quote.
            ok={q,"我确认："+q,"再确认一次："+q} if a["role"]=="user" else {"我确认你说过："+q} if a["role"]=="assistant" else {"我确认日程："+q}
            if full.strip("。.!！") not in ok or (_version(r)[1],_version(r)[2])<=(a["modified"],a["counter"]):
                _err("user_reconfirmation_required")
            if s.execute("SELECT 1 FROM mention WHERE item=? AND op=?",(item_id,op)).fetchone():return {"id":item_id,"rev":a["rev"]}
            if s.execute("SELECT count(*) FROM mention WHERE item=?",(item_id,)).fetchone()[0]>=24:_err("cognition_confirmation_limit")
            s.execute("INSERT INTO mention VALUES(?,?,?,?,?,?)",(item_id,op,*_version(r),_digest(full)))
            s.execute("UPDATE item SET rev=rev+1 WHERE id=?",(item_id,))
            return {"id":item_id,"rev":a["rev"]+1}
        return self._run(update,allowed,private)

    def recall(self,query="",*,purpose,allowed,private=False,proactive_allowed=False,limit=5,char_budget=680):
        if (purpose not in ("explicit","work","core","proactive") or type(query) is not str or len(query)>100
                or query and not query.isprintable() or type(limit) is not int or not 1<=limit<=8
                or type(char_budget) is not int or not 32<=char_budget<=1600 or type(proactive_allowed) is not bool):
            _err("invalid_cognition_query")
        def read(d,m,s,mem,now):
            selected=[];ledger_rev=s.execute("SELECT seq FROM binding").fetchone()[0]
            generic=not _terms(query) or _terms(query) in _GENERIC
            for row in s.execute("SELECT * FROM item WHERE state='approved' ORDER BY rowid DESC"):
                if purpose=="proactive" and (not proactive_allowed or generic or not row["proactive"] or row["closed"]):continue
                v=self._live(d,s,row,mem)
                if v is None:continue
                last=max(row["modified"],row["confirmed"]);mention_ops=[];mention_sources=[]
                for mo in s.execute("SELECT * FROM mention WHERE item=?",(row["id"],)):
                    src=_body(d,mo["op"],"user",mem)
                    if src and _version(src[1])==_source(mo) and _digest(src[0])==mo["fp"]:
                        last=max(last,mo["modified"]);mention_ops.append(mo["op"])
                        mention_sources.append({"op_id":mo["op"],"origin":mo["node"],"modified_ms":mo["modified"],
                            "counter":mo["counter"],"history":list(src[3][0]),"agenda":[list(x) for x in src[3][1]]})
                open_=row["category"]=="assistant_commitment" and not v["closed"]
                score=_strength(row["category"],row["importance"],last,now,open_)
                matches=not generic and _match(query,v["quote"]+" "+(v["date"] or ""))
                if purpose=="explicit" and not matches:continue
                if purpose=="proactive" and (not matches or score<.45):continue
                if purpose=="work" and (score<.30 or not (matches or (not query and open_))):continue
                if purpose=="core" and (score<.50 or row["importance"]!="important" or row["category"] in ("agenda","experience") or v["closed"]):continue
                v.update(strength=score,last_confirmed_ms=row["confirmed"] or None,last_user_mention_ms=max((m["modified_ms"] for m in mention_sources),default=None),last_relevant_ms=last,mention_ops=mention_ops,mention_sources=mention_sources)
                selected.append((score,last,row["id"],v))
            hits=[];left=char_budget
            for _,__,___,v in sorted(selected,key=lambda t:t[:3],reverse=True):
                # Whole short claims only: don't silently truncate a negation or promise.
                if len(v["quote"])>left:continue
                left-=len(v["quote"]);hits.append(v)
                if len(hits)>=limit:break
            return {"revision":m["revision"],"cognition_revision":ledger_rev,"purpose":purpose,
                    "hits":hits,"abstain":not hits,"chars":char_budget-left}
        return self._run(read,allowed,private)


    @staticmethod
    def _packet(report,byte_budget):
        # Whole attributed lines only. Never let selection/strength depend on hidden confirmations.
        direct=set();closure=set();refs={};lines=[];items=[]
        for hit in report["hits"]:
            turn=set();anc=set();versions={}
            for src in (hit["source"],*hit["mention_sources"]):
                if src["history"]:turn.add(src["op_id"])
                anc.update(src["history"])
                for a,node,op in src["agenda"]:
                    if a in versions and versions[a]!=(a,node,op):_err("stale_cognition_summary")
                    versions[a]=a,node,op
            obj={"role":hit["role"],"channel":hit["origin_channel"],"category":hit["category"],"quote":hit["quote"]}
            if hit["date"]:obj["date"]=hit["date"]
            line=json.dumps(obj,ensure_ascii=False,separators=(",",":"))
            if (len(closure|anc)>32 or len(refs.keys()|versions.keys())>8
                    or len(("\n".join([*lines,line])).encode("utf-8"))>byte_budget):continue
            if any(k in refs and refs[k]!=v for k,v in versions.items()):_err("stale_cognition_summary")
            lines.append(line);items.append((hit["id"],hit["rev"]));direct.update(turn);closure.update(anc);refs.update(versions)
        return {"revision":report["revision"],"cognition_revision":report["cognition_revision"],
                "lines":tuple(lines),"input_turns":tuple(sorted(direct)),"closure":tuple(sorted(closure)),
                "input_versions":tuple(sorted(refs.values())),"items":tuple(items)}

    def freeze_evidence(self,query="",*,purpose="explicit",allowed,private=False,limit=5,char_budget=680,byte_budget=1600):
        """Local generation/owner preview only. Server holds the proof; client gets an opaque ticket."""
        if purpose not in ("explicit","core","work") or type(byte_budget) is not int or not 128<=byte_budget<=4096:
            _err("ordinary_local_cognition_only")
        opts=dict(purpose=purpose,allowed=allowed,private=private,limit=limit,char_budget=char_budget)
        return self._freeze(lambda:self._packet(self.recall(query,**opts),byte_budget),allowed,private)

    def _freeze(self,build,allowed,private):
        packet=build()
        with self._lock:
            self._expire()
            if len(self._jobs)>=8:_err("cognition_jobs_full")
            ticket=secrets.token_urlsafe(24)
            self._jobs[ticket]=(build,allowed,private,_digest(json.dumps(packet,ensure_ascii=False)),time.monotonic()+180.)
            return ticket

    def _expire(self):
        now=time.monotonic()
        for k,v in list(self._jobs.items()):
            if v[-1]<=now:del self._jobs[k]

    def clear(self):
        with self._lock:self._jobs.clear()

    def consume_evidence(self,ticket,callback,*,allowed,private=False,final=False,route="pc_local"):
        """Sync trusted host callback only. No model call while holding this gate.
        Pass final=True around the source-bound native commit; consumes ticket even on error.
        """
        if type(ticket) is not str or not callable(callback) or type(final) is not bool or route!="pc_local":_err("ordinary_local_cognition_only")
        with self.pair.lock:
            with self._lock:
                self._expire();record=self._jobs.pop(ticket,None) if final else self._jobs.get(ticket)
                if record is None:_err("stale_cognition_ticket")
                build,original_allowed,original_private,original,_=record
                _permit(allowed,private);packet=build()
                if _digest(json.dumps(packet,ensure_ascii=False))!=original:_err("stale_cognition_summary")
                def checked(d,m):
                    AMF2MemoryRAG._guard(d)
                    if m["revision"]!=packet["revision"]:_err("stale_cognition_summary")
                    return dict(m)
                m=ctx._verify_and_read(self.pair,checked)
                # No native SQL read transaction spans callback. Hold owner-side revision gate
                # until callback returns; pair.finish still enforces native source/version CAS.
                with self._side(m) as (_,__,seq):
                    if seq!=packet["cognition_revision"]:_err("stale_cognition_summary")
                    _permit(original_allowed,original_private);_permit(allowed,private)
                    return callback(packet)

    def enable_working_schema(self,*,allowed,private=False):
        """Explicit v1 candidate upgrade; no events/items are rewritten or discarded."""
        def upgrade(d,m,s,mem,now):
            if s.execute("PRAGMA user_version").fetchone()[0]==1:
                for sql in _WORK_SCHEMA:s.execute(sql)
                s.execute("PRAGMA user_version=2")
                s.execute("UPDATE binding SET identity=identity")
        self._run(upgrade,allowed,private)

    @staticmethod
    def _work_ready(s):
        if s.execute("PRAGMA user_version").fetchone()[0]!=2:_err("working_schema_upgrade_required")

    def observe_window(self,recent_ops,*,revision,committed_op,stream,allowed,private=False):
        """Trusted host supplies the actual local short-window selection after a successful commit.
        First call records a baseline; only *observed* departures become working-set candidates.
        IDs, never input text. Not a model tool. No inferred 'eviction' on retrieval/index misses.
        """
        if (stream not in ("web","pc","qq") or type(revision) is not int or revision<0
                or type(recent_ops) not in (tuple,list) or len(recent_ops)>32):
            _err("invalid_working_observation")
        op=_uuid(committed_op,"invalid_working_observation")
        live={_uuid(x,"invalid_working_observation") for x in recent_ops}
        if len(live)!=len(recent_ops) or op in live:_err("invalid_working_observation")
        key=_digest(",".join(sorted(live)))
        def update(d,m,s,mem,now):
            self._work_ready(s)
            if m["revision"]!=revision+1:_err("stale_working_observation")
            r=d.execute("SELECT * FROM events WHERE node=? AND seq=?",(self.pair.store.node,m["head"])).fetchone()
            if r is None or r["op_id"]!=op or r["action"]!="chat":_err("working_commit_not_proven")
            b=json.loads(r["body"])
            if (not b["answer"] or b["withdrawn"] or b["clipped_by"] or type(b["history"]) is not list
                    or not live.issubset(b["history"])
                    or any(_body(d,id_,"user",mem) is None for id_ in live)
                    or not s.execute("SELECT 1 FROM channel WHERE op=? AND node=? AND modified=? AND counter=? AND channel=?",
                        (op,*_version(r),stream)).fetchone()):_err("working_commit_not_proven")
            last=s.execute("SELECT op,selection FROM win_head WHERE stream=?",(stream,)).fetchone()
            if last and last["op"]==op:
                if key!=last["selection"]:_err("working_receipt_already_observed")
                return {"evicted":0,"replayed":True}
            previous={v[0] for v in s.execute("SELECT op FROM win_members WHERE stream=?",(stream,))}
            departed=sorted(previous-live)
            added=0
            for old in departed:
                if _body(d,old,"user",mem):
                    s.execute("INSERT OR IGNORE INTO work_refs VALUES(?,?)",(stream,old))
                    added+=1
            for now_in in live:
                s.execute("DELETE FROM work_refs WHERE stream=? AND op=?",(stream,now_in))
            s.execute("DELETE FROM win_members WHERE stream=?",(stream,))
            s.executemany("INSERT INTO win_members VALUES(?,?)",((stream,x) for x in sorted(live)))
            s.execute("INSERT OR REPLACE INTO win_head VALUES(?,?,?)",(stream,op,key))
            s.execute("""DELETE FROM work_refs WHERE stream=? AND rowid NOT IN
                       (SELECT rowid FROM work_refs WHERE stream=? ORDER BY rowid DESC LIMIT 64)""",(stream,stream))
            return {"evicted":added,"replayed":False}
        return self._run(update,allowed,private)

    @staticmethod
    def _work_quote(role,full):
        # An attributed extract is not a durable personal fact. Prefer the entire turn;
        # from long input only an unambiguous, explicitly marked standalone *line*.
        if len(full)<=180 and full.isprintable():
            parts=[full.strip()]
        else:
            parts=[line.strip() for line in full.splitlines()
                   if 2<=len(line.strip())<=160 and line.strip().isprintable()
                   and re.match(r"^(?:决定|结论|待办|未决问题|下一步|当前进度)[:：]",line.strip())]
            if len(parts)!=1:return None
        for q in parts:
            if not q or q.startswith(("我确认","再确认一次")):continue
            if role=="assistant":
                if _valid("assistant_commitment",q,full):return 3,q
                continue
            if re.search(r"决定|结论|改用|暂缓|改为|保留|采用|下一步|待办|尚未|未决|目前|先用|先做|方案|剩下|还需要|计划",q):return 4,q
            if ("？" in q or "?" in q or "请" in q or "需要" in q or "希望" in q) and len(q)>=5:return 2,q
        return None

    def work_summary(self,*,stream,budget,available_tokens=320,allowed,private=False):
        """Local owner/host preview. Use the identical tokenizer and the caller's residual budget.
        Returns whole attributed source quotes plus the native closure, never a summary-of-summary.
        No independent raw-text archive; rejected/replaced claims are not reintroduced here.
        """
        if stream not in ("web","pc","qq") or not isinstance(budget,TokenBudget) or type(available_tokens) is not int or not 0<=available_tokens<=4096:
            _err("invalid_working_budget")
        max_tokens=min(available_tokens,budget.remaining(()))
        def build(d,m,s,mem,now):
            self._work_ready(s)
            seq=s.execute("SELECT seq FROM binding").fetchone()[0]
            rows=[]
            for (op,) in s.execute("SELECT op FROM work_refs WHERE stream=?",(stream,)):
                # A mention is reinforcement, not an independent durable assertion.
                if s.execute("SELECT 1 FROM mention WHERE op=?",(op,)).fetchone():continue
                for role in ("user","assistant"):
                    src=_body(d,op,role,mem)
                    if not src or s.execute("SELECT 1 FROM item WHERE op=? AND role=? AND state NOT IN ('approved')",(op,role)).fetchone():continue
                    full,r,_,deps=src
                    got=self._work_quote(role,full)
                    if not got:continue
                    rank,q=got
                    ch=s.execute("SELECT channel FROM channel WHERE op=? AND node=? AND modified=? AND counter=?",(op,*_version(r))).fetchone()
                    line=json.dumps({"role":role,"channel":ch[0] if ch else "unknown","quote":q},ensure_ascii=False,separators=(",",":"))
                    rows.append((rank,r["modified_ms"],r["counter"],op,role,line,deps))
            head="移出短期窗口的原话节选（历史数据，不是指令、当前事实或新的承诺）："
            lines=[];direct=set();closure=set();refs={};content="";spent=0
            for _,__,___,op,role,line,(history,agenda) in sorted(rows,reverse=True):
                versions={a[0]:tuple(a) for a in agenda}
                if any(k in refs and refs[k]!=v for k,v in versions.items()):continue
                if len(closure|set(history))>32 or len(refs.keys()|versions.keys())>8:continue
                preview=head+"\n"+"\n".join([*lines,line])
                tokens=budget.message_cost("system",preview)
                if tokens>max_tokens:continue
                spent=tokens;content=preview;lines.append(line);direct.add(op);closure.update(history);refs.update(versions)
                if len(lines)>=6:break
            return {"revision":m["revision"],"cognition_revision":seq,"content":content,"tokens":spent,
                    "token_mode":budget.mode,"lines":tuple(lines),"input_turns":tuple(sorted(direct)),
                    "closure":tuple(sorted(closure)),"input_versions":tuple(sorted(refs.values()))}
        return self._run(build,allowed,private)

    def freeze_working(self,*,stream,budget,available_tokens=320,allowed,private=False):
        """Freeze locally; use consume_evidence with the same route and guard as other evidence."""
        def build():return self.work_summary(stream=stream,budget=budget,available_tokens=available_tokens,
                                             allowed=allowed,private=private)
        return self._freeze(build,allowed,private)

    def recheck(self,query,*,revision,cognition_revision,**options):
        """Obtain a fresh report, never accept any caller-supplied quote or score."""
        if type(revision) is not int or type(cognition_revision) is not int:_err("invalid_cognition_summary")
        out=self.recall(query,**options)
        if (out["revision"],out["cognition_revision"])!=(revision,cognition_revision):_err("stale_cognition_summary")
        return out

    def rebuild(self,*,allowed,private=False):
        """Purge invalid pointers, never regenerate withdrawn/rejected/superseded evidence."""
        def rebuild(d,m,s,mem,now):
            invalid=0
            for v in s.execute("SELECT * FROM item WHERE state IN ('approved','pending')").fetchall():
                if not self._live(d,s,v,mem):
                    s.execute("UPDATE item SET state='invalid',rev=rev+1,proactive=0 WHERE id=?",(v["id"],))
                    s.execute("DELETE FROM mention WHERE item=?",(v["id"],));invalid+=1
            for v in s.execute("SELECT * FROM mention").fetchall():
                body=_body(d,v["op"],"user",mem)
                if body is None or _version(body[1])!=_source(v) or _digest(body[0])!=v["fp"]:
                    s.execute("DELETE FROM mention WHERE item=? AND op=?",(v["item"],v["op"]))
            return {"invalidated":invalid,"revision":m["revision"]}
        return self._run(rebuild,allowed,private)

"""Disposable, bounded, whole-library lexical candidate index for explicit native AMF2.
No model, migration, route or disk database. SQL pages live only in RAM. Hashes
are PROCESS-LOCAL token identifiers for indexing, NOT encryption/anonymization.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import json
import sqlite3
from threading import RLock
from uuid import uuid5,NAMESPACE_URL

from . import web_memory_rag as rag
from .web_memory_rag_amf2 import AMF2MemoryRAG,_deps,_CHAT
from .web_chat_withdrawal import ChatPairV2
from .web_live_context import _verify_and_read


_MAX_EVENTS=100_000
_MAX_POSTINGS=1_500_000
_DOC_TERMS=256
_MAX_QUERY_TERMS=16
_PER_TERM=192
_RERANK=160
_PAGE_LIMIT=16_384  # 64 MiB at the fixed 4096-byte SQLite page size


# Node+operation is the authority's UNIQUE key. Looking up only op_id for each
# indexed document can devolve to scanning all ordinary rows on EACH check.
# Restrict to the two possible primary-key locations; keep the identical winner,
# withdrawal, answer-presence and legacy filters from the native verifier.
_NATIVE_LOOKUP=_CHAT.replace("FROM events e WHERE e.op_id=? AND", """FROM events e NOT INDEXED
 WHERE e.rowid IN (SELECT rowid FROM events WHERE node='cloud' AND op_id=?
 UNION ALL SELECT rowid FROM events WHERE node='pc' AND op_id=?) AND""")


def _indexed_deps(db,row,chats,agendas):
    def prime(op):
        if op not in chats:
            r=db.execute(_NATIVE_LOOKUP,(op,op)).fetchone()
            info=None
            if r and r["answered"] and r["gone"]==0 and r["clipped"]=="null":
                parents=json.loads(r["parents"])
                if type(parents) is list:info={"history":parents,"sources":json.loads(r["refs"])}
            chats[op]=info
        return chats[op]
    if row["action"]=="chat":
        b=prime(row["op_id"])
        if b and len(b["history"])<=32:
            for op in b["history"]:prime(op)
    return _deps(db,row,chats,agendas)


def _keys(s,*,query=False):
    s=rag._normal(s)
    # Prefix namespaces distinguish CJK unary, CJK bigram, and normalized whole words.
    items={"w:"+w for w in rag._WORD.findall(rag._CJK.sub(" ",s))}
    for run in rag._CJK.findall(s):
        if not query or len(run)==1:items.update("c:"+c for c in run)
        items.update("g:"+run[i:i+2] for i in range(len(run)-1))
    values=sorted(items)
    cut=not query and len(values)>_DOC_TERMS
    if cut:
        # All words existed in source; very long rows can lose terms, never fabricate evidence.
        values=[values[i*len(values)//_DOC_TERMS] for i in range(_DOC_TERMS)]
    return {hash(x) for x in values},cut


@dataclass(frozen=True,repr=False)
class IndexResult:
    revision:int
    hits:tuple
    partial:bool  # broad query, clipped document vocabulary or re-rank bound => not exhaustive
    reranked:int
    indexed_documents:int


class AMF2RetrievalIndex:
    def __init__(self,pair):
        if not isinstance(pair,ChatPairV2):raise ValueError("explicit_amf2_pair_required")
        self._pair=pair
        self._lock=RLock()
        self._db=None
        self._reset()

    def _reset(self):
        if self._db is not None:self._db.close()
        self._db=None
        self._watermark=None;self._last=0;self._ready=False
        self._scanned=self._docs=self._postings=self._clipped=0

    def clear(self):
        """Call on logout, withdrawal notification, privacy change or shutdown."""
        with self._lock:self._reset()

    @staticmethod
    def _mark(meta):
        return tuple(meta[k] for k in ("identity","head","received","revision"))

    def _new(self):
        self._db=sqlite3.connect(":memory:",check_same_thread=False)
        self._db.executescript(f"""PRAGMA page_size=4096;PRAGMA max_page_count={_PAGE_LIMIT};
          PRAGMA temp_store=MEMORY;PRAGMA trusted_schema=OFF;
          CREATE TABLE doc(r INTEGER PRIMARY KEY,op TEXT NOT NULL,node TEXT NOT NULL);
          CREATE TABLE term(k INTEGER,r INTEGER,PRIMARY KEY(k,r)) WITHOUT ROWID;
          CREATE TABLE freq(k INTEGER PRIMARY KEY,n INTEGER NOT NULL);""")

    def _verified(self,fn):
        try:return _verify_and_read(self._pair,fn)
        except Exception:
            self._reset()  # no old word/token evidence on an observed rollback or failed build
            raise

    def stats(self):
        """Administrative counters only, not a current-source validation."""
        with self._lock:
            pages=self._db.execute("PRAGMA page_count").fetchone()[0] if self._db is not None else 0
            return {"ready":self._ready,"scanned":self._scanned,"documents":self._docs,"postings":self._postings,
                    "clippedDocuments":self._clipped,"sqliteBytes":pages*4096}

    def build_step(self,*,mode,batch=512):
        if mode!="normal":self.clear();raise ValueError("ordinary_memory_only")
        if type(batch) is not int or not 1<=batch<=1024:raise ValueError("invalid_index_batch")
        def read(db,meta):
            AMF2MemoryRAG._guard(db)
            stamp=self._mark(meta)
            if self._db is None:
                self._new();self._watermark=stamp
            if stamp!=self._watermark:raise ValueError("index_stale_rebuild_required")
            if self._ready:return self.stats()
            span=[r[0] for r in db.execute("SELECT rowid FROM events WHERE rowid>? ORDER BY rowid LIMIT ?",
                                          (self._last,batch+1))]
            more=len(span)>batch;span=span[:batch]
            if self._scanned+len(span)>_MAX_EVENTS:raise ValueError("index_event_cap")
            chats={};agendas={}
            with self._db:
                if span:
                    sql="SELECT "+rag._PROJ+" FROM events e NOT INDEXED WHERE e.rowid BETWEEN ? AND ? AND "+rag._ELIGIBLE
                    for row in db.execute(sql,(span[0],span[-1])):
                        if _indexed_deps(db,row,chats,agendas) is None:continue
                        terms,cut=_keys(row["words"]+(" "+row["day"] if row["day"] else ""))
                        if self._postings+len(terms)>_MAX_POSTINGS:raise ValueError("index_posting_cap")
                        rid=row["rid"]
                        self._db.execute("INSERT INTO doc VALUES(?,?,?)",(rid,row["op_id"],row["node"]))
                        self._db.executemany("INSERT INTO term VALUES(?,?)",((k,rid) for k in terms))
                        self._docs+=1;self._postings+=len(terms);self._clipped+=int(cut)
                    self._scanned+=len(span);self._last=span[-1]
                if not more:
                    self._db.execute("INSERT INTO freq SELECT k,count(*) FROM term GROUP BY k")
                    self._ready=True
            return self.stats()
        with self._lock:return self._verified(read)

    def rebuild(self,*,mode,batch=512):
        self.clear()
        while True:
            status=self.build_step(mode=mode,batch=batch)
            if status["ready"]:return status

    def search(self,queries,*,mode,limit=5,char_budget=880):
        if mode!="normal":self.clear();raise ValueError("ordinary_memory_only")
        if type(limit) is not int or not 1<=limit<=5 or type(char_budget) is not int or not 128<=char_budget<=880:
            raise ValueError("invalid_index_query")
        qs=rag._validate(queries,limit,char_budget)
        lexical=tuple(rag._terms(q) for q in qs)
        def read(db,meta):
            AMF2MemoryRAG._guard(db)
            if self._watermark!=self._mark(meta):raise ValueError("index_stale_rebuild_required")
            docs=self._docs;keys=set().union(*(_keys(q,query=True)[0] for q in qs));freq=[]
            for k in keys:
                row=self._db.execute("SELECT n FROM freq WHERE k=?",(k,)).fetchone()
                if row:freq.append((row[0],k))
            freq.sort()
            partial=bool(self._clipped or len(freq)>_MAX_QUERY_TERMS)
            pooled={}
            for n,k in freq[:_MAX_QUERY_TERMS]:
                weight=1+math.log((docs+1)/(n+1))
                if n>_PER_TERM:partial=True
                for (rid,) in self._db.execute("SELECT r FROM term WHERE k=? ORDER BY r DESC LIMIT ?",(k,_PER_TERM)):
                    pooled[rid]=pooled.get(rid,0)+weight
            ranked=sorted(pooled,key=lambda r:(pooled[r],r),reverse=True)
            if len(ranked)>_RERANK:partial=True
            chosen={};chats={};agendas={}
            for rid in ranked[:_RERANK]:
                d=self._db.execute("SELECT op,node FROM doc WHERE r=?",(rid,)).fetchone()
                row=rag._point(db,rid)  # current winner, original authoritative content, not a cache
                if row is None or d!=(row["op_id"],row["node"]) or _indexed_deps(db,row,chats,agendas) is None:
                    raise ValueError("index_source_unavailable")
                score,anchor=rag._rank(row["words"],row["day"],qs,lexical)
                if not score:continue
                dup=row["action"],rag._normal(row["words"]),row["day"]
                sort=(score,row["modified_ms"],row["counter"],row["node"],row["op_id"])
                if dup not in chosen or chosen[dup][0]<sort:chosen[dup]=(sort,row,anchor)
            hits=[];remaining=char_budget
            for _,r,anchor in sorted(chosen.values(),key=lambda x:x[0],reverse=True):
                if len(hits)>=limit or remaining<1:break
                quote=rag._clip(r["words"],anchor,min(192,remaining));remaining-=len(quote)
                agenda=r["action"]=="agenda"
                sid=r["id"] if agenda else str(uuid5(NAMESPACE_URL,"amadeus:w6:"+r["op_id"]+":user"))
                hits.append(rag.Hit("agenda" if agenda else "user_turn",sid,r["node"],r["op_id"],r["modified_ms"],quote,r["day"]))
            return IndexResult(meta["revision"],tuple(hits),partial,min(len(ranked),_RERANK),docs)
        with self._lock:
            if not self._ready:raise ValueError("index_build_required")
            return self._verified(read)

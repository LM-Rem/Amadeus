"""Disposable, persistent hashed lexical projection for isolated component store.

Trusted ordinary/local caller only, not authentication or an autonomous intent
selector. No text copies or embedding/model/provider. The authority and its
independent witness remain the source of truth; the index is always replaceable.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import secrets
import sqlite3
from threading import RLock
from uuid import NAMESPACE_URL, uuid5

from . import web_memory_rag as rag
from .web_memory_incremental_index import _evidence_queries
from .web_memory_component_store import ComponentStore, Ref, KINDS, MAX_EVENTS
from .web_memory_retrieval_index import _DOC_TERMS,_MAX_POSTINGS,_PAGE_LIMIT,_PER_TERM,_RERANK,_MAX_QUERY_TERMS

APP=0x41434935
VERSION=1
MAX_DELTA=256
RAW=("user","assistant","agenda")
MAX_DERIVED=32
_META="""CREATE TABLE meta(one INTEGER PRIMARY KEY CHECK(one=1), pair TEXT NOT NULL,
 node TEXT NOT NULL,salt BLOB NOT NULL,stamp TEXT,revision INTEGER,last INTEGER,
 witness TEXT,docs INTEGER NOT NULL,postings INTEGER NOT NULL,clipped INTEGER NOT NULL,
 rebuilds INTEGER NOT NULL,delta_rows INTEGER NOT NULL)"""
_TABLES=(
    "CREATE TABLE doc(d INTEGER PRIMARY KEY,ref TEXT UNIQUE NOT NULL,kind TEXT NOT NULL)",
    "CREATE TABLE term(k INTEGER,d INTEGER,PRIMARY KEY(k,d)) WITHOUT ROWID",
    "CREATE TABLE freq(k INTEGER PRIMARY KEY,n INTEGER NOT NULL)",
)
_FIELDS="pair,node,salt,stamp,revision,last,witness,docs,postings,clipped,rebuilds,delta_rows"


@dataclass(frozen=True,repr=False)
class Recall:
    revision:int
    refs:tuple[Ref,...]
    partial:bool
    scanned:int


def _uri(p,mode):return p.resolve().as_uri()+"?mode="+mode


def _identity(p):
    st=p.stat()
    return st.st_dev,st.st_ino


def _keys(text,salt,*,query=False):
    text=rag._normal(text)
    words={"w:"+w for w in rag._WORD.findall(rag._CJK.sub(" ",text))}
    for run in rag._CJK.findall(text):
        if not query or len(run)==1:words.update("c:"+c for c in run)
        words.update("g:"+run[i:i+2] for i in range(len(run)-1))
    terms=sorted(words);clipped=not query and len(terms)>_DOC_TERMS
    if clipped:terms=[terms[i*len(terms)//_DOC_TERMS] for i in range(_DOC_TERMS)]
    return {int.from_bytes(hashlib.blake2b(k.encode("utf8"),digest_size=8,key=salt).digest(),"big",signed=True)
            for k in terms},clipped


def _specific(text,q):
    hay=rag._normal(text)
    words=set(rag._WORD.findall(rag._CJK.sub(" ",hay)))
    return all(p in hay if rag._CJK.search(p) else p in words or
               re.search(r"(?<![\w])"+re.escape(p)+r"(?![\w])",hay) is not None for p in q.split())


class ComponentMemoryIndex:
    """One independent projection path per node. No business schema writes.
    A stale index may still contain term hashes until refresh/clear. These are
    NOT encrypted: never treat index files as shareable or anonymity protection.
    """
    @classmethod
    def initialize(cls,path,store):
        p=Path(path).resolve()
        if not isinstance(store,ComponentStore) or p in (store.path,store.floor) or p.exists():
            raise ValueError("component_index_new_path_required")
        with p.open("xb"):pass
        db=sqlite3.connect(_uri(p,"rw"),uri=True)
        try:
            db.execute("PRAGMA application_id="+str(APP));db.execute("PRAGMA user_version="+str(VERSION))
            db.execute("PRAGMA page_size=4096");db.execute(_META)
            for sql in _TABLES:db.execute(sql)
            db.execute("INSERT INTO meta VALUES(1,?,?,?,NULL,NULL,NULL,NULL,0,0,0,0,0)",
                       (store.pair,store.node,secrets.token_bytes(16)));db.commit()
        finally:db.close()
        return cls(p,store)

    def __init__(self,path,store):
        if not isinstance(store,ComponentStore):raise ValueError("component_index_store_required")
        self.path=Path(path).resolve();self.store=store;self._lock=RLock();self._db=None
        if self.path in (store.path,store.floor) or not self.path.is_file():raise ValueError("component_index_path_required")
        db=sqlite3.connect(_uri(self.path,"ro"),uri=True)
        try:
            if (db.execute("PRAGMA application_id").fetchone()[0]!=APP or db.execute("PRAGMA user_version").fetchone()[0]!=VERSION):
                raise ValueError("component_index_schema")
            if db.execute("SELECT pair,node FROM meta WHERE one=1").fetchone()!=(store.pair,store.node):
                raise ValueError("component_index_identity")
        finally:db.close()
        self._file=_identity(self.path)
        db=sqlite3.connect(_uri(self.path,"rw"),uri=True,check_same_thread=False)
        try:
            db.row_factory=sqlite3.Row
            db.execute("PRAGMA secure_delete=ON");db.execute("PRAGMA temp_store=MEMORY")
            db.execute("PRAGMA max_page_count="+str(_PAGE_LIMIT))
            self._db=db
        except BaseException:db.close();raise

    def close(self):
        with self._lock:
            if self._db is not None:self._db.close();self._db=None

    def _open(self):
        if self._db is None or _identity(self.path)!=self._file:
            raise ValueError("component_index_closed_or_replaced")
        m=self._db.execute("SELECT "+_FIELDS+" FROM meta WHERE one=1").fetchone()
        if not m or (m["pair"],m["node"])!=(self.store.pair,self.store.node):
            raise ValueError("component_index_identity")
        return dict(m)

    def clear(self):
        """Drops all derived terms; no source records, no provider actions."""
        with self._lock:
            m=self._open()
            with self._db:
                for table in ("term","freq","doc"):self._db.execute("DELETE FROM "+table)
                self._db.execute("""UPDATE meta SET stamp=NULL,revision=NULL,last=NULL,witness=NULL,
                    docs=0,postings=0,clipped=0,delta_rows=0,salt=? WHERE one=1""",(secrets.token_bytes(16),))

    def _mode(self,mode):
        if mode!="normal":self.clear();raise ValueError("ordinary_component_index_only")

    def stats(self):
        with self._lock:
            m=self._open()
            return {"ready":m["stamp"] is not None,"revision":m["revision"],
                    "documents":m["docs"],"postings":m["postings"],"clippedDocuments":m["clipped"],
                    "rebuilds":m["rebuilds"],"deltaRows":m["delta_rows"],
                    "sqliteBytes":self._db.execute("PRAGMA page_count").fetchone()[0]*4096}

    @staticmethod
    def _witness(db,m):
        states=dict(db.execute("SELECT state,count(*) FROM refs GROUP BY state"))
        return {"events":m["events"],"refs":m["refs"],"eligible":states.get("eligible",0),
                "invalid":states.get("invalid",0),"retired":states.get("retired",0),
                "pending":states.get("pending",0)+states.get("unknown",0),
                "held":db.execute("SELECT count(*) FROM components WHERE held=1").fetchone()[0],
                "dead":db.execute("SELECT count(*) FROM dead").fetchone()[0]}

    def _rows(self,db,first,last):
        return db.execute("""SELECT e.rowid,c.key,c.kind FROM events e NOT INDEXED
          CROSS JOIN components c ON c.event=e.id JOIN refs r ON r.key=c.key
          WHERE e.rowid BETWEEN ? AND ? AND r.state='eligible' AND c.held=0 AND c.kind IN ('user','assistant','agenda')
          ORDER BY e.rowid""",(first,last))

    def _add(self,db,m,first,last):
        counts=Counter()
        for row in self._rows(db,first,last):
            d,key,kind=row;ref=Ref(*key.split("|"))
            v=self.store._describe(db,ref)
            terms,cut=_keys(v.text,m["salt"])
            m["docs"]+=1;m["postings"]+=len(terms);m["clipped"]+=int(cut)
            if m["postings"]>_MAX_POSTINGS:raise ValueError("component_index_capacity")
            self._db.execute("INSERT INTO doc VALUES(?,?,?)",(d,key,kind))
            self._db.executemany("INSERT INTO term VALUES(?,?)",((k,d) for k in terms));counts.update(terms)
        self._db.executemany("INSERT INTO freq VALUES(?,?) ON CONFLICT(k) DO UPDATE SET n=n+excluded.n",counts.items())

    def _mark(self,m,authority,witness,last):
        m.update(stamp=authority["stamp"],revision=authority["revision"],last=last,witness=json.dumps(witness,sort_keys=True))
        self._db.execute("UPDATE meta SET "+",".join(k+"=?" for k in _FIELDS.split(","))+" WHERE one=1",
                         tuple(m[k] for k in _FIELDS.split(",")))

    def _can_append(self,db,m,auth,witness,last):
        if m["stamp"] is None:return False
        old=json.loads(m["witness"]);delta=witness["events"]-old["events"]
        if (not 1<=delta<=MAX_DELTA or not 1<=auth["revision"]-m["revision"]<=delta or
                old["pending"] or old["held"] or witness["pending"] or witness["held"] or
                any(witness[k]!=old[k] for k in ("invalid","retired","dead")) or
                witness["eligible"]-old["eligible"]!=delta or witness["refs"]-old["refs"]!=delta):
            return False
        rows=db.execute("SELECT wire,body FROM events WHERE rowid>? ORDER BY rowid LIMIT ?",(m["last"],delta+1)).fetchall()
        return len(rows)==delta and last>m["last"] and all(r[1] is not None and json.loads(r[0])["action"]=="add" for r in rows)

    def _ensure(self,db,auth,*,force=False):
        m=self._open()
        if not force and (m["stamp"],m["revision"])==(auth["stamp"],auth["revision"]):
            return m
        witness=self._witness(db,auth)
        if witness["events"]>MAX_EVENTS:raise ValueError("component_index_capacity")
        last=db.execute("SELECT coalesce(max(rowid),0) FROM events").fetchone()[0]
        if not force and self._can_append(db,m,auth,witness,last):
            with self._db:
                self._add(db,m,m["last"]+1,last)
                m["delta_rows"]+=witness["events"]-json.loads(m["witness"])["events"]
                self._mark(m,auth,witness,last)
        else:
            self.clear();m=self._open()
            with self._db:
                for first in range(1,last+1,512):self._add(db,m,first,min(last,first+511))
                m["rebuilds"]+=1;self._mark(m,auth,witness,last)
        return m

    def refresh(self,*,mode,force=False):
        self._mode(mode)
        if type(force) is not bool:raise ValueError("invalid_component_index_refresh")
        with self.store._lock,self._lock:
            try:
                with self.store._tx() as (db,auth):self._ensure(db,auth,force=force)
                return self.stats()
            except BaseException:self.clear();raise

    def _search(self,db,m,queries,roles):
        if not queries or not roles:return [],False,0
        keys=set().union(*(_keys(q,m["salt"],query=True)[0] for q in queries))
        freq={}
        for k in keys:
            row=self._db.execute("SELECT n FROM freq WHERE k=?",(k,)).fetchone()
            if row:freq[k]=row[0]
        ranked=sorted((n,k) for k,n in freq.items());partial=bool(m["clipped"] or len(ranked)>_MAX_QUERY_TERMS)
        pool=Counter()
        for n,k in ranked[:_MAX_QUERY_TERMS]:
            if n>_PER_TERM:partial=True
            args=[k,*roles,_PER_TERM]
            sql="SELECT d.d FROM term t JOIN doc d ON d.d=t.d WHERE t.k=? AND d.kind IN ("+",".join("?" for _ in roles)+") ORDER BY t.d DESC LIMIT ?"
            # Rarer terms contribute more; no high-frequency phrase invented.
            for (d,) in self._db.execute(sql,args):pool[d]+=1+m["docs"]//max(1,n)
        shortlist=pool.most_common(_RERANK);partial|=len(pool)>_RERANK
        hits=[];threshold=max(3,min(128,m["docs"]//40))
        for rid,_ in shortlist:
            d=self._db.execute("SELECT ref,kind FROM doc WHERE d=?",(rid,)).fetchone()
            if not d:raise ValueError("component_index_source_mismatch")
            ref=Ref(*d[0].split("|"))
            if ref.kind!=d[1] or ref.kind not in roles:raise ValueError("component_index_source_mismatch")
            v=self.store._describe(db,ref)
            best=0
            for q in queries:
                if not _specific(v.text,q):continue
                if not any(freq.get(k,threshold+1)<=threshold for k in _keys(q,m["salt"],query=True)[0]):continue
                score,_=rag._rank(v.text,None,(q,),(rag._terms(q),));best=max(best,score)
            if best:hits.append((best,v.recorded_ms,v.written_ms,ref.key,ref))
        return hits,partial,len(shortlist)

    def _derived(self,queries,roles,include_claims,approved_summaries,stream):
        """No derived text in persistent index. Re-run current review projection
        with explicit trusted permissions; arbitrary claim or summary bodies do
        not become evidence just by having eligible graph nodes."""
        hits=[];partial=False;scanned=0
        if not queries:return hits,partial,scanned
        if include_claims and "claim" in roles:
            from .web_cognition_projection import ComponentCognition
            cognition=ComponentCognition(self.store)
            refs=cognition.approved_refs(allowed=True)
            partial|=len(refs)>MAX_DERIVED
            for r in refs[:MAX_DERIVED]:
                out=cognition.project_approved(r,allowed=True);scanned+=1
                if out["status"]!="approved" or out["grant"]!=r:raise ValueError("component_review_unavailable")
                quote=out["quote"]
                v=self.store.describe(r,mode="normal")
                score=max((rag._rank(quote,None,(q,),(rag._terms(q),))[0] for q in queries if _specific(quote,q)),default=0)
                if score:hits.append((score,v.recorded_ms,v.written_ms,r.key,r))
        if approved_summaries and "summary" in roles:
            from .web_component_evidence_reply import _work,_working_id
            for r in approved_summaries:
                v=self.store.describe(r,mode="normal");scanned+=1
                if (len(v.parents)!=1 or v.parents[0].kind!="user" or
                    r.operation!=_working_id(stream,v.parents[0]) or v.text!="amadeus-working-v1:"+stream):
                    raise ValueError("unproven_working_extract")
                quote=_work(v.parents[0],self.store.read(v.parents[0],mode="normal"))
                if not quote:raise ValueError("unproven_working_extract")
                score=max((rag._rank(quote,None,(q,),(rag._terms(q),))[0] for q in queries if _specific(quote,q)),default=0)
                if score:hits.append((score,v.recorded_ms,v.written_ms,r.key,r))
        return hits,partial,scanned

    def retrieve(self,queries,*,mode,limit=5,roles=None,include_claims=False,approved_summaries=(),stream=None):
        """Explicit recall only; never automatic relevance or proactive eligibility.
        Call freeze(result.refs,revision=result.revision,mode='normal') before
        model dispatch; label assistant, approved claim and working evidence by
        actual role and revalidate host authority separately."""
        self._mode(mode)
        if type(queries) is str:queries=[queries]
        qs=_evidence_queries(rag._validate(queries,limit,880))
        if type(limit) is not int or not 1<=limit<=5:raise ValueError("invalid_component_index_query")
        roles=RAW if roles is None else roles
        if (type(roles) not in (tuple,list) or not roles or len(set(roles))!=len(roles) or any(r not in KINDS for r in roles) or
                type(include_claims) is not bool or type(approved_summaries) not in (list,tuple) or len(approved_summaries)>MAX_DERIVED or
                any(type(r) is not Ref or r.kind!="summary" for r in approved_summaries) or approved_summaries and stream not in ("web","pc","qq")):
            raise ValueError("invalid_component_index_roles")
        with self.store._lock,self._lock:
            try:
                with self.store._tx() as (db,auth):
                    m=self._ensure(db,auth);revision=auth["revision"]
                    hits,partial,scanned=self._search(db,m,qs,tuple(r for r in roles if r in RAW))
                extra,p,n=self._derived(qs,roles,include_claims,approved_summaries,stream)
                refs=tuple(row[-1] for row in sorted(set(hits+extra),reverse=True)[:limit])
                with self.store._tx() as (db,auth):
                    if auth["revision"]!=revision or auth["stamp"]!=m["stamp"]:
                        raise ValueError("stale_component_index_context")
                    for r in refs:self.store._describe(db,r)
                    return Recall(revision,refs,partial or p,scanned+n)
            except BaseException:
                self.clear();raise


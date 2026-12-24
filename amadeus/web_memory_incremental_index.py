"""Incremental, disposable AMF2 index. No transport, model, persistent raw text or migration.
Only proven forward ordinary chat additions are patched. All other changes require
a rebuild. A caller must explicitly request recall; an index is not an intent detector.
"""
from __future__ import annotations

from collections import Counter
from hashlib import sha256
import json
import re

from . import web_memory_rag as rag
from . import web_memory_retrieval_index as base
from .web_memory_rag_amf2 import AMF2MemoryRAG

MAX_DELTA = 256
MAX_EVENTS = 125_000  # leaves room for new input after an initial 100k corpus
# Frequency/breadth on inferred keywords are NOT proof of relevance. Only direct,
# specific (optionally reordered) literal fragments are eligible for local generation.
_GENERIC = rag._COMMON | frozenset(("今天","你好","谢谢","早安","晚安","最近","还好","没事",
    "早上好","晚上好","再见","在吗","聊天","说说","怎么样","天气不错","谢谢你","你好呀","thanks","hello","hi"))
_SPLIT = re.compile(r"[\s,，、;；]+")


def _evidence_queries(queries):
    """Only specific search phrases enter the generation shortlist. Greetings
    remain searchable in owner discovery, but cannot consume the last hit slot.
    Trim conversational punctuation only; do not change internal identifiers."""
    phrases=[]
    for q in queries:
        parts=[p for s in _SPLIT.split(q) if (p:=s.strip("。．.!！?？…「」『』“”"))]
        if parts and all(p not in _GENERIC and len(p)>=2 for p in parts):
            key=" ".join(parts)
            if key not in phrases:phrases.append(key)
    return tuple(phrases)

class AMF2IncrementalIndex(base.AMF2RetrievalIndex):
    def _reset(self):
        super()._reset()
        self._safety=None
        self._refreshes=self._added=self._last_added=0

    def stats(self):
        with self._lock:
            return {**super().stats(),"deltaRefreshes":self._refreshes,
                    "deltaRows":self._added,"lastDeltaRows":self._last_added}

    def _witness(self,db):
        # Revocations are monotone in authorised writers. Replays can erase
        # bodies without advancing head/received, including in a batch of new turns.
        # Any clock-held state is ineligible for the incremental fast path.
        path=self._pair.store.path.stat()
        return (path.st_dev,path.st_ino,
                db.execute("SELECT count(*) FROM chat_dead").fetchone()[0],
                db.execute("SELECT count(*) FROM tombstones").fetchone()[0],
                bool(db.execute("SELECT 1 FROM events WHERE held=1 LIMIT 1").fetchone()))

    def _verified(self,fn):
        def checked(db,meta):
            # A replaced business DB is never a continuation of this RAM index.
            if self._ready and self._witness(db)!=self._safety:
                raise ValueError("index_stale_rebuild_required")
            return fn(db,meta)
        return super()._verified(checked)

    def _add_span(self,db,first,last):
        chats={};agendas={};adds=Counter()
        sql="SELECT "+rag._PROJ+" FROM events e NOT INDEXED WHERE e.rowid BETWEEN ? AND ? AND "+rag._ELIGIBLE
        for r in db.execute(sql,(first,last)):
            if base._indexed_deps(db,r,chats,agendas) is None:continue
            rid=r["rid"]
            keys,cut=base._keys(r["words"]+(" "+r["day"] if r["day"] else ""))
            if self._postings+len(keys)>base._MAX_POSTINGS:raise ValueError("index_posting_cap")
            self._db.execute("INSERT INTO doc VALUES(?,?,?)",(rid,r["op_id"],r["node"]))
            self._db.executemany("INSERT INTO term VALUES(?,?)",((k,rid) for k in keys))
            adds.update(keys)
            self._docs+=1;self._postings+=len(keys);self._clipped+=int(cut)
        self._db.executemany("INSERT INTO freq VALUES(?,?) ON CONFLICT(k) DO UPDATE SET n=n+excluded.n",adds.items())

    def build_step(self,*,mode,batch=512):
        if mode!="normal":self.clear();raise ValueError("ordinary_memory_only")
        if type(batch) is not int or not 1<=batch<=1024:raise ValueError("invalid_index_batch")
        def read(db,m):
            AMF2MemoryRAG._guard(db);mark=self._mark(m)
            if self._db is None:
                self._new();self._watermark=mark;self._safety=self._witness(db)
            if mark!=self._watermark:raise ValueError("index_stale_rebuild_required")
            if not self._ready:
                span=[r[0] for r in db.execute("SELECT rowid FROM events WHERE rowid>? ORDER BY rowid LIMIT ?",(self._last,batch+1))]
                more=len(span)>batch;span=span[:batch]
                if self._scanned+len(span)>MAX_EVENTS:raise ValueError("index_event_cap")
                with self._db:
                    if span:
                        self._add_span(db,span[0],span[-1]);self._scanned+=len(span);self._last=span[-1]
                    if not more:
                        if self._witness(db)!=self._safety:raise ValueError("index_stale_rebuild_required")
                        self._ready=True
            return self.stats()
        with self._lock:return self._verified(read)

    def refresh(self,*,mode):
        """Fast path for at most 256 clean chat inserts. On an unsafe transition
        raises index_stale_rebuild_required and discards ALL derived pages. Caller may
        schedule build_step slices, never return old hits while rebuilding."""
        if mode!="normal":self.clear();raise ValueError("ordinary_memory_only")
        def read(db,m):
            AMF2MemoryRAG._guard(db)
            mark=self._mark(m);old=self._watermark;self._last_added=0
            witness=self._witness(db)
            def reject():raise ValueError("index_stale_rebuild_required")
            if witness!=self._safety:reject()
            if mark==old:return self.stats()
            if old[0]!=mark[0] or witness[-1]:reject()
            dh,dr,dv=(mark[i]-old[i] for i in (1,2,3))
            delta=dh+dr
            if min(dh,dr)<0 or not 1<=delta<=MAX_DELTA or not 1<=dv<=delta:reject()
            if self._scanned+delta>MAX_EVENTS:raise ValueError("index_event_cap")
            rows=list(db.execute("""SELECT rowid,node,seq,op_id,action,held,
                json_type(body,'$.answer') AS answered,json_array_length(body,'$.withdrawn') AS gone,
                json_type(body,'$.clipped_by') AS clipped FROM events WHERE rowid>? ORDER BY rowid LIMIT ?""",
                (self._last,delta+1)))
            if len(rows)!=delta:reject()
            cursors={self._pair.node:old[1],self._pair.store.peer:old[2]}
            for r in rows:
                node,op=r["node"],r["op_id"]
                if (node not in cursors or r["seq"]!=cursors[node]+1 or r["held"] or r["action"]!="chat"
                    or r["answered"]!="text" or r["gone"]!=0 or r["clipped"]!="null"):reject()
                if db.execute("SELECT 1 FROM events WHERE node=? AND op_id=?",
                              ("cloud" if node=="pc" else "pc",op)).fetchone():reject()
                # A late parent can make pre-existing, previously unverifiable
                # children eligible: never patch only the new row in that case.
                if db.execute("""SELECT 1 FROM chat_inputs i JOIN events e ON (e.node,e.seq)=(i.node,i.seq)
                    WHERE i.id=? AND e.rowid<=? LIMIT 1""",(op,self._last)).fetchone():reject()
                cursors[node]+=1
            if (cursors[self._pair.node],cursors[self._pair.store.peer])!=mark[1:3]:reject()
            with self._db:self._add_span(db,rows[0]["rowid"],rows[-1]["rowid"])
            self._last=rows[-1]["rowid"];self._scanned+=delta;self._watermark=mark
            self._refreshes+=1;self._added+=delta;self._last_added=delta
            return self.stats()
        with self._lock:
            if not self._ready:raise ValueError("index_build_required")
            return self._verified(read)

    def _specific(self,hit,queries):
        hay=rag._normal(hit.quote+(" "+hit.date if hit.date else ""))
        words=set(rag._WORD.findall(rag._CJK.sub(" ",hay)))
        for q in queries:
            parts=q.split()
            if not all((p in hay if rag._CJK.search(p) else p in words or p==hit.date) for p in parts):continue
            keys=base._keys(q,query=True)[0]
            if any((r:=self._db.execute("SELECT n FROM freq WHERE k=?",(k,)).fetchone())
                   and r[0]<=max(3,min(128,self._docs//40)) for k in keys):return True
        return False

    def search_report(self,memory,queries,*,mode,limit=5,char_budget=880):
        """Mint #199 marks, never trust caller-provided quotes. Same pair / same
        revision across candidate search and authority validation; no automatic
        model call. Use memory.prepare/model_input/finish for a pc_local turn."""
        if mode!="normal":self.clear();raise ValueError("ordinary_memory_only")
        if not isinstance(memory,AMF2MemoryRAG) or memory._pair is not self._pair:
            raise ValueError("same_amf2_memory_required")
        qs=rag._validate(queries,limit,char_budget);epoch=memory._stamp()
        with self._lock:
            active=_evidence_queries(qs)
            result=self.search(active or qs,mode=mode,limit=limit,char_budget=char_budget)
            mark=self._watermark
            def prove(db,m):
                if self._mark(m)!=mark or self._witness(db)!=self._safety:raise ValueError("stale_memory_context")
                marks=[];hits=[];chats={};agendas={}
                for h in result.hits:
                    if not self._specific(h,active):continue
                    loc=db.execute("SELECT rowid FROM events WHERE node=? AND op_id=?",(h.origin,h.op_id)).fetchone()
                    r=rag._point(db,loc[0]) if loc else None
                    if (not r or r["modified_ms"]!=h.modified_ms or h.quote not in r["words"]
                        or base._indexed_deps(db,r,chats,agendas) is None):raise ValueError("stale_memory_context")
                    marks.append((loc[0],r["words"].index(h.quote),len(h.quote),r["node"],h.op_id,h.modified_ms))
                    hits.append(h)
                state=m["identity"],m["revision"]
                key=sha256(json.dumps([qs,limit,char_budget],ensure_ascii=False).encode()).hexdigest()
                proof=memory._save(("native_report",state,key,char_budget,tuple(marks)),epoch)
                return rag.Report(state[1],tuple(hits),result.partial,None,result.reranked,proof)
            return self._verified(prove)

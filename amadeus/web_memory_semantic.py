"""Opt-in component retrieval fusion with already-resident local Ollama embeddings.

No network beyond literal IPv4 loopback; no model loading/pulling, background
worker, cloud fallback, raw text cache or persisted vectors. Embedding similarity
is a candidate signal, NOT evidence of factual relevance or proactive permission.
"""
from __future__ import annotations

from array import array
from contextlib import contextmanager
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException
import json
import math
import re
from threading import RLock
from time import monotonic

from . import web_memory_rag as rag
from .web_amf2_runtime import LocalAccess
from .web_memory_component_index import ComponentMemoryIndex, RAW
from .web_memory_component_store import ComponentStore, Ref
from .web_memory_incremental_index import _evidence_queries

MAX_BATCH=8
MAX_EMBED_TEXT_BYTES=2048
MAX_VECTOR_BYTES=16*1024*1024
MAX_VECTORS=8192
DEFAULT_VECTORS=4096
MAX_DIM=2048
MAX_RESPONSE=512*1024
MAX_OPERATION_SECONDS=12.0
SCAN_PAGE=128


class EmbeddingUnavailable(ValueError):
    """Fixed local capability error, never exposes service responses or input."""


def _unavailable():
    raise EmbeddingUnavailable("local_embedding_unavailable")


def _json_object(items):
    out={}
    for k,v in items:
        if k in out:_unavailable()
        out[k]=v
    return out


def _digest(x):
    if type(x) is not str:return None
    x=x.removeprefix("sha256:")
    return x if re.fullmatch("[0-9a-f]{64}",x) else None


def _remote(obj,depth=0):
    if depth>10:return True
    if type(obj) is list:return any(_remote(v,depth+1) for v in obj)
    if type(obj) is not dict:return False
    return any(bool(obj.get(k)) for k in ("remote_host","remote_model","cloud","cloud_model","remote")) or any(_remote(v,depth+1) for v in obj.values())


@dataclass(frozen=True)
class WeightTicket:
    model:str
    digest:str
    dimension:int


class LoopbackEmbedding:
    """Exact local, resident GGUF and embedding capability, pinned by owner.
    The host's local Ollama installation itself must be trusted. Fresh metadata
    checks cannot attest an arbitrary malicious local daemon or prevent external
    administrators from replacing a model mid-call; detect change and drop output.
    """
    def __init__(self,model,digest,dimension,*,port=11434,timeout=6.0):
        if (type(model) is not str or not 1<=len(model)<=128 or
                not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/:-]*",model) or
                "cloud" in model.lower() or "://" in model or "/../" in model or
                _digest(digest) is None or type(dimension) is not int or not 2<=dimension<=MAX_DIM or
                type(port) is not int or not 1<=port<=65535 or
                type(timeout) not in (int,float) or not 0.1<=timeout<=10):
            raise ValueError("invalid_local_embedding_config")
        self.model=model;self.digest=_digest(digest);self.dimension=dimension
        self.port=port;self.timeout=float(timeout)

    def _request(self,path,body=None,*,deadline):
        # Fixed literal host, fixed path supplied internally, no proxy/env lookup,
        # redirects, retries, downloads, paid API credentials, or URL overrides.
        remaining=deadline-monotonic()
        if remaining<=0:_unavailable()
        c=HTTPConnection("127.0.0.1",self.port,timeout=min(remaining,self.timeout))
        try:
            c.request("GET" if body is None else "POST",path,
                      body=None if body is None else json.dumps(body,ensure_ascii=False,separators=(",",":")).encode("utf8"),
                      headers={"Connection":"close","Content-Type":"application/json"})
            result=c.getresponse()
            if result.status!=200:_unavailable()
            raw=result.read(MAX_RESPONSE+1)
            if len(raw)>MAX_RESPONSE or monotonic()>deadline:_unavailable()
            out=json.loads(raw.decode("utf8"),object_pairs_hook=_json_object,parse_constant=lambda _: _unavailable())
            if type(out) is not dict or out.get("error"):_unavailable()
            return out
        except (OSError,HTTPException,ValueError,UnicodeError,RecursionError,TypeError):
            _unavailable()
        finally:c.close()

    def _model(self,out):
        rows=out.get("models")
        if type(rows) is not list or len(rows)>512:_unavailable()
        matched=[r for r in rows if type(r) is dict and (r.get("name")==self.model or r.get("model")==self.model)]
        if len(matched)!=1:_unavailable()
        r=matched[0]
        if ((r.get("name") not in (None,self.model)) or (r.get("model") not in (None,self.model)) or
            _digest(r.get("digest"))!=self.digest or _remote(r) or
            type(r.get("details")) is not dict or r["details"].get("format")!="gguf" or
            type(r.get("size")) is not int or r["size"]<=1024*1024):
            _unavailable()
        return r

    def ticket(self,deadline=None):
        deadline=monotonic()+MAX_OPERATION_SECONDS if deadline is None else deadline
        self._model(self._request("/api/tags",deadline=deadline))
        # Must already be resident. Never call pull/create/run or force preload.
        self._model(self._request("/api/ps",deadline=deadline))
        show=self._request("/api/show",{"model":self.model},deadline=deadline)
        caps=show.get("capabilities")
        if (_remote(show) or type(caps) is not list or "embedding" not in caps or
            not isinstance(show.get("details"),dict) or show["details"].get("format")!="gguf"):
            _unavailable()
        info=show.get("model_info",{})
        if type(info) is not dict:_unavailable()
        dimensions=[v for k,v in info.items() if k.endswith(".embedding_length")]
        if dimensions and any(type(v) is not int or v!=self.dimension for v in dimensions):
            _unavailable()
        return WeightTicket(self.model,self.digest,self.dimension)

    def embed(self,texts,*,ticket,cancel=None,deadline=None):
        if (type(texts) not in (tuple,list) or not 1<=len(texts)<=MAX_BATCH or
            any(not _valid_text(t) for t in texts) or type(ticket) is not WeightTicket):
            raise ValueError("invalid_embedding_batch")
        if cancel is not None and cancel.is_set():raise ValueError("embedding_cancelled")
        deadline=monotonic()+MAX_OPERATION_SECONDS if deadline is None else deadline
        if self.ticket(deadline)!=ticket:_unavailable()
        if cancel is not None and cancel.is_set():raise ValueError("embedding_cancelled")
        out=self._request("/api/embed",{"model":self.model,"input":list(texts),"truncate":False},deadline=deadline)
        if out.get("model")!=self.model or type(out.get("embeddings")) is not list or len(out["embeddings"])!=len(texts):
            _unavailable()
        vectors=tuple(_quantize(v,self.dimension) for v in out["embeddings"])
        if cancel is not None and cancel.is_set():raise ValueError("embedding_cancelled")
        # No retry. A changed resident/model identity invalidates even a successful HTTP response.
        if self.ticket(deadline)!=ticket:_unavailable()
        return vectors


def _valid_text(t):
    if type(t) is not str or not t.strip():return False
    try:return len(t.encode("utf8"))<=MAX_EMBED_TEXT_BYTES
    except UnicodeError:return False


@dataclass(frozen=True,repr=False)
class Vector:
    data:bytes
    norm:float


def _quantize(raw,dimension):
    if (type(raw) is not list or len(raw)!=dimension or
        any(type(v) not in (int,float) or abs(v)>1e9 or not math.isfinite(v) for v in raw)):
        _unavailable()
    n=math.hypot(*raw)
    if not math.isfinite(n) or n<=1e-12:_unavailable()
    q=array("b",(max(-127,min(127,round(127*v/n))) for v in raw))
    qn=math.sqrt(sum(v*v for v in q))
    if not qn:_unavailable()
    return Vector(q.tobytes(),qn)


def _similarity(a,b):
    return sum(x*y for x,y in zip(array("b",a.data),array("b",b.data)))/(a.norm*b.norm)


@dataclass(frozen=True,repr=False)
class SemanticCandidate:
    ref:Ref
    similarity:float


@dataclass(frozen=True,repr=False)
class HybridRecall:
    revision:int
    refs:tuple[Ref,...]            # selected sources; semantic-only explicit opt-in below
    lexical_refs:tuple[Ref,...]
    semantic_candidates:tuple[SemanticCandidate,...]  # related candidates, not memory truth
    semantic_only:tuple[Ref,...]   # must be labelled as unverified relevance if used
    partial:bool
    scanned:int
    fallback:str|None


class LocalSemanticMemory:
    """Trusted host-created overlay for #223. No autonomous background tasks.
    Explicit build_step embeds at most 8 currently authorized sources per call.
    Store revision changes purge invalid vectors and restart bounded enumeration.
    """
    def __init__(self,store,lexical,backend,*,enabled=False,max_vectors=DEFAULT_VECTORS,
                 min_similarity=0.86,min_margin=0.07,indexed_roles=("user","agenda")):
        if (not isinstance(store,ComponentStore) or not isinstance(lexical,ComponentMemoryIndex) or lexical.store is not store or
            type(backend) is not LoopbackEmbedding or type(enabled) is not bool or
            type(indexed_roles) not in (tuple,list) or not indexed_roles or
            any(type(r) is not str or r not in RAW for r in indexed_roles) or len(set(indexed_roles))!=len(indexed_roles) or
            type(max_vectors) is not int or not 1<=max_vectors<=MAX_VECTORS or
            max_vectors*backend.dimension>MAX_VECTOR_BYTES or
            type(min_similarity) not in (int,float) or not 0.7<=min_similarity<=0.99 or
            type(min_margin) not in (int,float) or not 0.01<=min_margin<=0.5):
            raise ValueError("invalid_semantic_memory_config")
        self.store=store;self.lexical=lexical;self.backend=backend;self.enabled=enabled
        self.max_vectors=max_vectors;self.min_similarity=min_similarity;self.min_margin=min_margin
        self.indexed_roles=tuple(indexed_roles);self._lock=RLock();self._reset()

    def _reset(self):
        self._vectors={};self._mark=None;self._ticket=None;self._reset_cursor()

    def _reset_cursor(self):
        self._cursor={r:"" for r in self.indexed_roles};self._done=set();self._next_role=0
        self._complete=False;self._skipped=0

    def clear(self):
        with self._lock:self._reset()

    @contextmanager
    def _access(self,access,cancel):
        if (type(access) is not LocalAccess or access.channel not in ("web","pc","qq") or
            access.mode!="normal" or access.route!="pc_local"):
            self.clear();raise ValueError("ordinary_local_semantic_only")
        try:
            with access.guard():
                if cancel is not None and cancel.is_set():raise ValueError("embedding_cancelled")
                yield
        except BaseException:
            self.clear();raise

    def configure(self,enabled,access):
        if type(enabled) is not bool:raise ValueError("invalid_semantic_enable")
        with self._access(access,None),self._lock:
            if self.enabled!=enabled:self._reset();self.enabled=enabled

    def stats(self):
        """Administrative counters, not a current-source authorization."""
        with self._lock:
            return {"enabled":self.enabled,"vectors":len(self._vectors),
                    "vectorBytes":len(self._vectors)*self.backend.dimension,"maxVectors":self.max_vectors,
                    "dimension":self.backend.dimension,"quantization":"normalized-int8",
                    "complete":self._complete,"indexedRoles":self.indexed_roles,"skippedTooLong":self._skipped}

    def _sync(self,db,meta):
        mark=(meta["revision"],meta["stamp"])
        if mark!=self._mark:
            # Source ref identity includes its content, direct parents, and version.
            # A new revision cannot make a revoked component usable.
            for r in tuple(self._vectors):
                row=db.execute("""SELECT 1 FROM refs r JOIN components c ON c.key=r.key JOIN events e ON e.id=c.event
                    WHERE r.key=? AND r.state='eligible' AND c.held=0 AND e.body IS NOT NULL""",(r.key,)).fetchone()
                if not row:self._vectors.pop(r)
            self._mark=mark;self._reset_cursor()

    def build_step(self,access,*,batch=MAX_BATCH,cancel=None):
        if type(batch) is not int or not 1<=batch<=MAX_BATCH:raise ValueError("invalid_semantic_batch")
        with self._access(access,cancel),self.store._lock,self._lock:
            if not self.enabled:return {**self.stats(),"fallback":"disabled","added":0}
            try:
                # Hold the authority read transaction through the local request to
                # avoid delivering source text while an already observed deletion
                # commits in this node. No remote transmission is possible.
                with self.store._tx() as (db,m):
                    self._sync(db,m)
                    if len(self._vectors)>=self.max_vectors or self._complete:
                        return {**self.stats(),"fallback":None,"added":0}
                    missing=[]
                    # Rotate allowed speaker categories: even a long assistant
                    # history cannot fill every slot before the user is visited.
                    for _ in self.indexed_roles:
                        role=self.indexed_roles[self._next_role]
                        self._next_role=(self._next_role+1)%len(self.indexed_roles)
                        if role in self._done:continue
                        rows=db.execute("""SELECT r.key FROM refs r JOIN components c ON c.key=r.key
                            WHERE r.key>? AND r.kind=? AND r.state='eligible' AND c.held=0
                            ORDER BY r.key LIMIT ?""",(self._cursor[role],role,SCAN_PAGE)).fetchall()
                        # Only source IDs and byte lengths during enumeration.
                        for row in rows:
                            ref=Ref(*row[0].split("|"));self._cursor[role]=ref.key
                            if ref in self._vectors:continue
                            n=db.execute("SELECT length(CAST(e.body AS BLOB)) FROM events e JOIN components c ON c.event=e.id WHERE c.key=?",(ref.key,)).fetchone()
                            if not n or not n[0] or n[0]>MAX_EMBED_TEXT_BYTES:
                                self._skipped+=1;continue
                            missing.append(ref)
                            if len(missing)>=min(batch,self.max_vectors-len(self._vectors)):break
                        else:
                            if len(rows)<SCAN_PAGE:self._done.add(role)
                        if missing:break
                    self._complete=len(self._done)==len(self.indexed_roles)
                    if not missing:return {**self.stats(),"fallback":None,"added":0}
                    deadline=monotonic()+MAX_OPERATION_SECONDS
                    ticket=self.backend.ticket(deadline)
                    if self._ticket is not None and ticket!=self._ticket:_unavailable()
                    texts=tuple(self.store._describe(db,r).text for r in missing)
                    packed=self.backend.embed(texts,ticket=ticket,cancel=cancel,deadline=deadline)
                    self._vectors.update(zip(missing,packed));self._ticket=ticket
                return {**self.stats(),"fallback":None,"added":len(missing)}
            except EmbeddingUnavailable:
                self._reset();return {**self.stats(),"fallback":"local_unavailable","added":0}

    def _lexical_result(self,lex,why):
        return HybridRecall(lex.revision,lex.refs,lex.refs,(),(),lex.partial or why!="disabled",lex.scanned,why)

    def retrieve(self,queries,access,*,roles=("user","agenda"),limit=5,include_semantic_only=False,cancel=None):
        """Explicit recall only. Default selected evidence remains lexical.
        Owner may allow related semantic candidates as separately labelled
        evidence; caller freezes exact refs at returned revision, checks actual
        source content and permissions, and must abstain from unsupported facts.
        """
        if type(queries) is str:queries=[queries]
        qs=_evidence_queries(rag._validate(queries,limit,880))
        if (type(roles) not in (tuple,list) or not roles or any(type(r) is not str or r not in RAW for r in roles) or
                len(set(roles))!=len(roles) or type(include_semantic_only) is not bool or type(limit) is not int or not 1<=limit<=5):
            raise ValueError("invalid_semantic_query")
        with self._access(access,cancel),self.store._lock,self._lock:
            lex=self.lexical.retrieve(queries,mode="normal",roles=roles,limit=limit)
            if not self.enabled:return self._lexical_result(lex,"disabled")
            with self.store._tx() as (db,m):
                if m["revision"]!=lex.revision:raise ValueError("stale_semantic_context")
                self._sync(db,m)
                if not qs or not self._vectors:return self._lexical_result(lex,"unindexed_or_generic")
                if cancel is not None and cancel.is_set():raise ValueError("embedding_cancelled")
                allowed=[(r,v) for r,v in self._vectors.items() if r.kind in roles]
                if not allowed:return self._lexical_result(lex,"unindexed_role")
                try:
                    deadline=monotonic()+MAX_OPERATION_SECONDS
                    ticket=self.backend.ticket(deadline)
                    if self._ticket!=ticket:_unavailable()
                    packed=self.backend.embed(qs,ticket=ticket,cancel=cancel,deadline=deadline)
                except EmbeddingUnavailable:
                    self._reset();return self._lexical_result(lex,"local_unavailable")
                selected={}
                for q in packed:
                    ranked=sorted(((_similarity(q,v),r) for r,v in allowed),reverse=True)
                    if ranked and ranked[0][0]>=self.min_similarity:
                        # No nearest-neighbour certainty if a competing meaning
                        # has near-equal representation. Lexical hits still stand.
                        if len(ranked)>1 and ranked[0][0]-ranked[1][0]<self.min_margin:continue
                        score,ref=ranked[0]
                        selected[ref]=max(score,selected.get(ref,-1.0))
                candidates=tuple(SemanticCandidate(ref,score) for ref,score in
                    sorted(selected.items(),key=lambda x:(x[1],x[0]),reverse=True)[:limit])
                for c in candidates:self.store._describe(db,c.ref)
                # Reciprocal-rank fusion, lexical weight 2. Semantic-only never
                # evicts a lexical hit merely because a vector score is high.
                scores={r:2/(60+i) for i,r in enumerate(lex.refs,1)}
                for i,c in enumerate(candidates,1):
                    if c.ref in scores or include_semantic_only:scores[c.ref]=scores.get(c.ref,0)+1/(60+i)
                refs=tuple(sorted(scores,key=lambda r:(scores[r],r),reverse=True)[:limit])
                only=tuple(r for r in refs if r not in lex.refs)
                if cancel is not None and cancel.is_set():raise ValueError("embedding_cancelled")
                for r in refs:self.store._describe(db,r)
                return HybridRecall(m["revision"],refs,lex.refs,candidates,only,
                    lex.partial or not self._complete or self._skipped>0,lex.scanned+len(allowed),None)


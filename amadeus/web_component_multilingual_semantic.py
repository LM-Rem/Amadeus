"""Owner-enabled persistent multilingual semantic projection, ordinary local only.

Disposable protected SQLite of normalized int8 vectors; no text copies or
model download, no cloud fallback, no tool/contact authority. All candidate
Refs are re-read from native authority before generation/freeze.
"""
from __future__ import annotations
from contextlib import contextmanager
from array import array
from dataclasses import dataclass
from hashlib import sha256
import json,math,operator,os,re,sqlite3,stat,struct
from pathlib import Path
from threading import RLock
from time import monotonic
from .web_memory_semantic import (LoopbackEmbedding,EmbeddingUnavailable,WeightTicket,Vector,_quantize,
    _similarity,_unavailable,_valid_text,_remote,HybridRecall,SemanticCandidate,MAX_BATCH,MAX_OPERATION_SECONDS)
from .web_memory_component_index import ComponentMemoryIndex,RAW,Recall
from .web_memory_component_store import ComponentStore,Ref
from .web_amf2_runtime import LocalAccess
from .web_memory_window import TokenBudget
from .web_memory_incremental_index import _evidence_queries
from . import web_memory_rag as rag

APP=0x41534d35;VERSION=1
MAX_ROWS=32768
MAX_VECTOR_PAYLOAD=128*1024*1024
MAX_PAGES=65536
PAGE=128
MAX_APPEND=256
RECIPE="conversation-recall-en-speaker-v2"
QUERY_PREFIX="Instruct: Given a personal conversation recall query, retrieve user-authored records that directly provide the requested past detail, preserving speaker and distinctions.\nQuery: "
ASSISTANT_PREFIX="Instruct: Given a personal conversation recall query, retrieve assistant-authored records that directly provide the requested past detail, preserving speaker and distinctions.\nQuery: "


def specific_semantic_recall(prompt,hint=None):
    """A safe concrete recall can have no usable exact keyword (long
    description, inflection, punctuation). Reject vague past references."""
    from .web_component_recall_strategy import natural_memory_hint
    hint=natural_memory_hint(prompt) if hint is None else hint
    if not hint.intent or hint.quiet or not hint.planner_allowed:return False
    if hint.queries:return True
    s=re.sub(r"记得|回忆|想起|回顾|查找|查询|以前|之前|上次|上回|那次|那个|那件事|事情|什么|怎么|哪里|何时|何事|哪儿|请问|能否|什么时候|我|你|我们|他们|您|的|吗|呢|吧|了|あれ|これ|それ|前回|以前|覚えて|思い出して|いますか|ますか|だった|どこ|いつ|何|なに|こと|もの|あなた|私|です|か|ね|の|は|が|を|に|で","",prompt)
    useful=re.findall(r"[\u3400-\u9fff\u3040-\u30ffA-Za-z0-9]",s)
    return len(useful)>=8 and len(set(useful))>=5


class EmbeddingVersionChanged(EmbeddingUnavailable):
    """Observed exact named model digest/dimension change; purge derived vectors."""


class MultilingualEmbedding(LoopbackEmbedding):
    """Qwen retrieval recipe: English query instruction and original unprefixed
    documents. CPU is explicit per embedding request only, never global Ollama.
    Fresh tags/ps/show and exact digest/size/shape still inherited from #229."""
    def __init__(self,model,digest,dimension,*,cpu=True,port=11434,timeout=6.0):
        if type(cpu) is not bool:raise ValueError("invalid_embedding_cpu_setting")
        super().__init__(model,digest,dimension,port=port,timeout=timeout)
        self.cpu=cpu

    @property
    def recipe(self):return RECIPE+("-cpu1024" if self.cpu else "-resident")

    def ticket(self,deadline=None):
        deadline=monotonic()+MAX_OPERATION_SECONDS if deadline is None else deadline
        def checked(path):
            doc=self._request(path,deadline=deadline)
            rows=doc.get("models")
            if type(rows) is list:
                for r in rows:
                    if type(r) is dict and (r.get("name")==self.model or r.get("model")==self.model):
                        digest=r.get("digest")
                        if type(digest) is str and digest.removeprefix("sha256:")!=self.digest:
                            raise EmbeddingVersionChanged("embedding_version_changed")
            return self._model(doc)
        checked("/api/tags")
        resident=checked("/api/ps")
        # Explicit CPU mode cannot silently consume the GPU that is serving LLM/TTS.
        if self.cpu and (type(resident.get("size_vram")) is not int or resident["size_vram"]!=0):_unavailable()
        show=self._request("/api/show",{"model":self.model},deadline=deadline)
        caps=show.get("capabilities");info=show.get("model_info",{})
        if (_remote(show) or type(caps) is not list or "embedding" not in caps or
            type(show.get("details")) is not dict or show["details"].get("format")!="gguf" or type(info) is not dict):_unavailable()
        dims=[v for k,v in info.items() if k.endswith(".embedding_length")]
        if dims and any(type(v) is not int or v!=self.dimension for v in dims):raise EmbeddingVersionChanged("embedding_version_changed")
        return WeightTicket(self.model,self.digest,self.dimension)

    def fits(self,text,role="document",speaker="user"):
        if type(text) is not str:return False
        actual=(ASSISTANT_PREFIX if speaker=="assistant" else QUERY_PREFIX)+text if role=="query" else text
        return _valid_text(actual) and (not self.cpu or TokenBudget().count(actual)<=900)

    def embed_role(self,texts,*,role,ticket,cancel=None,deadline=None,speaker="user"):
        if (role not in ("document","query") or speaker not in ("user","assistant") or type(texts) not in (tuple,list) or not 1<=len(texts)<=MAX_BATCH or
                any(not self.fits(t,role,speaker) for t in texts) or type(ticket) is not WeightTicket):
            raise ValueError("invalid_embedding_batch")
        actual=tuple(((ASSISTANT_PREFIX if speaker=="assistant" else QUERY_PREFIX)+t if role=="query" else t) for t in texts)
        if any(not _valid_text(t) for t in actual):raise ValueError("invalid_embedding_batch")
        if cancel is not None and cancel.is_set():raise ValueError("embedding_cancelled")
        deadline=monotonic()+MAX_OPERATION_SECONDS if deadline is None else deadline
        if self.ticket(deadline)!=ticket:_unavailable()
        if cancel is not None and cancel.is_set():raise ValueError("embedding_cancelled")
        payload={"model":self.model,"input":list(actual),"truncate":False}
        if self.cpu:payload["options"]={"num_gpu":0,"num_ctx":1024}
        out=self._request("/api/embed",payload,deadline=deadline)
        if out.get("model")!=self.model or type(out.get("embeddings")) is not list or len(out["embeddings"])!=len(actual):
            _unavailable()
        pack=tuple(_quantize(v,self.dimension) for v in out["embeddings"])
        if cancel is not None and cancel.is_set():raise ValueError("embedding_cancelled")
        if self.ticket(deadline)!=ticket:_unavailable()
        return pack

    def embed(self,texts,*,ticket,cancel=None,deadline=None):
        return self.embed_role(texts,role="document",ticket=ticket,cancel=cancel,deadline=deadline)


@dataclass(frozen=True,repr=False)
class SemanticConfig:
    model:str
    digest:str
    dimension:int
    enabled:bool=False
    cpu:bool=True
    port:int=11434
    max_vectors:int=16384
    min_similarity:float=.45
    min_margin:float=.07
    roles:tuple[str,...]=("user","agenda")
    fixture:bool=False

    def __post_init__(self):
        if (type(self.enabled) is not bool or type(self.fixture) is not bool or
            type(self.max_vectors) is not int or not 1<=self.max_vectors<=MAX_ROWS or
            type(self.dimension) is not int or self.max_vectors*self.dimension>MAX_VECTOR_PAYLOAD or
            type(self.min_similarity) not in (int,float) or not .30<=self.min_similarity<=.99 or
            type(self.min_margin) not in (int,float) or not .01<=self.min_margin<=.5 or
            type(self.roles) is not tuple or not self.roles or len(set(self.roles))!=len(self.roles) or
            any(r not in RAW for r in self.roles)):
            raise ValueError("invalid_persistent_semantic_config")
        MultilingualEmbedding(self.model,self.digest,self.dimension,cpu=self.cpu,port=self.port)


def _path(path,*,exists):
    p=Path(path)
    if (not p.is_absolute() or ".." in p.parts or str(p).startswith(("//","\\")) or
            p.parent.resolve(strict=True)!=p.parent):raise ValueError("unsafe_semantic_projection")
    for parent in (p.parent,*p.parent.parents):
        if getattr(parent.lstat(),"st_file_attributes",0)&0x400:raise ValueError("unsafe_semantic_projection")
    if os.name=="posix":
        st=p.parent.stat()
        if st.st_uid!=os.geteuid() or st.st_mode&0o077:raise ValueError("unsafe_semantic_projection")
    if exists:
        st=p.lstat()
        if (not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or p.resolve(strict=True)!=p or
                getattr(st,"st_file_attributes",0)&0x400 or os.name=="posix" and (st.st_uid!=os.geteuid() or st.st_mode&0o077)):
            raise ValueError("unsafe_semantic_projection")
    if p.with_name(p.name+"-wal").exists() or p.with_name(p.name+"-shm").exists():
        raise ValueError("unsafe_semantic_projection")
    journal=p.with_name(p.name+"-journal")
    if journal.exists():
        st=journal.lstat()
        if not stat.S_ISREG(st.st_mode) or st.st_nlink!=1 or getattr(st,"st_file_attributes",0)&0x400:
            raise ValueError("unsafe_semantic_projection")
    return p


def _seal(ref,data,norm):
    return sha256(ref.encode("ascii")+data+struct.pack("<d",norm)).digest()


class PersistentSemanticMemory:
    """Single host projection with incremental native event-row cursor.
    On unsafe change/rescan, keep only still-eligible exact Ref vectors, reset
    enumeration. On rollback, private/revoked authorization, or corrupted
    cache, purge entirely; never take a sidecar watermark as authority.
    """
    def __init__(self,path,store,lexical,config,*,allow_create=False):
        if (not isinstance(store,ComponentStore) or not isinstance(lexical,ComponentMemoryIndex) or lexical.store is not store or
            type(config) is not SemanticConfig or not config.enabled or type(allow_create) is not bool):
            raise ValueError("explicit_persistent_semantic_required")
        self.store=store;self.lexical=lexical;self.enabled=True;self.config=config
        self.backend=MultilingualEmbedding(config.model,config.digest,config.dimension,cpu=config.cpu,port=config.port)
        self.indexed_roles=config.roles;self.max_vectors=config.max_vectors
        self.min_similarity=config.min_similarity;self.min_margin=config.min_margin
        self._lock=RLock();self._db=None
        p=Path(path);existing=p.exists()
        p=_path(p,exists=existing)
        if p in (store.path,store.floor,lexical.path) or not existing and not allow_create:
            raise ValueError("semantic_projection_separate_required")
        self.path=p
        if not existing:
            os.close(os.open(p,os.O_CREAT|os.O_EXCL|os.O_RDWR,0o600))
        f=p.stat();self._file=(f.st_dev,f.st_ino)
        db=sqlite3.connect(p.as_uri()+"?mode=rw",uri=True,check_same_thread=False)
        db.row_factory=sqlite3.Row
        try:
            db.execute("PRAGMA trusted_schema=OFF");db.execute("PRAGMA secure_delete=ON")
            db.execute("PRAGMA journal_mode=DELETE");db.execute("PRAGMA synchronous=FULL")
            db.execute("PRAGMA temp_store=MEMORY");db.execute("PRAGMA cache_size=-4096")
            db.execute("PRAGMA max_page_count="+str(MAX_PAGES))
            self._identity=(store.pair,store.node,self.backend.model,self.backend.digest,self.backend.dimension,self.backend.recipe,
                            json.dumps(config.roles),config.max_vectors)
            if not existing:
                with db:
                    db.execute("PRAGMA application_id="+str(APP));db.execute("PRAGMA user_version="+str(VERSION))
                    db.execute("""CREATE TABLE meta(one INTEGER PRIMARY KEY CHECK(one=1),pair TEXT,node TEXT,model TEXT,
                      digest TEXT,dimension INTEGER,recipe TEXT,roles TEXT,cap INTEGER,stamp TEXT,revision INTEGER,
                      head INTEGER,received INTEGER,last INTEGER,witness TEXT,cursor INTEGER NOT NULL,skipped INTEGER NOT NULL)""")
                    db.execute("""CREATE TABLE vec(ref TEXT PRIMARY KEY,kind TEXT NOT NULL,data BLOB NOT NULL,
                        norm REAL NOT NULL,seal BLOB NOT NULL) WITHOUT ROWID""")
                    db.execute("INSERT INTO meta VALUES(1,?,?,?,?,?,?,?,?,NULL,NULL,NULL,NULL,NULL,NULL,0,0)",self._identity)
            self._db=db;self._open()
        except BaseException:db.close();self._db=None;raise

    def _open(self):
        if self._db is None:raise ValueError("semantic_projection_closed")
        p=_path(self.path,exists=True);f=p.stat()
        if (f.st_dev,f.st_ino)!=self._file:raise ValueError("semantic_projection_replaced")
        db=self._db
        if (db.execute("PRAGMA application_id").fetchone()[0]!=APP or db.execute("PRAGMA user_version").fetchone()[0]!=VERSION or
                db.execute("PRAGMA page_count").fetchone()[0]>MAX_PAGES):
            raise ValueError("semantic_projection_schema")
        m=db.execute("SELECT * FROM meta WHERE one=1").fetchone()
        if m is None or tuple(m)[1:9]!=self._identity:raise ValueError("semantic_projection_identity")
        return dict(m)

    def close(self):
        """Ordinary trusted shutdown; no memory cache or active request kept."""
        with self._lock:
            if self._db is not None:self._db.close();self._db=None

    def _wipe(self):
        with self._db:
            self._db.execute("DELETE FROM vec")
            self._db.execute("""UPDATE meta SET stamp=NULL,revision=NULL,head=NULL,received=NULL,last=NULL,witness=NULL,cursor=0,skipped=0 WHERE one=1""")

    def clear(self):
        # All stored vectors are derived/disposable ordinary data; secure_delete
        # clears current SQLite cells, not an assertion about SSD forensic erasure.
        with self._lock:
            if self._db is not None:
                self._open();self._wipe()

    @contextmanager
    def _access(self,access,cancel):
        if type(access) is not LocalAccess or access.channel not in ("web","pc","qq") or access.mode!="normal" or access.route!="pc_local":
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
            if self.enabled!=enabled:self.clear();self.enabled=enabled

    def stats(self):
        with self._lock:
            m=self._open();n=self._db.execute("SELECT count(*) FROM vec").fetchone()[0]
            if n>self.max_vectors:raise ValueError("semantic_projection_capacity")
            return {"enabled":self.enabled,"vectors":n,"vectorBytes":n*self.backend.dimension,
                    "dimension":self.backend.dimension,"maxVectors":self.max_vectors,"quantization":"normalized-int8",
                    "cursor":m["cursor"],"last":m["last"],"revision":m["revision"],
                    "complete":m["last"] is not None and m["cursor"]>=m["last"] and not m["skipped"],
                    "skippedTooLong":m["skipped"],"sqliteBytes":self._db.execute("PRAGMA page_count").fetchone()[0]*4096}

    def coverage(self,access):
        """Owner-only coverage counters; no embedding, no original text.
        Refresh authority on status so observed withdrawal also purges disk."""
        with self._access(access,None),self.store._lock,self._lock:
            with self.store._tx() as (db,m):self._sync(db,m)
            st=self.stats()
            return {"enabled":self.enabled,"indexed":st["vectors"],"capacity":st["maxVectors"],
                    "roles":self.indexed_roles,"complete_for_configured_roles":st["complete"],
                    "partial":not st["complete"],"long_records_skipped":st["skippedTooLong"],
                    "lifetime_semantic_full":False,
                    "note":"语义只检索已建立向量的普通记录，不保证终身全库语义覆盖或事实准确。未命中不代表不存在；原始普通记录仍可按词法检索。"}

    def _eligible(self,db,key):
        return db.execute("""SELECT 1 FROM refs r JOIN components c ON c.key=r.key JOIN events e ON e.id=c.event
          WHERE r.key=? AND r.state='eligible' AND c.held=0 AND e.body IS NOT NULL""",(key,)).fetchone() is not None

    def _sync(self,db,m):
        old=self._open()
        if (old["stamp"],old["revision"])==(m["stamp"],m["revision"]):return old
        witness=ComponentMemoryIndex._witness(db,m)
        last=db.execute("SELECT coalesce(max(rowid),0) FROM events").fetchone()[0]
        reset=False;safe=False
        if old["revision"] is not None:
            if m["revision"]<=old["revision"] or m["head"]<old["head"] or m["received"]<old["received"] or last<old["last"]:
                self._wipe();old=self._open()
            else:
                before=json.loads(old["witness"]);delta=witness["events"]-before["events"]
                safe=(1<=delta<=MAX_APPEND and 1<=m["revision"]-old["revision"]<=delta and
                    not before["pending"] and not before["held"] and not witness["pending"] and not witness["held"] and
                    all(before[k]==witness[k] for k in ("invalid","retired","dead")) and
                    witness["eligible"]-before["eligible"]==delta and witness["refs"]-before["refs"]==delta)
                if safe:
                    rows=db.execute("SELECT wire,body FROM events WHERE rowid>? ORDER BY rowid LIMIT ?",(old["last"],delta+1)).fetchall()
                    safe=len(rows)==delta and all(x[1] is not None and json.loads(x[0])["action"]=="add" for x in rows)
                reset=not safe
        with self._db:
            if reset:
                after=""
                while rows:=self._db.execute("SELECT ref FROM vec WHERE ref>? ORDER BY ref LIMIT ?",(after,PAGE)).fetchall():
                    for row in rows:
                        if not self._eligible(db,row[0]):self._db.execute("DELETE FROM vec WHERE ref=?",(row[0],))
                    after=rows[-1][0]
            cursor=0 if reset else old["cursor"];skipped=0 if reset else old["skipped"]
            self._db.execute("UPDATE meta SET stamp=?,revision=?,head=?,received=?,last=?,witness=?,cursor=?,skipped=? WHERE one=1",
                (m["stamp"],m["revision"],m["head"],m["received"],last,json.dumps(witness,separators=(",",":")),cursor,skipped))
        return self._open()

    def build_step(self,access,*,batch=MAX_BATCH,cancel=None):
        if type(batch) is not int or not 1<=batch<=MAX_BATCH:raise ValueError("invalid_semantic_batch")
        with self._access(access,cancel),self.store._lock,self._lock:
            if not self.enabled:return {**self.stats(),"added":0,"fallback":"disabled"}
            try:
                with self.store._tx() as (db,m):
                    mark=self._sync(db,m);room=self.max_vectors-self.stats()["vectors"]
                    if room<=0 or mark["cursor"]>=mark["last"]:return {**self.stats(),"added":0,"fallback":None}
                    rows=db.execute("""SELECT e.rowid,c.key,c.kind,r.state,c.held FROM events e LEFT JOIN components c
                        ON c.event=e.id LEFT JOIN refs r ON r.key=c.key WHERE e.rowid>? ORDER BY e.rowid LIMIT ?""",
                        (mark["cursor"],PAGE)).fetchall()
                    refs=[];texts=[];cursor=mark["cursor"];skip=mark["skipped"]
                    for row in rows:
                        cursor=row[0]
                        if row[2] not in self.indexed_roles or row[3]!="eligible" or row[4] or not row[1]:continue
                        if self._db.execute("SELECT 1 FROM vec WHERE ref=?",(row[1],)).fetchone():continue
                        r=Ref(*row[1].split("|"));text=self.store._describe(db,r).text
                        if not self.backend.fits(text):skip+=1;continue
                        refs.append(r);texts.append(text)
                        if len(refs)>=min(batch,room):break
                    pack=()
                    if refs:
                        deadline=monotonic()+MAX_OPERATION_SECONDS
                        ticket=self.backend.ticket(deadline)
                        pack=self.backend.embed_role(texts,role="document",ticket=ticket,cancel=cancel,deadline=deadline)
                    if cancel is not None and cancel.is_set():raise ValueError("embedding_cancelled")
                    with self._db:
                        self._db.executemany("INSERT INTO vec VALUES(?,?,?,?,?)",
                            [(r.key,r.kind,v.data,v.norm,_seal(r.key,v.data,v.norm)) for r,v in zip(refs,pack,strict=True)])
                        self._db.execute("UPDATE meta SET cursor=?,skipped=? WHERE one=1",(cursor,skip))
                return {**self.stats(),"added":len(refs),"fallback":None}
            except EmbeddingVersionChanged:
                self._wipe();return {**self.stats(),"added":0,"fallback":"local_unavailable"}
            except EmbeddingUnavailable:
                # No more inference until explicit resident retry; old vectors
                # remain bound to exact recipe/digest but are never queried
                # without fresh identity. Do not advance skipped cursor.
                return {**self.stats(),"added":0,"fallback":"local_unavailable"}

    @staticmethod
    def _lexical(lex,why):
        return HybridRecall(lex.revision,lex.refs,lex.refs,(),(),lex.partial or why!="disabled",lex.scanned,why)

    def retrieve(self,queries,access,*,roles=("user","agenda"),limit=5,include_semantic_only=False,cancel=None,semantic_query=None):
        if type(queries) is str:queries=[queries]
        full=bool(semantic_query and specific_semantic_recall(semantic_query))
        if type(queries) not in (tuple,list):raise ValueError("invalid_semantic_query")
        qs=_evidence_queries(rag._validate(queries,limit,880)) if queries else ()
        if (type(roles) not in (tuple,list) or not roles or any(r not in RAW for r in roles) or len(set(roles))!=len(roles) or
            type(include_semantic_only) is not bool or type(limit) is not int or not 1<=limit<=5):
            raise ValueError("invalid_semantic_query")
        if semantic_query is not None and type(semantic_query) is not str:raise ValueError("invalid_semantic_query")
        with self._access(access,cancel),self.store._lock,self._lock:
            lex=self.lexical.retrieve(queries,mode="normal",roles=roles,limit=limit) if queries else Recall(self.store.stats(mode="normal")["revision"],(),False,0)
            if not self.enabled:return self._lexical(lex,"disabled")
            with self.store._tx() as (db,m):
                if m["revision"]!=lex.revision:raise ValueError("stale_semantic_context")
                mark=self._sync(db,m);stats=self.stats()
                if not (qs or full) or not stats["vectors"]:return self._lexical(lex,"unindexed_or_generic")
                # Embed the complete concrete question when available. Lexical
                # still uses the planner's bounded terms; multiple weaker
                # semantic keyword vectors can swamp the good full-question
                # match and multiply the bounded CPU scan cost unnecessarily.
                speaker="assistant" if tuple(roles)==("assistant",) else "user"
                if full and self.backend.fits(semantic_query,"query",speaker):
                    qs=(semantic_query,)
                qs=tuple(q for q in qs if self.backend.fits(q,"query",speaker))
                if not qs:return self._lexical(lex,"semantic_query_too_long")
                if cancel is not None and cancel.is_set():raise ValueError("embedding_cancelled")
                try:
                    deadline=monotonic()+MAX_OPERATION_SECONDS
                    ticket=self.backend.ticket(deadline)
                    packed=self.backend.embed_role(qs,role="query",ticket=ticket,cancel=cancel,deadline=deadline,speaker=speaker)
                except EmbeddingVersionChanged:
                    self._wipe();return self._lexical(lex,"local_unavailable")
                except EmbeddingUnavailable:return self._lexical(lex,"local_unavailable")
                top=[[] for _ in packed];query_vectors=tuple((array("b",q.data),q.norm) for q in packed);n=0
                sql="SELECT ref,kind,data,norm,seal FROM vec WHERE kind IN ("+",".join("?" for _ in roles)+") ORDER BY ref"
                cur=self._db.execute(sql,tuple(roles))
                while rows:=cur.fetchmany(PAGE):
                    if cancel is not None and cancel.is_set():raise ValueError("embedding_cancelled")
                    if monotonic()>deadline:return self._lexical(lex,"semantic_scan_budget")
                    for row in rows:
                        key,kind,data,norm,seal=tuple(row)
                        if (type(data) is not bytes or len(data)!=self.backend.dimension or type(norm) not in (int,float) or
                            not math.isfinite(norm) or norm<=0 or seal!=_seal(key,data,norm)):
                            raise ValueError("semantic_projection_corrupt")
                        ref=Ref(*key.split("|"))
                        if ref.kind!=kind:raise ValueError("semantic_projection_corrupt")
                        vals=array("b",data);n+=1
                        for (query_vals,query_norm),rank in zip(query_vectors,top,strict=True):
                            score=sum(map(operator.mul,query_vals,vals))/(query_norm*norm)
                            if not math.isfinite(score) or not -1.00001<=score<=1.00001:raise ValueError("semantic_projection_corrupt")
                            rank.append((score,ref));rank.sort(reverse=True);del rank[3:]
                found={};ambiguous=False
                # Broad candidate recall, not a factual confidence test. Keep
                # competing nearby source quotes for the model to compare.
                for rank in top:
                    if len(rank)>1 and rank[0][0]>=self.min_similarity and rank[0][0]-rank[1][0]<self.min_margin:
                        ambiguous=True
                    for score,ref in rank:
                        if score<self.min_similarity:continue
                        self.store._describe(db,ref);found[ref]=max(score,found.get(ref,-1.))
                # Verify identity after scan as well; no second inference.
                try:
                    if self.backend.ticket(deadline)!=ticket:_unavailable()
                except EmbeddingVersionChanged:
                    self._wipe();return self._lexical(lex,"local_unavailable")
                except EmbeddingUnavailable:return self._lexical(lex,"local_unavailable")
                candidates=tuple(SemanticCandidate(r,score) for r,score in sorted(found.items(),key=lambda x:(x[1],x[0]),reverse=True)[:limit])
                scores={r:2/(60+i) for i,r in enumerate(lex.refs,1)}
                for i,c in enumerate(candidates,1):
                    if c.ref in scores or include_semantic_only:scores[c.ref]=scores.get(c.ref,0)+1/(60+i)
                ranked=sorted(scores,key=lambda r:(scores[r],r),reverse=True)
                refs=list(ranked[:limit])
                if include_semantic_only:
                    # Keep strong lexical anchors, but reserve at most two
                    # separately marked semantic-only candidates if broad
                    # exact terms otherwise fill the entire context budget.
                    novel=[c.ref for c in candidates if c.ref not in lex.refs]
                    reserve=min(2,len(novel),limit)
                    for r in novel[:reserve]:
                        if r in refs:continue
                        if len(refs)>=limit:
                            for i in range(len(refs)-1,-1,-1):
                                if refs[i] not in novel:refs.pop(i);break
                            else:break
                        refs.append(r)
                refs=tuple(refs)
                for r in refs:self.store._describe(db,r)
                if cancel is not None and cancel.is_set():raise ValueError("embedding_cancelled")
                return HybridRecall(m["revision"],refs,lex.refs,candidates,tuple(r for r in refs if r not in lex.refs),
                    lex.partial or not stats["complete"] or not set(roles)<=set(self.indexed_roles),lex.scanned+n,"candidate_ambiguous" if ambiguous else None)


def bind_daily_semantic(daily,config):
    """Trusted host only, before accepting a session. Neither route opts,
    model output nor a browser parameter can create a semantic projection."""
    from .web_component_daily import Daily
    from .web_component_idle_summary import IdleSummaryHost
    if type(daily) is not Daily or type(config) is not SemanticConfig or config.fixture!=daily.fixture or daily.sessions:
        raise ValueError("trusted_daily_semantic_config_required")
    if not config.enabled:return None
    if any(r.semantic is not None for r in daily.runs.values()):raise ValueError("ambiguous_semantic_config")
    semantic=PersistentSemanticMemory(daily.store.path.parent/"semantic-int8.db",daily.store,daily.index,config,allow_create=True)
    try:
        if daily.idle_summary is None:daily.idle_summary=IdleSummaryHost(daily.store)
        for runtime in daily.runs.values():
            runtime.inference_host=daily.idle_summary
            runtime.bind_semantic(semantic,automatic=True)
        return semantic
    except BaseException:semantic.close();raise

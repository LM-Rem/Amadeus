"""Explicit CPU-only, foreground-preemptible semantic maintenance.

Uses the existing native store, #265 disposable projection and #261 single slot.
Only temporary exact source batches cross trusted IPv4 loopback; no model start,
download, background service/provider, real historical authorization or extra LLM.
"""
from __future__ import annotations
from contextlib import contextmanager
from dataclasses import dataclass,field
from http.client import HTTPConnection,HTTPResponse,HTTPException
import json
from threading import RLock
from time import monotonic
from .web_component_multilingual_semantic import (
    PersistentSemanticMemory,MultilingualEmbedding,EmbeddingVersionChanged,_seal,PAGE)
from .web_memory_semantic import EmbeddingUnavailable,_unavailable,_json_object,MAX_RESPONSE,MAX_OPERATION_SECONDS
from .web_compute import _CancellableBody
from .web_memory_component_store import Ref
from .web_amf2_runtime import LocalAccess,LoopbackModel


class MaintenancePaused(ValueError):
    pass


@dataclass(frozen=True,repr=False)
class SemanticMaintenanceConfig:
    """Separate explicit owner startup authorization, even when retrieval is enabled.
    Each idle activation processes a bounded number of incremental batches;
    no autonomous retry/spinning or startup model invocation.
    """
    models:tuple[str,...]
    batch:int=8
    batches_per_idle:int=16

    def __post_init__(self):
        if (type(self.models) is not tuple or not self.models or len(self.models)>4 or len(set(self.models))!=len(self.models)
            or any(type(m) is not str or not m for m in self.models) or
            type(self.batch) is not int or not 1<=self.batch<=8 or
            type(self.batches_per_idle) is not int or not 1<=self.batches_per_idle<=32):
            raise ValueError("explicit_semantic_maintenance_required")


class _CancellableEmbedding(MultilingualEmbedding):
    """Same pinned #265 recipe, with bounded cancel polling at HTTP reads and
    trusted source guard immediately before the actual document POST.
    Closing the local client relinquishes the worker; the trusted daemon's
    internal accelerator/CPU cancellation latency requires separate measurement.
    """
    def __init__(self,backend,cancel,before_post):
        if type(backend) is not MultilingualEmbedding or not backend.cpu or not callable(before_post):
            raise ValueError("cpu_maintenance_required")
        super().__init__(backend.model,backend.digest,backend.dimension,cpu=True,
                         port=backend.port,timeout=backend.timeout)
        if self.recipe!=backend.recipe:raise ValueError("semantic_recipe_changed")
        self.cancel=cancel;self.before_post=before_post;self.posted=False

    def _request(self,path,body=None,*,deadline):
        if self.cancel.is_set():raise MaintenancePaused("cancelled")
        if path=="/api/embed":
            if self.posted:raise MaintenancePaused("duplicate_post")
            self.before_post()
            if self.cancel.is_set():raise MaintenancePaused("cancelled")
            self.posted=True
        remaining=deadline-monotonic()
        if remaining<=0:_unavailable()
        c=HTTPConnection("127.0.0.1",self.port,timeout=min(remaining,self.timeout))
        try:
            if self.cancel.is_set():raise MaintenancePaused("cancelled")
            raw=None if body is None else json.dumps(body,ensure_ascii=False,separators=(",",":")).encode("utf8")
            c.request("GET" if raw is None else "POST",path,body=raw,
                      headers={"Connection":"close","Content-Type":"application/json"})
            with HTTPResponse(_CancellableBody(c.sock,self.cancel,deadline)) as response:
                response.begin()
                if response.status!=200:_unavailable()
                data=response.read(MAX_RESPONSE+1)
            if self.cancel.is_set():raise MaintenancePaused("cancelled")
            if len(data)>MAX_RESPONSE or monotonic()>deadline:_unavailable()
            out=json.loads(data.decode("utf8"),object_pairs_hook=_json_object,parse_constant=lambda _: _unavailable())
            if type(out) is not dict or out.get("error"):_unavailable()
            return out
        except MaintenancePaused:raise
        except (OSError,HTTPException,ValueError,UnicodeError,RecursionError,TypeError):
            if self.cancel.is_set():raise MaintenancePaused("cancelled") from None
            _unavailable()
        finally:c.close()


@dataclass(frozen=True,repr=False)
class _Batch:
    revision:int
    stamp:str
    start:int
    cursor:int
    skipped:int
    refs:tuple[Ref,...]
    texts:tuple[str,...]=field(repr=False)


def native_projection_changed(overlay):
    """Trusted post-native-mutation invalidation, exclusively metadata.
    If the disposable cache cannot be advanced, forbid retrieval and do not
    misreport an already committed native withdrawal as failed/retryable.
    """
    if type(overlay) is not PersistentSemanticMemory:return False
    try:
        with overlay.store._lock,overlay._lock:
            with overlay.store._tx() as (db,m):overlay._sync(db,m)
        return True
    except Exception:
        with overlay._lock:
            overlay.enabled=False
            try:overlay.clear()
            except Exception:pass
        return False


class IdleSemanticMaintenance:
    def __init__(self,overlay,config,runtimes,host):
        from .web_component_idle_summary import IdleSummaryHost
        if (type(overlay) is not PersistentSemanticMemory or not overlay.config.cpu or type(config) is not SemanticMaintenanceConfig
            or type(runtimes) is not dict or not set(config.models)<=set(runtimes) or
            type(host) is not IdleSummaryHost or host.store is not overlay.store or
            any(r.store is not overlay.store or r.semantic is not overlay or r.inference_host is not host for r in runtimes.values())):
            raise ValueError("explicit_cpu_semantic_maintenance_required")
        self.overlay=overlay;self.store=overlay.store;self.config=config;self.host=host;self.runtimes=runtimes
        self._lock=RLock();self._state="waiting";self._batches=0;self._added=0;self._last_added=0;self._anchor=None

    def _status(self,state,added=None):
        with self._lock:
            self._state=state
            if added is not None:self._batches+=1;self._added+=added;self._last_added=added

    def status(self):
        host=self.host.status()
        with self._lock:
            state=self._state
            if state=="queued" and not host["queued"] and not host["running"]:state="paused_cancelled"
            return {"enabled":True,"state":state,"models":self.config.models,
                "batch":self.config.batch,"batches_per_idle":self.config.batches_per_idle,
                "successful_batches":self._batches,"added_since_start":self._added,"last_batch_added":self._last_added}

    def cancel_channel(self,channel):
        with self._lock:anchor=self._anchor
        if anchor is not None and anchor[1]==channel and self.host.cancel_answer(anchor[0]):
            self._status("paused_cancelled")
            return True
        return False

    def native_changed(self):
        # Cancellation signal is immediate; no waiting under native/host locks.
        self.host.cancel()
        ok=native_projection_changed(self.overlay)
        self._status("paused_native_change" if ok else "paused_projection_unavailable")
        return ok

    @contextmanager
    def _guard(self,runtime,access,epoch,cancel):
        # Do not call runtime._verified on normal foreground preemption:
        # that helper intentionally clears semantics on failed access, whereas
        # cancellation of an idle attempt must preserve the approved watermark.
        if cancel.is_set():raise MaintenancePaused("cancelled")
        if type(access) is not LocalAccess or access.channel not in ("web","pc","qq") or access.mode!="normal" or access.route!="pc_local":
            raise MaintenancePaused("permission")
        try:
            with access.guard(),runtime._gate:
                if cancel.is_set():raise MaintenancePaused("cancelled")
                if (not self.overlay.enabled or not runtime._enabled or runtime._epoch!=epoch or
                    runtime.semantic is not self.overlay or runtime.inference_host is not self.host or
                    runtime.backend.model not in self.config.models):
                    raise MaintenancePaused("permission")
                yield
        except MaintenancePaused:raise
        except Exception:
            if cancel.is_set():raise MaintenancePaused("cancelled") from None
            raise MaintenancePaused("permission") from None

    def _weights(self,runtime,weights,cancel):
        if cancel.is_set():raise MaintenancePaused("cancelled")
        try:
            if isinstance(runtime.backend,LoopbackModel):
                okay=weights is not None and runtime.backend.weights()==weights
            else:okay=weights is None and runtime.backend.ready() is True
        except Exception:okay=False
        if not okay:raise MaintenancePaused("weights_changed")

    def _prepare(self,runtime,answer,access,epoch,cancel):
        o=self.overlay;s=self.store
        with self._guard(runtime,access,epoch,cancel),s._lock,o._lock:
            with s._tx() as (db,m):
                s._describe(db,answer)
                mark=o._sync(db,m);n=o.stats()["vectors"];room=o.max_vectors-n
                if room<=0 and mark["cursor"]<mark["last"]:return None,"capacity"
                if mark["cursor"]>=mark["last"]:return None,"partial_skipped" if mark["skipped"] else "complete"
                rows=db.execute("""SELECT e.rowid,c.key,c.kind,r.state,c.held FROM events e LEFT JOIN components c
                    ON c.event=e.id LEFT JOIN refs r ON r.key=c.key WHERE e.rowid>? ORDER BY e.rowid LIMIT ?""",
                    (mark["cursor"],PAGE)).fetchall()
                cursor=mark["cursor"];skip=mark["skipped"];refs=[];texts=[]
                for row in rows:
                    cursor=row[0]
                    if row[2] not in o.indexed_roles or row[3]!="eligible" or row[4] or not row[1]:continue
                    if o._db.execute("SELECT 1 FROM vec WHERE ref=?",(row[1],)).fetchone():continue
                    ref=Ref(*row[1].split("|"));text=s._describe(db,ref).text
                    if not o.backend.fits(text):skip+=1;continue
                    refs.append(ref);texts.append(text)
                    if len(refs)>=min(self.config.batch,room):break
                if cursor<=mark["cursor"]:return None,"complete"
                plan=_Batch(m["revision"],m["stamp"],mark["cursor"],cursor,skip,tuple(refs),tuple(texts))
                return plan,None

    def _check(self,db,m,plan,answer):
        o=self.overlay
        if (m["revision"],m["stamp"])!=(plan.revision,plan.stamp):raise MaintenancePaused("stale")
        mark=o._open()
        if (mark["stamp"],mark["revision"],mark["cursor"])!=(plan.stamp,plan.revision,plan.start):
            raise MaintenancePaused("stale")
        self.store._describe(db,answer)
        for ref,text in zip(plan.refs,plan.texts,strict=True):
            if self.store._describe(db,ref).text!=text:raise MaintenancePaused("stale")
        if o.stats()["vectors"]+len(plan.refs)>o.max_vectors:raise MaintenancePaused("capacity")

    def _batch(self,runtime,answer,access,epoch,weights,cancel):
        o=self.overlay;s=self.store
        self._weights(runtime,weights,cancel)
        plan,reason=self._prepare(runtime,answer,access,epoch,cancel)
        if plan is None:return 0,reason
        def before_post():
            self._weights(runtime,weights,cancel)
            with self._guard(runtime,access,epoch,cancel),s._lock,o._lock:
                with s._tx() as (db,m):self._check(db,m,plan,answer)
        packed=()
        if plan.refs:
            adapter=_CancellableEmbedding(o.backend,cancel,before_post)
            deadline=monotonic()+MAX_OPERATION_SECONDS
            ticket=adapter.ticket(deadline)
            packed=adapter.embed_role(plan.texts,role="document",ticket=ticket,cancel=cancel,deadline=deadline)
            if not adapter.posted:raise MaintenancePaused("transport_guard_missing")
        # No source/authority/overlay mutation lock was held during inference.
        # This exact postcommit gate prevents a late result reviving withdrawn
        # material or advancing a newer writer's cursor.
        self._weights(runtime,weights,cancel)
        with self._guard(runtime,access,epoch,cancel),s._lock,o._lock:
            with s._tx() as (db,m):
                self._check(db,m,plan,answer)
                if cancel.is_set():raise MaintenancePaused("cancelled")
                with o._db:
                    o._db.executemany("INSERT INTO vec VALUES(?,?,?,?,?)",
                        [(r.key,r.kind,v.data,v.norm,_seal(r.key,v.data,v.norm)) for r,v in zip(plan.refs,packed,strict=True)])
                    o._db.execute("UPDATE meta SET cursor=?,skipped=? WHERE one=1",(plan.cursor,plan.skipped))
        return len(plan.refs),None

    def _run(self,runtime,answer,access,epoch,weights,cancel):
        self._status("running")
        try:
            for _ in range(self.config.batches_per_idle):
                if cancel.is_set():raise MaintenancePaused("cancelled")
                added,reason=self._batch(runtime,answer,access,epoch,weights,cancel)
                if reason:
                    self._status("complete" if reason=="complete" else "paused_"+reason)
                    return "empty" if reason=="complete" else "unavailable"
                self._status("running",added)
            st=self.overlay.stats()
            complete=st["last"] is not None and st["cursor"]>=st["last"]
            self._status(("partial_skipped" if st["skippedTooLong"] else "complete") if complete else "paused_batch_budget")
            return "saved"
        except EmbeddingVersionChanged:
            try:self.overlay.clear()
            except Exception:pass
            self._status("paused_weights_changed");return "weights_changed"
        except EmbeddingUnavailable:
            self._status("paused_cancelled" if cancel.is_set() else "paused_local_unavailable")
            return "cancelled" if cancel.is_set() else "unavailable"
        except MaintenancePaused as e:
            state=str(e)
            if state=="permission":
                try:self.overlay.clear()
                except Exception:pass
            self._status("paused_"+state)
            return "cancelled" if state=="cancelled" else "not_saved"
        except Exception:
            self._status("paused_cancelled" if cancel.is_set() else "paused_projection_unavailable")
            return "cancelled" if cancel.is_set() else "not_saved"

    def offer(self,runtime,answer,access,epoch,weights,source_cancel):
        # Host callback is only installed for an explicit operator-selected
        # model; anchor is a real newly committed local assistant source.
        if (runtime.backend.model not in self.config.models or self.runtimes.get(runtime.backend.model) is not runtime or
            type(answer) is not Ref or answer.kind!="assistant" or answer.origin!=self.store.node or source_cancel.is_set()):
            return "off"
        def run(cancel):return self._run(runtime,answer,access,epoch,weights,cancel)
        result=self.host.offer_maintenance(answer,run,source_cancel)
        if result=="queued":
            with self._lock:self._anchor=(answer,access.channel)
            self._status("queued")
        return result


def bind_daily_maintenance(daily,config):
    from .web_component_daily import Daily
    if type(daily) is not Daily or type(config) is not SemanticMaintenanceConfig or daily.sessions or daily.semantic_overlay is None:
        raise ValueError("trusted_semantic_maintenance_required")
    coordinator=IdleSemanticMaintenance(daily.semantic_overlay,config,daily.runs,daily.idle_summary)
    for runtime in daily.runs.values():
        if runtime.backend.model in config.models:runtime.semantic_maintenance=coordinator
    return coordinator

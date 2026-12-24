"""Formal PC-only signed opt-in to the existing source-bound memory runtime.

Uses fixed localhost resident GGUF chat and CPU Qwen embedding. Neither a boot
grant nor a model's output can authorize extra model calls/old-source indexing.
Only the separately signed, OS-pinned memory scope can enable these features.
"""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
from threading import Event,Thread
from contextlib import contextmanager
import os,sqlite3

from . import web_component_formal_activation as a
from . import web_component_formal_dual as dual
from .web_component_operator_binding import need
from .web_amf2_runtime import LoopbackModel
from .web_component_idle_summary import IdleSummaryHost
from .web_component_multilingual_semantic import SemanticConfig,PersistentSemanticMemory
from .web_component_semantic_idle import SemanticMaintenanceConfig,IdleSemanticMaintenance

FMT="amadeus-formal-pc-memory-307-v1"
GRANT="memory-grant-307.json"
MODEL="gemma4:12b-it-q4_K_M"
EMBED="qwen3-embedding:0.6b"
DIMS=1024
FLAGS=("planner","summary","semantic","token_meter")

def raw(p):return b"Amadeus/formal-pc-memory/v1\0"+a._json(p).encode("ascii")
def review(p):return sha256(raw(p)).hexdigest()

def validate_flags(c):
    caps=c["capabilities"];f=caps["memory"]
    need(all(type(v) is bool for v in a._obj(f,FLAGS).values()),"memory307_flags")
    if any(f.values()):
        need(c["node"]=="pc" and caps["llm"]=={"kind":"pc-local","model":MODEL},"memory307_direct_gemma_pc_only")
        # No recognized native tokenizer proof is present in the formal code
        # slot. #268 conservative 4096/384 budget stays active instead.
        need(not f["token_meter"],"memory307_native_tokenizer_not_reviewed")
    return any(f.values())

def shape(p):
    a._obj(p,("format","scope","pair","epoch","owner","boot_binding","config_sha256",
              "model","weights","features","embedding","from_ms","until_ms"))
    need(p["format"]==FMT and p["scope"]=="local-pc-ordinary-source-memory" and p["model"]==MODEL,"memory307_scope")
    for k in ("pair","epoch","owner"):a._uuid(p[k])
    for k in ("boot_binding","config_sha256","weights"):a._hex(p[k])
    need(all(type(v) is bool for v in a._obj(p["features"],FLAGS).values()),"memory307_flags")
    f=p["features"];need(any(f.values()) and not f["token_meter"],"memory307_feature_shape")
    need(type(p["from_ms"]) is int and type(p["until_ms"]) is int and 0<=p["from_ms"]<p["until_ms"],"memory307_window")
    if f["semantic"]:
        e=a._obj(p["embedding"],("model","digest","dimension","cpu","maintenance","source_scope"))
        need(e["model"]==EMBED and type(e["dimension"]) is int and e["dimension"]==DIMS and e["cpu"] is True
             and type(e["maintenance"]) is bool and e["source_scope"]=="ordinary-user-agenda-only","memory307_embedding_scope")
        a._hex(e["digest"])
    else:need(p["embedding"] is None,"memory307_embedding_not_granted")
    return p

def profile_match(profile,p,*,now=None):
    e,g,b=profile.validate();shape(p)
    need((p["pair"],p["epoch"],p["owner"],p["boot_binding"],p["config_sha256"])==
         (e["pair"],e["epoch"],e["roles"]["owner"]["authority"],b,g["config_sha256"]["pc"])
         and g["from_ms"]<=p["from_ms"]<p["until_ms"]<=g["until_ms"],"memory307_boot_binding")
    dual._window(p,dual._now() if now is None else now)
    return e

def verify(gate,profile,cfg,env):
    need(type(gate) is dual.FormalDualGate and type(profile) is dual.FormalDualProfile
         and gate.node=="pc" and validate_flags(cfg.obj),"memory307_formal_pc_required")
    p=shape(deepcopy(a._envelope(env)));e=profile_match(profile,p,now=gate.clock())
    need((p["boot_binding"],p["config_sha256"],p["features"])==
         (gate.binding,cfg.digest,cfg.obj["capabilities"]["memory"]),"memory307_config_binding")
    gate.crypto.verify(e["roles"]["owner"]["key"],raw(p),env["signature"])
    return p

class FormalMemory:
    """Bound only once before sessions, to the existing authorized Daily.

    The signed file is immutable for this process. Removing, replacing, editing
    or letting it expire revokes this optional runtime permanently until a
    separately reviewed restart. A tiny guard monitor does no model work.
    """
    def __init__(self,gate,profile,cfg,model,path,*,read):
        # read callback is the prechecked installed launcher reader, not user input.
        from .web_component_speech import ComponentPresentedLoopbackModel
        need(type(model) in (LoopbackModel,ComponentPresentedLoopbackModel) and model.model==MODEL and callable(read),"memory307_resident_model_only")
        self.gate=gate;self.path=Path(path);self.reader=read;self.model=model
        before,env=read();self.file_sha=before;self.p=verify(gate,profile,cfg,env)
        self.revoked=Event();self.stop=Event();self.daily=None;self.thread=None
        model.bind_reviewed_weights(self.p["weights"])

    def options(self):
        f=self.p["features"]
        return {"memory_planner_models":(MODEL,) if f["planner"] else (),
                "memory_summary_models":(MODEL,) if f["summary"] else ()}

    def check(self):
        if not self.revoked.is_set():
            try:
                dual._window(self.p,self.gate.clock())
                current,_=self.reader()
                need(current==self.file_sha,"memory307_grant_changed")
            except (ValueError,OSError,TypeError,KeyError):
                self.revoked.set()
        need(not self.revoked.is_set(),"memory307_permission_revoked")

    def cancel(self):
        # Signal first without waiting for the HTTP request's authorization
        # gate (semantic query scans may still be in that guard). The snapshot
        # only contains owned cancellation events, never source text. A new
        # lane admitted after this snapshot also sees the sticky revoked flag.
        if self.daily is None:return
        if self.daily.idle_summary is not None:self.daily.idle_summary.cancel()
        for lane in self.daily.sessions.copy().values():
            event=lane.get("pending")
            if event is not None:event.set()
        overlay=self.daily.semantic_overlay
        if overlay is not None:
            try:overlay.clear()
            except (ValueError,OSError,sqlite3.Error):pass

    def _watch(self):
        while not self.stop.wait(.25):
            try:self.check()
            except ValueError:
                self.cancel()
                return

    def bind(self,daily):
        from .web_component_operator_entry import AuthorizedDaily
        need(type(daily) is AuthorizedDaily and daily.admission is self.gate and daily.store is self.gate.store
             and daily.run.backend is self.model and not daily.sessions and self.daily is None,"memory307_daily_binding")
        self.check()
        if daily.idle_summary is None:daily.idle_summary=IdleSummaryHost(daily.store)
        for r in daily.runs.values():r.inference_host=daily.idle_summary
        e=self.p["embedding"]
        if e is not None:
            # The original convenience binder accepts exact Daily; this formal
            # AuthorizedDaily reuses its very same implementation objects, with
            # its stronger authorization guard rather than bypassing that guard.
            from .web_component_persistent_host import WitnessBoundStore
            need(type(daily.store) is WitnessBoundStore and daily.index.store is daily.store
                 and daily.semantic_overlay is None,"memory307_store_binding")
            cfg=SemanticConfig(EMBED,e["digest"],DIMS,enabled=True,cpu=True,roles=("user","agenda"))
            mem=PersistentSemanticMemory(daily.store.path.parent/"semantic-int8.db",daily.store,daily.index,cfg,allow_create=True)
            daily.semantic_overlay=mem
            for runtime in daily.runs.values():runtime.bind_semantic(mem,automatic=True)
            if e["maintenance"]:
                daily.semantic_maintenance=IdleSemanticMaintenance(mem,SemanticMaintenanceConfig((MODEL,),batch=8,batches_per_idle=16),
                                                                  daily.runs,daily.idle_summary)
                for runtime in daily.runs.values():runtime.semantic_maintenance=daily.semantic_maintenance
            daily.store.bind_semantic_projection(mem,daily.semantic_maintenance)
        self.daily=daily
        self.thread=Thread(target=self._watch,name="formal-memory-permission",daemon=True);self.thread.start()

    def close(self):
        self.stop.set()
        if self.thread is not None:self.thread.join()

def installed(gate,profile,cfg,model):
    from tools import component_control_boot282 as boot
    if not validate_flags(cfg.obj):return None
    path=boot.strict(boot._root()/GRANT);boot.admin_owned(path)
    def read():
        data=boot.read(boot.strict(path),65536)
        return sha256(data).hexdigest(),boot.json_bytes(data)
    return FormalMemory(gate,profile,cfg,model,path,read=read)

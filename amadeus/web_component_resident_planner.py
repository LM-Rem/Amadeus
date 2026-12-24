"""Opt-in planner for an exact trusted, directly resident LoopbackModel.

No model start/load/download/discovery across arbitrary providers or remote
fallback. Default model map is empty. Current utterance only, with fresh exact
GGUF identity proof before and after the fixed-loopback request.
"""
import re
from threading import RLock

from . import web_memory_plan as protocol
from .web_amf2_planner import AMF2LocalPlanner
from .web_amf2_runtime import LoopbackModel
from .web_pc_bridge import LocalPCExecutor
from .web_replica_dialogue import LocalDialogueBackend
from .web_memory_window import TokenBudget,CONTEXT_LIMIT


class ResidentPlannerExecutor(LocalPCExecutor):
    """Implements the existing AMF2LocalPlanner's trusted executor contract.

    Intentionally not the legacy bridge memory_plan route: the latter lacks
    the exact digest/instance work-claim contract used by new history jobs.
    """
    def __init__(self,backend):
        from .web_component_speech import ComponentPresentedLoopbackModel
        if (type(backend) not in (LoopbackModel,ComponentPresentedLoopbackModel)
                or type(backend._backend) is not LocalDialogueBackend):
            raise ValueError("direct_resident_planner_only")
        self.backend=backend
        self.model=backend.model
        self._lock=RLock()
        self._observed=None

    def _ticket(self):
        digest=self.backend.weights()
        return digest if type(digest) is str and re.fullmatch("[0-9a-f]{64}",digest) else None

    def catalog(self):
        with self._lock:
            ticket=self._ticket()
            self._observed=ticket
            names=[self.model] if ticket else []
            return {"online":bool(ticket),"node_name":("resident:"+ticket if ticket else ""),
                    "memory_plan_ready":bool(ticket),"llm_models":names,"memory_plan_models":names}

    def run_memory_plan(self,model,prompt,cancel):
        fallback=protocol.empty()
        if (model!=self.model or cancel.is_set() or not protocol.valid_prompt(prompt)):
            return fallback
        messages=[{"role":"system","content":protocol.SYSTEM},{"role":"user","content":prompt}]
        budget=TokenBudget(self.model,context_limit=CONTEXT_LIMIT,output_reserve=384)
        if budget.headroom(messages)<0:return fallback
        with self._lock:
            ticket=self._observed
            if ticket is None or self._ticket()!=ticket or cancel.is_set():return fallback
            try:
                # This uses the already fixed resident backend's literal loopback
                # /api/chat implementation and bounded response parser, not a URL
                # received from the user or from a model.
                doc=self.backend._backend._call("/api/chat",{"model":model,"stream":False,
                        "think":False,"format":"json","messages":messages,
                        "options":{"num_ctx":CONTEXT_LIMIT,"num_predict":200}},cancel=cancel)
            except (ValueError,OSError,TimeoutError):return fallback
            if self._ticket()!=ticket or cancel.is_set():return fallback
            if (type(doc) is not dict or doc.get("model")!=model or doc.get("done") is not True
                    or doc.get("done_reason","stop")!="stop" or doc.get("error")):return fallback
            msg=doc.get("message")
            if (type(msg) is not dict or msg.get("role")!="assistant" or msg.get("tool_calls")
                    or type(msg.get("content")) is not str or len(msg["content"])>4096):return fallback
            try:return protocol.parse_plan(protocol.strict_json(msg["content"]),prompt)
            except (ValueError,RecursionError):return fallback


def resident_memory_planner(backend,*,enabled=False):
    """Trusted host constructs at most one planner per selected direct local model."""
    if type(enabled) is not bool:raise ValueError("invalid_planner_setting")
    return AMF2LocalPlanner(ResidentPlannerExecutor(backend),backend.model,enabled=enabled)


def resident_memory_planners(backends,*,enabled_models=()):
    """Explicit model-name allowlist from host configuration; no HTTP selection.

    Unlisted models have no secondary planner at all. A bridge model cannot
    silently obtain permission by using the name of a direct resident model.
    """
    if (type(backends) not in (tuple,list) or type(enabled_models) not in (tuple,list)
            or len(enabled_models)>16 or any(type(n) is not str for n in enabled_models)
            or len(set(enabled_models))!=len(enabled_models)):
        raise ValueError("invalid_resident_planner_models")
    models={getattr(b,"model",None):b for b in backends}
    if len(models)!=len(backends) or not set(enabled_models)<=models.keys():
        raise ValueError("invalid_resident_planner_models")
    return {m:resident_memory_planner(models[m],enabled=True) for m in enabled_models}

"""Optional same-resident extractive compression of actual departed windows.

The default has no secondary model call. No service starts or cloud route.
Only trusted runtime calls after a successful native ordinary commit; one
bounded attempt, outside the store/host gate, and a source/route recheck
inside those gates before persisting source positions.
"""
from threading import Lock
from time import monotonic

from .web_component_lifetime import ComponentLifetime
from .web_component_summary_plan import ComponentSummaryPlanner,SCHEMA,STREAMS
from .web_component_resident_planner import ResidentPlannerExecutor
from .web_memory_component_store import ComponentStore,Ref
from .web_memory_agent import _permit
from .web_memory_window import TokenBudget,CONTEXT_LIMIT

_COOLDOWN=15.
_TIMEOUT=12.
_WORK_MS=14*86400*1000
_MAX_INPUT=2800
_MAX_OUTPUT=256


class _Deadline:
    def __init__(self,cancel,clock):
        self.cancel,self.clock=cancel,clock
        self.end=clock()+_TIMEOUT

    def is_set(self):
        return self.cancel.is_set() or self.clock()>=self.end


class ComponentSummaryOrchestrator:
    """Exact trusted resident adapter; normal mode and actual departure proof only."""
    def __init__(self,store,backend,*,clock=monotonic):
        if not isinstance(store,ComponentStore):raise ValueError("component_store_required")
        # Reuse exactly the same allowed backend family and live GGUF ticket
        # as the resident query planner. No legacy bridge or arbitrary subclass.
        self.executor=ResidentPlannerExecutor(backend)
        self.store,self.backend,self.model=store,backend,backend.model
        self.planner=ComponentSummaryPlanner(store,clock=clock)
        self._clock=clock;self._slot=Lock();self._last={};self._last_call=None

    def clear(self):
        self.planner.clear()

    def after_commit(self,lifetime,answer,*,stream,weights,guard,allowed,cancel,private=False,route="pc_local"):
        """Return aggregate status and optional Ref; never propagate optional errors.

        Caller retains its single-turn slot, but guard must be released during
        local inference. No caller/model-provided history is accepted here.
        """
        if (private or route!="pc_local" or stream not in STREAMS or
                not isinstance(lifetime,ComponentLifetime) or lifetime.store is not self.store or
                type(answer) is not Ref or answer.kind!="assistant" or answer.origin!=self.store.node or
                not callable(guard) or not callable(allowed) or cancel.is_set()):
            return "unavailable",None
        if not self._slot.acquire(False):return "busy",None
        plan=None
        try:
            now=self._clock()
            if self._last.get(stream)==answer:return "already_attempted",None
            if self._last_call is not None and now-self._last_call<_COOLDOWN:return "cooldown",None
            # Reserve the true fixed context on wire; use a deliberately smaller
            # input budget for optional work, source bodies kept whole.
            budget=TokenBudget(self.model,context_limit=_MAX_INPUT+_MAX_OUTPUT,output_reserve=_MAX_OUTPUT)
            with guard(),self.store._lock:
                _permit(allowed,False)
                plan=self.planner.prepare_departures(lifetime,answer,stream=stream,budget=budget,allowed=allowed)
            if plan is None:return "no_departure",None
            ticket=self.executor._ticket()
            if ticket is None or weights!=ticket or cancel.is_set():return "weights_changed",None
            with guard(),self.store._lock:
                messages=self.planner.model_input(plan,allowed=allowed)
            deadline=_Deadline(cancel,self._clock)
            if deadline.is_set():return "cancelled",None
            # Room is released while the same fixed loopback model is queried.
            # No retries; no additional provider. 15-second inter-call spacing
            # is measured independently of actual model workload.
            self._last[stream]=answer;self._last_call=self._clock()
            doc=self.backend._backend._call("/api/chat",{"model":self.model,"stream":False,
                "think":False,"format":"json","messages":list(messages),
                "options":{"num_ctx":CONTEXT_LIMIT,"num_predict":_MAX_OUTPUT}},cancel=deadline)
            if deadline.is_set():return "cancelled",None
            if self.executor._ticket()!=ticket:return "weights_changed",None
            if (type(doc) is not dict or doc.get("model")!=self.model or doc.get("done") is not True
                    or doc.get("done_reason","stop")!="stop" or doc.get("error")):
                return "invalid_output",None
            msg=doc.get("message")
            if (type(msg) is not dict or msg.get("role")!="assistant" or msg.get("tool_calls") or
                    type(msg.get("content")) is not str or len(msg["content"])>6000):
                return "invalid_output",None
            with guard(),self.store._lock:
                if deadline.is_set():return "cancelled",None
                ref=self.planner.finish(plan,msg["content"],allowed=allowed)
            return ("saved" if ref is not None else "empty"),ref
        except Exception:
            # Commit of the user's ordinary turn is already final. Optional
            # compression can always be skipped without its text or error details.
            return "not_saved",None
        finally:
            if plan is not None:self.planner.clear()
            self._slot.release()


def resident_summary_planners(store,backends,*,enabled_models=()):
    """Trusted per-backend enablement, never from an HTTP input or fixture."""
    if (type(backends) not in (tuple,list) or type(enabled_models) not in (tuple,list)
            or len(enabled_models)>16 or any(type(n) is not str for n in enabled_models) or
            len(set(enabled_models))!=len(enabled_models)):
        raise ValueError("invalid_resident_summary_models")
    by={getattr(b,"model",None):b for b in backends}
    if len(by)!=len(backends) or not set(enabled_models)<=by.keys():
        raise ValueError("invalid_resident_summary_models")
    return {name:ComponentSummaryOrchestrator(store,by[name]) for name in enabled_models}


def recent_summary_refs(store,lifetime,*,stream,allowed,exclude=(),limit=3):
    """Revalidate bounded recent actual-departure summaries for the same stream.

    Work horizon is 14 days, not deletion or loss of original raw RAG evidence.
    No summary is an independent fact; same budget/Ref admission is done by
    the runtime, not this selector.
    """
    if (not isinstance(store,ComponentStore) or not isinstance(lifetime,ComponentLifetime) or
            lifetime.store is not store or stream not in STREAMS or type(limit) is not int or
            not 1<=limit<=3 or type(exclude) not in (tuple,list,set) or any(type(r) is not Ref for r in exclude)):
        raise ValueError("invalid_work_summary_selector")
    _permit(allowed,False)
    with store._lock:
        now=lifetime.clock()
        if type(now) is not int or now<0:raise ValueError("invalid_lifetime_clock")
        seen=set(exclude)
        # Avoid automatically bringing back a raw turn admitted in the latest
        # actual window, or duplicating another already-selected source.
        receipts,_=lifetime._metadata("summary","window",stream=stream,node=store.node,limit=1)
        if receipts:
            _,pairs=lifetime._window(receipts[0],stream)
            seen.update(r for pair in pairs for r in pair)
        with store._tx() as (db,m):
            revision=m["revision"]
            rows=db.execute("""SELECT c.key FROM components c JOIN refs r ON r.key=c.key
                JOIN events e ON e.id=c.event WHERE c.kind='summary' AND r.state='eligible'
                AND c.held=0 AND c.recorded_ms BETWEEN ? AND ?
                AND (CASE WHEN json_valid(e.body) THEN json_extract(e.body,'$.schema') END)=?
                AND (CASE WHEN json_valid(e.body) THEN json_extract(e.body,'$.stream') END)=?
                ORDER BY c.recorded_ms DESC,c.origin DESC,c.seq DESC LIMIT 24""",
                (max(0,now-_WORK_MS),now,SCHEMA,stream)).fetchall()
        reader=ComponentSummaryPlanner(store);selected=[]
        for row in rows:
            _permit(allowed,False)
            r=Ref(*row[0].split("|"))
            try:packet=reader.render(r,allowed=allowed)
            except (ValueError,TypeError,KeyError,RecursionError):continue
            sources=packet["refs"][1:1+len(packet["lines"])]
            if (packet["revision"]!=revision or packet["stream"]!=stream or
                    not packet["actual_departure"] or set(sources)&seen):continue
            seen.update(sources);selected.append(r)
            if len(selected)>=limit:break
        _permit(allowed,False)
        return tuple(selected)

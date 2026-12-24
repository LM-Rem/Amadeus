"""Optional single-turn local memory planning. No model/provider is started by this module.

The upstream host must use an authenticated ordinary job ID for session, union all exact
input versions into its frozen request, and drop the evidence if it cannot preserve them.
After successful authoritative commit, finalize with that job's actual operation only.
"""
from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, replace
from hashlib import sha256
import json
import secrets
from threading import Lock
import time

from .web_memory_agent import MemoryAgentStore, _authority, _verified
from .web_memory_plan import local_model, parse_plan, valid_prompt
from .web_memory_rag import LocalMemoryRAG
from .web_store import _uuid

_TTL=180.0
_MAX_PENDING=64
_CHAR_BUDGET=640
_BYTE_BUDGET=1600


def _hash(text):
    return sha256(text.encode("utf-8")).digest()


def _permit(allowed,private,cancel):
    try:
        a=allowed() if callable(allowed) else allowed
        p=private() if callable(private) else private
        return a is True and p is False and cancel.is_set() is False
    except Exception:
        return False


def _plain(s,limit):
    return type(s) is str and 0<len(s)<=limit and s==s.strip() and s.isprintable()


def _validate(result,prompt):
    # Enforce the identical, independently parsed #197 schema even for an injected planner.
    cleaned=parse_plan(result,prompt)
    r=cleaned["remember"]
    rem=(r["category"],prompt.index(r["quote"]),len(r["quote"])) if r else None
    return tuple(cleaned["queries"]),rem


@dataclass(frozen=True,repr=False)
class MemoryPlan:
    """Opaque process-local reference. Not a grant or a web-facing identifier."""
    _token:str


@dataclass(frozen=True,repr=False)
class _Saved:
    session:bytes
    prompt:bytes
    cancel:object
    original_allow:object
    original_private:object
    route:tuple
    identity:str
    head:int
    deadline:float
    report:object
    remember:tuple|None


class LocalMemoryFlow:
    def __init__(self,server,store,*,enabled=False,clock=time.monotonic):
        self._server,self._store,self._enabled=server,store,enabled is True
        self._rag=LocalMemoryRAG(store.pair) if isinstance(store,MemoryAgentStore) else None
        self._clock=clock
        self._lock,self._busy=Lock(),Lock()
        self._epoch=0
        self._seen,self._saved=OrderedDict(),OrderedDict()

    def clear(self):
        """Logout/private/revoke: invalidate handles AND ignore an in-flight planner's result."""
        with self._lock:
            self._epoch+=1
            self._saved.clear()
            # Keep short-lived consumed job markers to avoid retry after toggling the lane.
            if self._rag is not None:self._rag.clear()

    def _prune(self):
        now=self._clock()
        for key,item in tuple(self._saved.items()):
            if item.deadline<=now: self._saved.pop(key,None)
        for key,until in tuple(self._seen.items()):
            if until<=now:self._seen.pop(key,None)

    def _route(self,allowed,private,cancel_event):
        if self._rag is None or not self._enabled or not _permit(allowed,private,cancel_event):
            return None
        try:
            cfg=self._server.live_settings.get()["llm"]
            model=cfg.get("model")
            if cfg.get("provider")!="pc_local" or not local_model(model):
                return None
            # Like ordinary local generation, use the in-process PC executor if explicitly mounted.
            executor=getattr(getattr(self._server,"live_text",None),"_local_pc_executor",None)
            if executor is None: executor=self._server.pc_bridge
            cat=executor.catalog()
            if (cat.get("online") is not True or cat.get("memory_plan_ready") is not True
                    or type(cat.get("llm_models")) not in (list,tuple) or model not in cat["llm_models"]
                    or type(cat.get("memory_plan_models")) not in (list,tuple)
                    or model not in cat["memory_plan_models"]
                    or not callable(getattr(executor,"run_memory_plan",None))):
                return None
            return executor,model,cat.get("node_name")
        except Exception:
            return None

    def prepare(self,prompt,cancel_event,*,allowed,private=False,session="ordinary"):
        """At most one in-flight planner per flow, one attempt per host job; no wait/retry."""
        try:
            if not valid_prompt(prompt) or not _plain(session,192):
                return None
            route=self._route(allowed,private,cancel_event)
            if route is None:return None
            s_key,p_key=_hash(session),_hash(prompt)
            # Integration supplies a unique immutable host job for session. For the optional
            # single-process default, repeated identical text on the same event is conservative.
            key=(s_key,p_key,id(cancel_event)) if session=="ordinary" else s_key
            now=self._clock()
            with self._lock:
                self._prune()
                if key in self._seen or len(self._seen)>=_MAX_PENDING:return None
                self._seen[key]=now+_TTL
                epoch=self._epoch
            if not self._busy.acquire(blocking=False):return None
            try:
                def start(db,meta):
                    with self._store._side(meta):
                        return meta["identity"],meta["head"]
                identity,head=_verified(self._store.pair,start)
                if self._route(allowed,private,cancel_event)!=route:return None
                with self._lock:
                    if epoch!=self._epoch:return None
                qs,rem=_validate(route[0].run_memory_plan(route[1],prompt,cancel_event),prompt)
                if self._route(allowed,private,cancel_event)!=route or not (qs or rem):return None
                report=None
                if qs:
                    r=self._rag.search(list(qs),mode="normal",limit=3,char_budget=_CHAR_BUDGET)
                    # Drop human-readable history quotes before retaining the opaque RAG receipt.
                    report=replace(r,hits=(),cursor=None)
                if self._route(allowed,private,cancel_event)!=route:return None
                with self._lock:
                    if epoch!=self._epoch or self._clock()>=now+_TTL:return None
                    token=secrets.token_hex(16)
                    self._saved[token]=_Saved(s_key,p_key,cancel_event,allowed,private,route,identity,head,
                                              now+_TTL,report,rem)
                    return MemoryPlan(token)
            finally:
                self._busy.release()
        except Exception:
            return None

    def _item(self,plan,prompt,cancel,allowed,private,session,*,consume):
        if type(plan) is not MemoryPlan or not valid_prompt(prompt) or not _plain(session,192):
            return None
        with self._lock:
            self._prune()
            item=self._saved.get(plan._token)
            if (item is None or item.prompt!=_hash(prompt) or item.session!=_hash(session)
                    or item.cancel is not cancel):return None
            if consume:self._saved.pop(plan._token,None)
            epoch=self._epoch
        if not self._permitted(item,epoch,cancel,allowed,private): return None
        return item,epoch

    def _permitted(self,item,epoch,cancel,allowed,private):
        if (self._clock()>=item.deadline or not _permit(item.original_allow,item.original_private,cancel)
                or self._route(allowed,private,cancel)!=item.route):
            return False
        with self._lock:
            return self._epoch==epoch

    def evidence(self,plan,*,prompt,cancel_event,allowed,private=False,session="ordinary"):
        """Fresh agenda text and exact input_versions from the SAME verified RAG snapshot."""
        try:
            found=self._item(plan,prompt,cancel_event,allowed,private,session,consume=False)
            if found is None:return None
            item,epoch=found
            if item.report is None:return None
            result=self._rag.generation_context(item.report,mode="normal",byte_budget=_BYTE_BUDGET)
            if (not result.text or not result.input_versions or len(result.input_versions)>3
                    or not self._permitted(item,epoch,cancel_event,allowed,private)):return None
            return result
        except Exception:
            return None

    def finalize(self,plan,op,*,prompt,cancel_event,allowed,private=False,session="ordinary"):
        """Once, following a successful ordinary commit; never changes the business ledger."""
        try:
            op=_uuid(op,"invalid_current_turn")
            found=self._item(plan,prompt,cancel_event,allowed,private,session,consume=True)
            if found is None:return None
            item,epoch=found
            if item.remember is None:return None
            def grant():
                return self._permitted(item,epoch,cancel_event,allowed,private)
            def actual(db,meta):
                if meta["identity"]!=item.identity:return False
                t=_authority(db,op,latest_only=True)
                if (t is None or t["origin"]!=self._store.pair.store.node
                        or t["user_text"]!=prompt):return False
                row=db.execute("SELECT seq FROM events WHERE node=? AND op_id=? AND action='chat'",
                               (t["origin"],op)).fetchone()
                return row is not None and row["seq"]>item.head
            if not _verified(self._store.pair,actual) or not grant():return None
            category,start,length=item.remember
            turn=self._store.begin(op,allowed=grant,private=False)
            return turn.step(json.dumps({"action":"remember","category":category,
                                         "quote":prompt[start:start+length]},ensure_ascii=False))
        except Exception:
            return None


"""Isolated ordinary current-only cloud reply on the existing QQ daily grant.

No token, network implementation, history retrieval, model selection, new ledger,
planner, image, private mode, or fallback from local execution. Trusted host
must choose QQ explicit cloud or independently verified offline PC before call.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
from threading import Event,Lock,RLock
from .qq_cloud_budget import DailyQQCloudBudget,_owner_digest,_valid_route
from .web_memory_component_store import ComponentStore
from .web_component_capacity_gate import ComponentCapacityGate
from .web_store import _text,_uuid
from .web_dashscope_text import _ROLE
from .web_cloud_text import _GUIDE,_PAIR
from . import web_qwen38_text
from .local import decode_pair
from .web_voice import prepare as aligned

PROMPT=_ROLE+_GUIDE+_PAIR
_MAX=128
_MAX_BYTES=4096

def _err(code):raise ValueError(code)
def _unique(pairs):
    d={}
    for k,v in pairs:
        if k in d:_err("cloud_invalid_reply")
        d[k]=v
    return d
def _parse(raw):
    try:return json.loads(raw,object_pairs_hook=_unique,parse_constant=lambda x:_err("cloud_invalid_reply"))
    except (ValueError,UnicodeError,TypeError,RecursionError):_err("cloud_invalid_reply")

def _request(model,host,path,words):
    """Pure existing fixed current-text protocol. No caller-provided messages."""
    if not _valid_route(model,host,path):_err("cloud_route_mismatch")
    if not words.isprintable() or len((PROMPT+words).encode("utf8"))>_MAX_BYTES:_err("invalid_cloud_current_text")
    if model=="qwen3.8-flash":
        # Honor a preexisting explicitly model-bound grant, never substitute this
        # model for qwen-flash. Reuse the strict successor wire contract.
        work=host.removesuffix(".cn-beijing.maas.aliyuncs.com")
        req=web_qwen38_text.prepare(workspace=work,model=model,region=web_qwen38_text.REGION,
                  current_text=words,consent=web_qwen38_text.CONSENT)
        if req.host!=host:_err("cloud_route_mismatch")
        return req.body
    if model!="qwen-flash":_err("cloud_route_mismatch")
    data={"model":model,"stream":False,"enable_thinking":False,"enable_search":False,
          "response_format":{"type":"json_object"},"n":1,"max_tokens":_MAX,
          "messages":[{"role":"system","content":PROMPT},{"role":"user","content":words}]}
    return json.dumps(data,ensure_ascii=False,separators=(",",":"),allow_nan=False).encode("utf8")

def _decode(model,raw):
    if model=="qwen3.8-flash":
        try:return web_qwen38_text.decode(raw).answer
        except (ValueError,UnicodeError,TypeError):_err("cloud_invalid_reply")
    if model!="qwen-flash" or type(raw) is not bytes or not 0<len(raw)<=65536:_err("cloud_invalid_reply")
    try:r=_parse(raw.decode("utf8","strict"))
    except (ValueError,UnicodeError):_err("cloud_invalid_reply")
    if (type(r) is not dict or r.get("model")!=model or "error" in r or r.get("object","chat.completion")!="chat.completion"
        or type(r.get("choices")) is not list or len(r["choices"])!=1):_err("cloud_invalid_reply")
    c=r["choices"][0]
    if type(c) is not dict or c.get("finish_reason")!="stop" or type(c.get("index",0)) is not int or c.get("index",0)!=0:_err("cloud_invalid_reply")
    m=c.get("message")
    if (type(m) is not dict or m.get("role")!="assistant" or type(m.get("content")) is not str
        or any(m.get(k) for k in ("audio","images","tool_calls","function_call","refusal","reasoning","reasoning_content"))):_err("cloud_invalid_reply")
    content=_parse(m["content"])
    if type(content) is not dict or set(content)!={"ja","zh"} or any(type(v) is not str for v in content.values()):_err("cloud_invalid_reply")
    try:answer=decode_pair(m["content"],ordinary_text=True);aligned(answer)
    except (ValueError,RuntimeError,TypeError):_err("cloud_invalid_reply")
    return answer

@dataclass(frozen=True,repr=False)
class CloudCurrentAccess:
    """Only the trusted host constructs this, once it knows actual QQ owner
    and mode. permission_stamp(owner) returns a stable opaque epoch or None.
    guard() serializes with ordinary authorizations, route and privacy changes.
    pc_online() returns authoritative True/False; None/unknown is NOT offline.
    """
    owner:str
    channel:str
    reason:str
    guard:object
    permission_stamp:object
    pc_online:object=None
    mode:str="normal"

class ComponentCloudCurrent:
    def __init__(self,store,budget,*,owner_id,provider,enabled=False):
        if (not isinstance(store,ComponentStore) or not isinstance(budget,DailyQQCloudBudget)
            or budget._owner!=_owner_digest(owner_id) or not callable(provider)
            or type(enabled) is not bool):_err("component_cloud_existing_grant_required")
        self.store=store;self.budget=budget;self.owner=owner_id;self.provider=provider
        self.capacity=ComponentCapacityGate(store)
        self._enabled=enabled;self._gate=RLock();self._slot=Lock();self._epoch=0;self._active=None

    def invalidate(self,*,disable=False):
        if type(disable) is not bool:_err("invalid_cloud_setting")
        with self._gate:
            self._epoch+=1
            if disable:self._enabled=False
            if self._active is not None:self._active.set()

    def configure(self,enabled):
        if type(enabled) is not bool:_err("invalid_cloud_setting")
        with self._gate:
            if self._enabled!=enabled:self.invalidate(disable=not enabled);self._enabled=enabled

    @contextmanager
    def _authorized(self,access,event,expected=None):
        # The existing daily authorization is specifically QQ. Never borrow it
        # for Web/Pocket/private, or accept its identity from current model text.
        if (type(access) is not CloudCurrentAccess or access.owner!=self.owner or access.channel!="qq" or access.mode!="normal"
            or access.reason not in ("explicit","pc_offline") or not callable(access.guard)
            or not callable(access.permission_stamp)):_err("cloud_current_qq_only")
        with access.guard(),self._gate:
            if not self._enabled or event.is_set():_err("cloud_current_disabled")
            stamp=access.permission_stamp(self.owner)
            if (type(stamp) not in (str,int) or type(stamp) is str and (not stamp or len(stamp)>128)
                    or type(stamp) is int and stamp<0):_err("cloud_not_authorized")
            if access.reason=="pc_offline":
                # 'Unknown', exception, online, local error/timeout never authorizes fallback.
                try:offline=callable(access.pc_online) and access.pc_online() is False
                except Exception:offline=False
                if not offline:_err("cloud_offline_unproven")
            fence=(self._epoch,stamp)
            if expected is not None and fence!=expected:_err("cloud_not_authorized")
            yield fence

    def _policy(self):
        state=self.budget.status()
        if state["enabled"] is not True:_err("cloud_not_authorized")
        route=(state["model"],state["host"],state["path"])
        if not _valid_route(*route):_err("cloud_route_mismatch")
        return state,route

    def _reserved(self,op,day):
        # Verify after debit and before dispatch/commit that its exact durable
        # request slot remains present in the existing ledger. No second debit.
        key=sha256(b"amadeus:qq-cloud-request:v1:"+("reply:"+op).encode("ascii")).digest()
        with self.budget._tx() as (db,rule):
            r=db.execute("SELECT day,slot FROM spent WHERE id=?",(key,)).fetchone()
            if not rule[5] or not r or r[0]!=day:_err("cloud_lost_reservation")

    def _fresh(self,op,revision=None):
        with self.store._tx() as (db,m):
            if (db.execute("SELECT 1 FROM components WHERE op=? LIMIT 1",(op,)).fetchone()
                    or db.execute("SELECT 1 FROM dead WHERE op=? LIMIT 1",(op,)).fetchone()):
                _err("component_op_used")
            if revision is not None and m["revision"]!=revision:_err("stale_component_context")

    def generate(self,access,*,op_id,prompt,cancel=None):
        """Single trusted host call; provider(host,path,body,cancel,before_post)
        must verify before_post immediately at its actual POST boundary.
        The supplied provider is an offline fake in this candidate; no credential
        or network driver is shipped. The legacy daily debit commits first.
        """
        op=_uuid(op_id,"invalid_op_id");words=_text(prompt,2000,"text",multiline=True)
        event=cancel or Event()
        if not self._slot.acquire(False):_err("component_cloud_busy")
        snap=None
        try:
            with self._authorized(access,event) as stamp:
                self._active=event
                state,route=self._policy()
                body=_request(*route,words)
                with self.store._lock:
                    self._fresh(op)
                    self.capacity.preflight(allowed=True,edges=1)
                    # No history, source reads, recent window, persona database, planner,
                    # memory proposal or agenda. Empty declared source set yields the
                    # native assistant dependency on current user only after append.
                    snap=self.store.freeze([],mode="normal")
            def check():
                with self._authorized(access,event,stamp):
                    policy,current=self._policy()
                    if current!=route or policy["day"]!=state["day"]:_err("cloud_route_changed")
                    self._reserved(op,state["day"])
                    with self.store._lock:
                        self.capacity.preflight(allowed=True,edges=1)
                        self._fresh(op,snap.revision)
            # Use the exact existing reply:op key, including across older protocol.
            with self._authorized(access,event,stamp):
                policy,current=self._policy()
                if current!=route or policy["day"]!=state["day"]:_err("cloud_route_changed")
                with self.store._lock:
                    self.capacity.preflight(allowed=True,edges=1)
                    self._fresh(op,snap.revision)
                self.budget.debit("reply:"+op,*route)
            # Mandatory post-debit latest permission check; no refund if lost.
            check()
            checked=[False];boundary=Lock()
            def before_post():
                with boundary:
                    if checked[0]:_err("cloud_duplicate_transport")
                    check();checked[0]=True
            # Provider callback has no history object or credentials in this module.
            # Must call the guard exactly once at POST. A timeout/unknown response
            # consumes the stable old budget key and cannot generate again.
            raw=self.provider(route[1],route[2],body,event,before_post)
            if not checked[0]:_err("cloud_transport_guard_missing")
            answer=_decode(route[0],raw)
            with self._authorized(access,event,stamp),self.store._lock:
                policy,current=self._policy()
                if current!=route or policy["day"]!=state["day"]:_err("cloud_route_changed")
                self._reserved(op,state["day"])
                with self.capacity.commit(allowed=True,events=2,refs=2,edges=1):
                    self._fresh(op,snap.revision)
                    u,a=self.store.append_turn(op,words,answer,context=snap,mode="normal");snap=None
                # Never infer memory/review grants from this untrusted cloud result.
                return {"user":u,"answer":a,"route":"cloud_current_only","history":0}
        finally:
            with self._gate:
                if snap is not None:
                    with self.store._lock:self.store._tickets.pop(snap.ticket,None)
                self._active=None
            self._slot.release()

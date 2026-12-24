"""Explicit owner-only administration mount for the existing loopback HTTPS service."""
from contextlib import contextmanager
from dataclasses import replace
import hmac
from hashlib import sha256
from pathlib import Path
import sqlite3
import ssl
import time
from threading import RLock
from .qq_catalog_admin import _load as _private_load, _save as _private_save

from . import web, web_admin, web_live_context as context
from .web_admin_persona import PersonaAdmin, apply_instructions
from .web_admin_stickers import StickerAdmin
from .web_memory_rag import LocalMemoryRAG
from .web_memory_agent import MemoryAgentStore

PERSONA="/api/admin/persona"
STICKERS="/api/admin/stickers"
RAG="/api/admin/memory/rag"
PROPOSALS="/api/admin/memory/proposals"
UNLOCK="/api/admin/unlock"
PLANNER="/api/admin/memory/planner"
_PATHS=web_admin.MEMORY_PATHS|{PERSONA,STICKERS,RAG,PROPOSALS,UNLOCK,PLANNER}
_TTL=600

def _problem(code,status=400):
    raise web._Problem(status,code)

def _exact(data,keys):
    if set(data)!=set(keys):
        _problem("invalid_admin_payload")

def _write(path,data):
    if path in web_admin.MEMORY_PATHS:
        return path.endswith(("/edit","/delete"))
    return ((path==PERSONA and data.get("action")!="get")
            or (path==STICKERS and data.get("action") not in ("list","preview"))
            or (path==PROPOSALS and data.get("action")!="list")
            or (path==PLANNER and data.get("action")!="get"))

class AdminController:
    def __init__(self,server,state,*,qq_dirs=None,clock=time.monotonic):
        self.server=server
        self.persona=PersonaAdmin(state/"admin-persona.sqlite3",default_persona=server.live_policy.persona)
        self.rag=LocalMemoryRAG(server.replica)
        self.proposals_path=state/"admin-memory-proposals.sqlite3"
        self.stickers=StickerAdmin(*qq_dirs) if qq_dirs is not None else None
        self.review_dir=state/"sticker-reviews"
        self.clock=clock
        self.unlocks={}
        self._snapshot=self.persona.snapshot()
        self._flow_lock=RLock()
        self._plans={}
        self._flow_path=state/"admin-memory-planner.json"
        self._flow_cfg=self._load_flow()
        self._flow=None
        if self._flow_cfg["enabled"]:
            self._flow=self._make_flow()

    def _load_flow(self):
        raw=_private_load(self._flow_path,4096,optional=True)
        if not raw:return {"rev":0,"enabled":False}
        if (type(raw) is not dict or set(raw)!={"rev","enabled"} or type(raw["rev"]) is not int
                or raw["rev"]<0 or type(raw["enabled"]) is not bool):
            raise ValueError("invalid_memory_planner_config")
        return raw

    def _make_flow(self):
        from .web_memory_flow import LocalMemoryFlow
        if not self.proposals_path.exists():
            MemoryAgentStore.initialize(self.proposals_path,self.server.replica)
        store=MemoryAgentStore(self.proposals_path,self.server.replica)
        return LocalMemoryFlow(self.server,store,enabled=True)

    def _planner_status(self):
        ready=False
        try:
            llm=self.server.live_settings.get()["llm"]
            executor=self.server.live_text._local_pc_executor or self.server.pc_bridge
            catalog=executor.catalog()
            ready=(llm.get("provider")=="pc_local" and catalog.get("online") is True
                   and catalog.get("memory_plan_ready") is True
                   and llm.get("model") in catalog.get("memory_plan_models",[]))
        except Exception:pass
        return {**self._flow_cfg,"ready":ready}

    def planner(self,data):
        if data.get("action")=="get":
            _exact(data,("action",));return self._planner_status()
        _exact(data,("action","expectedRev","enabled"))
        if data["action"]!="set" or type(data["enabled"]) is not bool or type(data["expectedRev"]) is not int:
            _problem("invalid_memory_planner_config")
        with self._flow_lock:
            if data["expectedRev"]!=self._flow_cfg["rev"]:_problem("memory_planner_revision_conflict",409)
            flow=self._make_flow() if data["enabled"] else None
            new={"rev":self._flow_cfg["rev"]+1,"enabled":data["enabled"]}
            _private_save(self._flow_path,new)
            self._plans.clear()
            if self._flow is not None and callable(getattr(self._flow,"clear",None)):self._flow.clear()
            self._flow_cfg,self._flow=new,flow
            return self._planner_status()

    def _flow_allowed(self,flow):
        return self._flow is flow and self._flow_cfg["enabled"] and self.permitted()

    def prepare_memory(self,ctx,prompt,job,cancel):
        flow=self._flow
        if (flow is None or not self._flow_allowed(flow) or cancel.is_set()
                or ctx is None or ctx.context_mode!="memory" or type(job) is not str):
            return ctx
        allowed=lambda:self._flow_allowed(flow)
        try:
            plan=flow.prepare(prompt,cancel,allowed=allowed,private=False,session=job)
            if plan is None or not allowed() or cancel.is_set():return ctx
            ev=flow.evidence(plan,prompt=prompt,cancel_event=cancel,allowed=allowed,private=False,session=job)
            signature=None
            if ev is not None and ev.revision==ctx.revision and ev.text:
                seen={v[0]:v for v in ctx.input_versions}
                conflict=any(v[0] in seen and seen[v[0]]!=v for v in ev.input_versions)
                merged=tuple(dict.fromkeys((*ctx.input_versions,*ev.input_versions)))
                if not conflict and len(merged)<=8:
                    updated=replace(ctx,system_prompt=ctx.system_prompt+"\n"+ev.text+"\n"+context._JSON_SPEC,input_versions=merged,memory_plan_augmented=True)
                    signature=(ev.revision,ev.input_versions,sha256(ev.text.encode("utf-8")).digest())
                    self.server.frozen_input_jobs.extend_context(ctx,updated,lambda:self.verify_memory(updated,prompt,job,cancel))
                    ctx=updated
            with self._flow_lock:
                now=self.clock()
                self._plans={k:v for k,v in self._plans.items() if v[0]>now}
                if len(self._plans)<128 and allowed():
                    self._plans[job]=(now+180,flow,plan,sha256(prompt.encode("utf-8")).digest(),cancel,signature)
            return ctx
        except Exception:
            # Memory planning is optional and must never trigger a second model or block chat.
            return ctx

    def verify_memory(self,ctx,prompt,job,cancel):
        if not ctx.memory_plan_augmented:return True
        with self._flow_lock:
            saved=self._plans.get(job)
        if saved is None:return False
        deadline,flow,plan,original,event,signature=saved
        if (signature is None or event is not cancel or self.clock()>deadline or cancel.is_set()
                or original!=sha256(prompt.encode("utf-8")).digest() or not self._flow_allowed(flow)):
            return False
        try:
            ev=flow.evidence(plan,prompt=prompt,cancel_event=cancel,allowed=lambda:self._flow_allowed(flow),private=False,session=job)
            return (ev is not None and self._flow_allowed(flow) and not cancel.is_set()
                    and (ev.revision,ev.input_versions,sha256(ev.text.encode("utf-8")).digest())==signature)
        except Exception:
            return False

    def finalize_memory(self,job,op,prompt):
        with self._flow_lock:
            saved=self._plans.pop(job,None)
        if saved is None:return
        deadline,flow,plan,original,cancel,_signature=saved
        if self.clock()>deadline or original!=sha256(prompt.encode("utf-8")).digest() or not self._flow_allowed(flow):return
        try:flow.finalize(plan,op,prompt=prompt,cancel_event=cancel,allowed=lambda:self._flow_allowed(flow),private=False,session=job)
        except Exception:pass

    def persona_snapshot(self):
        return dict(self._snapshot)

    def context_for(self,prompt):
        profile=self.persona_snapshot()
        out=context.build_live_context(self.server.replica,prompt,persona_version=profile["personaId"],
                                       enabled=self.server.live_policy.context_mode=="memory")
        return replace(out,system_prompt=apply_instructions(out.system_prompt,profile["instructions"]),
                       persona_revision=profile["rev"])

    def is_current(self,revision):
        return self._snapshot["rev"]==revision and self.persona.is_current(revision)

    def permitted(self):
        return not self.server.live_private.private_present()

    def clear(self):
        self.unlocks.clear()
        self.rag.clear()
        with self._flow_lock:
            self._plans.clear()
            if self._flow is not None and callable(getattr(self._flow,"clear",None)):self._flow.clear()

    def unlocked(self,owner):
        now=self.clock()
        active={s.id for s in self.server.sessions.values()}
        self.unlocks={key:deadline for key,deadline in self.unlocks.items() if key in active and deadline>now}
        return owner in self.unlocks

    def dispatch(self,path,data,owner):
        if not self.permitted():
            self.clear()
            _problem("admin_private_active",409)
        if path==UNLOCK:
            _exact(data,("password",))
            self.unlocked(owner)
            if len(self.server.failures)>=web._LOGIN_LIMIT:
                _problem("rate_limited",429)
            value=data["password"]
            try:candidate=value.encode("utf-8") if type(value) is str and len(value)<=1024 else b""
            except UnicodeError:candidate=b""
            if not candidate or not hmac.compare_digest(candidate,self.server.password):
                self.unlocks.pop(owner,None)
                self.server.failures.append(time.monotonic())
                _problem("invalid_credentials",401)
            self.unlocks[owner]=self.clock()+_TTL
            return {"unlocked":True,"expiresIn":_TTL}
        if _write(path,data) and not self.unlocked(owner):
            _problem("admin_locked",403)
        if path in web_admin.MEMORY_PATHS:
            return web_admin.dispatch_memory(self.server,path,data)
        action=data.get("action")
        if path==PLANNER:return self.planner(data)
        if path==PERSONA:
            if action=="get":
                _exact(data,("action",));return self.persona.get()
            if action=="save":
                _exact(data,("action","expectedRev","personaId","instructions"))
                result=self.persona.save(data["expectedRev"],data["personaId"],data["instructions"])
            elif action=="rollback":
                _exact(data,("action","expectedRev","targetRev"))
                result=self.persona.rollback(data["expectedRev"],data["targetRev"])
            else:_problem("invalid_admin_action")
            self._snapshot=self.persona.snapshot()
            return result
        if path==RAG:
            if set(data) not in ({"queries"},{"queries","cursor"}):_problem("invalid_admin_payload")
            return self.rag.search(data["queries"],mode="normal",cursor=data.get("cursor")).public()
        if path==PROPOSALS:
            if action=="list":
                _exact(data,("action","state"))
                if data["state"] not in ("pending","approved","rejected"):_problem("invalid_memory_state")
                if not self.proposals_path.exists():return {"items":[],"enabled":False}
                store=MemoryAgentStore(self.proposals_path,self.server.replica)
                result=store.list(data["state"],allowed=self.permitted,private=False)
                return result if isinstance(result,dict) else {"items":result,"enabled":True}
            if action=="review":
                _exact(data,("action","item_id","decision"))
                if not self.proposals_path.exists():_problem("proposal_unavailable",404)
                store=MemoryAgentStore(self.proposals_path,self.server.replica)
                return store.review(data["item_id"],data["decision"],allowed=self.permitted,private=False)
            _problem("invalid_admin_action")
        if path==STICKERS:
            if self.stickers is None:_problem("sticker_catalog_not_configured",409)
            if action in ("prepare","check"):
                from . import qq_sticker_review
                self.review_dir.mkdir(mode=0o700,exist_ok=True)
                if action=="prepare":
                    _exact(data,("action","revision"))
                    return qq_sticker_review.prepare(self.stickers.state,self.stickers.creds,self.review_dir,data["revision"])
                _exact(data,("action","revision","sha256"))
                return qq_sticker_review.check(self.stickers.state,self.stickers.creds,self.review_dir,data["revision"],data["sha256"])
            return self.stickers.handle(data)
        _problem("not_found",404)

class _Mixin:
    def _headers_ok(self):
        if self.path not in web_admin.ASSET_PATHS|_PATHS:
            return super()._headers_ok()
        web._Handler._headers_ok(self)
        if (self.client_address[0]!="127.0.0.1" or self.server.server_address[0]!="127.0.0.1"
            or not isinstance(self.connection,ssl.SSLSocket)
            or any(h.lower()=="forwarded" or h.lower().startswith("x-forwarded-") for h in self.headers)):
            _problem("not_found",404)
        if self.path in web_admin.ASSET_PATHS and self.command!="GET" or self.path in _PATHS and self.command!="POST":
            _problem("method_not_allowed",405)
        if self.command=="POST" and self.headers.get_all("Origin",[])!=[self.server.origin]:
            _problem("invalid_origin",403)

    def _get(self):
        if self.path not in web_admin.ASSET_PATHS:
            return super()._get()
        with self.server.gate:
            self.server.prune(time.monotonic())
            self._session()
            if not self.server.admin_controller.permitted():
                self.server.admin_controller.clear()
                _problem("admin_private_active",409)
            try:kind,body=web_admin.asset(self.path)
            except web_admin.AdminError as err:_problem(err.code,err.status)
        return self._reply(200,body,kind)

    def _post(self):
        controller=self.server.admin_controller
        if self.path not in _PATHS:
            if self.path in ("/api/logout","/api/revoke","/api/live/private/new","/api/live/private/stop"):
                with self.server.gate:self._owner()
                result=super()._post()
                with self.server.gate:controller.clear()
                return result
            return super()._post()
        with self.server.gate:
            owner=self._owner()
            if not controller.permitted():
                controller.clear();_problem("admin_private_active",409)
        data=self._body(limit=3*1024*1024 if self.path==STICKERS else 32768)
        with self.server.gate:
            owner=self._owner()
            try:
                result=controller.dispatch(self.path,data,owner)
            except web_admin.AdminError as err:
                _problem(err.code,err.status)
            except ValueError as err:
                code=err.args[0] if err.args and type(err.args[0]) is str else "admin_operation_refused"
                # Only known structured error tokens; never return raw file/SQL/path details.
                if not code.isascii() or not all(c.islower() or c.isdigit() or c=="_" for c in code) or len(code)>80:
                    code="admin_operation_refused"
                _problem(code,409 if "conflict" in code or "stale" in code else 400)
            except (OSError,sqlite3.Error):
                _problem("admin_storage_unavailable",409)
        return self._json(200,result)

@contextmanager
def mount(server,state_dir,*,qq_dirs=None,clock=time.monotonic):
    """Mount explicitly, never via a default public edge or the ordinary page."""
    state=Path(state_dir).absolute()
    if (not getattr(server,"secure_cookie",False) or server.server_address[0]!="127.0.0.1"
            or not state.is_dir() or state.resolve()!=state or getattr(server,"admin_controller",None) is not None):
        raise ValueError("authenticated_daily_admin_required")
    original=server.RequestHandlerClass
    jobs=server.frozen_input_jobs
    if jobs is None or jobs is not server.live_text.input_jobs:
        raise ValueError("admin_frozen_context_required")
    old_provider=jobs._provider
    old_check=jobs._persona_check
    controller=AdminController(server,state,qq_dirs=qq_dirs,clock=clock)
    class Handler(_Mixin,original):pass
    server.admin_controller=controller
    jobs._provider=controller.context_for
    jobs._persona_check=controller.is_current
    server.live_text._admin_persona_snapshot=controller.persona_snapshot
    server.live_text._admin_memory_prepare=controller.prepare_memory
    server.live_text._admin_memory_verify=controller.verify_memory
    server.memory_flow_finalize=controller.finalize_memory
    server.RequestHandlerClass=Handler
    try:yield controller
    finally:
        server.RequestHandlerClass=original
        jobs._provider=old_provider
        jobs._persona_check=old_check
        del server.live_text._admin_persona_snapshot
        del server.live_text._admin_memory_prepare
        del server.live_text._admin_memory_verify
        del server.memory_flow_finalize
        controller.clear()
        del server.admin_controller

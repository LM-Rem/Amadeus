"""Isolated s5 host for the actual daily Web shell. No AMF1, cloud, real data or model."""
from collections import OrderedDict
from contextlib import contextmanager,ExitStack
from pathlib import Path
from threading import Event,Lock,Thread
from contextlib import nullcontext
from tempfile import TemporaryDirectory
from uuid import uuid4
import json
import re
import secrets
import ssl
import time

from . import web,web_lan,web_voice
from .web_component_evidence_reply import ComponentEvidenceReply
from .web_component_lifetime import ComponentLifetime
from .web_memory_component_index import ComponentMemoryIndex
from .web_memory_component_store import ComponentStore,Ref
from .web_amf2_runtime import LocalAccess,LoopbackModel
from .web_store import _date,_text,_uuid
from .web_daily_live import _live_ui_root

M="normal"
MODEL="synthetic-daily232"
STATIC={"/":"index.html","/live.css":"live.css","/live.js":"live.js","/visual128.js":"visual128.js","/reflection127.js":"reflection127.js"}
JSON="application/json"
class Fixture:
    model=MODEL
    def ready(self):return True
    def generate(self,ctx,prompt,cancel):
        if cancel.is_set():raise ValueError("cancelled")
        for row in ctx.system_prompt.splitlines():
            try:
                x=json.loads(row)
                if x.get("kind")!="检索到的原文" or x.get("role")!="agenda":continue
                evidence=json.loads(x["quote"]);d=_date(evidence["date"])
                return "現在の日付は"+d+"です。｜当前日期是"+d+"。"
            except (ValueError,KeyError,TypeError,AttributeError):continue
        return "分かった。｜已收到这条本机合成消息。"

def _shape(d,required,optional=()):
    if type(d) is not dict or not set(required)<=set(d)<=set(required)|set(optional):raise ValueError("invalid_payload")
def _settings():
    presets={"llm":{"pc_local":{"label":"本机合成模型（不连接 Ollama）","model":MODEL}},
             "tts":{"server_default":{"label":"此候选未启用语音"}},"asr":{"server_default":{"label":"此候选未启用识别"}}}
    return {"presets":presets,"pc":{"online":True,"node_name":"本机合成验收","llm_models":[MODEL],"asr_models":[],"tts_voices":[]},
            "llm":{"provider":"pc_local","model":MODEL,"vision":"off"},"tts":{"provider":"server_default"},
            "asr":{"provider":"server_default"},"auto_speak":False}
class Daily:
    def __init__(self,store,idx,*,models=None,voice_backend=None,runtime_options=None,perception_backend=None,memory_planner_models=(),avatar_backend=None,memory_summary_models=(),token_meters=()):
        self.store,self.index=store,idx;self.semantic_overlay=None;self.semantic_maintenance=None
        backends=(Fixture(),) if models is None else tuple(models)
        # Trusted startup only. HTTP requests cannot supply an adapter, URL, secret or cloud path.
        if not 1<=len(backends)<=4 or (models is not None and any(not isinstance(b,LoopbackModel) for b in backends)):
            raise ValueError("component_local_models_required")
        if len({b.model for b in backends})!=len(backends) or any(b.model==MODEL for b in backends if isinstance(b,LoopbackModel)):
            raise ValueError("component_model_selection")
        opts=dict(runtime_options or {})
        from .web_component_resident_planner import resident_memory_planners
        planners=resident_memory_planners(backends,enabled_models=memory_planner_models)
        if planners and "planner" in opts:raise ValueError("ambiguous_memory_planner_config")
        from .web_component_summary_orchestration import resident_summary_planners
        summaries=resident_summary_planners(store,backends,enabled_models=memory_summary_models)
        if "summary_orchestrator" in opts or "inference_host" in opts:raise ValueError("ambiguous_memory_summary_config")
        from .web_component_token_meter import resident_token_meters
        meters=resident_token_meters(backends,token_meters)
        if "token_meter" in opts:raise ValueError("ambiguous_token_meter_config")
        from .web_component_idle_summary import IdleSummaryHost
        # Every selected model shares the one host priority lane when any
        # explicit resident-model compression permission is configured.
        self.idle_summary=IdleSummaryHost(store) if summaries else None
        def options(backend):
            return {**opts,**({"planner":planners[backend.model]} if backend.model in planners else {}),
                    **({"summary_orchestrator":summaries[backend.model]} if backend.model in summaries else {}),
                    **({"token_meter":meters[backend.model]} if backend.model in meters else {}),
                    "inference_host":self.idle_summary}
        self.runs={b.model:ComponentEvidenceReply(store,b,index=idx,lifetime=ComponentLifetime(store),enabled=True,**options(b)) for b in backends}
        self.model=backends[0].model
        self.fixture=models is None
        self.sessions={};self._slot=Lock();self.witness=None
        self.speech=None;self.auto_speak=False
        self.perception=perception_backend;self.avatar=avatar_backend
        if self.avatar is not None:
            from .web_component_avatar import ComponentAvatar
            if type(self.avatar) is not ComponentAvatar:raise ValueError("trusted_avatar_required")
        if self.perception is not None:
            from .web_component_perception import ComponentPerception
            if type(self.perception) is not ComponentPerception:raise ValueError("trusted_perception_required")
            v=self.perception.vision
            if v is not None and (v.model not in self.runs or self.runs[v.model].backend is not v.backend):
                raise ValueError("vision_requires_selected_local_model")
        if voice_backend is not None:
            from .web_component_speech import ComponentSpeech
            self.speech=ComponentSpeech(store,backend=voice_backend,enabled=True)
    @property
    def run(self):return self.runs[self.model]
    def lane(self,t):
        return self.sessions.setdefault(t,{"epoch":0,"private":False,"turns":OrderedDict(),"pending":None,"pending_op":None})
    def reset(self,token,lane,*,preserve_semantic=False):
        if self.idle_summary is not None:self.idle_summary.cancel()
        if self.semantic_overlay is not None and not preserve_semantic:self.semantic_overlay.clear()
        lane["epoch"]+=1;lane["turns"].clear()
        if lane["pending"] is not None:lane["pending"].set()
        if self.speech is not None:self.speech.stop(token)
        if self.perception is not None:self.perception.reset(token)
        if self.avatar is not None:self.avatar.revoke(token)
    def sweep(self,live):
        for token in self.sessions.keys()-live.keys():
            self.reset(token,self.sessions.pop(token))
        if self.speech is not None:self.speech.sweep(live)
        if self.perception is not None:self.perception.sweep(live)
        if self.avatar is not None:self.avatar.sweep(live)
        for lane in self.sessions.values():
            for key,(_,r) in list(lane["turns"].items()):
                if r.get("media") and time.monotonic()>=r["expiry"]:lane["turns"].pop(key,None)
    def clear(self,*,preserve_semantic=False):
        for token,lane in self.sessions.items():self.reset(token,lane,preserve_semantic=True)
        if self.speech is not None:self.speech.clear()
        if self.perception is not None:self.perception.clear()
        if self.avatar is not None:self.avatar.clear()
        for runtime in self.runs.values():runtime.clear(preserve_semantic=preserve_semantic)
    def close_idle(self):
        # Called on host exit OUTSIDE server.gate and before store close.
        if self.idle_summary is not None:self.idle_summary.close()
        if self.semantic_overlay is not None:self.semantic_overlay.close()
    def bind_semantic_config(self,config,*,maintenance=None):
        from .web_component_multilingual_semantic import bind_daily_semantic
        self.semantic_overlay=bind_daily_semantic(self,config)
        try:
            if maintenance is not None:
                from .web_component_semantic_idle import bind_daily_maintenance
                self.semantic_maintenance=bind_daily_maintenance(self,maintenance)
            if self.semantic_overlay is not None and hasattr(self.store,"bind_semantic_projection"):
                self.store.bind_semantic_projection(self.semantic_overlay,self.semantic_maintenance)
            return self.semantic_overlay
        except BaseException:
            if self.semantic_overlay is not None:self.semantic_overlay.close()
            raise
    def build_semantic(self,access,*,batch=8,cancel=None):
        # Trusted owner-only maintenance; no HTTP option or autonomous model
        # download. Shares the foreground lane across model selections.
        return self.run.build_semantic(access,batch=batch,cancel=cancel)
    def bind_witness(self,witness):
        from .web_component_external_witness import ComponentExternalWitness
        if self.sessions or self.witness is not None or not isinstance(witness,ComponentExternalWitness):
            raise ValueError("external_witness_binding")
        witness.assess(self.store,advance=True)
        self.witness=witness
    def check(self):
        if self.witness is not None:
            try:self.witness.assess(self.store,advance=True)
            except Exception:raise web._Problem(409,"external_witness_unavailable") from None
    def withdraw(self,operation,key):
        if self.witness is not None:self.witness.withdraw(self.store,operation,"agenda_subject",key)
        else:self.store.withdraw(operation,"agenda_subject",key,mode=M)
        self.check()
    def availability(self):
        available=[]
        for name,runtime in self.runs.items():
            try:
                if runtime.backend.ready():available.append(name)
            except (ValueError,OSError):pass
        return available
    def perception_info(self):
        p=self.perception;asr=False;vision=None
        if p is not None:
            try:asr=bool(p.asr is not None and p.asr.available())
            except (OSError,ValueError):pass
            if p.vision is not None and p.vision.model==self.model:
                try:
                    if p.vision.ticket() is not None:vision=p.vision.model
                except (OSError,ValueError):pass
        return {"asr":asr,"vision":vision}
    def settings(self,available,perception=None):
        perception=perception or {}
        if self.fixture and self.speech is None and self.perception is None:return _settings()
        data=_settings();data["presets"]["llm"]["pc_local"]={"label":"已认证电脑／本机模型","model":self.model}
        data["pc"].update(online=bool(available),node_name="合成算力协议验收",llm_models=available)
        data["llm"]["model"]=self.model;data["auto_speak"]=self.auto_speak
        data["memory_summary"]={"enabled":self.runs[self.model].summary_orchestrator is not None,
            "mode":"idle_preemptible","note":"普通回复先返回；空闲后台约12秒协作取消目标，用户新交互优先。默认关闭。",
            "worker":self.idle_summary.status()["state"] if self.idle_summary is not None else "off"}
        data["memory_token_meter"]={"configured":self.run.token_meter is not None,
            "note":"同权重/模板/本机原生计数合同，逐轮复核；缺失或变化回保守估算。"}
        if self.speech is not None:
            data["presets"]["tts"]["server_default"]={"label":"宿主固定、来源绑定语音"}
        if self.perception is not None and self.perception.asr is not None:
            from .web_component_perception import ASR_MODEL
            data["presets"]["asr"]={"pc_local":{"label":"宿主固定、本机识别草稿","model":ASR_MODEL}}
            data["asr"]={"provider":"pc_local","model":ASR_MODEL,"language":self.perception.asr.language}
            data["pc"]["asr_models"]=[ASR_MODEL] if perception.get("asr") else []
        data["pc"]["llm_vision_models"]=[self.model] if perception.get("vision")==self.model else []
        return data
    def status(self,available,perception=None):
        ready=self.model in available;perception=perception or {}
        return {"text_model":self.model,"llm_provider":"pc_local" if ready else "pc_local_unavailable",
                "tts_provider":"source_bound_local" if self.speech is not None else "未启用",
                "tts_voice":"宿主固定" if self.speech is not None else "未启用",
                "asr_provider":("pc_local" if perception.get("asr") else "pc_local_unavailable") if self.perception is not None and self.perception.asr is not None else "未启用",
                "pc_online":ready,"context_mode":"memory","persona":"kurisu-v5",
                "llm_vision":bool(ready and perception.get("vision")==self.model),
                "auto_speak":self.auto_speak,"avatar_configured":self.avatar is not None}
    def settings_write(self,d):
        if set(d)=={"auto_speak"} and type(d["auto_speak"]) is bool:
            if d["auto_speak"] and self.speech is None:raise ValueError("voice_unavailable")
            self.auto_speak=d["auto_speak"]
            if not self.auto_speak and self.speech is not None:
                for token in self.sessions:self.speech.stop(token)
            return
        _shape(d,("llm",));x=d["llm"];_shape(x,("provider","model"),("base_url","vision"))
        if (x["provider"]!="pc_local" or type(x["model"]) is not str or x["model"] not in self.runs or
                x.get("base_url","")!="" or x.get("vision","off") not in ("off","auto")):
            raise web._Problem(409,"local_route_only")
        if x["model"]!=self.model:
            self.clear();self.model=x["model"]
    def access(self,host,token,lane,*,private=False):
        # Model/speech use the same epoch and session guard, without holding it across I/O.
        epoch=lane["epoch"]
        @contextmanager
        def guard():
            with host.gate:
                host.prune(time.monotonic())
                if (token not in host.sessions or self.sessions.get(token) is not lane or lane["epoch"]!=epoch
                        or lane["private"]!=private):
                    raise web._Problem(409,"lane_changed")
                if not private:self.check()
                yield
        return LocalAccess("pc" if self.store.node=="pc" else "web",guard,mode="private" if private else M)
    def agenda(self):
        self.check()
        s=self.store;rev,refs,after=s.references("agenda",mode=M,limit=128)
        if after:raise ValueError("agenda_preview_capacity")
        out={}
        for ref in refs:
            c=s.describe(ref,mode=M);subject,_=c.agenda
            if subject in out:raise ValueError("agenda_version_conflict")
            row=json.loads(c.text);_shape(row,("date","title"))
            _,versions,more=s.agenda_versions(subject,mode=M,limit=64,revision=rev)
            timeline=[{"date":json.loads(v.text)["date"],"title":json.loads(v.text)["title"],"origin":v.ref.origin,
                       "op_id":v.ref.operation,"current":v.ref==ref,"kind":"created" if v.agenda[1]==1 else "revised"} for v in versions]
            original=next((x["date"] for x in timeline if x["kind"]=="created"),None)
            out[subject]={**row,"id":subject,"origin":ref.origin,"original_date":original,"current_date":row["date"],
                          "revised":c.agenda[1]>1,"timeline":timeline,"timeline_truncated":bool(more),"linked_turns":[]}
        return rev,out
    def state(self,private=False):
        if private:return {"revision":0,"agenda":[],"messages":[]}
        with self.store._lock:
            rev,items=self.agenda();rows=[]
            # Display is not the model window. Independent user originals remain readable when an
            # assistant component becomes invalid. The SQL only locates keys; authoritative reads
            # and complete lifecycle checks still go through the native store.
            with self.store._tx() as (db,m):
                if rev!=m["revision"]:raise ValueError("state_changed")
                for role in ("user","assistant"):
                    rows+=db.execute("""SELECT c.recorded_ms,c.written_ms,c.origin,c.seq,c.key
                        FROM components c INDEXED BY component_recent JOIN refs r ON r.key=c.key
                        WHERE c.kind=? AND c.held=0 AND r.state='eligible'
                        ORDER BY c.recorded_ms DESC,c.written_ms DESC,c.origin DESC,c.seq DESC LIMIT 65""",(role,)).fetchall()
            visible=[]
            for row in sorted(map(tuple,rows),reverse=True)[:64][::-1]:
                ref=Ref(*row[-1].split("|"));text=self.store.read(ref,mode=M)
                visible.append({"role":ref.kind,"text":text,"id":ref.operation,"origin":ref.origin})
            return {"revision":rev,"agenda":list(items.values()),"messages":visible,"partial":len(rows)>64}
    def memory(self,q):
        if type(q) is not str or len(q)>64 or q and not q.isprintable():raise ValueError("invalid_query")
        with self.store._lock:
            state=self.state();rev=state["revision"];msgs=state["messages"];partial=state["partial"]
            indexed=len(q)>=2 and any(ch.isalnum() for ch in q)
            if indexed:
                hit=self.index.retrieve([q],mode=M,roles=("user","assistant"),limit=5)
                if hit.revision!=rev:raise ValueError("state_changed")
                relevant={(r.origin,r.operation) for r in hit.refs};msgs=[]
                for origin,op in sorted(relevant):
                    with self.store._tx() as (db,_):
                        keys=db.execute("""SELECT c.key FROM components c JOIN refs r ON r.key=c.key
                             WHERE c.origin=? AND c.op=? AND c.kind IN ('user','assistant')
                             AND c.held=0 AND r.state='eligible'""",(origin,op)).fetchall()
                    for (k,) in keys:
                        ref=Ref(*k.split("|"))
                        msgs.append({"origin":origin,"id":op,"role":ref.kind,"text":self.store.read(ref,mode=M)})
                partial=True  # relevance top five, not a claim to list all matching source records
            grouped={}
            for m in msgs:grouped.setdefault((m["origin"],m["id"]),{})[m["role"]]=m["text"]
            turns=[{"origin":origin,"op_id":op,"user_text":v.get("user","（此原文不可用）"),
                    "assistant_zh":v.get("assistant","（此答复不可用）").split("｜",1)[-1]}
                   for (origin,op),v in grouped.items() if indexed or not q or any(q in x for x in v.values())]
            return {"revision":rev,"agenda":[x for x in state["agenda"] if not q or q in x["title"] or q in x["date"]],
                    "turns":turns,"next_cursor":None,"partial":partial}
    def edit(self,d):
        _shape(d,("op_id","date","title"),("id",));op=_uuid(d["op_id"],"invalid_op")
        date=_date(d["date"]);title=_text(d["title"],160,"title")
        with self.store._lock:
            _,items=self.agenda();subject=_uuid(d.get("id",op),"invalid_id")
            old=items.get(subject)
            if old and any(x["op_id"]==op for x in old["timeline"]):
                if any(x["op_id"]==op and x["date"]==date and x["title"]==title for x in old["timeline"]):return {"ok":True,"id":subject}
                raise ValueError("op_conflict")
            if "id" in d and not old:raise ValueError("agenda_not_found")
            if not old and len(items)>=128:raise ValueError("agenda_preview_capacity")
            # Reserve the native withdrawal runway for all ordinary append paths, not only answers.
            with self.run.capacity.commit(allowed=True,events=1,refs=1,edges=1):
                self.store.append_agenda(subject,op,json.dumps({"title":title,"date":date},ensure_ascii=False,separators=(",",":")),mode=M)
            self.check()
            return {"ok":True,"id":subject}
    def new(self,host,token,state,private,data):
        _shape(data,("op_id","text","confirm_current_text"),("component_media_only",));op=_uuid(data["op_id"],"invalid_op");text=_text(data["text"],2000,"text",multiline=True)
        media="component_media_only" in data
        if data["confirm_current_text"] is not True or media and data["component_media_only"] is not True:
            raise ValueError("confirmation_required")
        if not self._slot.acquire(False):raise web._Problem(409,"component_local_busy")
        cancel=Event()
        try:
            with host.gate:
                if token not in host.sessions or state is not self.sessions.get(token) or state["private"]!=private:
                    raise web._Problem(409,"lane_changed")
                access=self.access(host,token,state,private=private)
                runtime=self.run
                with access.guard():
                    runtime.preempt_idle()
                    if any(v[0]==op for v in state["turns"].values()):raise ValueError("turn_op_used")
                    if self.perception is not None:
                        self.perception.cancel_asr(token)
                        if not media and self.perception.media_claimed(token,op):
                            raise web._Problem(409,"frame_not_current")
                    elif media:raise web._Problem(409,"vision_not_supported")
                    state["pending"]=cancel;state["pending_op"]=op
                    for old,(_,r) in list(state["turns"].items()):
                        if r.get("media"):state["turns"].pop(old,None)
                    if self.speech is not None:self.speech.stop(token)
            if media:
                with runtime.foreground_model(cancel):
                    answer,face,motion=self.perception.ask(token,op,text,access,model=runtime.backend.model)
                saved={"private":private,"result":answer,"recent":0,"pose":(face,motion),"media":True,"expiry":time.monotonic()+180}
            elif private:
                # Never silently send private data to a normal history-bearing adapter.
                if not self.fixture:raise web._Problem(409,"private_generation_not_enabled")
                saved={"private":True,"result":"ええ。｜私密合成消息已收到。","recent":0}
            else:
                # Explicit query only from current original text; no fallback when PC fails.
                query=text[3:].strip() if text.startswith(("回忆：","查找：")) else ""
                queries=(query,) if 2<=len(query)<=64 and query.isalnum() else ()
                presentation=getattr(runtime.backend,"presentation",None)
                with presentation.turn(op) if presentation is not None else nullcontext():
                    try:receipt=runtime.generate(access,op_id=op,prompt=text,queries=queries,cancel=cancel)
                    except ValueError as err:
                        if str(err) in ("local_model_unavailable","pc_model_offline","pc_offline","model_offline"):
                            raise web._Problem(409,"verified_local_model_unavailable") from None
                        if str(err)=="component_ordinary_capacity_reserved":
                            raise web._Problem(409,str(err)) from None
                        raise
                    with access.guard():
                        saved={"private":False,"receipt":receipt["answer"],"recent":receipt["recent"],
                               "agenda_count":sum(r.kind=="agenda" for r in self.store.describe(receipt["answer"],mode=M).parents)}
                        if "tokenMeter" in receipt:saved["token_meter"]=receipt["tokenMeter"]
                        if receipt.get("semanticSource")=="trusted_pc":
                            sem_state=receipt["semanticState"]
                            saved["semantic_recall"]={"source":"lexical" if sem_state.startswith("remote_peer_") else "trusted_pc",
                                "state":sem_state,"partial":receipt["ragPartial"]}
                        pose=("neutral","none")
                        if presentation is not None:
                            try:pose=presentation.take(self.store,receipt["answer"])
                            except ValueError:pass  # presentation optional; committed answer is not re-generated
                        saved["pose"]=pose
            with access.guard():
                if cancel.is_set():raise web._Problem(409,"lane_changed")
                key=secrets.token_urlsafe(18);state["turns"][key]=(op,saved)
                if not private and not saved.get("media") and self.speech is not None:
                    try:
                        self.speech.bind(token,key,saved["receipt"],access,face=saved["pose"][0],motion=saved["pose"][1])
                        saved["speech"]=True
                    except (ValueError,web._Problem):saved["speech"]=False
                while len(state["turns"])>32:
                    old,_=state["turns"].popitem(last=False)
                    if self.speech is not None:self.speech.stop(token,old)
                return {"turn":key,"status":"done"}
        finally:
            with host.gate:
                if state.get("pending") is cancel:state["pending"]=None;state["pending_op"]=None
            self._slot.release()

class Handler(web._Handler):
    def send_header(self,keyword,value):
        daily=getattr(self.server,"daily",None)
        if keyword=="Content-Security-Policy":
            if getattr(self,"_component_stage_policy",None):value=self._component_stage_policy
            elif self.path=="/" and getattr(daily,"avatar",None) is not None and "frame-src " not in value:
                value+="; frame-src 'self'"
        if keyword=="Content-Type" and getattr(self,"_component_avatar_etag",None):
            super().send_header("ETag",self._component_avatar_etag)
        p=getattr(daily,"perception",None)
        if p is not None and self.path=="/":
            if keyword=="Permissions-Policy" and p.asr is not None:
                value=value.replace("microphone=()","microphone=(self)",1)
            if keyword=="Content-Security-Policy" and p.vision is not None:
                value=value.replace("img-src 'self' data:;","img-src 'self' data: blob:;",1)
                if "media-src " not in value:value+="; media-src blob:"
        return super().send_header(keyword,value)
    def _local_avatar(self):
        s=self.server;a=s.daily.avatar
        if a is None:raise web._Problem(404,"no_avatar")
        if (self.client_address[0]!="127.0.0.1" or s.server_address[0]!="127.0.0.1"
                or not isinstance(self.connection,ssl.SSLSocket) or any(
                    h.lower()=="forwarded" or h.lower().startswith("x-forwarded-") for h in self.headers)):
            raise web._Problem(404,"not_found")
        return a
    def _avatar_get(self):
        s=self.server;a=self._local_avatar()
        with s.gate:
            token,_,lane=self._session_data()
            access=s.daily.access(s,token,lane,private=lane["private"])
            try:
                if self.path=="/live-stage-frame":
                    body,self._component_stage_policy=a.stage(token,access)
                    return self._reply(200,body,"text/html; charset=utf-8",avatar=True)
                leases=self.headers.get_all("X-Amadeus-Avatar-Lease",[])
                if len(leases)!=1:raise ValueError("role_lease_unavailable")
                body,self._component_avatar_etag=a.pack(token,leases[0],access)
            except ValueError as exc:raise web._Problem(409,"role_unavailable") from None
            return self._reply(200,body,"application/octet-stream")
    def _avatar_post(self):
        s=self.server;a=self._local_avatar()
        with s.gate:token,lane=self._owner()
        d=self._body(limit=1024)
        with s.gate:
            current,lane=self._owner()
            if current!=token:raise web._Problem(409,"lane_changed")
            if self.path=="/api/live/avatar/release":
                _shape(d,("lease",))
                if type(d["lease"]) is not str:raise ValueError("invalid_role_lease")
                a.revoke(token,d["lease"]);return self._json(200,{"ok":True})
            access=s.daily.access(s,token,lane,private=lane["private"])
            try:
                if self.path=="/api/live/avatar/authorize":
                    _shape(d,("consent",));out=a.authorize(token,access,d["consent"])
                else:
                    _shape(d,("lease","turn"));out=a.check(token,d["lease"],access);turn=d["turn"]
                    if turn is not None and type(turn) is not str:raise ValueError("invalid_turn")
                    # A revoked answer cannot keep its stale pose, even without TTS.
                    out["pose_current"]=turn is None
                    if turn is not None:
                        item=lane["turns"].get(turn);r=item[1] if item else None
                        if r and not r["private"] and not r.get("media"):
                            with s.daily.store._lock:
                                try:s.daily.run.answer(access,r["receipt"]);out["pose_current"]=True
                                except ValueError:pass
            except ValueError:raise web._Problem(409,"role_unavailable") from None
            return self._json(200,out)
    def _binary(self,media_type,limit,minimum=2,even=False):
        if self.headers.get_all("Content-Type",[])!=[media_type]:raise web._Problem(415,"invalid_media_type")
        sizes=self.headers.get_all("Content-Length",[])
        if len(sizes)!=1 or not re.fullmatch(r"[0-9]{1,8}",sizes[0]):raise web._Problem(400,"invalid_length")
        n=int(sizes[0])
        if n>limit:raise web._Problem(413,"request_too_large")
        if n<minimum or even and n%2:raise web._Problem(400,"invalid_media_length")
        raw=self.rfile.read(n)
        if len(raw)!=n:raise web._Problem(400,"incomplete_request")
        self._body_read=True
        return raw
    def _perception(self):
        from .web_component_perception import MEDIA_CONSENT,MAX_FRAME,MAX_PCM_BYTES
        s=self.server;p=s.daily.perception
        if p is None:raise web._Problem(409,"perception_unavailable")
        with s.gate:
            token,lane=self._owner();private=lane["private"]
            access=s.daily.access(s,token,lane,private=private)
            model=s.daily.model
        if self.path=="/api/live/asr":
            if self.headers.get_all("X-Amadeus-ASR-Consent",[])!=["recognize-current-pcm-draft-only"]:
                raise web._Problem(403,"confirmation_required")
            raw=self._binary("application/octet-stream",MAX_PCM_BYTES,even=True)
            try:out=p.transcribe(token,raw,access)
            except ValueError as exc:
                code=str(exc)
                if code=="asr_busy":raise web._Problem(429,code) from None
                if code=="pc_asr_offline":raise web._Problem(503,code) from None
                raise web._Problem(409,"asr_failed") from None
            with access.guard():return self._json(200,out)
        if self.path=="/api/live/vision/frame":
            if (self.headers.get_all("X-Amadeus-Perception-Consent",[])!=[MEDIA_CONSENT] or
                    self.headers.get_all("X-Amadeus-Vision-Lane",[])!=["private" if private else "ordinary"]):
                raise web._Problem(403,"confirmation_required")
            ops=self.headers.get_all("X-Amadeus-Op",[])
            if len(ops)!=1:raise web._Problem(400,"invalid_op")
            op=_uuid(ops[0],"invalid_op")
            raw=self._binary("image/jpeg",MAX_FRAME,minimum=128)
            @contextmanager
            def upload_guard():
                with access.guard():
                    if lane["pending_op"] is not None or any(v[0]==op for v in lane["turns"].values()):
                        raise web._Problem(409,"frame_not_current")
                    yield
            # Reserve actual media scope under the same session gate used by text dispatch.
            staged_access=LocalAccess(access.channel,upload_guard,mode=access.mode)
            try:out=p.stage(token,op,raw,staged_access,model=model,consent=MEDIA_CONSENT)
            except ValueError as exc:
                code=str(exc)
                raise web._Problem(409,code if code in ("invalid_jpeg_frame","invalid_jpeg_metadata","invalid_jpeg_dimensions",
                    "vision_not_supported","frame_pending","frame_already_used","frame_not_current") else "frame_unavailable") from None
            with upload_guard():return self._json(200,out)
        d=self._body(limit=1024);_shape(d,("lane",),("op_id",))
        if d["lane"]!=("private" if private else "ordinary"):raise web._Problem(409,"lane_changed")
        with access.guard():
            p.cancel_frame(token,d.get("op_id"),access.mode)
            return self._json(200,{"cleared":True})
    def _session_data(self):
        s=self.server;s.prune(time.monotonic());token,session=self._session()
        return token,session,s.daily.lane(token)
    def _owner(self):
        token,session,lane=self._session_data()
        if (self.headers.get_all("Origin",[])!=[self.server.origin] or
            self.headers.get_all("X-CSRF-Token",[])!=[session.csrf]):raise web._Problem(403,"invalid_origin_or_csrf")
        return token,lane
    def _get(self):
        s=self.server
        if self.path in ("/live-stage-frame","/api/live-avatar-pack"):
            return self._avatar_get()
        if self.path in STATIC:
            name=STATIC[self.path];path=_live_ui_root()/name
            if path.is_symlink() or not path.is_file() or path.stat().st_size>1024*1024:raise web._Problem(404,"not_found")
            raw=path.read_bytes()
            if name=="index.html":
                notice="本机合成验收 · 不连接真实模型、账号及语音服务" if s.daily.fixture and s.daily.speech is None else "临时组件验收 · 仅可信宿主预先指定的本机算力及媒体，未启用云端回退"
                raw=raw.replace(b'<form id="login-form"', ('<p>'+notice+'</p><form id="login-form"').encode(),1)
            if name=="visual128.js" and s.daily.perception is not None and s.daily.perception.vision is not None:
                # Chromium adds an ICC APP2 chunk to canvas JPEGs. Canvas is sRGB;
                # remove all APP/comment metadata BEFORE both review and upload,
                # so the preview and actual bytes remain the same and metadata never leaves.
                old=b'function jpeg(c,q) { return new Promise(ok=>c.toBlob(ok,"image/jpeg",q)); }'
                if raw.count(old)!=1:raise web._Problem(500,"perception_ui_contract_changed")
                raw=raw.replace(old,b'''async function jpeg(c,q) {
  const blob=await new Promise(ok=>c.toBlob(ok,"image/jpeg",q));
  if(!blob)return null;
  const a=new Uint8Array(await blob.arrayBuffer());
  if(a[0]!==255||a[1]!==216)throw Error("invalid_canvas_jpeg");
  const chunks=[a.slice(0,2)];let i=2;
  while(i<a.length-2){
    const start=i;if(a[i++]!==255)throw Error("invalid_canvas_jpeg");
    while(i<a.length&&a[i]===255)i++;
    if(i+2>=a.length)throw Error("invalid_canvas_jpeg");
    const mark=a[i++],n=a[i]*256+a[i+1];
    if(n<2||i+n>a.length)throw Error("invalid_canvas_jpeg");
    if(mark===218){chunks.push(a.slice(start));return new Blob(chunks,{type:"image/jpeg"});}
    const app=mark>=224&&mark<=239;
    const jfif=mark===224&&n===16&&a[i+2]===74&&a[i+3]===70&&a[i+4]===73&&a[i+5]===70&&a[i+6]===0&&a[i+n-2]===0&&a[i+n-1]===0;
    if((!app&&mark!==254)||jfif)chunks.push(a.slice(start,i+n));i+=n;
  }
  throw Error("invalid_canvas_jpeg");
}''')
                raw=raw.replace("此刻仍只在本机预览。取消会保留你的输入。".encode(),
                                "此刻仍只在本机预览。确认后整轮图文仅作临时无记忆问答，不保存、不读取旧记忆、不同步。取消保留输入。".encode(),1)
                raw=raw.replace("附上此图发送".encode(),"附上此图，临时问答".encode(),1)
                raw=raw.replace("选择云模型时，该帧会离开本机。".encode(),"仅交给已确认的本机模型。".encode())
                raw=raw.replace("选择云模型时图像会离开本机。".encode(),"仅交给已确认的本机模型。".encode())
            if name=="live.js":
                # Asset stays shared. One additional acknowledged server-side transition is required
                # before the normal shell changes lanes; reset rendered normal content on entry.
                mark=b"if (state.privateMode === on) return;"
                if raw.count(mark)!=1:raise web._Problem(500,"daily_contract_changed")
                raw=raw.replace(mark,mark+("""
    try { await apiJson('/api/live/private/mode',{enabled:on}); }
    catch { notify('无法切换私密模式，请重新登录。');return; }
    state.app=null;renderHistory();renderAgenda();""").encode())
                raw=raw.replace(
                    '${state.memoryTurnCount} 轮`;'.encode(),'${state.memoryTurnCount} 轮${res.partial ? "（有界候选，并非完整清单）" : ""}`;'.encode())
                raw=raw.replace(b'item.revised && item.original_date !== item.current_date',
                                b'item.revised && item.original_date && item.original_date !== item.current_date')
                entry=b"state.session = session;"
                if raw.count(entry)!=1:raise web._Problem(500,"daily_contract_changed")
                raw=raw.replace(entry,entry+b" if(session.private_mode) setPrivateMode(true);")
                # Keep unsupported controls visibly unavailable. Do not acquire a microphone / camera.
                unsupported=['btn-mic','btn-screen','btn-video','btn-avatar','btn-file141','btn-video147',
                             'tab-reflection','proactive-toggle','stab-tts','stab-asr','set-api-key']
                if s.daily.speech is None:unsupported.append('btn-voice-toggle')
                if s.daily.avatar is not None:unsupported.remove('btn-avatar')
                if s.daily.perception is not None:
                    if s.daily.perception.asr is not None:unsupported.remove('btn-mic')
                    if s.daily.perception.vision is not None:
                        unsupported.remove('btn-file141');unsupported.remove('btn-video147')
                raw+=("""
;(() => {
  const why='临时组件日用验收未启用此功能';
  for(const id of """+json.dumps(unsupported)+"""){
    const el=document.getElementById(id); if(!el)continue;
    const lock=()=>{if(!el.disabled)el.disabled=true;if(el.title!==why)el.title=why;};
    lock();new MutationObserver(lock).observe(el,{attributes:true,attributeFilter:['disabled','title']});
  }
})();""").encode()
                err='notify("本轮回复未完成；可检查网络或「设置」中的模型配置。");'.encode()
                raw=raw.replace(err,('notify(e?.message==="verified_local_model_unavailable"?"所选电脑模型离线或权重未验证；未发往云端。":'
                                     'e?.message==="private_generation_not_enabled"?"本机可信算力的私密生成尚未启用；本轮未传输。":'
                                     'e?.message==="component_ordinary_capacity_reserved"?"普通记忆容量不足，已保留撤回空间；本轮未发送。":'
                                     '"本轮回复未完成；可检查网络或「设置」中的模型配置。");').encode(),1)
                raw=raw.replace(b'$("meta-context").textContent = `${st.context_mode || "memory"} \xc2\xb7 ${st.persona || "kurisu-v5"}`;',
                    ('$("meta-context").textContent = `${st.context_mode || "memory"} · ${st.persona || "kurisu-v5"}`'
                     '+(st.capacity_warning && st.capacity_warning!=="healthy" ? " · 记忆容量预警" : "")'
                     '+(st.semantic_coverage ? (st.semantic_coverage.enabled ? " · 语义已建 "+st.semantic_coverage.indexed+"条（未命中≠不存在）" : " · 语义暂不可用") : "")'
                     '+(st.semantic_coverage?.maintenance?.enabled ? (st.semantic_coverage.maintenance.state==="running" ? " · 空闲补建中" : st.semantic_coverage.maintenance.state==="queued" ? " · 等待空闲补建" : st.semantic_coverage.maintenance.state.startsWith("paused") ? " · 语义补建暂停" : "") : "");').encode(),1)
                from .web_component_peer_semantic308 import RemoteSemanticMemory
                if type(s.daily.run.semantic) is RemoteSemanticMemory:
                    old='pill.textContent = `记忆 ${h}轮 · 日程 ${a}项`;'.encode()
                    new=('pill.textContent = `记忆 ${h}轮 · 日程 ${a}项`;'  # preserve existing context badge
                         'const sr=meta.semantic_recall;if(sr?.source==="lexical"){'
                         'const reasons={remote_peer_offline:"电脑语义离线",remote_peer_unsynced:"双端记忆尚未同步",'
                         'remote_peer_unauthorized:"电脑语义未授权",remote_peer_stale:"记忆版本已变化",'
                         'remote_peer_unindexed:"电脑语义尚未索引",remote_peer_busy:"电脑语义繁忙",'
                         'remote_peer_query_limit:"检索问题超出语义预算"};'
                         'pill.textContent+=" · "+(reasons[sr.state]||"电脑语义不可用")+"，词法检索";}'
                         'else if(sr?.source==="trusted_pc")pill.textContent+=" · 电脑语义"+(sr.partial?"（部分）":"");').encode()
                    if raw.count(old)!=1:raise web._Problem(500,"semantic_peer_ui_contract_changed")
                    raw=raw.replace(old,new,1)
                if s.daily.perception is not None:
                    from .web_component_perception import MEDIA_CONSENT
                    def edit(old,new):
                        nonlocal raw
                        old=old.encode();new=new.encode()
                        if raw.count(old)!=1:raise web._Problem(500,"perception_ui_contract_changed")
                        raw=raw.replace(old,new,1)
                    if s.daily.perception.asr is not None:
                        edit('rawHeaders: { "Content-Type": "application/octet-stream", Accept: "application/json" }',
                             'rawHeaders: { "Content-Type": "application/octet-stream", "X-Amadeus-ASR-Consent":"recognize-current-pcm-draft-only", Accept: "application/json" }')
                        edit("语音识别服务离线；可在「设置 → 语音识别」配置云端 ASR 或启动电脑桥接。","本机语音识别服务离线；不会转云。")
                    if s.daily.perception.vision is not None:
                        edit('"X-Amadeus-Vision-Lane": lane, Accept:','"X-Amadeus-Vision-Lane": lane, "X-Amadeus-Perception-Consent":"'+MEDIA_CONSENT+'", Accept:')
                        edit('{ op_id: opId, text: clean, confirm_current_text: true }','{ op_id: opId, text: clean, confirm_current_text: true,...(snap?{component_media_only:true}:{}) }')
                        edit('if (meta.private || meta.context_mode === "private") {','if(meta.media_ephemeral){pill.textContent="本轮图文 · 临时无记忆";pill.hidden=false;pill.classList.add("private");return;}\n    if (meta.private || meta.context_mode === "private") {')
                        edit('if (state.parts.length <= 1) {','if (state.lastMeta?.media_ephemeral || state.parts.length <= 1) {')
                        edit('if (!state.session || !state.turn || !indices.length','if (state.lastMeta?.media_ephemeral || !state.session || !state.turn || !indices.length')
                        edit('if (present && state.autoSpeak && state.parts.length) {','if (present && state.autoSpeak && state.parts.length && !result.meta?.media_ephemeral) {')
                if s.daily.speech is not None:
                    from .web_component_speech import patch_live_js
                    raw=patch_live_js(raw)
                if s.daily.avatar is not None:
                    from .web_component_avatar import patch_live_js
                    raw=patch_live_js(raw)
            mime="text/html" if name.endswith(".html") else "text/css" if name.endswith(".css") else "text/javascript"
            self._reply(200,raw,mime+"; charset=utf-8");return
        if self.path=="/api/devices":return super()._get()
        if self.path=="/api/session":
            with s.gate:
                _,session,lane=self._session_data()
                return self._json(200,{**session.public(s.node),"private_mode":lane["private"]})
        if self.path in ("/api/live/settings","/api/live/status"):
            with s.gate:token,_,lane=self._session_data()
            # Weight discovery is read-only and potentially slow; never block privacy/logout.
            available=s.daily.availability();perception=s.daily.perception_info()
            with s.gate:
                now,_,current=self._session_data()
                if token!=now:raise web._Problem(409,"lane_changed")
                out=s.daily.settings(available,perception) if self.path.endswith("/settings") else s.daily.status(available,perception)
                if self.path.endswith("/status") and not current["private"]:
                    s.daily.check()
                    out["capacity_warning"]=s.daily.run.capacity.status(allowed=True)["warning"]
                    if s.daily.semantic_overlay is not None:
                        try:
                            out["semantic_coverage"]=s.daily.semantic_overlay.coverage(s.daily.access(s,token,current))
                            out["semantic_coverage"]["maintenance"]=s.daily.semantic_maintenance.status() if s.daily.semantic_maintenance is not None else {"enabled":False,"state":"off"}
                        except (ValueError,OSError):out["semantic_coverage"]={"enabled":False,"partial":True,
                            "lifetime_semantic_full":False,"note":"语义投影不可用；未命中不代表原始记忆不存在。"}
                return self._json(200,out)
        with s.gate,s.daily.store._lock:
            _,_,lane=self._session_data()
            if self.path=="/api/state":out=s.daily.state(lane["private"])
            else:raise web._Problem(404,"not_found")
            self._json(200,out)
    def _post(self):
        s=self.server
        if self.headers.get_all("Origin",[])!=[s.origin]:raise web._Problem(403,"invalid_origin")
        if self.path in ("/api/login","/api/logout","/api/revoke"):
            super()._post()
            with s.gate:s.daily.sweep(s.sessions)
            return
        if self.path in ("/api/live/avatar/authorize","/api/live/avatar/check","/api/live/avatar/release"):
            return self._avatar_post()
        if self.path in ("/api/live/asr","/api/live/vision/frame","/api/live/vision/clear"):
            return self._perception()
        with s.gate:self._owner()
        d=self._body();p=self.path
        if p=="/api/live/settings":
            with s.gate:
                token,lane=self._owner()
                if lane["private"]:raise web._Problem(403,"ordinary_only")
                s.daily.settings_write(d)
            available=s.daily.availability();perception=s.daily.perception_info()
            with s.gate:
                self._owner()
                if token not in s.sessions:raise web._Problem(409,"lane_changed")
                return self._json(200,s.daily.settings(available,perception))
        if p=="/api/current76/speak":
            _shape(d,("turn","index","consent"))
            with s.gate:
                token,lane=self._owner()
                if lane["private"] or s.daily.speech is None or type(d["turn"]) is not str or d["turn"] not in lane["turns"]:
                    raise web._Problem(409,"voice_unavailable")
                access=s.daily.access(s,token,lane)
                if not lane["turns"][d["turn"]][1].get("speech"):raise web._Problem(409,"voice_unavailable")
            try:wav=s.daily.speech.speak(token,d["turn"],d["index"],d["consent"],access)
            except ValueError as err:
                code=str(err)
                if code=="voice_busy":raise web._Problem(429,code) from None
                raise web._Problem(409,code if code in ("voice_unavailable","voice_failed","voice_cancelled","not_current","already_issued","invalid_voice_index") else "voice_unavailable") from None
            with access.guard(),s.daily.store._lock:
                # A late result may never escape after a fresh withdrawal, stop or logout.
                s.daily.speech.show(token,d["turn"],access)
                return self._reply(200,wav,"audio/wav")
        with s.gate,s.daily.store._lock:
            token,lane=self._owner();private=lane["private"]
            if p=="/api/live/private/mode":
                _shape(d,("enabled",))
                if type(d["enabled"]) is not bool:raise ValueError("invalid_mode")
                if d["enabled"]!=private:
                    s.daily.reset(token,lane);lane["private"]=d["enabled"]
                out={"private":lane["private"]}
            elif p in ("/api/current76/new","/api/live/private/new"):out=None
            elif p in ("/api/current76/show","/api/live/private/show"):
                _shape(d,("turn",))
                if private!=(p=="/api/live/private/show") or type(d["turn"]) is not str or d["turn"] not in lane["turns"]:
                    raise web._Problem(404,"turn_not_found")
                r=lane["turns"][d["turn"]][1]
                if r["private"]!=private:raise web._Problem(404,"turn_not_found")
                access=s.daily.access(s,token,lane,private=private)
                with access.guard():
                    raw=r["result"] if private or r.get("media") else s.daily.run.answer(access,r["receipt"])
                    if not private and s.daily.speech is not None and r.get("speech"):
                        out=s.daily.speech.show(token,d["turn"],access)
                    else:
                        face,motion=r.get("pose",("neutral","none"))
                        out={"status":"done","parts":[{"ja":v.ja,"zh":v.zh,"used":False} for v in web_voice.prepare(raw)],
                             "meta":{"face":face,"motion":motion}}
                    out["meta"].update(private=private,context_mode="stateless" if r.get("media") else "private" if private else "memory",
                                       history_turns=r["recent"],agenda_count=r.get("agenda_count",0),
                                       media_ephemeral=bool(r.get("media")),vision=bool(r.get("media")))
                    if not private and "token_meter" in r:out["meta"]["token_meter"]=dict(r["token_meter"])
                    if not private and "semantic_recall" in r:out["meta"]["semantic_recall"]=dict(r["semantic_recall"])
            elif p=="/api/current76/stop":
                _shape(d,("turn",))
                if type(d["turn"]) is not str:raise ValueError("invalid_turn")
                if not private and s.daily.speech is not None:s.daily.speech.stop(token,d["turn"])
                out={"ok":True}
            elif p=="/api/live/private/stop":
                _shape(d,("clear",))
                if d["clear"] is not True:raise ValueError("invalid_payload")
                if private:lane["turns"].clear()
                out={"ok":True}
            elif private:raise web._Problem(403,"ordinary_only")
            elif p=="/api/agenda":out=s.daily.edit(d)
            elif p in ("/api/delete","/api/history"):
                _shape(d,("id","op_id") if p=="/api/delete" else ("id",));key=_uuid(d["id"],"invalid_id")
                _,items=s.daily.agenda()
                if p=="/api/delete":
                    if key not in items:raise ValueError("agenda_not_found")
                    s.daily.withdraw(_uuid(d["op_id"],"invalid_op"),key);out={"ok":True}
                else:out={"history":items.get(key,{}).get("timeline",[])}
            elif p=="/api/live/memory/query":
                _shape(d,("query",));out=s.daily.memory(d["query"])
            else:raise web._Problem(409,"feature_unavailable_in_synthetic_preview")
            if out is not None:return self._json(200,out)
        out=s.daily.new(s,token,lane,p=="/api/live/private/new",d)
        with s.gate:
            self._owner()
            if out["turn"] not in lane["turns"]:raise web._Problem(409,"lane_changed")
            self._json(200,out)
    def do_POST(self):
        def guarded():
            try:self._post()
            except (ValueError,TypeError):raise web._Problem(409,"unavailable_or_invalid") from None
        self._dispatch(guarded)

class _MediaPolicy:
    # Reuse original CSP/transport/cookie code, permitting only blob: media. Not the old AMF1 media store.
    media=None;handoff=None
    def __init__(self,server):self.server=server
    def sweep(self,check_text=False):self.server.daily.sweep(self.server.sessions)
    def stop(self):
        if self.server.daily.speech is not None:self.server.daily.speech.clear()
        if self.server.daily.perception is not None:self.server.daily.perception.clear()
        if self.server.daily.avatar is not None:self.server.daily.avatar.clear()

class Server(web_lan._LanServer):
    def prune(self,now):
        super().prune(now);self.daily.sweep(self.sessions)

@contextmanager
def preview(password,cert,key,*,pair=None,node="pc",models=None,voice_backend=None,runtime_options=None,perception_backend=None,avatar_backend=None,memory_summary_models=(),token_meters=()):
    if type(password) is not str or not 16<=len(password)<=128:raise ValueError("synthetic_password_required")
    with TemporaryDirectory(prefix="amadeus-s5-daily-") as tmp,ExitStack() as stack:
        p=Path(tmp);db=ComponentStore.initialize(p/"native.db",p/"native.floor",pair=pair or str(uuid4()),node=node);stack.callback(db.close)
        idx=ComponentMemoryIndex.initialize(p/"search.db",db);stack.callback(idx.close)
        tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.minimum_version=ssl.TLSVersion.TLSv1_2;tls.load_cert_chain(cert,key,password=web_lan._reject_encrypted_key)
        s=Server(0,password.encode(),address="127.0.0.1",tls=tls);stack.callback(s.server_close)
        s.RequestHandlerClass=Handler
        s.daily=Daily(db,idx,models=models,voice_backend=voice_backend,runtime_options=runtime_options,
                      perception_backend=perception_backend,avatar_backend=avatar_backend,memory_summary_models=memory_summary_models,
                      token_meters=token_meters);s.node=db.node
        if s.daily.speech is not None or s.daily.perception is not None or s.daily.avatar is not None:s.voice=_MediaPolicy(s)
        thread=Thread(target=s.serve_forever,kwargs={"poll_interval":.02},daemon=True);thread.start()
        try:yield s
        finally:
            try:
                with s.gate:s.daily.clear()
                s.shutdown();thread.join(4)
            finally:s.daily.close_idle()

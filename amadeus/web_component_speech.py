"""s5 ordinary-source speech and presentation bridge; no disk or cloud TTS.

Trusted host must derive opaque owner/turn from authenticated current session
and pass a LocalAccess guard bound to its ordinary epoch. Never accept source
refs, voice, face/motion or owner identity from a request body. Source metadata
and playback permits are in RAM only, not user cognition or history.
"""
from __future__ import annotations

from collections import OrderedDict
from contextlib import contextmanager
from contextvars import ContextVar
from base64 import b64decode
from dataclasses import dataclass, field
from hashlib import sha256
import re
from threading import Event, Lock, RLock, Thread
from time import monotonic
from uuid import UUID, uuid4

from . import web_voice, web_live_context as live
from .web_amf2_runtime import LocalAccess, LoopbackModel
from .web_component_bridge_model import ComponentBridgeModel
from .web_memory_component_store import ComponentStore, Ref
from .web_pc_bridge import PCBridgeHub, _BridgeJob

CONSENT="send-reviewed-japanese-segment-once"
MAX_OWNERS=8
MAX_TURNS_PER_OWNER=512
TTL=180
POLL=.05
_TOKEN=re.compile(r"[A-Za-z0-9_-]{16,128}")
_VOICES=("F1","F2","F3","F4","F5","kurisu","amadeus","phone","pilot")


def _token(v):
    if type(v) is not str or _TOKEN.fullmatch(v) is None:
        raise ValueError("invalid_speech_handle")
    return v


def _scope(access):
    if (type(access) is not LocalAccess or access.mode!="normal" or access.route!="pc_local" or
            access.channel not in ("web","pc","qq")):
        raise ValueError("ordinary_component_speech_only")


@dataclass(repr=False)
class _Pose:
    op:str
    proof:str|None=None
    face:str="neutral"
    motion:str="none"
    spent:bool=False


class PresentationMailbox:
    """Ephemeral presentation from the *same* trusted generation invocation.

    A host wraps runtime.generate in turn(op), then takes metadata against
    the real committed assistant Ref before exiting. Identical strings from
    another turn cannot claim or reuse this receipt. No source text stored.
    """
    def __init__(self):
        self._slot=Lock()
        self._active=ContextVar("s5_presentation_receipt",default=None)

    @contextmanager
    def turn(self,operation):
        try:valid=type(operation) is str and str(UUID(operation))==operation
        except ValueError:valid=False
        if not valid:raise ValueError("invalid_presentation_op")
        if not self._slot.acquire(False):raise ValueError("presentation_busy")
        ticket=self._active.set(_Pose(operation))
        try:yield self
        finally:
            self._active.reset(ticket);self._slot.release()

    def record(self,answer,face,motion):
        current=self._active.get()
        if current is None:return  # compatible with ordinary non-presented runtime
        if current.proof is not None or current.spent:raise ValueError("presentation_already_recorded")
        web_voice.prepare(answer)
        current.proof=sha256(answer.encode("utf8")).hexdigest()
        current.face=live.parse_face(face);current.motion=live.parse_motion(motion)

    def take(self,store,ref):
        current=self._active.get()
        if (current is None or current.proof is None or not isinstance(store,ComponentStore) or
                type(ref) is not Ref or ref.kind!="assistant" or ref.operation!=current.op):
            raise ValueError("presentation_receipt_unavailable")
        try:
            value=store.describe(ref,mode="normal")
            if sha256(value.text.encode("utf8")).hexdigest()!=current.proof:
                raise ValueError("presentation_source_mismatch")
            return current.face,current.motion
        finally:
            current.proof=None;current.face="neutral";current.motion="none";current.spent=True


class ComponentPresentedLoopbackModel(LoopbackModel):
    """Reuse local model identity and the existing single bilingual generation."""
    def __init__(self,model):
        super().__init__(model);self.presentation=PresentationMailbox()

    def generate(self,ctx,prompt,cancel,*,history_ticket=None):
        if history_ticket is None:raise ValueError("local_model_unavailable")
        answer,face,motion=self._backend.reply(self.model,ctx,prompt,cancel,history_ticket=history_ticket)
        if cancel.is_set() or self.weights()!=history_ticket:raise ValueError("local_model_unavailable")
        self.presentation.record(answer,face,motion)
        return answer


class ComponentPresentedBridgeModel(ComponentBridgeModel):
    """The existing verified PC history worker, preserving its two pose fields."""
    def __init__(self,hub,model):
        super().__init__(hub,model);self.presentation=PresentationMailbox()

    def generate(self,ctx,prompt,cancel,*,history_ticket=None):
        if history_ticket is None or cancel.is_set() or history_ticket!=self.weights():
            raise ValueError("pc_model_offline")
        messages=[{"role":"system","content":ctx.system_prompt},*ctx.history_messages,{"role":"user","content":prompt}]
        answer,face,motion=self._hub.run_llm_local_history(self.model,messages,cancel,history_ticket=history_ticket)
        if cancel.is_set() or history_ticket!=self.weights():raise ValueError("pc_model_offline")
        web_voice.prepare(answer);self.presentation.record(answer,face,motion)
        return answer


class ComponentVoiceHub(PCBridgeHub):
    """Existing bridge protocol with an additional s5 speech-instance gate.

    A worker exchange that changes the instance cancels pinned queued/active
    speech jobs BEFORE the base class is permitted to issue or finish them.
    Otherwise the legacy TTS queue could reveal the previous turn's Japanese
    text to a replacement instance. LLM/ASR and old hubs are unchanged.
    """
    def __init__(self,**kwargs):
        super().__init__(**kwargs);self._voice_gate=RLock()

    def exchange(self,packet):
        with self._voice_gate:
            incoming=packet.get("instance") if type(packet) is dict else None
            with self._lock:
                if incoming!=self._instance:
                    for key,job in tuple(self._jobs.items()):
                        if job.kind=="tts" and job.required_instance:
                            job.cancel.set();job.status="failed";job.error="cancelled"
                            self._jobs.pop(key,None);job.done.set()
            return super().exchange(packet)

    def run_pinned_tts(self,voice,ja,cancel,*,timeout=42.0):
        with self._voice_gate,self._lock:
            if not self._online_locked(self._clock()) or voice not in self._tts_voices or cancel.is_set():
                raise ValueError("voice_unavailable")
            if len(self._jobs)>=16:raise ValueError("voice_busy")
            worker=self._instance
            job=_BridgeJob(id=uuid4().hex,kind="tts",payload={"voice":voice,"text":ja},
                           cancel=cancel,required_instance=worker)
            self._jobs[job.id]=job
        deadline=self._clock()+timeout
        try:
            while not job.done.wait(.05):
                with self._lock:
                    if (cancel.is_set() or not self._online_locked(self._clock()) or
                            self._instance!=worker or voice not in self._tts_voices):
                        cancel.set();raise ValueError("voice_cancelled")
                if self._clock()>=deadline:raise ValueError("voice_failed")
            with self._lock:
                if (cancel.is_set() or self._instance!=worker or job.status!="done" or
                        not self._online_locked(self._clock()) or job.result is None):
                    raise ValueError("voice_cancelled")
                payload=job.result.get("wav_b64")
            if type(payload) is not str or len(payload)>2*web_voice.MAX_WAV_BYTES:
                raise ValueError("voice_failed")
            return web_voice._checked_wav(b64decode(payload.encode("ascii"),validate=True))
        finally:
            with self._voice_gate,self._lock:
                self._jobs.pop(job.id,None)

class ComponentPCVoice:
    """Explicit configured local PC voice, existing authenticated hub only.
    No cloud route or retry, reject replacement/vanished worker identity.
    """
    def __init__(self,hub,voice):
        if not isinstance(hub,ComponentVoiceHub) or type(voice) is not str or voice not in _VOICES:
            raise ValueError("verified_component_voice_required")
        self._hub=hub;self.voice=voice

    def identity(self):
        h=self._hub
        with h._lock:
            return h._instance if h._online_locked(h._clock()) and self.voice in h._tts_voices else None

    def available(self):return self.identity() is not None

    def synthesize(self,ja,cancel):
        worker=self.identity()
        if worker is None or cancel.is_set():raise ValueError("voice_unavailable")
        wav=self._hub.run_pinned_tts(self.voice,ja,cancel)
        if cancel.is_set() or self.identity()!=worker:raise ValueError("voice_cancelled")
        return web_voice._checked_wav(wav)


@dataclass(repr=False)
class _Ticket:
    owner:str
    handle:str
    ref:Ref
    part_count:int
    parts:tuple
    face:str
    motion:str
    expires:float
    cancel:Event=field(default_factory=Event)
    issued:set=field(default_factory=set)
    delivered:set=field(default_factory=set)


class ComponentSpeech:
    """Current owner-specific ordinary speech; all source and lane checks repeated.

    No audio cache. One synth in flight per controller, one issue per segment
    (selected segment clicks supported, UI preserves sentence order). A short
    watcher active only during synthesis cancels if source/lease/owner expires.
    """
    def __init__(self,store,backend=None,*,enabled=False,clock=monotonic):
        if (not isinstance(store,ComponentStore) or type(enabled) is not bool or not callable(clock) or
            backend is not None and type(backend) not in (web_voice.MockVoiceBackend,web_voice.F1VoiceBackend,ComponentPCVoice)
            or enabled and backend is None):
            raise ValueError("ordinary_local_speech_config_required")
        self.store=store;self.backend=backend;self.enabled=enabled;self.clock=clock
        self._lock=RLock();self._slot=Lock();self._current={};self._seen={}

    def _drop(self,owner):
        t=self._current.pop(owner,None)
        if t:
            t.cancel.set();t.parts=();t.face="neutral";t.motion="none"
        return t is not None

    def clear(self):
        with self._lock:
            for owner in tuple(self._current):self._drop(owner)

    def configure(self,enabled):
        if type(enabled) is not bool or enabled and self.backend is None:raise ValueError("invalid_speech_config")
        with self._lock:
            if self.enabled!=enabled:self.clear();self.enabled=enabled

    def sweep(self,live_owners):
        """Call under the host session lifecycle gate on logout/revoke/expiry."""
        with self._lock:
            now=self.clock()
            for owner,t in tuple(self._current.items()):
                if owner not in live_owners or now>=t.expires:self._drop(owner)
            for owner in tuple(self._seen):
                if owner not in live_owners:self._seen.pop(owner)

    def stop(self,owner,turn=None):
        """Trusted host called after CSRF/session check; wrong old handle cannot
        cancel the new answer. The stopped handle cannot be rebound/replayed."""
        _token(owner)
        if turn is not None:_token(turn)
        with self._lock:
            t=self._current.get(owner)
            stopped=bool(t and (turn is None or t.handle==turn) and self._drop(owner))
            return {"ok":True,"stopped":stopped,"face":"neutral","motion":"none"}

    def _get(self,owner,turn):
        if not self.enabled:raise ValueError("voice_unavailable")
        _token(owner);_token(turn)
        t=self._current.get(owner)
        if not t or t.handle!=turn:raise ValueError("not_current")
        if t.cancel.is_set() or self.clock()>=t.expires:
            self._drop(owner);raise ValueError("not_current")
        return t

    def _source(self,t):
        try:
            actual=self.store.describe(t.ref,mode="normal").text
            parts=web_voice.prepare(actual)
            if parts!=t.parts:raise ValueError("component_source_changed")
        except (ValueError,OSError):
            self._drop(t.owner);raise ValueError("not_current") from None
        return parts

    @contextmanager
    def _check_scope(self,owner,turn,access):
        _token(owner);_token(turn)
        entered=False
        try:
            _scope(access)
            with access.guard(),self._lock,self.store._lock:
                t=self._get(owner,turn);self._source(t);entered=True;yield t
        except BaseException:
            # Drop only the failed handle, never a different new turn.
            with self._lock:
                current=self._current.get(owner)
                if not entered and current and current.handle==turn:self._drop(owner)
            raise

    def bind(self,owner,turn,assistant_ref,access,*,face="neutral",motion="none"):
        """Only after a real ordinary native assistant commit. Ordinary source
        must be selected by the trusted host's actual turn receipt."""
        _token(owner);_token(turn);_scope(access)
        if type(assistant_ref) is not Ref or assistant_ref.kind!="assistant":raise ValueError("assistant_component_required")
        with access.guard(),self._lock,self.store._lock:
            if not self.enabled:raise ValueError("voice_unavailable")
            previous=self._current.get(owner)
            face,motion=live.parse_face(face),live.parse_motion(motion)
            if previous and previous.handle==turn:
                if (previous.ref,previous.face,previous.motion)!=(assistant_ref,face,motion):
                    self._drop(owner);raise ValueError("presentation_conflict")
                self._get(owner,turn);self._source(previous);return
            if owner not in self._seen and len(self._seen)>=MAX_OWNERS:
                raise ValueError("speech_owner_capacity")
            seen=self._seen.setdefault(owner,set())
            if turn in seen:raise ValueError("not_current")
            if len(seen)>=MAX_TURNS_PER_OWNER:raise ValueError("speech_turn_capacity")
            self._drop(owner)
            parts=web_voice.prepare(self.store.describe(assistant_ref,mode="normal").text)
            seen.add(turn)
            self._current[owner]=_Ticket(owner,turn,assistant_ref,len(parts),parts,face,motion,self.clock()+TTL)

    def show(self,owner,turn,access):
        with self._check_scope(owner,turn,access) as t:
            return {"status":"done","parts":[{"ja":p.ja,"zh":p.zh,"used":i in t.delivered} for i,p in enumerate(t.parts)],
                    "meta":{"face":t.face,"motion":t.motion,"private":False}}

    def _watch(self,t,access,done):
        while not done.wait(POLL):
            if t.cancel.is_set():return
            try:
                with self._check_scope(t.owner,t.handle,access) as current:
                    if current is not t:raise ValueError("not_current")
            except BaseException:
                t.cancel.set()
                return

    def speak(self,owner,turn,index,consent,access):
        if type(index) is not int or index<0 or consent!=CONSENT:
            raise ValueError("invalid_voice_index")
        # A busy voice lane did not admit a request; no automatic retry here.
        if not self._slot.acquire(False):raise ValueError("voice_busy")
        done=Event();watch=None;t=None;admitted=False
        try:
            # Leave service gate BEFORE synthesis. Browser stop, logout and
            # replicated withdrawal can progress while the local worker runs.
            with self._check_scope(owner,turn,access) as t:
                if index>=t.part_count:raise ValueError("invalid_voice_index")
                if index in t.issued:raise ValueError("already_issued")
                if not self.backend.available():raise ValueError("voice_unavailable")
                t.issued.add(index);admitted=True;ja=t.parts[index].ja
            watch=Thread(target=self._watch,args=(t,access,done),name="component-speech-lease",daemon=True);watch.start()
            try:wav=web_voice._checked_wav(self.backend.synthesize(ja,t.cancel))
            except Exception as exc:
                if t.cancel.is_set():raise ValueError("not_current") from None
                code=exc.args[0] if type(exc) is ValueError and len(exc.args)==1 else ""
                raise ValueError(code if code in web_voice._PUBLIC_ERRORS else "voice_failed") from None
            done.set()
            with self._check_scope(owner,turn,access) as current:
                if t is not current or t.cancel.is_set():raise ValueError("not_current")
                t.delivered.add(index)
                return wav
        except BaseException:
            if admitted and t is not None:
                with self._lock:
                    if self._current.get(owner) is t:self._drop(owner)
            raise
        finally:
            done.set()
            if watch is not None:watch.join(.4)  # watcher never owns the backend slot
            self._slot.release()


def patch_live_js(raw):
    """Serve only from the new s5 daily candidate, never modify shared assets.
    Adds explicit server stop and bounded periodic source authorization while
    a browser plays a fresh or buffered WAV. Already heard sound cannot be
    recalled; browser stop/offline is immediate local, lease checks fail closed.
    """
    if type(raw) is not bytes:raise ValueError("invalid_live_ui_contract")
    text=raw.decode("utf8")
    def once(old,new):
        nonlocal text
        if text.count(old)!=1:raise ValueError("live_speech_contract_changed")
        text=text.replace(old,new)
    once('function stopPlayback(msg = "") {',
         'function stopPlayback(msg = "", cancelServer = false) {\n'
         '    if (cancelServer && state.session && state.turn && !state.privateMode) '
         'apiJson("/api/current76/stop",{turn:state.turn}).catch(()=>{});')
    # Deliberate interruption only, not the internal start/reset or normal end.
    if 'stopPlayback("已停止朗读。")' not in text:raise ValueError("live_speech_contract_changed")
    text=text.replace('stopPlayback("已停止朗读。")','stopPlayback("已停止朗读。",true)')
    text=text.replace('stopPlayback("自动朗读已关闭。")','stopPlayback("自动朗读已关闭。",true)')
    text=text.replace('stopPlayback(); interruptPerformance();','stopPlayback("",true); interruptPerformance();')
    text=text.replace('stopPlayback(); clearPerformance();','stopPlayback("",true); clearPerformance();')
    text=text.replace('stopPlayback(); revokeTurnBlobs();','stopPlayback("",true); revokeTurnBlobs();')
    once('if (fromAhead || cached) await confirmPlayable(idx, run);','await confirmPlayable(idx, run);')
    once('function playClip126(url, run, onStarted) {','function playClip126(url, run, onStarted, partIndex) {')
    once('let settled = false, begun = false;','let settled = false, begun = false, leaseTimer = null, leaseDeadline = null;')
    once('settled = true;\n        audio.removeEventListener("playing", started);',
         'settled = true;\n        clearTimeout(leaseTimer); clearTimeout(leaseDeadline);\n        audio.removeEventListener("playing", started);')
    once('const started = () => {\n        if (!begun && run.current()',
         'const lease = async () => {\n'
         '        if (settled || !run.current()) return;\n'
         '        leaseDeadline = setTimeout(()=>finish(new Error("not_current")),1500);\n'
         '        try { await confirmPlayable(partIndex,run); if (!settled) leaseTimer=setTimeout(lease,450); }\n'
         '        catch(e) { finish(e); } finally { clearTimeout(leaseDeadline); }\n'
         '      };\n      const started = () => {\n        if (!begun && run.current()')
    once('audio.src = url;\n      audio.play().catch(finish);','audio.src = url;\n      leaseTimer=setTimeout(lease,450);\n      audio.play().catch(finish);')
    once('ahead = fetchSegmentWav(indices[n+1],run).then(url=>({url}),err=>({err}));\n          }\n        });',
         'ahead = fetchSegmentWav(indices[n+1],run).then(url=>({url}),err=>({err}));\n          }\n        },idx);')
    once('stopPlayback(msg); clearPerformance();','stopPlayback(msg,err?.status===409 || err?.message==="not_current"); clearPerformance();')
    once('else if ($("btn-menu").getAttribute("aria-expanded") === "true") setMenuOpen(false);','else if ($("btn-menu").getAttribute("aria-expanded") === "true") setMenuOpen(false);\n      else if (state.session && state.turn && !state.privateMode) stopPlayback("",true);')
    return text.encode("utf8")


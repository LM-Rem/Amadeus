"""Optional owner-approved local media on the SAME formal s5 HTTPS browser.

No upload, new listener, cloud provider, fixture switch, model discovery at
construction, or different storage. Unselected capabilities never probe assets.
"""
from pathlib import Path
from .web_component_operator_binding import need
from .web_component_daily import Handler, _MediaPolicy
from .web_component_formal_dual import FormalDualGate
from .web_component_operator_host import _verified_config
from .web_component_avatar import ComponentAvatar
from .web_component_perception import ComponentPerception,ComponentLocalVision,ComponentLocalASR,ComponentBridgeASR
from .web_component_speech import ComponentPresentedLoopbackModel,PresentationMailbox,ComponentSpeech
from .web_component_bridge_model import ComponentBridgeModel
from .web_pc_bridge import LocalPCExecutor
from .web_voice import F1VoiceBackend

ROLE_GET=frozenset(("/api/live-avatar-pack","/live-stage-frame"))
ROLE_POST=frozenset(("/api/live/avatar/authorize","/api/live/avatar/check","/api/live/avatar/release"))
ASR=frozenset(("/api/live/asr",))
VISION=frozenset(("/api/live/vision/frame","/api/live/vision/clear"))
SPEAK=frozenset(("/api/current76/speak","/api/live/settings"))

def validate_caps(c):
    # parse_config separately fixes exact fields, SHA, model ID and local-only paths.
    caps=c["capabilities"];pc=c["node"]=="pc"
    need(caps["avatar"]["kind"] in ("disabled","local-pinned"),"formal309_avatar_scope")
    for key,value in (("asr","pc-local-sensevoice"),("vision","pc-local-vision"),("speech","pc-local-voice")):
        need(caps[key]["kind"]=="disabled" or pc and caps[key]["kind"]==value or
             (not pc and key=="asr" and caps[key]["kind"]=="pc-bridge-sensevoice"),"formal309_local_media_only")
    return any(caps[k]["kind"]!="disabled" for k in ("avatar","asr","vision","speech"))

def presented(c):
    caps=c["capabilities"]
    return caps["avatar"]["kind"]!="disabled" or caps["vision"]["kind"]!="disabled"

class _BoundVision(ComponentLocalVision):
    def ticket(self):
        # Preserve the optional #307 approved-weight pin on this SAME object as
        # well as the #246 resident/vision checks before and after dispatch.
        ticket=super().ticket();pin=self.backend._reviewed_weights
        return ticket if pin is None or ticket==pin else None

def _role(path,digest):
    from tools.component_identity_workflow295 import protect
    p=Path(path)
    # ACL read-only; do not create the directory, fix permissions or scan assets.
    # Each actual delivery additionally verifies canonical path, identity, size,
    # whole SHA and all 33 pinned members via ComponentAvatar.
    protect(p.parent,p)
    return ComponentAvatar(p,digest)

def cloud_asr(gate,cfg):
    c=_verified_config(cfg)
    need(type(gate) is FormalDualGate and gate.node=="cloud" and c["purpose"]=="formal-plan" and
         (c["pair"],c["epoch"],c["node"],cfg.digest)==(gate.store.pair,gate.e["epoch"],gate.node,gate._grant["config_sha256"]["cloud"]),"formal309_owner_config_mismatch")
    validate_caps(c);return c["capabilities"]["asr"]["kind"]=="pc-bridge-sensevoice"

def install(s,base,gate,cfg,*,shared=None):
    if cfg is None:return base
    c=_verified_config(cfg)
    need(type(gate) is FormalDualGate and s.daily.admission is gate and s.daily.store is gate.store
         and c["purpose"]=="formal-plan" and (c["pair"],c["epoch"],c["node"])==(gate.store.pair,gate.e["epoch"],gate.node)
         and cfg.digest==gate._grant["config_sha256"][gate.node],"formal309_owner_config_mismatch")
    if not validate_caps(c):return base
    caps=c["capabilities"];d=s.daily
    need(d.perception is None and d.avatar is None and s.server_address[0]=="127.0.0.1","formal309_operator_only")
    avatar=caps["avatar"];asr=vision=None
    with gate.admitted():
        if avatar["kind"]=="local-pinned":
            d.avatar=_role(avatar["path"],avatar["sha256"])
            if type(d.run.backend) is ComponentBridgeModel:
                # #293 keeps EXACTLY the same model, hub and independently verified
                # Web/QQ scopes. Pose is used only within a current Web turn.
                d.run.backend.presentation=PresentationMailbox()
        if caps["asr"]["kind"]=="pc-bridge-sensevoice":
            from .web_component_shared_pc293 import SharedQQWebMount
            need(type(shared) is SharedQQWebMount and shared.asr309 and shared.gate is gate and shared.server is s
                 and shared.model is d.run.backend and shared.web_available(),"formal309_approved_shared_worker_required")
            asr=ComponentBridgeASR(shared.hub)
        elif caps["asr"]["kind"]!="disabled":asr=ComponentLocalASR(LocalPCExecutor())
        if caps["vision"]["kind"]!="disabled":
            need(d.run.backend.model==caps["llm"]["model"] and type(d.run.backend) is ComponentPresentedLoopbackModel,
                 "formal309_exact_vision_backend")
            vision=_BoundVision(d.run.backend)
        if asr or vision:d.perception=ComponentPerception(asr=asr,vision=vision)
        speech=caps["speech"]["kind"]!="disabled"
        if speech:
            need(c["node"]=="pc" and caps["speech"]["voice"]=="F1" and d.speech is None,"formal309_local_f1_only")
            d.speech=ComponentSpeech(d.store,F1VoiceBackend(),enabled=True)
        s.voice=_MediaPolicy(s)
    get=ROLE_GET if d.avatar is not None else frozenset()
    post=(ROLE_POST if d.avatar is not None else frozenset()) | (ASR if asr else frozenset()) | (VISION if vision else frozenset()) | (SPEAK if speech else frozenset())
    # On the standalone PC permit clearing the current lane (no private model route).
    # Do not enable it on the shared cloud worker whose existing authority is ordinary-only.
    if c["node"]=="pc":post=post|frozenset(("/api/live/private/mode",))
    class ApprovedMedia(base):
        # Only named paths bypass the *route list*; the same owner cookie, CSRF,
        # consent, ticket and #282 per-response and operation guards still run.
        def _get(h):
            if h.path not in get:return super()._get()
            h._guard();return Handler._get(h)
        def _post(h):
            if h.path not in post:return super()._post()
            h._guard();return Handler._post(h)
    return ApprovedMedia

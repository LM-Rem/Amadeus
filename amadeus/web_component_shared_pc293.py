"""Two independent owner scopes sharing one enrolled PC worker/native runtime.

QQ owns its own gateway lifecycle. Browser access retains session/CSRF and its
own scope. The shared compute credential is a common dependency, not a license
to infer one scope from the other. Optional paid Web remains separately signed.
"""
from pathlib import Path
import sqlite3
from hashlib import sha256
from threading import Event
from copy import deepcopy
from . import web_component_formal_activation as a
from . import web_component_formal_web_routes as web
from .web_component_operator_qq290 import QQCloudMount,InstalledQQ
from .web_component_operator_binding import need
from .web_component_speech import ComponentSpeech,ComponentPCVoice

class WebApproval:
    """Independent existing #286 installed Web grant; removing only its mount
    file cancels only browser use. Shared PC-grant revocation stops both."""
    def __init__(self,installation):
        from tools import component_control_boot282 as boot
        need(type(installation) is InstalledQQ and installation.gate.node=="cloud","shared_cloud_install_required")
        self.install=installation;self.gate=installation.gate;self.grant=deepcopy(installation.pcgrant);self.files={}
        self._revoked=False
        def read(path):
            path=boot.strict(path);boot.admin_owned(path);raw=boot.read(path,65536)
            h=sha256(raw).hexdigest();self.files[path]=h
            return boot.json_bytes(raw),h
        p=self.install.root;self.manifest=p/"web-routes-286.json";d,_=read(self.manifest);self.files.pop(self.manifest);self.doc=deepcopy(d)
        a._obj(d,("format","pc_grant_sha256","paid_grant_sha256","budget_path","secret_path"))
        need(d["format"]=="amadeus-formal-web-mount-v1","shared_web_manifest")
        grant,h=read(p/"web-pc-grant-286.json")
        need(h==d["pc_grant_sha256"] and grant==self.grant,"shared_same_pc_worker_grant")
        self.route=web.verify(self.gate,grant,web.PC)["route"]
    def granted(self):
        if self._revoked:return False
        from tools import component_control_boot282 as boot
        try:
            for p,h in self.files.items():
                boot.admin_owned(boot.strict(p));need(sha256(boot.read(p,65536)).hexdigest()==h,"shared_web_grant_drift")
            boot.admin_owned(boot.strict(self.manifest));now=boot.json_bytes(boot.read(self.manifest,65536))
            a._obj(now,("format","pc_grant_sha256","paid_grant_sha256","budget_path","secret_path"))
            need(all(now[k]==self.doc[k] for k in ("format","pc_grant_sha256")),"shared_web_grant_drift")
            # Do not silently re-enable an installation after drift or expiry.
            need(web.verify(self.gate,self.grant,web.PC)["route"]==self.route,"shared_web_grant")
        except Exception:self._revoked=True
        return not self._revoked

class SharedQQWebMount(QQCloudMount):
    """Independent Web/QQ scope, one exact ComponentBridgeModel and hub."""
    def __init__(self,installation,cold_review,*,media_config=None):
        super().__init__(installation,cold_review)
        self.asr309=False
        if media_config is not None:
            from .web_component_formal_media309 import cloud_asr
            self.asr309=cloud_asr(self.gate,media_config)
            if self.asr309:
                from .web_component_bridge_model import ComponentBridgeModel
                from .web_component_perception import ComponentPerceptionHub
                # No job, listener or runtime exists yet. Exactly one active hub.
                self.hub=ComponentPerceptionHub();self.model=ComponentBridgeModel(self.hub,self.route["model"])
        self.web_approval=WebApproval(installation)
        from .web_component_shared_paid311 import installed as install_paid
        self.paid_web=None;self.paid_web_refused=False
        try:self.paid_web=install_paid(self,self.web_approval.doc)
        except (ValueError,OSError,TypeError,KeyError,sqlite3.Error):self.paid_web_refused=True
        self.qq_stop=Event()  # separate; QQ stop cannot terminate shared hub
        self._web_cancelled=False

    def _cancel_web(self):
        if not self._web_cancelled:
            self._web_cancelled=True
            if self.server is not None:
                with self.server.gate:
                    # Daily.reset cancels only that browser's pending event,
                    # retained answer handles and owned speech. Never clear
                    # the shared runtime or the QQ inbox / QQ active event.
                    for token,lane in tuple(self.server.daily.sessions.items()):
                        self.server.daily.reset(token,lane)
                    self.server.daily.auto_speak=False

    def web_available(self):
        if self.stop.is_set() or not self.web_approval.granted():
            self._cancel_web();return False
        return not self._web_cancelled

    def web_check(self):
        with self.gate.admitted():
            need(self.web_available(),"shared_web_scope_revoked")
            need(self.server is not None and self.server.daily.run.backend is self.model,"shared_native_binding")

    def check(self):
        need(not self.stop.is_set(),"shared_worker_closed")
        web_ok=self.web_available()
        qq_ok=self.qq_granted()
        if not qq_ok:self.cancel_qq()
        need(web_ok or qq_ok,"shared_worker_no_authority")
        if self.server:
            need(self.server.daily.run.backend is self.model and not any(
                x.get("private") for k,x in self.server.daily.sessions.items() if k in self.server.sessions),"shared_native_scope")

    def allowed_asr(self,packet):
        from .web_component_perception import ASR_MODEL
        return [ASR_MODEL] if self.asr309 and self.server and self.web_available() and ASR_MODEL in packet.get("asr_models",[]) else []

    def allowed_voices(self,packet):
        voice=self.route["voice"]
        voices=super().allowed_voices(packet)
        if voice and self.web_available() and voice in packet.get("tts_voices",[]) and voice not in voices:voices.append(voice)
        return voices

    def attach(self,server,base):
        handler=super().attach(server,base)
        voice=self.route["voice"]
        if voice:
            server.daily.speech=ComponentSpeech(self.gate.store,ComponentPCVoice(self.hub,voice),enabled=True)
        server.daily.web_access_check=self.web_check
        if self.paid_web is not None:handler=self.paid_web.attach(server,handler)
        return handler

    def close(self):
        try:
            if self.paid_web is not None:self.paid_web.close()
        finally:super().close()


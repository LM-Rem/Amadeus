"""Explicit QQ text-only attachment for the installed #282 runtime.

No authority is derived from an ordinary browser or the core startup grant.
The QQ owner/app, old four files, PC checkpoint paths and fixed external
destination are #285/#289 signed. The separately signed PC compute route
constrains the existing worker identity, resident weights and bearer. No
public listener, paid path, proactive path or media capability is mounted.
"""
from contextlib import contextmanager,ExitStack
from copy import deepcopy
from hashlib import sha256
from hmac import compare_digest
from pathlib import Path
from threading import Event,Thread
import json,re
from . import web_component_formal_activation as a
from . import web_component_formal_qq as qq
from . import web_component_formal_web_routes as web_routes
from . import web_component_qq_peer_checkpoint as pc
from .web_component_operator_services import _peer_listener
from .web_component_operator_binding import need
from .web_component_speech import ComponentVoiceHub
from .web_component_bridge_model import ComponentBridgeModel

FMT="amadeus-operator-qq-mount-290-v1"
WORKER="/api/live/pc-bridge/exchange"

class InstalledQQ:
    """Each explicit command consumes one independently installed mount. A
    changed or removed grant/manifest closes authority even during egress."""
    def __init__(self,gate,profile,*,other_ports):
        from tools import component_control_boot282 as boot
        self.gate=gate;self.profile=profile;self.files={};self.root=boot._root()
        def get(name,expected=None):
            path=boot.strict(self.root/name);boot.admin_owned(path);raw=boot.read(path,65536)
            h=sha256(raw).hexdigest()
            if expected is not None:need(a.HEX.fullmatch(expected) and h==expected,"qq_install_file_drift")
            self.files[path]=h;return boot.json_bytes(raw)
        self.doc=get("qq-mount-290.json")
        d=a._obj(self.doc,("format","node","qq_grant_sha256","live_spec_sha256","pc_grant_sha256","pc_retention"))
        need(d["format"]==FMT and d["node"]==gate.node,"qq_install_node")
        self.grant=get("qq-owner-grant-290.json",a._hex(d["qq_grant_sha256"]))
        self.payload,self.binding=qq.validated(profile,self.grant)
        p=self.payload;need(p["profile"]==gate.binding and "live_config_sha256" in p and p["route"]=="pc-bridge","qq_install_live_required")
        self.live=self.pcgrant=self.retention=None
        if gate.node=="cloud":
            need(d["pc_retention"] is None,"qq_install_cloud_shape")
            live=self.live=get("qq-live-spec-290.json",a._hex(d["live_spec_sha256"]))
            a._obj(live,("credentials_dir","network_pins","peer_port","peer_lane"))
            need(a.digest(live)==p["live_config_sha256"],"qq_install_live_binding")
            self.pcgrant=get("web-pc-grant-286.json",a._hex(d["pc_grant_sha256"]))
            route=web_routes.verify(gate,self.pcgrant,web_routes.PC)["route"]
            need(route["model"]==p["model"],"qq_pc_model_mismatch")
            gate._lane(live["peer_lane"],server=False);port=live["peer_port"]
        else:
            need(d["pc_grant_sha256"] is None and d["live_spec_sha256"] is None,"qq_install_pc_shape")
            r=self.retention=a._obj(d["pc_retention"],("path","floor","lane","port"))
            need(p["pc_retention_sha256"]==a.digest({"path":r["path"],"floor":r["floor"]}),"qq_install_retention_binding")
            for k in ("path","floor"):
                path=Path(r[k]);need(path.is_absolute() and path.resolve()==path,"qq_install_path")
            gate._lane(r["lane"],server=True);port=r["port"]
        need(type(port) is int and 1024<=port<=65535 and port not in other_ports,"qq_separate_peer_port")
        need(self.granted(),"qq_install_authority")

    def granted(self):
        try:
            from tools import component_control_boot282 as boot
            for p,h in self.files.items():
                boot.admin_owned(boot.strict(p));need(sha256(boot.read(p,65536)).hexdigest()==h,"qq_install_file_drift")
            self.gate.require_ready();_,b=qq.validated(self.profile,self.grant);need(b==self.binding,"qq_install_grant_drift")
            if self.pcgrant:web_routes.verify(self.gate,self.pcgrant,web_routes.PC)
            return True
        except Exception:return False

    def provision(self,cold_review):
        need(self.granted(),"qq_install_authority")
        if self.gate.node=="cloud":
            return qq.provision(self.profile,self.grant,self.gate,cold_review=cold_review)
        r=self.retention;pc.PCRetention.provision(r["path"],r["floor"],gate=self.gate,profile=self.profile,grant=self.grant)
        return {"pc_retention_provisioned":True,"production_channel_started":False}

    @contextmanager
    def pc_listener(self):
        need(self.gate.node=="pc" and self.granted(),"qq_install_pc_required")
        r=self.retention
        with pc.PCRetention(r["path"],r["floor"],gate=self.gate,profile=self.profile,grant=self.grant) as retention:
            witness=pc.PCWitness(self.gate,retention)
            class Guarded:
                def respond(_,env):
                    need(self.granted(),"qq_install_authority");return witness.respond(env)
            srv=_peer_listener(pc._handler(Guarded()),r["port"],self.gate._lane(r["lane"],server=True))
            th=Thread(target=srv.serve_forever,kwargs={"poll_interval":.1},daemon=True);th.start()
            try:yield
            finally:srv.shutdown();th.join(5);srv.server_close()

class QQCloudMount:
    """One real #282 server's native runtime, one signed existing bridge
    worker, and the existing formal QQ gateway. Worker is not a Web session.
    All received media capability lists are dropped before the native hub.
    """
    def __init__(self,installation,cold_review):
        need(type(installation) is InstalledQQ and installation.gate.node=="cloud" and installation.granted(),"qq_cloud_install")
        self.install=installation;self.gate=installation.gate;self.review=cold_review
        self.route=deepcopy(web_routes.verify(self.gate,installation.pcgrant,web_routes.PC)["route"])
        self.hub=ComponentVoiceHub()
        self.model=ComponentBridgeModel(self.hub,self.route["model"])
        self.server=None;self.worker=None;self.seq=-1;self.stop=Event();self.qq_stop=self.stop;self.thread=None;self._worker_state=None;self._lane=None;self.features_install=None;self._features_revoked=False

    def check(self):
        need(not self.stop.is_set() and self.install.granted(),"qq_install_authority")
        if self.server:
            need(self.server.daily.run.backend is self.model and not any(x.get("private") for k,x in self.server.daily.sessions.items() if k in self.server.sessions),"qq_native_scope")

    def cancel_qq_inference(self):
        # Stop only this channel's pending inference before a shared worker
        # can claim it. The ledger is finalized by its own owner/thread.
        with self.gate.lock:
            lane=self._lane
            if lane is not None:
                with lane.dialogue._gate:
                    if lane.dialogue._active is not None:lane.dialogue._active.set()
    def cancel_qq(self):
        self.qq_stop.set();self.cancel_qq_inference()
    def prepare_features(self):
        # Called ONLY for the distinct, explicit feature startup command.
        from .web_component_formal_qq_features294_install import InstalledQQFeatures
        need(self.server is None and self.features_install is None,"qq_features_explicit_install_required")
        self.features_install=InstalledQQFeatures(self.install,self.hub)
    def qq_granted(self):
        return not self.qq_stop.is_set() and self.install.granted()
    def allowed_asr(self,packet):return []  # Only separately authorized ordinary Web accepts a mic draft.
    def allowed_voices(self,packet):
        feature=self.features_install
        voice=feature.voice() if feature is not None and not self._features_revoked and self.qq_granted() else None
        return [voice] if voice and voice in packet.get("tts_voices",[]) else []
    def before_exchange(self):
        if self.features_install is not None and not self._features_revoked and not self.features_install.granted():
            # Only feature authority was lost; cancel the current QQ event,
            # not its independent text lane or any shared Web turn.
            self._features_revoked=True;self.cancel_qq_inference()
    def pc_online(self):
        with self.gate.admitted():
            if self.model.weights()==(self.worker,self.route["weights"]):return True
            return False if self._worker_state is False else None

    def exchange(self,bearer,packet):
        with self.gate.admitted():
            self.check();r=self.route
            need(type(bearer) is str and bearer.isascii() and bearer.startswith("Bearer ") and 39<=len(bearer)<=512
                 and compare_digest(sha256(bearer[7:].encode("ascii")).hexdigest(),r["token_sha256"]),"qq_pc_credential")
            need(type(packet) is dict and type(packet.get("instance")) is str and re.fullmatch(r"[a-f0-9]{32}",packet["instance"])
                 and type(packet.get("seq")) is int and packet["seq"]>self.seq,"qq_pc_worker_sequence")
            self.before_exchange()
            pkt=deepcopy(packet);m=r["model"]
            present=m in pkt.get("llm_models",[]) and m in pkt.get("memory_plan_models",[]) and m in pkt.get("history_window_models",[]) and pkt.get("history_window_weights",{}).get(m)==r["weights"]
            if r["worker"]=="pin-first-authenticated-session":
                need(self.worker==pkt["instance"] or self.worker is None and present,"qq_pc_worker")
            else:need(pkt["instance"]==r["worker"],"qq_pc_worker")
            pkt.update(llm_models=[m] if present else [],history_window_models=[m] if present else [],memory_plan_models=[m] if present else [],
                       history_window_weights={m:r["weights"]} if present else {},tts_voices=self.allowed_voices(pkt),asr_models=self.allowed_asr(pkt),llm_vision_models=[])
            out=self.hub.exchange(pkt);self.seq=pkt["seq"];self.worker=pkt["instance"]
            # Only an authenticated explicit worker closing packet establishes
            # offline; a timeout, mismatched digest, missing catalog is unknown.
            closing=packet["pull"] is False and packet["active"] is None and not any(packet.get(k) for k in ("llm_models","tts_voices","asr_models"))
            self._worker_state=False if closing else None
            return out

    def attach(self,server,base):
        from .web_component_operator_entry import AuthorizedDaily
        need(self.server is None and type(server.daily) is AuthorizedDaily and server.daily.admission is self.gate
             and server.daily.store is self.gate.store and server.daily.run.backend is self.model
             and server.server_address[0]=="127.0.0.1","qq_native_operator_mount")
        self.server=server;m=self
        class Mounted(base):
            def _post(h):
                if h.path!=WORKER:return super()._post()
                h._guard()
                need(not any(h.headers.get_all(k) for k in ("Origin","Cookie","Referer","X-CSRF-Token","Forwarded","X-Forwarded-For","X-Forwarded-Host","X-Forwarded-Proto","Sec-Fetch-Site"))
                     and len(h.headers.get_all("Authorization",[]))==1,"qq_worker_headers")
                header=h.headers["Authorization"]
                need(type(header) is str and header.startswith("Bearer ") and header.isascii() and len(header)<=512
                     and compare_digest(sha256(header[7:].encode("ascii")).hexdigest(),m.route["token_sha256"]),"qq_pc_credential")
                data=h._body(limit=4*1024*1024)
                with m.gate.admitted():
                    out=m.exchange(header,data);return h._json(200,out)
        return Mounted

    def start(self):
        need(self.server is not None and self.thread is None,"qq_explicit_start_required")
        def run():
            try:
                # The signed worker must actually be online with the specified
                # resident digest. No probing other models, no browser token.
                while not self.qq_stop.is_set():
                    need(self.qq_granted(),"qq_install_authority")
                    if self.model.weights()==(self.worker,self.route["weights"]):break
                    if self.qq_stop.wait(.4):return
                if self.qq_stop.is_set():return
                i=self.install
                # PC retention may be finishing its own boot. Retry only
                # failed connection before an active QQ lane exists.
                while not self.qq_stop.is_set():
                    started=False
                    try:
                        with qq.mount(self.server,self.gate,i.profile,i.grant,cold_review=self.review,still_granted=self.qq_granted,
                                      live=True,live_spec=i.live) as lane:
                            started=True
                            self._lane=lane
                            if self.features_install is not None:
                                self.features_install.attach(lane,pc_online=self.pc_online)
                            lane.enable()
                            print(json.dumps({"qq_mount":"text_authorized","delivery_confirmed":False}),flush=True)
                            lane.serve(self.qq_stop);return
                    except (ConnectionRefusedError,TimeoutError):
                        # Uncertainty after starting must never trigger resend.
                        if started:raise
                        if self.qq_stop.wait(1):return
            except Exception:
                print(json.dumps({"qq_mount":"refused_or_interrupted","delivery_confirmed":False}),flush=True)
            finally:self._lane=None;self.qq_stop.set()
        print(json.dumps({"qq_mount":"awaiting_signed_pc_worker","delivery_confirmed":False}),flush=True)
        self.thread=Thread(target=run,daemon=True,name="formal-qq-290");self.thread.start()

    def close(self):
        self.stop.set();self.cancel_qq()
        if self.thread is not None:
            self.thread.join(30)
            need(not self.thread.is_alive(),"qq_stop_uncertain")
        self.server=None


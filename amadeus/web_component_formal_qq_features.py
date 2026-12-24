"""Independent owner grant for the existing native QQ media/follow-up engine.

No second model, provider, hub, ledger, pairing or default QQ capability. All
operations execute inside the existing FormalQQ peer+dirty checkpoint boundary.
The optional current-text cloud grant is separately signed; only a fake provider
can be injected in this release (the true API driver remains unmounted).
"""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path,PureWindowsPath,PurePosixPath
import re
import json
import time
from contextlib import closing
from http.client import HTTPSConnection
import ssl
from hmac import compare_digest
from tempfile import TemporaryDirectory
from threading import local
from contextlib import contextmanager

from . import web_component_formal_activation as a,web_component_formal_qq as qq
from . import web_component_formal_dual as f
from . import web_component_offline_migration as old
from .web_component_persistent_qq import _RoutedDialogue
from .web_component_qq_proactive import ComponentQQSources,ComponentQQDispatch
from .web_component_current_cloud import ComponentCloudCurrent
from .web_component_qq_media import _sticker_fingerprints
from .web_component_speech import ComponentPCVoice
from .web_component_bridge_model import ComponentBridgeModel
from .qq_proactive import QQProactiveOutbox,Policy
from .qq_media import StickerCatalog,installed_silk_encoder
from .qq_cloud_budget import _valid_route
from .qq_transport import QQReceipt
from .qq_channel import ChannelError

FORMAT="amadeus-qq-independent-functional-grant-v1"
FEATURES="local-media-followup"
CLOUD="current-text-cloud-only"
need=qq.need
_ID=re.compile(r"[A-Za-z0-9_-]{1,128}\Z")


def message(p):
    return b"Amadeus/s5/qq-functional-grant/v1\0"+p["scope"].encode("ascii")+b"\0"+a._json(p).encode("ascii")


def _path_text(v):
    need(type(v) is str and 0<len(v)<=1024 and v.isprintable(),"qq_feature_path")
    p=PureWindowsPath(v) if PureWindowsPath(v).drive else PurePosixPath(v)
    need(p.is_absolute() and str(p)==v and ".." not in p.parts,"qq_feature_path")


def _payload(profile,qq_grant,p,scope):
    need(scope in (FEATURES,CLOUD),"qq_feature_scope")
    owner,binding=qq.validated(profile,qq_grant)
    common=("format","scope","qq_grant","approval","from_ms","until_ms")
    extra=("voice","stickers","auto_media","proactive","followup") if scope==FEATURES else ("model","host","path","fallback")
    a._obj(p,common+extra+(("credential_file","credential_sha256") if scope==CLOUD and "credential_file" in p else ()))
    if scope==CLOUD and "credential_file" in p:_path_text(p["credential_file"]);a._hex(p["credential_sha256"])
    need((p["format"],p["scope"],p["qq_grant"])==(FORMAT,scope,binding) and
         a._uuid(p["approval"]) not in (owner["approval"],owner["cold_approval"],profile.validate()[1]["approval"]),"qq_feature_separate_approval")
    f._window(p,f._now())
    need(owner["from_ms"]<=p["from_ms"] and p["until_ms"]<=owner["until_ms"],"qq_feature_window")
    if scope==FEATURES:
        from .web_component_speech import _VOICES
        # Actual PC voice is the existing worker-side known label only.
        need(p["voice"] is None or type(p["voice"]) is str and p["voice"] in _VOICES,"qq_feature_voice")
        need(all(type(p[k]) is bool for k in ("auto_media","proactive","followup")) and
             (not p["followup"] or p["proactive"]) and
             (not p["auto_media"] or p["voice"] is not None or p["stickers"] is not None),"qq_feature_policy")
        if p["stickers"] is not None:
            d=a._obj(p["stickers"],("root","files"));_path_text(d["root"])
            need(type(d["files"]) is dict and 1<=len(d["files"])<=32 and
                 all(type(k) is str and _ID.fullmatch(k) for k in d["files"]),"qq_catalog_shape")
            for h in d["files"].values():a._hex(h)
    else:
        need(type(p["fallback"]) is bool and _valid_route(p["model"],p["host"],p["path"]),"qq_cloud_signed_route")
    return owner


def verify_grant(profile,qq_grant,envelope,scope=FEATURES):
    env=deepcopy(envelope);p=a._envelope(env);_payload(profile,qq_grant,p,scope)
    e,_,_=profile.validate()
    profile.crypto.verify(e["roles"]["owner"]["key"],message(p),env["signature"])
    return p,a.digest(env)


def sign_grant(profile,qq_grant,payload,signer,*,confirmed_digest):
    p=deepcopy(payload);_payload(profile,qq_grant,p,p.get("scope"))
    need(confirmed_digest==a.digest(p) and callable(signer),"qq_feature_confirmation_required")
    e,_,_=profile.validate()
    sig=signer(message(p));profile.crypto.verify(e["roles"]["owner"]["key"],message(p),sig)
    return {"payload":p,"signature":sig}


def sign_enrolled_owner(profile,qq_grant,payload,owner_directory,secret,*,confirmed_digest):
    from tools import component_owner_identity280 as ids
    from .web_component_cold_capture import _dir
    p=deepcopy(payload);_payload(profile,qq_grant,p,p.get("scope"));e,_,_=profile.validate()
    need(confirmed_digest==a.digest(p) and callable(secret),"qq_feature_confirmation_required")
    folder=_dir(owner_directory);identity=ids.identity(folder/"public.json","owner");r=e["roles"]["owner"]
    need((identity["public_key"],identity["authority"],identity["domain"])==(r["key"],r["authority"],r["domain"]),"qq_feature_signed_owner_required")
    key=old._path(folder/"private.pk8")
    need(key.stat().st_size<=8192 and key.read_bytes().startswith(b"-----BEGIN " + b"ENCRYPTED PRIVATE KEY-----"),"qq_owner_key_encrypted_required")
    def sign(data):
        with TemporaryDirectory(prefix="amadeus-qq-features-owner-") as d:
            d=Path(d);m=d/"message";m.write_bytes(data)
            return ids._run(profile.crypto,("pkeyutl","-sign","-inkey",key,"-passin","stdin","-rawin","-in",m),
                            folder=d,secret=secret()).hex()
    return sign_grant(profile,qq_grant,p,sign,confirmed_digest=confirmed_digest)


def catalog_manifest(catalog):
    need(type(catalog) is StickerCatalog,"qq_owner_catalog_required")
    files=_sticker_fingerprints(catalog)
    need(set(files)==set(catalog.ids) and files,"qq_catalog_unavailable")
    root=catalog._root;_path_text(str(root))
    need(root.resolve()==root and root.is_dir() and root.name=="qq-stickers","qq_catalog_scope")
    return {"root":str(root),"files":files}


class FeatureAttachment:
    """Create in the installed cloud process before enabling the original
    FormalQQ lane. Bind same store and source proofs, unchanged old ledgers.
    No caller-controlled provider/codec or TTS fixture is accepted in live.
    """
    def __init__(self,lane,feature_grant,*,still_granted,voice=None,stickers=None,
                 pc_online=lambda:None,fixture_voice=None,fixture_encoder=None,
                 cloud_grant=None,cloud_still_granted=None,cloud_provider=None):
        need(type(lane) is qq.FormalQQ and not lane._enabled and lane.features is None and callable(still_granted)
             and callable(pc_online),"qq_feature_host_order")
        self.lane=lane;self.grant=deepcopy(feature_grant);self.still_granted=still_granted
        self.p,self.binding=verify_grant(lane.profile,lane.grant,self.grant)
        p=self.p;self.voice=voice;self.stickers=stickers;self.cloud=None;self.cloud_binding=None
        self.cloud_grant=deepcopy(cloud_grant);self.cloud_still_granted=cloud_still_granted;self.pc_online=pc_online
        need(still_granted() is True,"qq_feature_revoked")
        need((p["stickers"] is None)==(stickers is None) and (stickers is None or catalog_manifest(stickers)==p["stickers"]),"qq_signed_catalog_binding")
        if lane._live:
            cfg=lane.live_config
            need(type(cfg) is dict and (p["voice"] is None or cfg.get("allow_voice") is True) and
                 (not p["auto_media"] or cfg.get("auto_media") is True) and
                 (not p["proactive"] or cfg.get("allow_proactive") is True and cfg.get("proactive_extended") is True) and
                 (not p["followup"] or cfg.get("proactive_memory") is True) and
                 (stickers is None or cfg.get("auto_media") is True or set(stickers.ids)<=set(cfg.get("sticker_map",{}).values())),"qq_old_feature_scope")
            need(fixture_voice is None and fixture_encoder is None and cloud_provider is None,"qq_real_injected_provider_refused")
            if cloud_grant is not None:need(cfg.get("cloud_daily") is True and cfg.get("allow_cloud") is False,"qq_old_cloud_grant_disabled")
            if p["voice"] is not None:
                need(type(voice) is ComponentPCVoice and voice.voice==p["voice"] and type(lane.run.backend) is ComponentBridgeModel
                     and voice._hub is lane.run.backend._hub,"qq_signed_same_pc_voice")
                self.synth=self._synth;self.encoder=installed_silk_encoder()
                need(callable(self.encoder),"qq_local_silk_unavailable")
            else:
                need(voice is None,"qq_unapproved_voice");self.synth=self.encoder=None
        else:
            # Explicit synthetic lane only. Tests supply a fixed nonmusical
            # PCM silence/codec fixture or same-hub fake PC protocol.
            need(voice is None and ((p["voice"] is None and fixture_voice is None and fixture_encoder is None)
                 or p["voice"] is not None and callable(fixture_voice) and callable(fixture_encoder)),"qq_fixture_voice_binding")
            self.synth=fixture_voice;self.encoder=fixture_encoder
        if cloud_grant is not None:
            need(callable(cloud_still_granted) and cloud_still_granted() is True,"qq_cloud_separate_grant_required")
            c,self.cloud_binding=verify_grant(lane.profile,lane.grant,self.cloud_grant,CLOUD)
            need(c["approval"]!=p["approval"],"qq_cloud_independent_approval")
            b=lane.budget.status();need(b["enabled"] and b["cap"]==16 and
                    (b["model"],b["host"],b["path"])==(c["model"],c["host"],c["path"]),"qq_existing_cloud_budget_scope")
            self.c=c
            if lane._live:
                need("credential_file" in c and cloud_provider is None,"qq_signed_real_cloud_key_required")
                cloud_provider=SignedCurrentProvider(self)
            else:
                need("credential_file" not in c and callable(cloud_provider),"qq_fixture_cloud_required")
            self.cloud=ComponentCloudCurrent(lane.run.store,lane.budget,owner_id=lane.owner,provider=cloud_provider,enabled=False)
        else:
            need(cloud_provider is None and cloud_still_granted is None,"qq_cloud_separate_grant_required")
            self.c=None
        self.sources=None;self.outbox=None;self.dispatcher=None;self._last_tick=0.0;self._scope=local()

    def granted(self):
        try:
            p,d=verify_grant(self.lane.profile,self.lane.grant,self.grant)
            return self.still_granted() is True and p==self.p and d==self.binding and (
                self.stickers is None or catalog_manifest(self.stickers)==p["stickers"])
        except Exception:return False

    def cloud_allowed(self):
        if self.cloud is None or not self.granted():return False
        try:
            c,d=verify_grant(self.lane.profile,self.lane.grant,self.cloud_grant,CLOUD)
            return self.cloud_still_granted() is True and c==self.c and d==self.cloud_binding
        except Exception:return False

    def _online(self):
        # An explicit cloud or independently confirmed PC offline is the only
        # possible route. Unknown connectivity and timeout never fall back.
        if not self.cloud_allowed() or not self.c["fallback"]:return True
        try:return self.pc_online()
        except Exception:return None

    def _synth(self,ja,cancel,*,pc_only):
        need(pc_only is True and self.granted() and self.lane.permission(self.lane.owner) is not None,"qq_local_voice_scope")
        wav=self.voice.synthesize(ja,cancel)
        need(self.granted() and self.lane.permission(self.lane.owner) is not None,"qq_local_voice_scope")
        return wav

    def install(self):
        l=self.lane;p=self.p
        need(not l._enabled and l.features is None and self.granted(),"qq_feature_host_order")
        with l._peer_operation(),l.ledger.operation(),l.guard():
            if p["proactive"]:
                policy=Policy(daily_cap=16,quiet_start=None,quiet_end=None,cooldown_seconds=0)
                path=qq._files(l.ledger.active)["proactive"];old._path(path)
                out=self.outbox=QQProactiveOutbox(path,l.owner,clock=l.inbox.clock,policy=policy)
                self.sources=ComponentQQSources(l.run.store,clock=l.inbox.clock,policy=policy,enabled=True,
                    memory_enabled=p["followup"],allowed=lambda:l.permission(l.owner) is not None and self.granted(),
                    private=l._private,authority_node=l.run.store.node)
                self.dispatcher=ComponentQQDispatch(self.sources,out)
                l.transport.allow_proactive=True
            self.dialogue=_GrantedDialogue(owner_id=l.owner,inbox=l.inbox,receipt_db=qq._files(l.ledger.active)["dialogue"],
                runtime=l.run,transport=l.transport,guard=l.guard,permission_stamp=l.permission,
                enabled=False,sources=self.sources,proactive=self.outbox,resume_pending=None,cloud=self.cloud,pc_online=self._online,
                voice_fixture=self.synth,silk_fixture=self.encoder,stickers=self.stickers,automatic_media=p["auto_media"],features=self)
            l.dialogue=self.dialogue;l.features=self

    def enable(self):
        need(self.granted(),"qq_feature_revoked")
        if self.cloud is not None:self.cloud.configure(self.cloud_allowed())

    def close(self):
        if self.cloud is not None:self.cloud.invalidate(disable=True)

    @contextmanager
    def external_scope(self,kind):
        prev=getattr(self._scope,"kind",None);self._scope.kind=kind
        try:
            need(self.granted(),"qq_optional_feature_revoked");yield
        finally:self._scope.kind=prev

    def external_permitted(self):
        if getattr(self._scope,"kind",None) in ("media","proactive"):return self.granted()
        return True

    def tick(self):
        """Explicit/ready-loop source-bound follow-up, NOT an independent model
        call or hidden paid decision, respects old daily cap/activity/intent."""
        l=self.lane
        if self.dispatcher is None or l.permission(l.owner) is None or not self.granted():return "disabled"
        try:
            with l._peer_operation(),l.ledger.operation(),l.guard():
                if l.permission(l.owner) is None or not self.outbox.status(l.owner)["enabled"]:return "disabled"
                self.dispatcher.offer_current(l.owner)
                def permit(o):return l.permission(o) is not None and l.dialogue.activity_ok and self.granted()
                def transport(o,t,i):
                    with self.external_scope("proactive"):return l.transport.send(o,kind="text",content=t,msg_seq=1)
                return self.dispatcher.dispatch(l.owner,permitted=permit,guard=l.guard,transport=transport)
        except ChannelError as e:
            if str(e)=="qq_peer_lane_busy":return "busy"
            raise

    def due_tick(self):
        # Host calls only after original QQ gateway reports READY. No thread
        # started by installation; ordinary messages remain first priority.
        if self.dispatcher is None:return
        now=time.monotonic()
        if now-self._last_tick>=60:
            self._last_tick=now
            return self.tick()


class SignedCurrentProvider:
    """Only the independently signed QQ current-text grant may create this.
    Exact old route, signed key hash, existing 16-count debit before this
    invocation. No retry, redirect/proxy, media, history, or Web budget.
    """
    def __init__(self,attachment):
        self.attachment=attachment
        need(attachment.lane._live and "credential_file" in attachment.c,"qq_real_cloud_key_scope")
    def __call__(self,host,path,body,cancel,before_post):
        from .web_component_current_cloud import _request
        ft=self.attachment;c=ft.c;l=ft.lane
        need((host,path)==(c["host"],c["path"]) and ft.cloud_allowed() and callable(before_post),"qq_cloud_revoked")
        # Validate exact existing current-only request (no model-selectable route).
        try:msg=json.loads(body.decode("utf8"))["messages"][-1]["content"]
        except Exception:raise ValueError("qq_cloud_wire") from None
        need(body==_request(c["model"],host,path,msg) and not cancel.is_set(),"qq_cloud_wire")
        ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT);ctx.load_default_certs()
        with closing(HTTPSConnection(host,443,context=ctx,timeout=10)) as conn:
            conn.set_debuglevel(0);conn.connect()
            with l.guard():
                need(ft.cloud_allowed() and l.permission(l.owner) is not None and not cancel.is_set(),"qq_cloud_revoked")
                before_post()
                key=old._path(c["credential_file"])
                before=old._signature(key);need(0<before[2]<=1024,"qq_cloud_key_scope")
                raw=key.read_bytes().strip();need(old._signature(key)==before and 8<=len(raw)<=1024 and
                    all(33<=v<=126 for v in raw) and compare_digest(sha256(raw).hexdigest(),c["credential_sha256"]),"qq_cloud_key_mismatch")
                need(not cancel.is_set() and ft.cloud_allowed(),"qq_cloud_revoked")
                conn.sock.settimeout(2)
                conn.request("POST",path,body=body,headers={"Authorization":"Bearer "+raw.decode("ascii"),
                             "Content-Type":"application/json","Accept-Encoding":"identity"})
            conn.sock.settimeout(10)
            with conn.getresponse() as response:
                need(response.status==200 and response.getheader("Content-Encoding","identity").lower()=="identity" and
                    response.getheader("Content-Type","").split(";",1)[0].strip().lower()=="application/json","qq_cloud_bad_response")
                data=response.read(65537);need(len(data)<=65536 and not cancel.is_set(),"qq_cloud_bad_response")
                return data


class _GrantedDialogue(_RoutedDialogue):
    def __init__(self,*args,features,**kwargs):
        self.features=features
        super().__init__(*args,**kwargs)
    def _route(self,text):
        ft=self.features
        if ft.cloud is not None:ft.cloud.configure(ft.cloud_allowed())
        if not ft.granted():
            for prefix,code in (("/voice ","voice_unavailable"),("/sticker ","sticker_unavailable"),("/cloud ","cloud_not_authorized")):
                if text.startswith(prefix):return code,None
            return "local",None
        if self.cloud is not None and not ft.cloud_allowed() and text.startswith("/cloud "):return "cloud_not_authorized",None
        return super()._route(text)
    def _media_permission(self,stamp,event):
        return self.features.granted() and super()._media_permission(stamp,event)
    def _proof(self,*args,**kw):
        return self.features.external_permitted() and super()._proof(*args,**kw)
    def _media(self,*args,**kw):
        try:
            with self.features.external_scope("media"):return super()._media(*args,**kw)
        except ValueError:return "media_withdrawn",False
    def _cloud_access(self,stamp,event,reason):
        from .web_component_current_cloud import CloudCurrentAccess
        from contextlib import contextmanager
        @contextmanager
        def guarded():
            need(self.features.cloud_allowed(),"qq_cloud_revoked")
            with self._authorized(stamp,event):yield
        return CloudCurrentAccess(self.owner,"qq",reason,guarded,
                         lambda o:self.permission_stamp(o) if self.features.cloud_allowed() else None,self.pc_online)

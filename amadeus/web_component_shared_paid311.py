"""One explicit Web-only paid lane atop the enrolled Web+QQ shared host.

No second PC hub, no paid QQ ledger or secret fallback, and no automatic charge
when a bridge disappears. The separate signed policy may explicitly permit a
manual unknown-state choice; the previous policy stays confirmed-offline only.
"""
from copy import deepcopy
from contextlib import contextmanager
from hashlib import sha256
from pathlib import Path
import os

from . import web_component_formal_web_routes as routes
from . import web_component_formal_activation as a
from . import web_component_formal_dual as dual
from .web_component_operator_binding import need
from .web_component_web_current_cloud import WebCurrentAccess,_file

class SharedPaidWeb(routes.FormalRouteMount):
    """Separately checked grant and ledger; exactly one paid mount, same native store."""
    def __init__(self,shared,doc,*,read_grant,secret_reader,read_manifest=None):
        from .web_component_shared_pc293 import SharedQQWebMount
        need(type(shared) is SharedQQWebMount and shared.gate.node=="cloud","shared_paid_formal_host_required")
        a._obj(doc,("format","pc_grant_sha256","paid_grant_sha256","budget_path","secret_path"))
        need(doc["format"]=="amadeus-formal-web-mount-v1" and all(type(doc[k]) is str for k in
             ("paid_grant_sha256","budget_path","secret_path")),"shared_paid_explicit_binding")
        self.shared=shared;self._read_grant=read_grant;self._grant_pin=a._hex(doc["paid_grant_sha256"])
        self._read_manifest=read_manifest;self._manifest_pin={k:doc[k] for k in ("format","paid_grant_sha256","budget_path","secret_path")}
        pin,env=read_grant();need(pin==self._grant_pin,"shared_paid_grant_drift")
        p=routes.verify(shared.gate,env,routes.CLOUD)
        self._signed=p;self._valid=True;self._permit_unknown=p["route"]["review"]=="each-current-turn-when-unavailable"
        ledger=routes.WebTextLedger(Path(doc["budget_path"]),shared.gate,env)
        super().__init__(shared.gate,paid_grant=env,ledger=ledger,confirmed_pc_offline=shared.pc_online,secret=secret_reader)

    def granted(self):
        if self._valid:
            try:
                if self._read_manifest is not None:
                    now=self._read_manifest();a._obj(now,("format","pc_grant_sha256","paid_grant_sha256","budget_path","secret_path"))
                    need(all(now[k]==v for k,v in self._manifest_pin.items()),"shared_paid_grant_drift")
                current,_=self._read_grant()
                need(current==self._grant_pin,"shared_paid_grant_drift")
                dual._window(self._signed,self.gate.clock())
            except (ValueError,OSError,TypeError,KeyError):
                self._valid=False
        return self._valid and not self.shared.stop.is_set()

    def _bind(self,h,*,replace=False):
        # Independent signed Web paid scope must not require the Web-to-PC
        # grant, but it MUST still require the same native owner session/CSRF,
        # ordinary mode and actual peer admission gate. No second personality,
        # model runtime, bridge or saved history is assembled by this path.
        from .web_component_daily import Daily
        token,lane=h._owner();need(not lane["private"],"web_ordinary_required")
        s=h.server;g=self.gate
        need(self._server is s and self.granted(),"shared_paid_scope_revoked")
        base=Daily.access(s.daily,s,token,lane)
        @contextmanager
        def guard():
            with g.admitted(),base.guard():
                need(self.granted(),"shared_paid_scope_revoked")
                yield
                need(self.granted(),"shared_paid_scope_revoked")
        if token!=self._token or lane["epoch"]!=self._epoch:
            need(replace,"web_session_not_open")
            self._clear();self._token=token;self._epoch=lane["epoch"]
            x=WebCurrentAccess(self._owner,token,guard,lambda _:lane["epoch"],self._online,
                lambda v:v is self._confirmed,reason="explicit_pc_unavailable" if self._permit_unknown else "explicit_pc_offline")
            self._paid=routes.FormalPaidText(g,self.paid_grant,ledger=self._ledger,access=x,secret=self._secret)
        # Route mount only uses .guard; base LocalAccess identity belongs to
        # the real session for other fields.
        from .web_amf2_runtime import LocalAccess
        return token,LocalAccess(base.channel,guard,mode=base.mode,route=base.route)

    def attach(self,server,base):
        paid_handler=super().attach(server,base);m=self
        class Mounted(paid_handler):
            def _post(h):
                # Crucial: #286 standalone mount owns its private WORKER path;
                # shared service has exactly one existing authenticated worker.
                if h.path==m.WORKER:return base._post(h)
                if h.path.startswith(m.BASE) and not m.granted():
                    with h.server.gate:m._clear()
                    raise ValueError("shared_paid_scope_revoked")
                return super()._post()
            def _get(h):
                if h.path in ("/formal-web","/formal-web.js"):need(m.granted(),"shared_paid_scope_revoked")
                return super()._get()
            def _json(h,code,obj,*args,**kw):
                if h.path==m.BASE+"paid/review" and code==200:
                    state=m._online()
                    obj={**obj,"pc_state":"online" if state is True else "offline" if state is False else "unknown",
                         "unknown_state_manually_allowed":m._permit_unknown}
                return super()._json(code,obj,*args,**kw)
            def _reply(h,code,data,content_type,*args,**kw):
                if code==200 and h.path in (m.BASE+"paid/review",m.BASE+"paid/send") and not m.granted():
                    return super()._reply(503,b'{"error":"shared_paid_scope_revoked"}',"application/json",*args,**kw)
                if code==200 and h.path=="/api/logout":
                    with h.server.gate:m._clear()
                if code==200 and h.path=="/" and m.granted() and type(data) is bytes:
                    marker=b'<form id="chat-form"'
                    if data.count(marker)==1:
                        data=data.replace(marker,('<p class="modal-note"><a href="/formal-web">电脑不可用时：手动选择云端文字（每次明确收费确认）</a></p>').encode("utf8")+marker,1)
                if code==200 and h.path=="/formal-web" and type(data) is bytes:
                    msg=("此页只发送核对后的本轮文字，不传历史、不自动收费。电脑在线时拒绝。电脑状态未知时，"
                         +("仍可在主人逐次确认后发送。" if m._permit_unknown else "本次签权不允许发送，请先取得已认证离线状态。"))
                    data=data.replace(b"<main>",b'<main><p role="note">'+msg.encode("utf8")+'</p><a href="/">返回日常聊天</a>'.encode("utf8"),1)
                if code==200 and h.path=="/formal-web.js" and type(data) is bytes:
                    # Keep existing two-step UI. Make unknown/offline evidence
                    # visible inside the exact per-turn review before payment.
                    old=b'v.model+" @ "+v.host'
                    data=data.replace(old,b'v.model+" @ "+v.host+" / PC: "+v.pc_state',1)
                return super()._reply(code,data,content_type,*args,**kw)
        return Mounted

def installed(shared,doc):
    fields=[doc[k] for k in ("paid_grant_sha256","budget_path","secret_path")]
    if all(v is None for v in fields):return None
    from tools import component_control_boot282 as boot
    need(all(type(v) is str for v in fields),"shared_paid_explicit_binding")
    path=boot.strict(shared.install.root/"web-paid-grant-286.json")
    boot.admin_owned(path)
    # File and path must have their own private scope. The actual secret is
    # never read during mounting; only the fixed current-round request uses it.
    keypath=Path(doc["secret_path"])
    need(os.name=="posix" and keypath.is_absolute() and keypath.resolve()==keypath,"web_private_posix_credential_required")
    need(Path(doc["budget_path"])!=keypath,"shared_paid_distinct_budget");_file(keypath)
    def read():
        p=boot.strict(path);boot.admin_owned(p);raw=boot.read(p,32768)
        return sha256(raw).hexdigest(),boot.json_bytes(raw)
    def secret():
        _file(keypath)
        with keypath.open("rb") as f:contents=f.read(1026)
        need(len(contents)<=1025,"web_secret_unavailable")
        return contents.rstrip(b"\n").decode("ascii")
    manifest=shared.install.root/"web-routes-286.json"
    def read_manifest():
        p=boot.strict(manifest);boot.admin_owned(p);return boot.json_bytes(boot.read(p,65536))
    return SharedPaidWeb(shared,doc,read_grant=read,secret_reader=secret,read_manifest=read_manifest)

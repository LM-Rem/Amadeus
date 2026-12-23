"""Opt-in AMF1 business replica. No discovery, broker, provider or public node route."""
import argparse
from contextlib import closing, contextmanager
import getpass
import hmac
from http.server import ThreadingHTTPServer
import os
import re
from pathlib import Path
import sqlite3
import ssl
import stat
from threading import Thread
import time
from uuid import UUID

from . import web, web_provider_service as gate, web_private_tls, web_transport as wire
from .web_live_proactive import LiveProactive
from .web_replica_dialogue import PCDialogue
from . import web_voice
from .web_lan import _LanServer, _reject_encrypted_key, replica_admission, verify_replica_identity
from .web_private_pair import HOST
from .p9_pilot import certificate_id

_PC = "pc.db"
_JOURNAL = _PC + ".sync.sqlite3"
_OWNER = "owner.sqlite3"
_OWNER_APP = 0x414F3136
_TLS = {"ca", "cert", "key", "peer_sha256"}
_GET = {"/", "/app.js", "/style.css", "/api/session", "/api/state", "/api/replica/status"}
_POST = {"/api/login", "/api/logout", "/api/agenda", "/api/delete", "/api/history", "/api/sync", "/api/pc-followup"}
_CHAT_GET = "/api/pc-dialogue/models"
_CHAT = {"/api/pc-dialogue/"+name for name in ("mode","clear","start","show","stop")}
_SPEAK = "/api/pc-dialogue/speak"
_VOICES = ("F1","F2","F3","F4","F5","kurisu","amadeus","phone","pilot")
_PC_STATIC={"/":("index.html","text/html"),"/app.js":("replica.js","text/javascript"),
            "/pc-followup.js":("pc_followup148.js","text/javascript"),
            "/pc-stage.js":("pc_stage133.js","text/javascript"),"/asr134.js":("asr134.js","text/javascript")}
_ASSETS = Path(__file__).resolve().parent.parent / "clients" / "replica116"


_LIVE_UI = _ASSETS.parent / "live_ui"
_SHARED_STATIC = {
    "/live.css": ("live.css", "text/css"),
    "/pc_shared157.css": ("pc_shared157.css", "text/css"),
    "/pc_shared_media157.js": ("pc_shared_media157.js", "text/javascript"),
    "/pc_shared157.js": ("pc_shared157.js", "text/javascript"),
}
_PC_SYNC_PANEL = """<section class="control-group" aria-label="本机与云端同步">
  <span class="group-label">电脑与云端同步</span>
  <p id="pc-sync-status" class="modal-note" role="status" aria-live="polite">正在读取同步状态…</p>
  <div class="row-actions">
    <button id="pc-sync-toggle" class="btn-ghost" type="button" disabled>暂停同步</button>
    <button id="pc-sync-now" class="btn-ghost" type="button" disabled>立即同步</button>
    <button id="pc-model-refresh" class="btn-ghost" type="button">刷新本机模型</button>
  </div>
</section>"""


def _shared_bytes(name):
    # Callers pass only fixed names from the explicit table above (or the index).
    p = _LIVE_UI / name
    try:
        if p.resolve(strict=True) != p or not p.is_file() or p.stat().st_size > 262144:
            raise ValueError
        return p.read_bytes()
    except (OSError, ValueError):
        raise web._Problem(500, "shared_ui_unavailable") from None


def _shared_index(local_asr):
    """Project local capabilities into the actual cloud DOM; never run its cloud controller."""
    page = _shared_bytes("index.html").decode("utf-8").replace("\r\n", "\n")
    def required(needle, replacement):
        nonlocal page
        if page.count(needle) != 1:
            raise web._Problem(500, "shared_ui_contract_changed")
        page = page.replace(needle, replacement)

    # Scripts come exclusively from this entry's same-origin allowlist, even when the
    # cloud entry evolves. Unknown future script shapes fail closed instead of running.
    page = re.sub(r"<script\b[^>]*>\s*</script>", "", page, flags=re.I)
    if re.search(r"<script\b", page, re.I):
        raise web._Problem(500, "shared_ui_contract_changed")
    scripts = ["/pc-stage.js", "/pc-followup.js"]
    if local_asr:
        scripts.append("/asr134.js")
    scripts.extend(("/pc_shared_media157.js", "/pc_shared157.js"))
    required("</head>", '<link rel="stylesheet" href="/pc_shared157.css">\n' +
             "\n".join(f'<script src="{url}" defer></script>' for url in scripts) + "\n</head>")
    required("<body>", '<body data-pc-mode="shared">')
    required('<form id="chat-form"', '<div id="pc-asr-host" class="control-group" hidden></div>\n      <form id="chat-form"')
    required('<form id="settings-form"', _PC_SYNC_PANEL + '\n      <form id="settings-form"')
    # Replace only view-specific copy; ordinary edits to cloud wording must not
    # break the replica. Structural hooks, not translated labels, identify fields.
    def copy_for(hook, text):
        nonlocal page
        pattern = rf'(<[a-z]+\b[^>]*\b{hook}[^>]*>)[^<]*(</[a-z]+>)'
        page = re.sub(pattern, lambda m: m[1]+text+m[2], page, count=1)
    for hook, text in (
        ('class="tagline"', 'LOCAL REPLICA · AUTHORIZED TERMINAL ONLY'),
        ('class="gate-hint"', '使用本机独立口令登录。电脑离线时仍可使用；本机服务重启后需重新登录。'),
        ('id="pc-status-banner"', '当前连接：独立电脑副本'),
        ('class="modal-desc"', '从本机选择 Live2D 角色包。只在当前浏览器加载，不上传，也不写入同步库。'),
        *((f'id="{key}"', '待确认') for key in ("meta-node","meta-voice","meta-asr","meta-context")),
    ):
        copy_for(hook, text)
    page = re.sub(r'<a\b[^>]*href="/current76"[^>]*>[^<]*</a>', '<span class="link-quiet">本机独立会话</span>', page)
    page = page.replace('云语音请求一旦发出，即使按 Esc 也可能计费。', '只使用本机已启用的语音。')
    page = page.replace('例如 Maia / alloy / F1 / kurisu', '选择启动时已启用的本机声线')
    page = page.replace('模型与 API 设置', '本机模型与同步设置')

    # Keep visible but unavailable media buttons familiar without permitting capture or
    # file selection. Do not render a working API-key input or unimplemented history tabs.
    hidden = {"tab-memory", "tab-reflection", "set-vision-row", "set-key-row", "set-url-row",
              "a-clear-cache", "set-lang-row"}
    disabled = {"set-provider", "set-vision", "set-base-url", "set-api-key", "set-clear-key", "set-lang",
                "tab-memory", "tab-reflection", "a-clear-cache", "btn-video", "btn-screen", "btn-file141",
                "btn-video147", "btn-visual-recent", "btn-video-flip", "btn-video-close"}
    if not local_asr:
        disabled.add("btn-mic")
    def availability(m):
        tag, attrs, ident = m.group(1), m.group(2), m.group(3)
        if ident not in disabled | hidden:
            return m.group(0)
        if ident in hidden and not re.search(r"\shidden(?:\s|$)", attrs):
            attrs += " hidden"
        if ident in disabled:
            place = {"btn-video":"摄像头", "btn-screen":"共享屏幕", "btn-file141":"图片",
                     "btn-video147":"视频文件", "btn-mic":"语音输入"}.get(ident, "此项功能")
            label = place + ("：本机未启用语音识别" if ident == "btn-mic" else "：独立电脑副本不支持")
            attrs = re.sub(r'\s(?:title|aria-label)="[^"]*"', "", attrs)
            attrs += f' disabled title="{label}" aria-label="{label}"'
        return "<" + tag + attrs + ">"
    return re.sub(r'<([A-Za-z][\w-]*)(\s+[^<>]*?\bid="([^"]+)"[^<>]*)>', availability, page).encode("utf-8")


def _separate(tls, browser_cert, browser_key):
    if type(tls) is not dict or set(tls) != _TLS:
        raise ValueError("complete_node_identity_required")
    if any(os.path.samefile(browser_key, tls[name]) for name in ("ca", "key", "cert")):
        raise ValueError("separate_browser_and_node_identity_required")
    browser_pin = certificate_id(browser_cert)
    if browser_pin in (certificate_id(tls["cert"]), certificate_id(tls["ca"]), str(tls["peer_sha256"]).lower()):
        raise ValueError("separate_browser_and_node_identity_required")


@contextmanager
def mount_cloud(pair, *, port, tls, browser_cert, browser_key):
    """Mount only on the already-owned live AMF1 cloud pair, never reopen its DB.

    Explicit, pinned node mTLS on its own loopback socket. Use matching local/remote
    port numbers if the operator separately provisions a private forward.
    """
    if not isinstance(pair, gate._Pair) or pair.node != "cloud" or pair.done.is_set():
        raise ValueError("active_daily_cloud_pair_required")
    if any(os.path.lexists(p/"INSPECTION_ONLY") for p in pair.store.path.parents):
        raise ValueError("inspection_only")
    _separate(tls, browser_cert, browser_key)
    with pair.lock:
        pair._vector()
        if getattr(pair, "_live_replication_active", False):
            raise ValueError("replica_listener_already_active")
        pair._live_replication_active = True
        pair.contact_ttl = 15.0
    try:
        with pair.listener(port=port, tls=tls) as listener:
            listener.daemon_threads = False  # finish in-flight exchanges before releasing AMF1
            thread = Thread(target=listener.serve_forever, kwargs={"poll_interval": .05},
                            name="amadeus-daily-replica", daemon=True)
            thread.start()
            try:
                yield listener.server_port
            finally:
                listener.shutdown()
                thread.join()
    finally:
        with pair.lock:
            pair._live_replication_active = False
            del pair.contact_ttl


def _root(value, *, fresh=False):
    p = Path(value)
    if (not p.is_absolute() or p.resolve() != p or p.is_symlink() or
            any(os.path.lexists(a/"INSPECTION_ONLY") for a in (p, *p.parents))):
        raise ValueError("dedicated_pc_directory_required")
    if fresh:
        # Fail on an existing directory, even if empty: never adopt an old backup.
        p.mkdir(mode=0o700)
    s = p.stat()
    if not stat.S_ISDIR(s.st_mode) or (os.name == "posix" and
            (s.st_uid != os.geteuid() or s.st_mode & 0o077)):
        raise ValueError("private_pc_directory_required")
    return p


def _regular(p):
    s = p.lstat()
    if (p.resolve(strict=True) != p or not stat.S_ISREG(s.st_mode) or s.st_nlink != 1
            or os.name == "posix" and (s.st_uid != os.geteuid() or s.st_mode & 0o077)):
        raise ValueError("private_pc_file_required")


class _PCFollowup(LiveProactive):
    """Node-local delivery marks; never import unscoped or foreign-node suppression."""
    def __init__(self,pair,directory):
        super().__init__(pair,directory)
        identity=pair.store.identity()
        if not isinstance(identity,str) or str(UUID(identity))!=identity:
            raise ValueError("wrong_pc_replica")
        self._path=Path(directory)/("pc-followup148-"+identity+".json")

    def _load(self):
        try:
            if os.path.lexists(self._path): _regular(self._path)
        except (ValueError,OSError):
            raise ValueError("state_unavailable") from None
        return super()._load()


def init_pc(directory):
    root = _root(directory, fresh=True)
    pair = gate._Pair(root/_PC, "pc")
    try:
        with closing(sqlite3.connect(root/_OWNER)) as db, db:
            db.execute(f"PRAGMA application_id={_OWNER_APP}")
            db.execute("CREATE TABLE owner (singleton INTEGER PRIMARY KEY CHECK(singleton=1), identity TEXT NOT NULL)")
            db.execute("INSERT INTO owner VALUES(1,?)", (pair.store.identity(),))
        for name in (_OWNER, _PC, _JOURNAL):
            (root/name).chmod(0o600)
    finally:
        pair.stop()


class _PCPair(gate._Pair):
    """Retain the proven durable exchange; do not burn two idle TLS handshakes/second."""
    contact_ttl = 15.0

    def _loop(self):
        delay = 1.0
        while not self.done.is_set():
            self.wake.clear()
            try:
                self._round()
                with self.lock:
                    head, received = self._vector()
                    idle = self.ledger.current.paused or self._settled(self.ledger.current, head, received)
                timeout, delay = (12.0 if idle else .25), 1.0
            except (wire.TransportError, sqlite3.Error, ValueError, OSError) as error:
                with self.lock:
                    self.active, self.contact, self.was_settled = "offline", 0.0, False
                    self.error = str(error) if isinstance(error, wire.TransportError) else "transport_unavailable"
                timeout, delay = delay, min(60., delay * 2)
            if not self.done.is_set():
                self.wake.wait(timeout)


@contextmanager
def _pc_pair(directory, peer_port=None, tls=None):
    root = _root(directory)
    for name in (_OWNER, _PC, _JOURNAL):
        _regular(root/name)
        for suffix in ("-journal", "-wal", "-shm"):
            f = root/(name + suffix)
            if os.path.lexists(f):
                _regular(f)
    with closing(sqlite3.connect((root/_OWNER).as_uri()+"?mode=rw", uri=True, timeout=.2)) as owner:
        owner.execute("PRAGMA trusted_schema=OFF")
        if owner.execute("PRAGMA application_id").fetchone() != (_OWNER_APP,):
            raise ValueError("wrong_pc_owner")
        try:
            owner.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError:
            raise ValueError("pc_replica_in_use") from None
        fixed = owner.execute("SELECT identity FROM owner WHERE singleton=1").fetchone()
        # Verify both independently initialized DBs before constructors can create a new identity.
        for name, app, query in (
            (_PC, gate.APP, "SELECT identity FROM replica WHERE one=1 AND node='pc'"),
            (_JOURNAL, 0x41575331, "SELECT identity FROM sync_receipt WHERE singleton=1 AND node='pc'"),
        ):
            with closing(sqlite3.connect((root/name).as_uri()+"?mode=ro", uri=True)) as db:
                db.execute("PRAGMA trusted_schema=OFF")
                if (not fixed or db.execute("PRAGMA application_id").fetchone() != (app,) or
                        db.execute(query).fetchone() != fixed):
                    raise ValueError("wrong_pc_replica")
        pair = _PCPair(root/_PC, "pc", peer_port=peer_port, tls=tls)
        try:
            yield pair
        finally:
            pair.stop()


class _Handler(web._Handler):
    def _headers_ok(self):
        super()._headers_ok()
        proxy_names={"forwarded","via","x-forwarded","x-real-ip","client-ip","x-client-ip",
                    "true-client-ip","cf-connecting-ip","x-original-url","x-rewrite-url","x-original-host"}
        if any(h.lower() in proxy_names or h.lower().startswith(("x-forwarded-","proxy-","x-envoy-"))
               for h in self.headers):
            raise web._Problem(403,"direct_connection_required")
        if self.server.frontend == "shared" and self.command == "GET":
            if self.path in _SHARED_STATIC:
                return
            if self.path in {"/app.js", "/style.css"}:
                raise web._Problem(404, "not_found")
        if self.server.dialogue is not None:
            if self.command == "GET" and self.path == _CHAT_GET:
                return
            if self.command == "GET" and self.path=="/asr134.js" and self.server.pc_asr:
                return
            if self.command == "POST" and (self.path in _CHAT or
                    self.path==_SPEAK and self.server.tts_voices or
                    self.server.pc_asr and self.path in self.server.asr_paths):
                if self.headers.get_all("Origin", []) != [self.server.origin]:
                    raise web._Problem(403,"invalid_origin")
                return
        if self.command == "GET" and self.path in _GET|{"/pc-stage.js","/pc-stage-frame","/pc-followup.js"}:
            return
        if self.command != "POST" or self.path not in _POST or (self.path == "/api/sync" and not self.server.linked):
            raise web._Problem(404, "not_found")
        if self.headers.get_all("Origin", []) != [self.server.origin]:
            raise web._Problem(403, "invalid_origin")

    def _token(self):
        token=super()._token()
        # The TCP accept address, not a client header. A known password can establish
        # its own independent session, but moving another admitted device's cookie cannot.
        if (token and self.server.admission.is_lan and self.server.token_sources.get(token)!=self.client_address[0]):
            return None
        return token

    def _login(self,data,now):
        result,token=super()._login(data,now)
        if self.server.admission.is_lan:
            self.server.token_sources[token]=self.client_address[0]
        return result,token

    def _session(self):
        token, session = super()._session()
        if (self.server.dialogue and self.server.dialogue.mode(session.id) == "private"
                and self.path in {"/api/state","/api/replica/status","/api/sync","/api/history","/api/agenda","/api/delete","/api/pc-followup"}):
            raise web._Problem(409,"private_mode")
        return token, session

    def _post(self):
        if self.server.pc_asr and self.path in self.server.asr_paths:
            return self.server.pc_asr.post(self)
        if self.path not in _CHAT and self.path not in (_SPEAK,"/api/pc-followup"):
            return super()._post()
        with self.server.gate:
            self.server.prune(time.monotonic())
            self._session()
        data = self._body(limit=4096) if self.path=="/api/pc-followup" else self._body()
        with self.server.gate:
            self.server.prune(time.monotonic())
            _, s = self._session()
            csrf = self.headers.get_all("X-CSRF-Token",[])
            if len(csrf)!=1 or not web._TOKEN.fullmatch(csrf[0]) or not hmac.compare_digest(s.csrf,csrf[0]):
                raise web._Problem(403,"invalid_csrf")
            if self.path=="/api/pc-followup":
                # Authoritative private session was checked under the gate. No client may
                # assert an ordinary lane on behalf of a private or different login.
                if type(data) is not dict or data.get("mode")!="normal":
                    raise web._Problem(400,"invalid_payload")
                try:
                    out=self.server.followup.handle(s.id,data)
                except ValueError as exc:
                    code=str(exc)
                    if code not in {"stale_card","stale_local_context","state_unavailable","not_enabled"}:
                        raise web._Problem(400,"invalid_payload") from None
                    raise web._Problem(503 if code=="state_unavailable" else 409,code) from None
            else:
                try:
                    if self.path==_SPEAK:
                        ticket=self.server.dialogue.reserve_speech(s.id,data)
                    else:
                        action=self.path.rsplit("/",1)[-1]
                        out=self.server.dialogue.command(s.id,action,data)
                        if action=="mode" and out.get("mode")=="private":
                            self.server.followup.drop_session(s.id)
                        if self.server.pc_asr and action in ("mode","clear"):
                            self.server.pc_asr.drop(s.id)
                except FileExistsError:
                    raise web._Problem(409,"op_conflict") from None
                except ValueError:
                    raise web._Problem(400,"invalid_dialogue_request") from None
        if self.path!=_SPEAK:
            return self._json(200,out)
        t,index,voice,ja=ticket
        try:
            try:
                wav=web_voice._checked_wav(self.server.media.run_tts(voice,ja,t.cancel))
            except Exception:
                with self.server.gate:
                    t.speech_off=True
                raise web._Problem(409 if t.cancel.is_set() else 503,
                                   "speech_not_current" if t.cancel.is_set() else "local_voice_unavailable") from None
            with self.server.gate:
                self.server.prune(time.monotonic())
                _, owner=self._session()
                self.server.dialogue.finish_speech(owner.id,ticket)
            return self._reply(200,wav,"audio/wav")
        finally:
            self.server.dialogue.speech_slot.release()

    def send_header(self,name,value):
        if getattr(self,"_frame_policy",None):
            if name.lower()=="content-security-policy":value=self._frame_policy
            if name.lower()=="x-frame-options":value="SAMEORIGIN"
        elif getattr(self,"path",None)=="/":
            if name.lower()=="content-security-policy":value+="; frame-src 'self'; media-src blob:"
            if name.lower()=="permissions-policy" and self.server.pc_asr:
                value="camera=(), microphone=(self), geolocation=()"
        super().send_header(name,value)

    def _get(self):
        if self.server.frontend == "shared":
            if self.path == "/":
                return self._reply(200, self.server.shared_index, "text/html; charset=utf-8")
            if self.path in _SHARED_STATIC:
                name, kind = _SHARED_STATIC[self.path]
                return self._reply(200, _shared_bytes(name), kind + "; charset=utf-8")
        if self.path=="/pc-stage-frame":
            from .web_daily_live import _stage_frame
            with self.server.gate:
                self.server.prune(time.monotonic());self._session()
            body,self._frame_policy=_stage_frame()
            return self._reply(200,body,"text/html; charset=utf-8")
        if self.path == _CHAT_GET:
            with self.server.gate:
                self.server.prune(time.monotonic())
                self._session()
            models = self.server.dialogue.backend.models()
            with self.server.gate:
                self.server.prune(time.monotonic())
                self._session()
            return self._json(200,{"models":models})
        if self.path == "/api/replica/status":
            # Poll counters only. No repeated transfer of the complete conversation history.
            with self.server.gate:
                self.server.prune(time.monotonic())
                self._session()
                pair = self.server.replica
                with pair.lock:
                    head, received = pair._vector()
                    with closing(pair.store._open()) as db:
                        revision = pair.store._check(db)["revision"]
                    status = pair._summary(head, received)
            return self._json(200, {"revision":revision,"sync":status})
        if self.path in _PC_STATIC:
            name,mime=_PC_STATIC[self.path]
            p = _ASSETS/name
            if p.resolve(strict=True) != p or not p.is_file() or p.stat().st_size > 65536:
                raise web._Problem(500,"static_unavailable")
            return self._reply(200,p.read_bytes(),mime+"; charset=utf-8")
        return super()._get()

    def _json(self, status, value, **opts):
        if status == 200 and self.path in {"/api/login","/api/session"} and "csrf" in value:
            with self.server.gate:
                d = self.server.dialogue
                value = {**value, "replica_link": self.server.linked, "pc_dialogue":bool(d),
                         "pc_voices":list(self.server.tts_voices),"pc_asr":bool(self.server.pc_asr),
                         "pc_mode": d.mode(value["device_id"]) if d else "ordinary"}
        super()._json(status, value, **opts)


class _Server(_LanServer):
    daemon_threads = False
    dialogue = None
    pc_asr = media = None
    tts_voices = asr_paths = ()

    def __init__(self,port,password,*,admission,tls):
        self.admission=admission
        self.token_sources={}
        super().__init__(port,password,address=admission.address,tls=tls)

    def verify_request(self,request,client_address):
        return self.admission.admits(client_address[0])

    def prune(self,now):
        super().prune(now)
        for token in self.token_sources.keys()-self.sessions.keys():
            self.token_sources.pop(token,None)
        owners={s.id for s in self.sessions.values()}
        if hasattr(self,"followup"): self.followup.sweep(owners)
        if self.dialogue:
            self.dialogue.sweep(owners)
            if self.pc_asr: self.pc_asr.sweep(owners)

    def service_actions(self):
        with self.gate:
            self.prune(time.monotonic())

    def serve_forever(self, poll_interval=.25):
        if self.linked:
            self.replica.start_configured_sync()
        try:
            ThreadingHTTPServer.serve_forever(self,poll_interval=poll_interval)
        finally:
            with self.gate:
                self.sessions.clear();self.token_sources.clear();self.followup.sweep(set())
                if self.dialogue:
                    self.dialogue.sweep(set())
                if self.pc_asr: self.pc_asr.sweep(set())
            self.replica.stop()


@contextmanager
def open_pc(directory, password, cert, key, *, port=0, peer_port=None, tls=None, ollama_models=(),
            tts_voices=(),local_asr=False,resource_root=None,bind=HOST,allow_lan=False,allowed_clients=(),
            frontend="legacy"):
    """Independent local HTTPS; data sync and resident local Ollama are separately opt-in."""
    if (type(password) is not str or not 16 <= len(password) <= 256 or
            not password.strip() or not password.isprintable()):
        raise ValueError("local_pc_password_required")
    if type(port) is not int or not (port == 0 or 1024 <= port <= 65535):
        raise ValueError("invalid_pc_browser_port")
    if frontend not in ("legacy", "shared"):
        raise ValueError("invalid_pc_frontend")
    shared_index = _shared_index(local_asr) if frontend == "shared" else None
    admission=replica_admission(bind,allow_lan=allow_lan,allowed_clients=allowed_clients)
    if admission.is_lan and port==0:
        raise ValueError("explicit_lan_port_required")
    if (tls is None) != (peer_port is None):
        raise ValueError("complete_node_identity_required")
    if tls is not None:
        if type(peer_port) is not int or not 1024 <= peer_port <= 65535 or peer_port == port:
            raise ValueError("invalid_replica_port")
        _separate(tls, cert, key)
        # Validate credentials now; don't present a running paired service with an invalid configuration.
        web_private_tls._credentials(**tls, server=False)
    if (type(tts_voices) not in (tuple,list) or len(tts_voices)>len(_VOICES)
            or any(type(v) is not str or v not in _VOICES for v in tts_voices)
            or len(set(tts_voices))!=len(tts_voices) or type(local_asr) is not bool
            or (tts_voices or local_asr) and not ollama_models):
        raise ValueError("invalid_local_media_configuration")
    if resource_root is not None:
        root=Path(resource_root)
        if (not (tts_voices or local_asr) or not root.is_absolute() or
                str(root).replace(chr(92),"/").startswith("//") or root.resolve()!=root or not root.is_dir()
                or set(tts_voices)&set(_VOICES[5:]) and root!=Path(__file__).resolve().parents[1]):
            raise ValueError("invalid_local_resource_root")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.load_cert_chain(cert,key,password=_reject_encrypted_key)
    if admission.is_lan:
        verify_replica_identity(ctx,cert,admission.address)
    with _pc_pair(directory, peer_port, tls) as pair, _Server(port,password.encode(),admission=admission,tls=ctx) as server:
        server.frontend, server.shared_index = frontend, shared_index
        server.RequestHandlerClass = _Handler
        server.replica, server.store, server.node = pair, pair.store, "pc"
        server.followup = _PCFollowup(pair,directory)
        server.linked = peer_port is not None
        if ollama_models:
            server.dialogue = PCDialogue(server,ollama_models)
        if tts_voices or local_asr:
            from .web_pc_bridge import LocalPCExecutor
            # Constructor stores paths and locks; explicitly configured engines load only on use.
            server.media=LocalPCExecutor(repo_root=resource_root)
            server.tts_voices=tuple(tts_voices)
        if local_asr:
            from .web_replica_asr import ASR_PATHS,PCASR
            server.pc_asr=PCASR(server,server.media);server.asr_paths=ASR_PATHS
        server.cookie_name = "__Host-amadeus_replica_" + str(server.server_port)
        try:
            yield server
        finally:
            # Join bounded request workers before releasing any initialized local voice subprocess.
            server.server_close()
            if server.media is not None:
                for eng in server.media._tts_cache.values():
                    close=getattr(eng,"close",None)
                    if close:close()


def main(argv=None):
    p = argparse.ArgumentParser(description="日用 AMF1 电脑副本：默认本机 HTTPS；局域网和双向同步各自独立启用。")
    subs = p.add_subparsers(dest="action", required=True)
    for act in ("init-pc", "serve-pc"):
        sub = subs.add_parser(act)
        sub.add_argument("--state", required=True, help="专用绝对路径；初始化时必须不存在")
    sub.add_argument("--cert",required=True,help="浏览器服务器证书")
    sub.add_argument("--key",required=True,help="浏览器服务器私钥")
    sub.add_argument("--frontend",choices=("legacy","shared"),default="legacy",help="shared：与云端同版界面；legacy：原工程界面")
    sub.add_argument("--port",type=int,default=8786)
    sub.add_argument("--bind",default=HOST,help="默认 127.0.0.1；局域网只允许一个精确 RFC1918 IPv4")
    sub.add_argument("--allow-lan",action="store_true",help="显式允许指定设备通过直连可信局域网登录")
    sub.add_argument("--allow-client",action="append",default=[],help="允许的一个私网设备 IPv4；可重复，最多八个，不接受地址段")
    sub.add_argument("--peer-port",type=int)
    sub.add_argument("--ollama-model", action="append", default=[], help="启用本机 Ollama 对话；可重复指定已加载的模型，不下载或代启动")
    sub.add_argument("--tts-voice",action="append",default=[],choices=_VOICES,help="显式启用可选本地 TTS；可重复")
    sub.add_argument("--local-asr",action="store_true",help="显式启用本机语音转文字草稿")
    sub.add_argument("--resource-root",help="本机 F1/SenseVoice 资源的绝对根目录；Kurisu 暂只支持本机源码根")
    for flag in ("node-ca","node-cert","node-key","peer-sha256"):
        sub.add_argument("--"+flag)
    args = p.parse_args(argv)
    try:
        if args.action == "init-pc":
            init_pc(args.state)
            print("已初始化专用空电脑副本，尚未连接或复制数据。")
            return
        conf = dict(ca=args.node_ca,cert=args.node_cert,key=args.node_key,peer_sha256=args.peer_sha256)
        if args.peer_port is not None and not all(conf.values()) or args.peer_port is None and any(conf.values()):
            raise ValueError("complete_node_identity_required")
        password = getpass.getpass("请输入本机浏览器的独立口令（至少16位）：")
        with open_pc(args.state,password,args.cert,args.key,port=args.port,peer_port=args.peer_port,
                     tls=conf if args.peer_port is not None else None, ollama_models=args.ollama_model,
                     tts_voices=args.tts_voice,local_asr=args.local_asr,resource_root=args.resource_root,
                     bind=args.bind,allow_lan=args.allow_lan,allowed_clients=args.allow_client,frontend=args.frontend) as server:
            print(f"Amadeus 电脑数据副本：{server.origin}/", flush=True)
            server.serve_forever()
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, sqlite3.Error) as exc:
        code = exc.args[0] if isinstance(exc,ValueError) else type(exc).__name__
        p.exit(2,f"未启动电脑副本：{code if isinstance(code,str) and code.isidentifier() else 'setup_refused'}。\n")


if __name__ == "__main__":
    main()


"""Single-node, login-gated local Studio. No remote APIs, node listeners or implicit device use."""
import argparse
from contextlib import ExitStack
import getpass
import os
from pathlib import Path
import sqlite3
from threading import Lock
import time

from . import web, web_compute, web_unified as unified
from .web_mic_draft import _asset
from .web_studio_avatar import StudioAvatarMixin, load_media
from .web_studio_mic import StudioMicMixin, mic_page
from .web_voice_session import VoiceSessions


_NAV = {"/studio-nav.js": ("text/javascript; charset=utf-8", "studio77/nav.js"),
        "/studio-nav.css": ("text/css; charset=utf-8", "studio77/nav.css")}


class _StudioStore(unified._UnifiedStore):
    _application_id = 0x414D5831  # AMX1. No migration/open of AML1, AMI1 or AMU1.


class StudioPair(unified.UnifiedPair):
    _store_type = _StudioStore

    def __init__(self, db):
        super().__init__(db, "pc")


class _Http(web._Server):
    """Lightweight fixture without private assets/selected memories. Only directly on 127.0.0.1."""
    serve_forever = unified._Server.serve_forever
    verify_request = unified._Server.verify_request


def _page(studio, enabled):
    html = _asset("index.html")
    marker = b'<form id="chat-form"'
    if html.count(marker) != 1:
        raise web._Problem(500, "static_unavailable")
    if not studio:
        note = '<p class="memory-jump"><a id="studio-open" href="/studio">进入统一体验室</a><small>同一会话，不会自动开麦或显示角色</small></p>'
    else:
        html = mic_page(html, enabled)
        marker_nav = b'<section id="chat-finder"'
        if html.count(marker_nav) != 1 or html.count(b"</head>") != 1:
            raise web._Problem(500, "static_unavailable")
        html = html.replace(marker_nav, _asset("studio77/nav.fragment.html") + marker_nav)
        html = html.replace(b"</head>", b'<link rel="stylesheet" href="/studio-nav.css">'
                            b'<script src="/studio-nav.js" defer></script></head>')
        note = '<p class="memory-jump"><strong>本机统一体验室</strong><small>键入或录制草稿后手动发送。回复与朗读为模拟；角色只在本机显式加载。</small></p>'
    return html.replace(marker, note.encode() + marker, 1)


class _Handler(StudioAvatarMixin, StudioMicMixin, unified._Handler):
    def _headers_ok(self):
        if (self.client_address[0] != "127.0.0.1" or self.server.server_address[0] != "127.0.0.1" or
                any(h.lower() == "forwarded" or h.lower().startswith("x-forwarded-") for h in self.headers)):
            raise web._Problem(403, "direct_loopback_required")
        if self.path == "/studio" or self.path in _NAV:
            web._Handler._headers_ok(self)
            if self.command != "GET":
                raise web._Problem(404, "not_found")
            return
        super()._headers_ok()

    def send_header(self, name, value):
        if name.lower() == "permissions-policy" and getattr(self, "_studio_mic_page", False):
            value = "camera=(), microphone=(self), geolocation=()"
        if name.lower() == "set-cookie" and not getattr(self.server, "secure_cookie", False):
            # The dedicated document and mic script also require authorization, not just /api/.
            value = value.replace("; Path=/api/; HttpOnly;", "; Path=/; HttpOnly;")
        super().send_header(name, value)

    def _get(self):
        if self.path in _NAV:
            with self.server.gate:
                self.server.prune(time.monotonic())
                self._session()
            kind, asset = _NAV[self.path]
            return self._reply(200, _asset(asset), kind)
        if self.path not in ("/", "/studio"):
            return super()._get()
        studio = self.path == "/studio"
        if studio:
            with self.server.gate:
                self.server.prune(time.monotonic())
                self._session()
        html = _page(studio, self.server.transcriber is not None)
        self._studio_mic_page = studio
        self._reply(200, html, "text/html; charset=utf-8")


def make_server(db, password, *, port=0, cert=None, key=None, model_root=None, runtime_root=None, transcriber=None):
    if type(port) is not int or not 0 <= port <= 65535 or (cert is None) != (key is None):
        raise ValueError("invalid_studio_listener")
    if transcriber is not None and not callable(transcriber):
        raise ValueError("invalid_local_transcriber")
    if cert is None and (model_root is not None or runtime_root is not None):
        raise ValueError("private_avatar_requires_loopback_tls")
    unified._check_password(password, False, False)
    if password in (os.environ.get(n) for n in ("AMADEUS_UNIFIED_PASSWORD", "AMADEUS_AVATAR_LAB_PASSWORD", "AMADEUS_MIC_PASSWORD")):
        raise ValueError("separate_studio_password_required")
    media = load_media(model_root, runtime_root)
    with ExitStack() as stack:
        pair = StudioPair(db)
        stack.callback(pair.stop)
        if cert is not None:
            server = unified.make_browser(pair, password, cert, key, port, local_memory=True)
            server.cookie_name = "__Host-amadeus_studio_" + str(server.server_port)
            stack.callback(server.server_close)
        else:
            server = _Http(port, password.encode("utf-8"))
            stack.callback(server.server_close)
            server.node, server.replica, server.store = pair.node, pair, pair.store
            server.memory_sources = server.sync_controls = False
            server.compute = unified._LocalRouting(server, web_compute.MockComputeBackend(voice=True))
            server.voice = VoiceSessions(server, "mock", False, web._ROOT, handoff_enabled=True)
            server.cookie_name = "amadeus_studio_fixture_" + str(server.server_port)
        server.RequestHandlerClass = _Handler
        server.voice.media = media
        server.transcriber, server.mic_slot = transcriber, Lock()
        stack.pop_all()
        return server


def main(argv=None):
    p = argparse.ArgumentParser(description="本机统一体验室。仅回环、模拟对话和语音；不启用 API、云同步或真实模型服务。")
    p.add_argument("--db", required=True, help="独立 AMX1 合成资料库；不可指定日常库")
    p.add_argument("--port", type=int, default=0)
    p.add_argument("--cert", type=Path, help="浏览器已信任的本机证书，需要有 127.0.0.1 IP SAN")
    p.add_argument("--key", type=Path)
    p.add_argument("--model-dir", type=Path, help="仅受信 HTTPS 模式；显式提供已预检的本机角色路径")
    p.add_argument("--runtime-dir", type=Path)
    p.add_argument("--local-asr", action="store_true", help="显式启用已安装的本机 SenseVoice，仍须逐次确认")
    args = p.parse_args(argv)
    try:
        password = os.environ.get("AMADEUS_STUDIO_PASSWORD") or getpass.getpass("本机统一体验口令（16字符以上）：")
        decoder = None
        if args.local_asr:
            from .speech import Transcriber
            decoder = Transcriber().decode
        with make_server(args.db, password, port=args.port, cert=args.cert, key=args.key,
                         model_root=args.model_dir, runtime_root=args.runtime_dir, transcriber=decoder) as s:
            print("Amadeus 本机统一体验室：" + s.origin + "/", flush=True)
            try:
                s.serve_forever()
            except KeyboardInterrupt:
                pass
            finally:
                s.replica.stop()
    except (OSError, ValueError, RuntimeError, ImportError, sqlite3.Error):
        p.exit(2, "统一体验室未启动：请核对独立库、口令、本机端口和显式的证书、角色或本机识别配置。\n")


if __name__ == "__main__":
    main()

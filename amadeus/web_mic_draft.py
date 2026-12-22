"""Local-only, explicit microphone draft preview. The regular UI remains microphone=()."""
import argparse
from contextlib import ExitStack
import os
import sqlite3
import stat
from threading import Lock

from . import web, web_unified
from .speech import Transcriber
from .web_confirmed_mic import ConfirmedMicMixin, MAX_PCM as _MAX

_EXTRA = {"/mic", "/mic-input.js"}
_UPLOAD = "/api/mic/transcribe"


class _Store(web_unified._UnifiedStore):
    _application_id = 0x414D4931  # AMI1, never open a normal cloud/desktop/preview archive.


class MicPair(web_unified.UnifiedPair):
    _store_type = _Store


def _asset(name):
    p = web._ROOT / name
    if p.resolve(strict=True) != p or not stat.S_ISREG(p.lstat().st_mode):
        raise web._Problem(404, "not_found")
    with p.open("rb") as src:
        data = src.read(web._STATIC_LIMIT + 1)
    if len(data) > web._STATIC_LIMIT:
        raise web._Problem(500, "static_unavailable")
    return data


class _Handler(ConfirmedMicMixin, web_unified._Handler):
    def _headers_ok(self):
        if self.path in _EXTRA or self.path == _UPLOAD:
            web._Handler._headers_ok(self)
            if self.client_address[0] != "127.0.0.1":
                raise web._Problem(404, "not_found")
            if self.path in _EXTRA and self.command == "GET":
                return
            if self.path == _UPLOAD and self.command == "POST":
                if self.headers.get_all("Origin", []) != [self.server.origin]:
                    raise web._Problem(403, "invalid_origin")
                return
            raise web._Problem(404, "not_found")
        super()._headers_ok()

    def send_header(self, name, value):
        if name == "Permissions-Policy" and getattr(self, "_mic_page", False):
            value = "camera=(), microphone=(self), geolocation=()"
        super().send_header(name, value)

    def _get(self):
        if self.path not in _EXTRA and self.path != "/":
            return super()._get()
        if self.path in _EXTRA:
            self._mic_owner()
        if self.path == "/mic-input.js":
            return self._reply(200, _asset("mic-input.js"), "text/javascript; charset=utf-8")
        html = _asset("index.html")
        mark = b'<form id="chat-form"'
        if html.count(mark) != 1:
            raise web._Problem(500, "static_unavailable")
        if self.path == "/":
            link = '<p class="memory-jump"><a href="/mic">进入本机语音输入试用</a><small>点击后不会自动开麦</small></p>'
            html = html.replace(mark, link.encode() + mark)
        else:
            pane = _asset("mic-input.fragment.html")
            if self.server.transcriber is not None:
                pane = pane.replace(b'data-asr="off"', b'data-asr="local"')
            html = html.replace(mark, pane + mark)
            html = html.replace(b"</head>", b'<script src="/mic-input.js" defer></script></head>', 1)
            self._mic_page = True
        self._reply(200, html, "text/html; charset=utf-8")

    def _post(self):
        if self.path != _UPLOAD:
            return super()._post()
        return self._confirmed_pcm()


def make_browser(pair, password, cert, key, port=0, *, transcriber=None):
    if not isinstance(pair, MicPair) or pair.node != "pc" or pair._client_tls is not None:
        raise ValueError("isolated_mic_pair_required")
    if transcriber is not None and not callable(transcriber):
        raise ValueError("invalid_local_transcriber")
    server = web_unified.make_browser(pair, password, cert, key, port, local_memory=False)
    server.cookie_name = "__Host-amadeus_mic_" + str(server.server_port)
    server.RequestHandlerClass = _Handler
    server.transcriber, server.mic_slot = transcriber, Lock()
    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description="本机语音输入草稿：仅 127.0.0.1 HTTPS，不接云、外部 ASR 或真实生成模型。")
    parser.add_argument("--db", required=True, help="新的 AMI1 合成试用数据库")
    parser.add_argument("--cert", required=True, help="浏览器信任且包含 127.0.0.1 的证书")
    parser.add_argument("--key", required=True)
    parser.add_argument("--port", type=int, default=8769)
    parser.add_argument("--local-asr", action="store_true", help="显式启用已安装的本机 SenseVoice；否则仅录音试听")
    args = parser.parse_args(argv)
    try:
        with ExitStack() as stack:
            transcriber = Transcriber().decode if args.local_asr else None
            pair = MicPair(args.db, "pc")
            stack.callback(pair.stop)
            server = stack.enter_context(make_browser(pair, os.environ.get("AMADEUS_MIC_PASSWORD"),
                args.cert, args.key, args.port, transcriber=transcriber))
            print(f"Amadeus 本机语音草稿：{server.origin}/", flush=True)
            try:
                server.serve_forever()
            except KeyboardInterrupt:
                pass
    except (ValueError, OSError, ImportError, RuntimeError, sqlite3.Error):
        parser.exit(2, "语音输入未启动。请核对独立口令、证书、本机端口、AMI1 库和可选本机 ASR 环境。\n")


if __name__ == "__main__":
    main()

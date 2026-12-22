"""Opt-in, authenticated, browser-local avatar scaffold. No user asset routes and no uploads."""
from base64 import b64encode
from contextlib import contextmanager
from hashlib import sha256
import ssl
import time

from . import web

ROOT = web._ROOT.parent / "avatar86"
FRAME = "/avatar86-frame"
BRIDGE = "/avatar86.js"
PAGE = "/current76"
PANEL = ('<section id="avatar86"><h2>本机角色</h2><p>仅在本浏览器加载。不开麦，不上传素材，不调用模型。</p>'
         '<button type="button" id="a86-open">选择本机角色</button> '
         '<button type="button" id="a86-close" hidden>卸载角色</button> '
         '<label id="a86-label" hidden>本次表情 <select id="a86-face"><option value="neutral">自然</option>'
         '<option value="smile">微笑</option><option value="shy">害羞</option><option value="surprise">惊讶</option>'
         '</select></label><p id="a86-note" role="status"></p><div id="a86-view"></div></section>').encode()


def decorate(raw):
    if raw.count(b"</main>") != 1 or raw.count(b"</head>") != 1:
        raise web._Problem(500, "avatar_page_incompatible")
    return raw.replace(b"</main>", PANEL + b"</main>").replace(
        b"</head>", b'<script defer src="/avatar86.js"></script></head>')


def _frame():
    code = (ROOT / "frame.js").read_bytes().replace(b"__PINS__", (ROOT / "pins.json").read_bytes())
    code = code.replace(b"\r\n", b"\n")
    if b"</script" in code.lower():
        raise web._Problem(500, "avatar_frame_invalid")
    tag = b64encode(sha256(code).digest()).decode()
    policy = ("default-src 'none'; sandbox allow-scripts; base-uri 'none'; frame-ancestors 'self'; "
              "form-action 'none'; style-src 'unsafe-inline'; img-src blob: data:; connect-src blob:; "
              f"script-src 'sha256-{tag}' blob: 'unsafe-eval'; worker-src 'none'; object-src 'none'")
    return (ROOT / "frame.html").read_bytes().replace(b"__SCRIPT__", code), policy


class _Mixin:
    def _headers_ok(self):
        if self.path not in (FRAME, BRIDGE):
            return super()._headers_ok()
        web._Handler._headers_ok(self)
        if (self.command != "GET" or self.client_address[0] != "127.0.0.1" or
                self.server.server_address[0] != "127.0.0.1" or not isinstance(self.connection, ssl.SSLSocket) or
                any(h.lower() == "forwarded" or h.lower().startswith("x-forwarded-") for h in self.headers)):
            raise web._Problem(404, "not_found")

    def _get(self):
        if self.path not in (FRAME, BRIDGE):
            return super()._get()
        with self.server.gate:
            self.server.prune(time.monotonic())
            self._session()
        if self.path == BRIDGE:
            return self._reply(200, (ROOT / "bridge.js").read_bytes(), "text/javascript; charset=utf-8")
        body, self._frame_policy = _frame()
        self._reply(200, body, "text/html; charset=utf-8")

    def send_header(self, name, value):
        if getattr(self, "_frame_policy", None):
            if name.lower() == "content-security-policy":
                value = self._frame_policy
            elif name.lower() == "x-frame-options":
                value = "SAMEORIGIN"
        elif getattr(self, "path", None) == PAGE and name.lower() == "content-security-policy" and "frame-src" not in value:
            value += "; frame-src 'self'"
        super().send_header(name, value)


@contextmanager
def mount(server):
    """After the current-answer mount only. Code and fixed hashes, not a filesystem server."""
    if (not getattr(server, "current76", None) or not getattr(server, "secure_cookie", False) or
            server.server_address[0] != "127.0.0.1" or getattr(server, "current76_page", None)):
        raise ValueError("authenticated_daily_current_page_required")
    original = server.RequestHandlerClass
    class Handler(_Mixin, original):
        pass
    server.RequestHandlerClass, server.current76_page = Handler, decorate
    try:
        yield server
    finally:
        server.RequestHandlerClass = original
        del server.current76_page

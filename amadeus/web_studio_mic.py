"""Authenticated microphone draft panel for the opt-in, local-PC Studio only."""
from . import web
from .web_confirmed_mic import ConfirmedMicMixin
from .web_mic_draft import _asset

_SCRIPT = "/studio-mic.js"
_TRANSCRIBE = "/api/mic/transcribe"


def mic_page(html: bytes, asr_enabled: bool) -> bytes:
    """Decorate the authenticated Studio page, not its login page."""
    form = b'<form id="chat-form"'
    if html.count(form) != 1 or html.count(b"</head>") != 1:
        raise web._Problem(500, "static_unavailable")
    pane = _asset("mic-input.fragment.html")
    flags = b'data-asr="off"'
    if pane.count(flags) != 1:
        raise web._Problem(500, "static_unavailable")
    flags_new = (b'data-asr="local"' if asr_enabled else flags) + b' data-mic-studio="true"'
    pane = pane.replace(flags, flags_new)
    return html.replace(form, pane + form).replace(
        b"</head>", b'<script src="/studio-mic.js" defer></script></head>')


class StudioMicMixin(ConfirmedMicMixin):
    def _headers_ok(self):
        if self.path not in (_SCRIPT, _TRANSCRIBE):
            return super()._headers_ok()
        web._Handler._headers_ok(self)
        s = self.server
        if (self.client_address[0] != "127.0.0.1" or s.server_address[0] != "127.0.0.1" or
                s.node != "pc" or
                any(k.lower() == "forwarded" or k.lower().startswith("x-forwarded-") for k in self.headers) or
                s.origin not in {
                    f"http://127.0.0.1:{s.server_port}", f"https://127.0.0.1:{s.server_port}"}):
            raise web._Problem(404, "not_found")
        if self.path == _SCRIPT and self.command == "GET":
            return
        if self.path == _TRANSCRIBE and self.command == "POST":
            if self.headers.get_all("Origin", []) != [s.origin]:
                raise web._Problem(403, "invalid_origin")
            return
        raise web._Problem(404, "not_found")

    def _get(self):
        if self.path != _SCRIPT:
            return super()._get()
        self._mic_owner()
        return self._reply(200, _asset("mic-input.js"), "text/javascript; charset=utf-8")

    def _post(self):
        if self.path != _TRANSCRIBE:
            return super()._post()
        return self._confirmed_pcm()

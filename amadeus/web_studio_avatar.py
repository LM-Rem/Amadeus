"""Optional private avatar mount for the Studio's direct, TLS-protected loopback origin."""
import ssl
import time

from . import web
from .web_avatar_lab import load_media  # Existing immutable hash-checked model, runtime and project renderer.


class StudioAvatarMixin:
    """No listener, path discovery, proxy mode, or privileges beyond Studio's current login."""

    def _headers_ok(self):
        if not self.path.startswith(web._AVATAR):
            return super()._headers_ok()
        web._Handler._headers_ok(self)  # Same checks as the parent app; never trust a forwarded Host or Origin.
        if (self.command != "GET" or self.client_address[0] != "127.0.0.1" or
                self.server.server_address[0] != "127.0.0.1" or
                not getattr(self.server, "secure_cookie", False) or
                not isinstance(self.connection, ssl.SSLSocket) or
                any(h.lower() == "forwarded" or h.lower().startswith("x-forwarded-") for h in self.headers)):
            raise web._Problem(404, "not_found")

    def send_header(self, keyword, value):
        if keyword.lower() == "cache-control" and getattr(self, "path", "").startswith(web._AVATAR):
            value = "private, no-store"
            super().send_header("Vary", "Cookie")
        return super().send_header(keyword, value)

    def _get(self):
        if not self.path.startswith(web._AVATAR):
            return super()._get()
        media = self.server.voice.media if self.server.voice else None
        if media is None:
            raise web._Problem(404, "not_found")

        def authorized():
            try:
                self._session()
                return True
            except web._Problem:
                return False

        with self.server.gate:
            self.server.prune(time.monotonic())
            part = media.fetch(self.path[len(web._AVATAR):], authorized)
        self._reply(part.status, part.body, part.kind, avatar=part.status == 200)

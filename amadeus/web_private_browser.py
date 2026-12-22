"""Agenda HTTP API bridge for a synthetic loopback PrivatePair, not a deployable site.

The caller owns both listeners. The browser cannot exchange events, set a peer,
initiate a dial or see node credentials. Explicit sync_once() is a PC operation.
"""
from http.server import ThreadingHTTPServer
import ssl

from . import web
from .web_lan import _LanServer, _reject_encrypted_key
from .web_private_pair import HOST, PrivatePair

_READ = {"/api/session", "/api/state", "/api/devices"}
_WRITE = {"/api/login", "/api/logout", "/api/revoke", "/api/agenda", "/api/delete", "/api/history"}


class _AgendaHandler(web._Handler):
    def _headers_ok(self):
        super()._headers_ok()
        if self.path not in (_READ if self.command == "GET" else _WRITE if self.command == "POST" else ()):
            raise web._Problem(404, "not_found")
        if self.command == "POST" and self.headers.get_all("Origin", []) != [self.server.origin]:
            raise web._Problem(403, "invalid_origin")


class _BrowserServer(_LanServer):
    def verify_request(self, request, address):
        return address[0] == HOST

    def serve_forever(self, poll_interval=.5):
        # No automatic replica worker and no stop() on the caller-owned pair.
        try:
            ThreadingHTTPServer.serve_forever(self, poll_interval=poll_interval)
        finally:
            with self.gate:
                self.sessions.clear()


def make_browser(pair, password, cert, key, port=0):
    """Mount browser sessions on the node's exact store, ledger and operation lock."""
    if not isinstance(pair, PrivatePair) or pair.done.is_set():
        raise ValueError("live_private_pair_required")
    if (not isinstance(password, str) or not 16 <= len(password) <= 256 or
            not password.strip() or not password.isprintable()):
        raise ValueError("separate_browser_password_required")
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError("invalid_port")
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(cert, key, password=_reject_encrypted_key)
    server = _BrowserServer(port, password.encode("utf-8"), address=HOST, tls=tls)
    server.RequestHandlerClass = _AgendaHandler
    server.cookie_name = "__Host-amadeus_pair_" + str(server.server_port)
    server.node, server.replica, server.store = pair.node, pair, pair.store
    return server

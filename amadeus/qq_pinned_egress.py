"""Deployment-only QQ transport for the daily service's exact hosts guard.

No DNS, no mutation of the provider resolver, no retries after HTTP send.
Root-owned launcher supplies fixed verified QQ IPv4 destinations. TLS uses
original official hostname and default CA verification for every connection.
"""
import http.client
import ipaddress
import json
import socket
import ssl
from urllib.parse import urlsplit
from amadeus import qq_transport as qt

QQ_HOSTS = frozenset({"api.bot.qq.com", "api.sgroup.qq.com"})


def make_pinned_transport(pins):
    if set(pins) != QQ_HOSTS:
        raise ValueError("bad_qq_pins")
    pinned = {h: tuple(str(ipaddress.IPv4Address(ip)) for ip in ips) for h, ips in pins.items()}
    if any(not 1 <= len(ips) <= 8 or any(not ipaddress.IPv4Address(ip).is_global for ip in ips)
           for ips in pinned.values()):
        raise ValueError("bad_qq_pins")

    def tls_connect(host, timeout):
        if host not in pinned:
            raise ValueError("unapproved_qq_host")
        for ip in pinned[host]:
            raw = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            try:
                raw.settimeout(timeout)
                raw.connect((ip, 443))
                return ssl.create_default_context().wrap_socket(raw, server_hostname=host)
            except OSError:
                raw.close()
            except BaseException:
                raw.close()
                raise
        raise OSError("pinned_qq_tls_unavailable")

    class QQHTTPSConnection(http.client.HTTPSConnection):
        def connect(self):
            if self.host != "api.bot.qq.com" or self.port != 443 or self._tunnel_host is not None:
                raise ValueError("unapproved_qq_http")
            self.sock = tls_connect(self.host, self.timeout)

    def request(method, path, headers, body):
        conn = QQHTTPSConnection("api.bot.qq.com", timeout=12)
        try:
            raw = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf8")
            conn.request(method, path, raw, headers)
            response = conn.getresponse()
            payload = response.read(262145)
            try: obj = json.loads(payload) if len(payload) <= 262144 else None
            except (ValueError, UnicodeError, RecursionError): obj = None
            return response.status, dict(response.getheaders()), obj
        finally:
            conn.close()

    class PinnedWebSocket(qt._WebSocket):
        def __init__(self, url):
            p = urlsplit(url)
            if (p.scheme != "wss" or p.hostname not in pinned or p.port not in (None, 443)
                    or p.username is not None or p.password is not None or p.fragment):
                raise ValueError("unapproved_qq_ws")
            try: import websocket
            except ImportError: raise qt._Halt("websocket_dependency_missing") from None
            if websocket.isEnabledForTrace(): raise qt._Halt("websocket_trace_enabled")
            self.mod = websocket
            tls = tls_connect(p.hostname, 10)
            try:
                self.sock = websocket.create_connection(url, socket=tls, timeout=10, redirect_limit=0,
                    suppress_origin=True, http_no_proxy=["*"])
            except BaseException:
                tls.close()
                raise
            if self.sock.getstatus() != 101:
                self.close()
                raise qt._Halt("handshake_rejected")
    return request, PinnedWebSocket

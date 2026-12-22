"""Standalone loopback HTTPS release candidate for synthetic browser acceptance."""
import argparse
from functools import partial
import os
import sqlite3
import ssl

from . import web
from .web_lan import _LanServer, _reject_encrypted_key
from .web_replica import ReplicaStore


_HOST = "127.0.0.1"
_PASSWORD_ENV = "AMADEUS_HOST_PASSWORD"
# Deliberately not derived from the general LAN, replica or node API.
_READ = frozenset({"/", "/style.css", "/app.js", "/api/session", "/api/devices",
                   "/api/state", "/api/compute", "/api/voice"})
_WRITE = frozenset({"/api/login", "/api/logout", "/api/revoke", "/api/agenda", "/api/delete",
                    "/api/history", "/api/chat", "/api/compute/start", "/api/compute/status",
                    "/api/compute/cancel", "/api/voice/start", "/api/voice/next",
                    "/api/voice/ack", "/api/voice/stop"})


class _HostStore(ReplicaStore):
    _application_id = 0x414D4831  # AMH1. Never open a W1, W6/PC or desktop data file here.


class _HostHandler(web._Handler):
    def _headers_ok(self):
        super()._headers_ok()
        routes = _READ if self.command == "GET" else _WRITE if self.command == "POST" else ()
        if self.path not in routes:
            raise web._Problem(404, "not_found")
        if self.command == "POST" and self.headers.get_all("Origin", []) != [self.server.origin]:
            raise web._Problem(403, "invalid_origin")

    def _json(self, status, value, **options):
        if status == 200:
            if self.path in ("/api/session", "/api/login") and "csrf" in value:
                value = {**value, "standalone_pc": True, "host_candidate": True}
            elif "sync" in value:
                # The local ledger protects database identity/rollback. There is
                # no replica transport, so do not advertise sync status.
                value = {k: v for k, v in value.items() if k != "sync"}
        super()._json(status, value, **options)


class _HostServer(_LanServer):
    def __init__(self, port, password, *, tls):
        super().__init__(port, password, address=_HOST, tls=tls)
        self.RequestHandlerClass = _HostHandler
        self.cookie_name = "__Host-amadeus_host_" + str(self.server_port)

    def verify_request(self, request, address):
        return address[0] == _HOST


def make_server(db_path, password, cert, key, port=0):
    """Only one node and fixture engine. No address, peer or model override."""
    if (not isinstance(password, str) or not 16 <= len(password) <= 256 or
            not password.strip() or not password.isprintable() or
            password in {os.environ.get(name) for name in
                         ("AMADEUS_WEB_PASSWORD", "AMADEUS_PC_PASSWORD", "AMADEUS_SYNC_TOKEN")}):
        raise ValueError("separate_host_password_required")
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(certfile=cert, keyfile=key, password=_reject_encrypted_key)
    return web.make_server(db_path, password, port, node="pc", compute_backend="mock", voice="mock",
                           _server_factory=partial(_HostServer, tls=tls), _replica_factory=_HostStore)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Amadeus 独立主机合成候选：只在 127.0.0.1 上提供 HTTPS。")
    parser.add_argument("--db", required=True, help="独立合成候选数据库，不能使用已有 Web 或桌面库")
    parser.add_argument("--cert", required=True, help="含 127.0.0.1 IP SAN 的本机 PEM 证书链")
    parser.add_argument("--key", required=True, help="本机服务可读取的 PEM 私钥（不可提交）")
    parser.add_argument("--port", type=int, default=8767)
    args = parser.parse_args(argv)
    try:
        server = make_server(args.db, os.environ.get(_PASSWORD_ENV), args.cert, args.key, args.port)
    except (ValueError, OSError, RuntimeError, sqlite3.Error):
        parser.exit(2, "候选未启动：请核对独立口令、可信证书与对应私钥、候选库和回环端口。\n")
    with server:
        print(f"Amadeus 独立主机合成候选：{server.origin}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()

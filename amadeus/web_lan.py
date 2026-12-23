"""Opt-in, single-user PC HTTPS entry point. No peer, discovery or public bind."""
import argparse
from dataclasses import dataclass
from functools import partial
from ipaddress import IPv4Address, IPv4Network
import os
import socket
from socketserver import TCPServer
import sqlite3
import ssl

from . import web


_HOME = tuple(IPv4Network(network) for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16"))
_LOOPBACK = "127.0.0.1"
# Intentionally do not derive this list from every route on the shared server.
_BROWSER_GET = frozenset(("/", "/style.css", "/app.js", "/api/session", "/api/devices",
                          "/api/state", "/api/compute", "/api/voice"))
_BROWSER_POST = frozenset(("/api/login", "/api/logout", "/api/revoke", "/api/chat",
                           "/api/agenda", "/api/delete", "/api/history", "/api/compute/start",
                           "/api/compute/status", "/api/compute/cancel"))


def _home(ip):
    return any(ip in net and ip not in (net.network_address, net.broadcast_address) for net in _HOME)


def selected_address(bind=_LOOPBACK, *, allow_lan=False):
    """No DNS/interface discovery; require both exact RFC1918 IPv4 and explicit opt-in."""
    if type(bind) is not str or type(allow_lan) is not bool:
        raise ValueError("invalid_bind")
    if bind == _LOOPBACK and not allow_lan:
        return bind
    ip = IPv4Address(bind)
    if not allow_lan or str(ip) != bind or not _home(ip):
        raise ValueError("invalid_bind")
    return bind


@dataclass(frozen=True)
class ReplicaAdmission:
    """Policy for the daily PC replica only. Do not weaken the isolated legacy preview."""
    address: str
    clients: frozenset

    @property
    def is_lan(self):
        return self.address!=_LOOPBACK

    def admits(self,remote):
        return type(remote) is str and remote in self.clients


def replica_admission(bind=_LOOPBACK, *, allow_lan=False, allowed_clients=()):
    address=selected_address(bind,allow_lan=allow_lan)
    if type(allowed_clients) not in (list,tuple) or len(allowed_clients)>8:
        raise ValueError("invalid_lan_clients")
    if not allow_lan:
        if allowed_clients: raise ValueError("lan_opt_in_required")
        return ReplicaAdmission(address,frozenset((_LOOPBACK,)))
    # No DNS, CIDR, wildcard, remote discovery or automatic trust for router/PC/loopback.
    # Without interface masks, conservatively reject ambiguous common /24 broadcast/network hosts.
    def host(v):
        if type(v) is not str: raise ValueError("invalid_lan_client")
        ip=IPv4Address(v)
        if str(ip)!=v or not _home(ip) or ip.packed[-1] in (0,255):
            raise ValueError("invalid_lan_client")
        return v
    host(address)
    clients=frozenset(host(v) for v in allowed_clients)
    if not clients-{address} or len(clients)!=len(allowed_clients):
        raise ValueError("explicit_remote_client_required")
    return ReplicaAdmission(address,clients)


def verify_replica_identity(server_tls,cert,address):
    """Verify the actual loaded server identity with a standard IPv4 TLS handshake entirely in memory.

    This one-use client trusts only the explicitly supplied server certificate/chain as its local
    preflight anchor. It NEVER installs a CA or changes any real client's trust requirements.
    """
    try:
        cctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        cctx.minimum_version=ssl.TLSVersion.TLSv1_2
        cctx.hostname_checks_common_name=False
        cctx.verify_flags |= ssl.VERIFY_X509_PARTIAL_CHAIN
        cctx.load_verify_locations(cafile=os.fspath(cert))
        ci,co,si,so=(ssl.MemoryBIO() for _ in range(4))
        peers=((cctx.wrap_bio(ci,co,server_hostname=address),co,si),
               (server_tls.wrap_bio(si,so,server_side=True),so,ci))
        done=[False,False]
        for _ in range(32):
            for i,(peer,send,recv) in enumerate(peers):
                if not done[i]:
                    try:
                        peer.do_handshake();done[i]=True
                    except (ssl.SSLWantReadError,ssl.SSLWantWriteError):
                        pass
                if send.pending:recv.write(send.read())
            if all(done):return
    except (ssl.SSLError,OSError,ValueError,AttributeError) as exc:
        raise ValueError("tls_identity_not_valid_for_lan_ip") from exc
    raise ValueError("tls_identity_not_valid_for_lan_ip")


class _LanHandler(web._Handler):
    def _headers_ok(self):
        super()._headers_ok()
        routes = _BROWSER_GET if self.command == "GET" else _BROWSER_POST
        loopback_voice = (self.server.selected == _LOOPBACK and self.server.voice is not None
                          and self.path in {"/api/" + name for name in web._VOICE_POST})
        if self.path not in routes and not loopback_voice:
            raise web._Problem(404, "not_found")
        if self.command == "POST" and self.headers.get_all("Origin", []) != [self.server.origin]:
            # Login is a POST too. Never accept an unspecified/guessed external origin.
            raise web._Problem(403, "invalid_origin")

    def _json(self, status, value, **options):
        if status == 200 and self.path in ("/api/session", "/api/login") and "csrf" in value:
            value = {**value, "standalone_pc": True}
        super()._json(status, value, **options)


class _LanServer(web._Server):
    secure_cookie = True

    def __init__(self, port, password, *, address, tls):
        self.selected, self.tls = address, tls
        super().__init__(port, password)
        self.RequestHandlerClass = _LanHandler
        self.authority = address if self.server_port == 443 else f"{address}:{self.server_port}"
        self.origin = "https://" + self.authority
        self.cookie_name = "__Host-amadeus_pc_" + str(self.server_port)

    def server_bind(self):
        self.server_address = (self.selected, self.server_address[1])
        # HTTPServer normally reverse-resolves the address; independent startup needs no DNS.
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def verify_request(self, request, client_address):
        source = IPv4Address(client_address[0])
        return source.is_loopback or (self.selected != _LOOPBACK and _home(source))

    def finish_request(self, request, client_address):
        # Handshake in a bounded request worker, not the accept loop. Never parse cleartext.
        request.settimeout(_LanHandler.timeout)
        with self.tls.wrap_socket(request, server_side=True) as stream:
            super().finish_request(stream, client_address)


def _reject_encrypted_key():
    # Do not hang a headless launcher with an OpenSSL password prompt.
    raise ValueError("unattended_key_required")


def make_server(db_path, password, cert, key, port=0, *, bind=_LOOPBACK, allow_lan=False,
                compute_backend="mock", compute_models=None, voice=None):
    address = selected_address(bind, allow_lan=allow_lan)
    if voice is not None and address != _LOOPBACK:
        raise ValueError("voice_requires_loopback")
    if (not isinstance(password, str) or not 16 <= len(password) <= 256
            or not password.strip() or not password.isprintable()
            or password in (os.environ.get("AMADEUS_WEB_PASSWORD"), os.environ.get("AMADEUS_SYNC_TOKEN"))):
        raise ValueError("separate_pc_password_required")
    if compute_backend is None:
        raise ValueError("missing_pc_backend")
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(certfile=cert, keyfile=key, password=_reject_encrypted_key)
    return web.make_server(db_path, password, port, node="pc", peer=None, sync_token=None,
                           compute_backend=compute_backend, compute_models=compute_models,
                           voice=voice, _server_factory=partial(_LanServer, address=address, tls=tls))


def main(argv=None):
    parser = argparse.ArgumentParser(description="电脑独立 HTTPS 文字服务；默认只绑定 127.0.0.1。")
    parser.add_argument("--db", required=True, help="独立电脑数据库，不要指向真实记录")
    parser.add_argument("--cert", required=True, help="与绑定 IP 相符的 PEM 服务器证书链")
    parser.add_argument("--key", required=True, help="仅服务器账号可读的 PEM 私钥文件")
    parser.add_argument("--port", type=int, default=8766)
    parser.add_argument("--bind", default=_LOOPBACK, help="一个确定的 IPv4，不接受域名或通配地址")
    parser.add_argument("--allow-lan", action="store_true", help="明确允许在所选家庭网 IPv4 上监听")
    parser.add_argument("--compute", choices=("mock", "ollama"), default="mock")
    parser.add_argument("--compute-model", dest="models", action="append",
                        help="精确本地模型名，可重复；不安装或下载模型")
    parser.add_argument("--voice", choices=("mock", "f1"), help="只在回环 HTTPS 启用语音")
    args = parser.parse_args(argv)
    try:
        server = make_server(args.db, os.environ.get("AMADEUS_PC_PASSWORD"), args.cert, args.key,
                             args.port, bind=args.bind, allow_lan=args.allow_lan,
                             compute_backend=args.compute, compute_models=args.models, voice=args.voice)
    except (ValueError, OSError, RuntimeError, sqlite3.Error):
        parser.exit(2, "电脑 HTTPS 未启动：请核对独立口令、绑定地址、端口、证书、模型配置和隔离数据库。\n")
    with server:
        print(f"Amadeus 电脑独立 HTTPS：{server.origin}/ （{args.compute}）", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()

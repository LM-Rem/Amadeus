"""Integrated synthetic HTTPS browser+replica entry. No public listener or API by default."""
import argparse
from contextlib import ExitStack
from http.server import ThreadingHTTPServer
import os
import sqlite3
import ssl
from threading import Thread

from . import web, web_compute, web_transport
from .web_cloud_text import CloudTextBackend
from .web_cloud_tts import CloudTTSBackend
from .web_memory_browser import MEMORY_READ, MEMORY_WRITE, MemoryBrowserMixin
from .web_lan import _LanServer, _reject_encrypted_key
from .web_private_pair import HOST, PrivatePair
from .web_replica import ReplicaStore
from .web_voice_session import VoiceSessions


class _UnifiedStore(ReplicaStore):
    _application_id = 0x414D5531  # AMU1, distinct from previous unpaired API or pair previews.


class UnifiedPair(PrivatePair):
    _store_type = _UnifiedStore

    def start_configured_sync(self):
        # Reuse W6's bounded one-thread retry/pause/stop lifecycle, but only
        # when this concrete PC pair is equipped with the explicit mTLS route.
        if self.node != "pc" or self._client_tls is None or self.done.is_set():
            raise ValueError("private_peer_not_configured")
        web_transport.ReplicaTransport.start(self)

    def sync_once(self):
        if self.worker is not None:
            raise ValueError("automatic_sync_owns_pair")
        return super().sync_once()


_READ = frozenset(("/", "/app.js", "/style.css", "/api/session", "/api/state", "/api/devices",
                   "/api/compute", "/api/voice"))
_WRITE = frozenset(("/api/login", "/api/logout", "/api/revoke", "/api/chat", "/api/agenda",
                    "/api/history", "/api/delete", "/api/compute/start", "/api/compute/status",
                    "/api/compute/cancel", "/api/voice/start", "/api/voice/next", "/api/voice/ack",
                    "/api/voice/stop", "/api/voice/handoff", "/api/voice/claim", "/api/voice/lease",
                    "/api/voice/handoff/cancel"))


class _Handler(MemoryBrowserMixin, web._Handler):
    def _headers_ok(self):
        super()._headers_ok()
        if self.command == "GET" and (self.path in _READ or self.server.memory_sources and self.path in MEMORY_READ):
            return
        if self.command != "POST" or (self.path not in _WRITE and
                not (self.path == "/api/sync" and self.server.sync_controls) and
                not (self.server.memory_sources and self.path in MEMORY_WRITE)):
            raise web._Problem(404, "not_found")
        if self.headers.get_all("Origin", []) != [self.server.origin]:
            raise web._Problem(403, "invalid_origin")

    def _json(self, status, value, **kwargs):
        if status == 200 and self.path in ("/api/login", "/api/session") and "csrf" in value:
            value = {**value, "unified_preview": True, "sync_controls": self.server.sync_controls,
                     "memory_sources": self.server.memory_sources}
        super()._json(status, value, **kwargs)


class _LocalRouting(web._Routing):
    """The work is local to the selected business node, not a broker for remote PC jobs."""
    def __init__(self, server, backend):
        models = backend.models()
        self.server, self.backend = server, "api" if isinstance(backend, CloudTextBackend) else "mock"
        self.hub = web_compute.ComputeHub(models)
        self.turns = {}
        self.workers = [web_compute.ComputeWorker(backend, self.hub.exchange, models)]
        self.standalone = False  # State includes replica progress even without a connected peer.


class _Server(_LanServer):
    allow_reuse_address = os.name == "posix"  # fast restart; no SO_REUSEPORT, Windows remains exclusive

    def verify_request(self, request, address):
        return address[0] == HOST

    def serve_forever(self, poll_interval=.25):
        started = []
        try:
            if self.sync_controls:
                self.replica.start_configured_sync()
            for worker in self.compute.workers:
                worker.start()
                started.append(worker)
            ThreadingHTTPServer.serve_forever(self, poll_interval=poll_interval)
        finally:
            with self.gate:
                self.sessions.clear()
                self.voice.stop()
                self.compute.sweep()
            for worker in started:
                worker.stop()
            if self.sync_controls:
                self.replica.stop()


def _check_password(password, text, voice):
    # A fixture-only launch never inspects a provider key.
    names = ["AMADEUS_WEB_PASSWORD", "AMADEUS_HOST_PASSWORD", "AMADEUS_PC_PASSWORD",
             "AMADEUS_API_PREVIEW_PASSWORD", "AMADEUS_SYNC_TOKEN"]
    if text:
        names.append("AMADEUS_LLM_API_KEY")
    if voice:
        names.append("AMADEUS_TTS_API_KEY")
    if (type(password) is not str or not 16 <= len(password) <= 256 or not password.strip()
            or not password.isprintable() or password in (os.environ.get(n) for n in names)):
        raise ValueError("separate_unified_password_required")


def make_browser(pair, password, cert, key, port=0, *, text_api=None, tts_api=None, budget=None, auto_sync=False,
                 local_memory=True):
    """An explicit application mount. Pair owns the exact DB/ledger and its separate node listener."""
    if not isinstance(pair, UnifiedPair) or pair.done.is_set():
        raise ValueError("live_unified_pair_required")
    if (type(port) is not int or not 0 <= port <= 65535 or type(auto_sync) is not bool or type(local_memory) is not bool or
            auto_sync and (pair.node != "pc" or pair._client_tls is None)):
        raise ValueError("invalid_unified_network")
    _check_password(password, text_api is not None, tts_api is not None)
    if ((text_api is not None and not isinstance(text_api, CloudTextBackend)) or
            (tts_api is not None and not isinstance(tts_api, CloudTTSBackend)) or
            (pair.node != "cloud" and (text_api is not None or tts_api is not None))):
        raise ValueError("invalid_explicit_cloud_backend")
    if text_api is not None or tts_api is not None:
        from .web_cloud_budget import RequestBudget, wrap_text_backend, wrap_tts_backend
        if not isinstance(budget, RequestBudget):
            raise ValueError("persistent_budget_required")
        budget.usage()  # Do not admit an API-enabled listener with a missing or alien ledger.
        if text_api is not None:
            text_api = wrap_text_backend(text_api, budget)
        if tts_api is not None:
            tts_api = wrap_tts_backend(tts_api, budget)
    elif budget is not None:
        raise ValueError("budget_requires_explicit_backend")
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(cert, key, password=_reject_encrypted_key)
    server = _Server(port, password.encode("utf-8"), address=HOST, tls=tls)
    try:
        server.RequestHandlerClass = _Handler
        server.cookie_name = "__Host-amadeus_unified_" + str(server.server_port)
        server.node, server.replica, server.store = pair.node, pair, pair.store
        server.sync_controls, server.memory_sources = auto_sync, local_memory
        backend = text_api if text_api is not None else web_compute.MockComputeBackend(voice=True)
        server.compute = _LocalRouting(server, backend)
        server.voice = VoiceSessions(server, "api" if tts_api is not None else "mock",
                                     False, web._ROOT, handoff_enabled=True, backend_override=tts_api)
    except BaseException:
        server.server_close()
        raise
    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description="统一云/电脑浏览器合成候选：只绑定本机 HTTPS 回环。")
    parser.add_argument("--node", choices=("cloud", "pc"), required=True)
    parser.add_argument("--db", required=True, help="新的独立 AMU1 测试库")
    parser.add_argument("--cert", required=True, help="浏览器可信回环证书")
    parser.add_argument("--key", required=True)
    parser.add_argument("--port", type=int, default=8768)
    parser.add_argument("--node-port", type=int, help="可选 mTLS 端口；云监听、电脑主动连接")
    for flag in ("node-ca", "node-cert", "node-key", "peer-sha256"):
        parser.add_argument("--" + flag)
    parser.add_argument("--text-api", nargs="?", const="compatible", choices=("compatible", "dashscope"), help="仅云端；需另行许可和显式服务商配置")
    parser.add_argument("--tts-api", choices=("compatible", "dashscope"), help="仅云端；另行许可和显式配置")
    parser.add_argument("--budget-ledger", help="启用任何 API 必须指定预先初始化的本机绝对账本路径")
    parser.add_argument("--no-local-memory", action="store_true", help="禁用仅本机使用的选源预览")
    args = parser.parse_args(argv)
    conf = dict(ca=args.node_ca, cert=args.node_cert, key=args.node_key, peer_sha256=args.peer_sha256)
    configured = args.node_port is not None
    if (configured and (not all(conf.values()) or not 1024 <= args.node_port <= 65535)
            or not configured and any(v is not None for v in conf.values())
            or (args.text_api or args.tts_api) and args.node != "cloud"):
        parser.error("节点连接须一次明确指定端口、证书和对端指纹；外部 API 仅可显式用于云角色。")
    if bool(args.text_api or args.tts_api) != bool(args.budget_ledger):
        parser.error("API 必须与已初始化的日/月共享次数账本一起显式启用；不创建或重置账本。")
    with ExitStack() as stack:
        try:
            password = os.environ.get("AMADEUS_UNIFIED_PASSWORD")
            _check_password(password, args.text_api, args.tts_api)
            if configured and (os.path.samefile(args.cert, args.node_cert)
                               or os.path.samefile(args.key, args.node_key)):
                raise ValueError("separate_browser_and_node_identity_required")
            text_api, tts_api, budget = None, None, None
            if args.budget_ledger:
                from .web_cloud_budget import RequestBudget
                budget = RequestBudget(args.budget_ledger)
            if args.text_api == "compatible":
                from .web_api_preview import _text_from_env
                text_api = _text_from_env(os.environ)
            elif args.text_api == "dashscope":
                from .web_dashscope_text import DashScopeTextBackend
                text_api = DashScopeTextBackend.from_env()
            if args.tts_api == "compatible":
                tts_api = CloudTTSBackend.from_env()
            elif args.tts_api == "dashscope":
                from .web_dashscope_tts import DashScopeTTSBackend
                tts_api = DashScopeTTSBackend.from_env()
            client_sync = args.node == "pc" and configured
            pair = UnifiedPair(args.db, args.node, peer_port=args.node_port if client_sync else None,
                               tls=conf if client_sync else None)
            stack.callback(pair.stop)
            browser = stack.enter_context(make_browser(pair, password,
                        args.cert, args.key, args.port, text_api=text_api, tts_api=tts_api, budget=budget,
                        auto_sync=client_sync, local_memory=not args.no_local_memory))
            if args.node == "cloud" and configured:
                listener = stack.enter_context(pair.listener(port=args.node_port, tls=conf))
                thread = Thread(target=listener.serve_forever, daemon=True, name="unified-loopback-node")
                thread.start()
                stack.callback(thread.join, 3)
                stack.callback(listener.shutdown)
        except (TypeError, ValueError, OSError, ImportError, RuntimeError, sqlite3.Error):
            parser.exit(2, "统一候选未启动：请核对独立合成库、浏览器口令、回环证书、节点和 API 配置。\n")
        print(f"Amadeus 统一浏览器候选（仅回环 · {args.node}）：{browser.origin}/", flush=True)
        try:
            browser.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()

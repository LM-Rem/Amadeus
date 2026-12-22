"""Explicit single-node, HTTPS-loopback API preview; not a public service."""
import argparse
from functools import partial
import os
import sqlite3
import ssl

from . import web
from .web_host_candidate import _HostHandler, _HostServer, _HostStore
from .web_lan import _reject_encrypted_key


class _ApiStore(_HostStore):
    _application_id = 0x414D4131  # AMA1; never read or convert a W1/W6/AMH1 database.


class _ApiHandler(_HostHandler):
    def _json(self, status, value, **options):
        if status == 200 and self.path in ("/api/session", "/api/login") and "csrf" in value:
            value = {**value, "api_preview": True}
        super()._json(status, value, **options)


class _ApiServer(_HostServer):
    def __init__(self, port, password, *, tls):
        super().__init__(port, password, tls=tls)
        self.RequestHandlerClass = _ApiHandler
        self.cookie_name = "__Host-amadeus_api_" + str(self.server_port)


def make_server(db_path, password, cert, key, port=0, *, text_api=None, tts_api=None):
    # An API adapter must be explicitly passed; no implicit environment credential lookup.
    if text_api is None and tts_api is None:
        raise ValueError("explicit_api_preview_required")
    if text_api is not None:
        from .web_cloud_text import CloudTextBackend
        if not isinstance(text_api, CloudTextBackend):
            raise ValueError("invalid_compute_backend")
    if tts_api is not None:
        from .web_cloud_tts import CloudTTSBackend
        if not isinstance(tts_api, CloudTTSBackend):
            raise ValueError("invalid_voice_configuration")
    if (not isinstance(password, str) or not 16 <= len(password) <= 256 or
            not password.strip() or not password.isprintable() or
            password in {os.environ.get(name) for name in ("AMADEUS_HOST_PASSWORD", "AMADEUS_WEB_PASSWORD",
                                                           "AMADEUS_PC_PASSWORD", "AMADEUS_SYNC_TOKEN")}):
        raise ValueError("separate_api_preview_password_required")
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.minimum_version = ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(certfile=cert, keyfile=key, password=_reject_encrypted_key)
    return web.make_server(db_path, password, port, node="pc", compute_backend=text_api or "mock",
                           voice="api" if tts_api is not None else "mock", _api_preview=True,
                           _voice_backend=tts_api, _server_factory=partial(_ApiServer, tls=tls),
                           _replica_factory=_ApiStore)


def _text_from_env(environ):
    from .web_cloud_text import CloudTextBackend
    if environ.get("AMADEUS_LLM_ENABLED") != "1":
        raise ValueError("explicit_text_api_enable_required")
    return CloudTextBackend(endpoint=environ.get("AMADEUS_LLM_ENDPOINT"), model=environ.get("AMADEUS_LLM_MODEL"),
                            api_key=environ.get("AMADEUS_LLM_API_KEY"), enabled=True,
                            max_requests=int(environ.get("AMADEUS_LLM_MAX_REQUESTS", "0")), voice=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Amadeus API 独立合成预览：仅本机 HTTPS 回环，不可用真实资料。")
    parser.add_argument("--db", required=True, help="新的隔离预览数据库")
    parser.add_argument("--cert", required=True)
    parser.add_argument("--key", required=True)
    parser.add_argument("--port", type=int, default=8768)
    parser.add_argument("--text-api", action="store_true", help="显式启用已授权的文字 API，不探测服务商")
    parser.add_argument("--tts-api", action="store_true", help="显式启用已授权的 TTS API，不探测服务商")
    args = parser.parse_args(argv)
    try:
        if not (args.text_api or args.tts_api):
            raise ValueError("explicit_api_preview_required")
        text_api = _text_from_env(os.environ) if args.text_api else None
        tts_api = None
        if args.tts_api:
            from .web_cloud_tts import CloudTTSBackend
            tts_api = CloudTTSBackend.from_env()
        server = make_server(args.db, os.environ.get("AMADEUS_API_PREVIEW_PASSWORD"), args.cert, args.key,
                             args.port, text_api=text_api, tts_api=tts_api)
    except (TypeError, ValueError, OSError, RuntimeError, sqlite3.Error):
        parser.exit(2, "API 预览未启动：需单独授权、进程配置、请求上限、回环证书与独立新库。\n")
    with server:
        print(f"Amadeus API 预览（仅回环）：{server.origin}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()

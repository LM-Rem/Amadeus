"""Isolated 127.0.0.1 avatar lab, trusted HTTPS or explicit local HTTP; no cloud APIs or node listener."""
import argparse
import getpass
from hashlib import sha256
import os
from pathlib import Path
import sqlite3
import time

from . import avatar, web, web_avatar_preflight as verify, web_unified as unified


LAB = Path(__file__).resolve().parents[1] / "clients" / "avatar-lab"
_STATIC = {"": ("text/html; charset=utf-8", LAB / "index.html"),
           "avatar.js": ("text/javascript; charset=utf-8", LAB / "avatar.js"),
           "avatar.css": ("text/css; charset=utf-8", LAB / "avatar.css")}
# The renderer config is a separately pinned fixed project file (see load_media).


class _LabStore(unified._UnifiedStore):
    _application_id = 0x414D4C31  # AML1: distinct from product, unified preview and other labs.


class _LabPair(unified.UnifiedPair):
    _store_type = _LabStore


class Media:
    """Not a file server. Fixed trusted renderer/runtime and verified model aliases only."""
    def __init__(self, model, files):
        self.model, self.files = model, files

    def fetch(self, key, authorize):
        if key.startswith("model/"):
            return self.model.get(key[6:], method="GET", same_origin=True, authorize=authorize)
        if authorize() and key in self.files:
            kind, body = self.files[key]
            return verify.Reply(200, kind, body)
        return verify.Reply(404, "application/octet-stream", b"")


def load_media(model_root, runtime_root):
    if model_root is None and runtime_root is None:
        return None
    if not model_root or not runtime_root:
        raise ValueError("both_directories_required")
    model = verify.prepare(model_root, avatar.AI_POET_ENTRY, avatar.AI_POET)
    runtime = Path(runtime_root)
    if not runtime.is_absolute() or ".." in runtime.parts or len(runtime.parts) <= 1:
        raise ValueError("local_runtime_directory_required")
    files = {}
    for key, digest in avatar.RUNTIME.items():
        raw = verify._read(runtime / key, 2 << 20)
        if sha256(raw).hexdigest() != digest:
            raise ValueError("runtime_profile_rejected")
        files["vendor/" + key] = ("text/javascript; charset=utf-8", raw)
    # The app's fixed local trusted configuration is separate from user model material.
    cfg = verify._read(LAB.parent / "live2d" / "runtime-config.js", 8192)
    if sha256(cfg).hexdigest() != "a585f2e782fced2c2aca8644faaa55642e0372e274fe8bb41a60cea60839d895":
        raise ValueError("runtime_config_changed")
    files["runtime-config.js"] = "text/javascript; charset=utf-8", cfg
    for key, (mime, path) in _STATIC.items():
        files[key] = mime, verify._read(path, 128 << 10)
    return Media(model, files)


class _LabHandler(unified._Handler):
    def _headers_ok(self):
        if self.command == "GET" and self.path.startswith(web._AVATAR):
            web._Handler._headers_ok(self)  # exact internal Host, same Origin/fetch site, encoding and path.
            if self.client_address[0] != "127.0.0.1":
                raise web._Problem(404, "not_found")
            return
        super()._headers_ok()

    def send_header(self, keyword, value):
        if keyword == "Cache-Control" and getattr(self, "path", "").startswith(web._AVATAR):
            value = "private, no-store"
            super().send_header("Vary", "Cookie")
        super().send_header(keyword, value)

    def _get(self):
        if not self.path.startswith(web._AVATAR):
            return super()._get()
        media = self.server.voice.media
        if not media:
            raise web._Problem(404, "not_found")
        def current():
            try:
                self._session()
                return True
            except web._Problem:
                return False
        with self.server.gate:
            self.server.prune(time.monotonic())
            data = media.fetch(self.path[len(web._AVATAR):], current)
        self._reply(data.status, data.body, data.kind, avatar=data.status == 200)


def make_server(db, password, cert, key, *, port=0, model_root=None, runtime_root=None):
    # Avoid opening a business DB, binding or partially serving a mismatching asset set.
    media = load_media(model_root, runtime_root)
    unified._check_password(password, False, False)
    pair = _LabPair(db, "cloud")
    try:
        server = unified.make_browser(pair, password, cert, key, port, local_memory=False)
        server.cookie_name = "__Host-amadeus_avatar_lab_" + str(server.server_port)
        server.RequestHandlerClass = _LabHandler
        server.voice.media = media
        return server
    except BaseException:
        pair.stop()
        raise


def make_http_server(db, password, *, port=0, model_root=None, runtime_root=None):
    """No certificate setup: local-only synthetic trial. Never deploy or use across LAN."""
    media = load_media(model_root, runtime_root)
    unified._check_password(password, False, False)
    server = web.make_server(db, password, port, node="pc", compute_backend="mock", voice="mock",
                             _replica_factory=_LabStore)
    server.cookie_name = "amadeus_avatar_lab_http_" + str(server.server_port)
    server.RequestHandlerClass = _LabHandler
    server.memory_sources = server.sync_controls = False
    server.voice.media = media
    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True)
    parser.add_argument("--cert")
    parser.add_argument("--key")
    parser.add_argument("--http-loopback", action="store_true", help="explicit 127.0.0.1 HTTP fixture, no certificate required")
    parser.add_argument("--port", type=int, default=0)
    parser.add_argument("--model-dir", type=Path)
    parser.add_argument("--runtime-dir", type=Path)
    a = parser.parse_args(argv)
    password = os.environ.get("AMADEUS_AVATAR_LAB_PASSWORD") or getpass.getpass("Local lab password (16+ characters): ")
    try:
        if a.http_loopback:
            if a.cert or a.key: raise ValueError("contradictory_fixture_mode")
            srv = make_http_server(a.db, password, port=a.port, model_root=a.model_dir, runtime_root=a.runtime_dir)
        else:
            if not a.cert or not a.key: raise ValueError("explicit_https_or_local_http_required")
            srv = make_server(a.db, password, a.cert, a.key, port=a.port, model_root=a.model_dir, runtime_root=a.runtime_dir)
    except (OSError, RuntimeError, ValueError, sqlite3.Error):
        parser.exit(2, "Local lab not started: check fixture DB, password, TLS material and both explicit model directories.\n")
    with srv:
        print(srv.origin + "/", flush=True)
        try: srv.serve_forever()
        except KeyboardInterrupt: pass
        finally: srv.replica.stop()


if __name__ == "__main__":
    main()

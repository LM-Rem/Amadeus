"""W1 single-user, loopback-only Web development server (no cloud or real model)."""
import argparse
from collections import deque
from dataclasses import dataclass
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import secrets
import socket
import sqlite3
import stat
from threading import BoundedSemaphore, RLock
import time

from . import web_transport as _wire


_STATIC = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/style.css": ("style.css", "text/css; charset=utf-8"),
}
_ROOT = Path(__file__).resolve().parent.parent / "clients" / "web"
_ACTIONS = frozenset({"chat", "agenda", "delete"})
_MAX_BODY = 32768
_REJECT_DRAIN_LIMIT = _MAX_BODY + 1
_REJECT_DRAIN_TIMEOUT = 0.20
_STATIC_LIMIT = 1024 * 1024
_MAX_SESSIONS = 64
_SESSION_AGE = 8 * 3600
_LOGIN_LIMIT = 8
_LOGIN_WINDOW = 60
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}\Z")
_CODE = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")
_CSP = ("default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "connect-src 'self'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'")


class _ListenUnavailable(OSError):
    pass


class _Problem(Exception):
    def __init__(self, status, code):
        self.status = status
        self.code = code


@dataclass(frozen=True)
class _Session:
    id: str
    name: str
    csrf: str
    expires: float

    def public(self, node):
        return {"csrf": self.csrf, "device_id": self.id, "device_name": self.name, "node": node}


def _object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_field")
        result[key] = value
    return result


def _nonfinite(_):
    raise ValueError("invalid_json")


def _open_store(path):
    from .web_store import WebStore
    return WebStore(path)


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False  # Do not share a port with another listener on Windows.
    request_queue_size = 16

    def __init__(self, port, password):
        self.gate = RLock()
        self.clients = BoundedSemaphore(24)
        self.sessions = {}
        self.failures = deque(maxlen=_LOGIN_LIMIT)
        self.password = password
        self.node = "local"
        self.replica = None
        super().__init__(("127.0.0.1", port), _Handler)
        self.authority = f"127.0.0.1:{self.server_port}"
        self.origin = "http://" + self.authority
        self.cookie_name = "amadeus_w1_" + str(self.server_port)

    def serve_forever(self, poll_interval=0.5):
        if self.replica is not None:
            self.replica.start()
        try:
            super().serve_forever(poll_interval=poll_interval)
        finally:
            if self.replica is not None:
                self.replica.stop()

    def server_bind(self):
        if os.name == "nt" and hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()

    def process_request(self, request, address):
        if not self.clients.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, address)
        except Exception:
            self.clients.release()
            raise

    def process_request_thread(self, request, address):
        try:
            super().process_request_thread(request, address)
        finally:
            self.clients.release()

    def handle_error(self, request, address):
        # No browser command, request payload, password, cookie or exception text in logs.
        pass

    def prune(self, now):
        for key in [key for key, session in self.sessions.items() if session.expires <= now]:
            del self.sessions[key]
        while self.failures and self.failures[0] <= now - _LOGIN_WINDOW:
            self.failures.popleft()


class _Handler(BaseHTTPRequestHandler):
    timeout = 5
    server_version = "Amadeus-W1"
    sys_version = ""

    def log_message(self, *_):
        pass

    def finish(self):
        super().finish()
        if not getattr(self, "_drain_rejected", False):
            return
        # The response was already written. Signal EOF on output before
        # discarding pending input; closing with unread bytes can abort TCP
        # and lose that response, even on Windows loopback.
        deadline = time.monotonic() + _REJECT_DRAIN_TIMEOUT
        remaining = _wire.WIRE_LIMIT if getattr(self, "path", None) == _wire.ROUTE else _REJECT_DRAIN_LIMIT
        try:
            self.connection.shutdown(socket.SHUT_WR)
            while remaining:
                budget = deadline - time.monotonic()
                if budget <= 0:
                    break
                self.connection.settimeout(budget)
                chunk = self.connection.recv(min(4096, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
        except OSError:
            # No alternate response or retry: the peer closed or the deadline elapsed.
            pass

    def _reply(self, status, body, kind, *, cookie=None):
        self.close_connection = True
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", _CSP)
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if cookie is not None:
            # Local HTTP only. A deployed TLS origin needs a separate Secure cookie policy.
            age = _SESSION_AGE if cookie else 0
            self.send_header("Set-Cookie", f"{self.server.cookie_name}={cookie}; Path=/api/; "
                             f"HttpOnly; SameSite=Strict; Max-Age={age}")
        if status == 429:
            self.send_header("Retry-After", str(_LOGIN_WINDOW))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)
        self._drain_rejected = status >= 400 and not getattr(self, "_body_read", False)

    def _json(self, status, value, **options):
        self._reply(status, json.dumps(value, separators=(",", ":"), ensure_ascii=True,
                                       allow_nan=False).encode("ascii"), "application/json; charset=utf-8", **options)

    def send_error(self, code, message=None, explain=None):
        self._json(405 if code == 501 else code, {"error": "method_not_allowed" if code == 501 else "bad_request"})

    def _headers_ok(self):
        s = self.server
        if self.headers.get_all("Host", []) != [s.authority]:
            raise _Problem(403, "invalid_host")
        parts = self.requestline.split()
        if len(parts) != 3 or parts[1] != self.path:
            raise _Problem(400, "invalid_target")
        origin = self.headers.get_all("Origin", [])
        site = self.headers.get_all("Sec-Fetch-Site", [])
        # Public landing page may be opened from a link. Private API reads/writes
        # never get this navigation exception, and a frame is not a top-level tab.
        landing = (self.command == "GET" and self.path == "/" and not origin
                   and self.headers.get_all("Sec-Fetch-Mode", []) == ["navigate"]
                   and self.headers.get_all("Sec-Fetch-Dest", []) == ["document"])
        if ((origin and origin != [s.origin]) or
                (site and site not in (["none"], ["same-origin"]) and not landing)):
            raise _Problem(403, "invalid_origin")
        if self.headers.get_all("Transfer-Encoding") or self.headers.get_all("Content-Encoding"):
            raise _Problem(400, "unsupported_encoding")
        if self.headers.get_all("Expect"):
            raise _Problem(417, "unsupported_expectation")

    def _body(self, *, limit=_MAX_BODY):
        if len(self.headers.get_all("Content-Type", [])) != 1:
            raise _Problem(415, "json_required")
        if self.headers.get_content_type() != "application/json":
            raise _Problem(415, "json_required")
        lengths = self.headers.get_all("Content-Length", [])
        if not lengths:
            raise _Problem(411, "length_required")
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,12}", lengths[0]):
            raise _Problem(400, "invalid_length")
        size = int(lengths[0])
        if size > limit:
            raise _Problem(413, "request_too_large")
        raw = self.rfile.read(size)
        if len(raw) != size:
            raise _Problem(400, "incomplete_request")
        self._body_read = True
        try:
            data = json.loads(raw.decode("utf-8"), object_pairs_hook=_object, parse_constant=_nonfinite)
        except (ValueError, RecursionError):
            raise _Problem(400, "invalid_json") from None
        if not isinstance(data, dict):
            raise _Problem(400, "object_required")
        return data

    def _token(self):
        cookies = self.headers.get_all("Cookie", [])
        if len(cookies) != 1:
            return None
        hits = []
        for part in cookies[0].split(";"):
            key, sep, value = part.strip().partition("=")
            if sep and key == self.server.cookie_name:
                hits.append(value)
        return hits[0] if len(hits) == 1 and _TOKEN.fullmatch(hits[0]) else None

    def _session(self):
        token = self._token()
        s = self.server.sessions.get(token)
        if s is None:
            raise _Problem(401, "unauthorized")
        return token, s

    def _get(self):
        if self.path in _STATIC:
            filename, kind = _STATIC[self.path]
            # The URL is never decoded or passed into the filesystem.
            try:
                asset = _ROOT / filename
                if asset.resolve(strict=True) != asset or not stat.S_ISREG(asset.lstat().st_mode):
                    raise _Problem(404, "not_found")
                with asset.open("rb") as f:
                    data = f.read(_STATIC_LIMIT + 1)
            except OSError:
                raise _Problem(404, "not_found") from None
            if len(data) > _STATIC_LIMIT:
                raise _Problem(500, "static_unavailable")
            self._reply(200, data, kind)
            return
        if self.path not in ("/api/session", "/api/state", "/api/devices"):
            raise _Problem(404, "not_found")
        with self.server.gate:
            self.server.prune(time.monotonic())
            _, session = self._session()
            if self.path == "/api/session":
                answer = session.public(self.server.node)
            elif self.path == "/api/devices":
                answer = {"devices": [{"id": x.id, "name": x.name, "current": x.id == session.id}
                                      for x in self.server.sessions.values()]}
            else:
                answer = (self.server.replica.state() if self.server.replica is not None
                          else self.server.store.state())
        self._json(200, answer)

    def _login(self, data, now):
        s = self.server
        if len(s.failures) >= _LOGIN_LIMIT:
            raise _Problem(429, "rate_limited")
        if set(data) != {"password", "device_name"}:
            raise _Problem(400, "invalid_login")
        name, password = data["device_name"], data["password"]
        if not isinstance(name, str) or not 1 <= len(name.strip()) <= 64 or not name.isprintable():
            raise _Problem(400, "invalid_device_name")
        if not isinstance(password, str):
            raise _Problem(400, "invalid_login")
        try:
            candidate = password.encode("utf-8")
        except UnicodeEncodeError:
            raise _Problem(400, "invalid_login") from None
        if len(candidate) > 1024 or not hmac.compare_digest(candidate, s.password):
            s.failures.append(now)
            raise _Problem(401, "invalid_credentials")
        old = self._token()
        if old not in s.sessions and len(s.sessions) >= _MAX_SESSIONS:
            raise _Problem(429, "device_limit")
        s.sessions.pop(old, None)
        token = secrets.token_urlsafe(32)
        session = _Session(secrets.token_hex(16), name.strip(), secrets.token_urlsafe(32), now + _SESSION_AGE)
        s.sessions[token] = session
        return session.public(s.node), token

    def _node_exchange(self):
        node = self.server
        if node.node != "cloud":
            raise _Problem(404, "not_found")
        if self.client_address[0] != "127.0.0.1" or any(
            self.headers.get_all(header)
            for header in ("Cookie", "Origin", "Referer", "Sec-Fetch-Site", "Sec-Fetch-Mode",
                           "Sec-Fetch-Dest", "Sec-Fetch-User", "X-CSRF-Token")
        ):
            raise _Problem(403, "invalid_node_context")
        values = self.headers.get_all("Authorization", [])
        expected = ("Bearer " + node.replica.token).encode("ascii")
        if len(values) != 1 or not hmac.compare_digest(values[0].encode("latin-1"), expected):
            raise _Problem(401, "unauthorized_node")
        result = node.replica.exchange(self._body(limit=_wire.WIRE_LIMIT))
        body = _wire.dumps(result)
        if len(body) > _wire.WIRE_LIMIT:
            raise _Problem(500, "transport_unavailable")
        self._reply(200, body, "application/json; charset=utf-8")

    def _post(self):
        if self.path == _wire.ROUTE:
            self._node_exchange()
            return
        action = self.path.removeprefix("/api/")
        possible = _ACTIONS | {"login", "logout", "revoke"}
        if self.server.replica is not None:
            possible |= {"history"}
            if self.server.node == "pc":
                possible |= {"sync"}
        if self.path != "/api/" + action or action not in possible:
            raise _Problem(404, "not_found")
        if action != "login":
            # Authenticate before reading application data; recheck after the read.
            with self.server.gate:
                self.server.prune(time.monotonic())
                self._session()
            if self.headers.get_all("Origin", []) != [self.server.origin]:
                raise _Problem(403, "invalid_origin")
        data = self._body()
        cookie = None
        with self.server.gate:
            now = time.monotonic()
            self.server.prune(now)
            if action == "login":
                answer, cookie = self._login(data, now)
            else:
                token, session = self._session()
                csrf = self.headers.get_all("X-CSRF-Token", [])
                if len(csrf) != 1 or not _TOKEN.fullmatch(csrf[0]) or not hmac.compare_digest(csrf[0], session.csrf):
                    raise _Problem(403, "invalid_csrf")
                if action == "logout":
                    if data:
                        raise _Problem(400, "invalid_payload")
                    del self.server.sessions[token]
                    answer, cookie = {"ok": True}, ""
                elif action == "revoke":
                    if set(data) != {"id"} or not isinstance(data["id"], str):
                        raise _Problem(400, "invalid_device")
                    victim = next((key for key, device in self.server.sessions.items()
                                   if device.id == data["id"]), None)
                    if victim is None:
                        raise _Problem(404, "not_found")
                    del self.server.sessions[victim]
                    answer = {"ok": True}
                    if victim == token:
                        cookie = ""
                elif action == "sync":
                    command = data.get("action")
                    if set(data) != {"action"} or command not in ("now", "resume", "pause"):
                        raise _Problem(400, "invalid_sync_action")
                    answer = {"sync": self.server.replica.control(command)}
                elif action == "history":
                    item_id = data.get("id")
                    if set(data) != {"id"} or not isinstance(item_id, str) or not 1 <= len(item_id) <= 64:
                        raise _Problem(400, "invalid_history_id")
                    try:
                        answer = {"history": self.server.replica.history(item_id)}
                    except _wire.TransportError:
                        raise
                    except ValueError:
                        raise _Problem(400, "invalid_history_id") from None
                else:
                    try:
                        answer = (self.server.replica.state(action, data) if self.server.replica is not None
                                  else self.server.store.apply(action, data))
                    except _wire.TransportError:
                        raise
                    except FileExistsError:
                        raise _Problem(409, "conflict") from None
                    except KeyError:
                        raise _Problem(404, "not_found") from None
                    except ValueError as err:
                        code = err.args[0] if err.args and isinstance(err.args[0], str) else ""
                        raise _Problem(400, code if _CODE.fullmatch(code) else "invalid_payload") from None
        self._json(200, answer, cookie=cookie)

    def _dispatch(self, handler):
        try:
            self._headers_ok()
            handler()
        except _Problem as err:
            self._json(err.status, {"error": err.code})
        except _wire.TransportError as err:
            self._json(400 if err.args[0] == "peer_invalid" else 409, {"error": err.args[0]})
        except (TimeoutError, ConnectionError):
            self.close_connection = True
        except Exception:
            self._json(500, {"error": "internal_error"})

    def do_GET(self):
        self._dispatch(self._get)

    def do_POST(self):
        self._dispatch(self._post)


def make_server(db_path, password, port=0, *, node="local", peer=None, sync_token=None):
    """Return an unserved, loopback-bound HTTP server; restart discards sessions."""
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError("invalid_port")
    if not isinstance(password, str) or not password.strip() or len(password.encode("utf-8")) > 1024:
        raise ValueError("invalid_password")
    if node not in ("local", "cloud", "pc") or node != "pc" and peer is not None:
        raise ValueError("invalid_node")
    peer_port = _wire.port_for(peer) if node == "pc" else None
    if node != "local":
        _wire.validated_key(sync_token, password)
    try:
        server = _Server(port, password.encode("utf-8"))
    except OSError as err:
        raise _ListenUnavailable(err.errno, "loopback listener unavailable") from err
    try:
        if node == "local":
            server.store = _open_store(db_path)
        else:
            from .web_replica import ReplicaStore
            if peer_port == server.server_port:
                raise ValueError("invalid_peer")
            server.node = node
            server.store = ReplicaStore(db_path, node)
            server.replica = _wire.ReplicaTransport(server.store, db_path, node, sync_token, peer_port)
    except BaseException:
        server.server_close()
        raise
    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description="Amadeus W1：仅本机回环，单用户、离线模拟。")
    parser.add_argument("--db", required=True, help="独立 W1 数据库路径，请勿使用现有业务数据库")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--node", choices=("local", "cloud", "pc"), default="local")
    parser.add_argument("--peer", help="电脑节点的回环云地址")
    args = parser.parse_args(argv)
    try:
        server = make_server(args.db, os.environ.get("AMADEUS_WEB_PASSWORD"), args.port, node=args.node,
                             peer=args.peer, sync_token=os.environ.get("AMADEUS_SYNC_TOKEN"))
    except _ListenUnavailable:
        parser.exit(2, "无法绑定指定回环端口：请检查已有监听，或等待旧进程的连接释放。\n")
    except (ValueError, OSError, RuntimeError, sqlite3.Error):
        parser.exit(2, "无法启动：请核对 Web 口令、端口、隔离数据库及双节点配置。\n")
    with server:
        print(f"Amadeus W1 本机模拟：{server.origin}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()

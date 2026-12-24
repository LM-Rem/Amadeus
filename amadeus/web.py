"""Single-user loopback Web service with opt-in replication and PC text compute."""
import argparse
from collections import deque
from contextlib import closing
from http.client import HTTPConnection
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
from .web_voice_session import VoiceProblem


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


_COMPUTE_ROUTE = "/internal/compute"
_COMPUTE_POST = {"compute/start", "compute/status", "compute/cancel"}
_VOICE_POST = {"voice/start", "voice/next", "voice/ack", "voice/stop"}
# The separate HTTPS/LAN handler deliberately only imports _VOICE_POST.
_HANDOFF_POST = {"voice/handoff", "voice/claim", "voice/lease", "voice/handoff/cancel"}
_AVATAR = "/api/voice/avatar/"
_AVATAR_CSP = ("default-src 'none'; script-src 'self' 'unsafe-eval'; style-src 'self'; "
               "img-src 'self' data: blob:; connect-src 'self'; frame-ancestors 'self'; "
               "form-action 'none'; base-uri 'none'")
_COMPUTE_WIRE_MAX = 64 * 1024
_TERMINAL = {"done", "failed", "cancelled"}


def _compute_send(port, token, backend, source, target, message):
    """Only this launcher's literal configured loopback peer, no redirects or proxy."""
    body = _wire.dumps({"backend": backend, "source": source, "target": target, "payload": message})
    if len(body) > _COMPUTE_WIRE_MAX:
        raise ValueError("invalid_compute_payload")
    with closing(HTTPConnection("127.0.0.1", port, timeout=1.25)) as client:
        client.request("POST", _COMPUTE_ROUTE, body, {"Content-Type": "application/json",
                       "Authorization": "Bearer " + token, "Connection": "close"})
        with closing(client.getresponse()) as response:
            sizes = response.headers.get_all("Content-Length", [])
            if (response.status != 200 or response.headers.get_content_type() != "application/json"
                    or response.headers.get_all("Transfer-Encoding") or response.headers.get_all("Content-Encoding")
                    or len(sizes) != 1 or not re.fullmatch(r"[0-9]{1,6}", sizes[0])
                    or not 1 <= int(sizes[0]) <= _COMPUTE_WIRE_MAX):
                raise ValueError("compute_unavailable")
            raw = response.read(int(sizes[0]))
            if len(raw) != int(sizes[0]):
                raise ValueError("compute_unavailable")
            return json.loads(raw.decode("utf-8"), object_pairs_hook=_object, parse_constant=_nonfinite)


@dataclass
class _Turn:
    owner: str
    model: str
    digest: str
    job: str | None = None
    text: str | None = None
    status: str = "queued"
    error: str | None = None
    finished_at: float = 0.0

    def finish(self, status, error=None):
        self.status, self.error = status, error
        self.job = self.text = None
        self.finished_at = time.monotonic()


class _Routing:
    """Under the browser gate. Remote workers never get the database or a session."""
    def __init__(self, server, backend, models, peer_port, bilingual=False, *, api_preview=False):
        from . import web_compute as c
        self.server = server
        if isinstance(backend, str):
            if backend not in ("mock", "ollama"):
                raise ValueError("invalid_compute_backend")
            self.backend = backend
        elif isinstance(backend, c.OllamaComputeBackend):
            self.backend = "ollama"
        elif isinstance(backend, c.MockComputeBackend):
            self.backend = "mock"
        elif api_preview and server.node == "pc" and peer_port is None:
            # The dedicated API factory verifies the concrete adapter type; the
            # frozen mock host need not import or package optional API modules.
            if not all(callable(getattr(backend, name, None)) for name in ("models", "generate")):
                raise ValueError("invalid_compute_backend")
            self.backend = "api"
        else:
            raise ValueError("invalid_compute_backend")
        if self.backend not in ("mock", "ollama", "api"):
            raise ValueError("invalid_compute_backend")
        if self.backend == "api":
            if models is not None or not backend.models():
                raise ValueError("invalid_compute_configuration")
            models = backend.models()
        elif models is None:
            models = c.MOCK_MODELS if self.backend == "mock" else c.DEFAULT_OLLAMA_MODELS
        self.hub = c.ComputeHub(models)
        self.turns = {}
        self.workers = []
        self.standalone = server.node == "pc" and peer_port is None
        if server.node == "pc":
            if isinstance(backend, str):
                backend = (c.MockComputeBackend(models, voice=True) if bilingual and backend == "mock" else
                           c.OllamaComputeBackend(models, voice=True) if bilingual else
                           c.MockComputeBackend(models) if backend == "mock" else c.OllamaComputeBackend(models))
            self.workers.append(c.ComputeWorker(backend, self.hub.exchange, models))
            if peer_port is not None:
                def send(message):
                    replica = server.replica
                    with replica.lock:
                        replica._vector()
                        paired = replica.ledger.current
                        if not paired.peer or replica.error in ("wrong_replica", "snapshot_rollback"):
                            raise ValueError("compute_peer_unavailable")
                    return _compute_send(peer_port, replica.token, self.backend,
                                         paired.identity, paired.peer, message)
                self.workers.append(c.ComputeWorker(backend, send, models))

    def catalog(self):
        return {"node": self.server.node, "backend": self.backend,
                "standalone": self.standalone, "models": self.hub.catalog()}

    def finish_pending(self, op_id, turn):
        if turn.status in _TERMINAL:
            return
        try:
            state = self.hub.status(turn.job)
            status = state["status"]
            if status == "done":
                payload = (turn.model, {"op_id": op_id, "text": turn.text}, state["result"])
                inputs = getattr(self.server, "frozen_input_jobs", None)
                if inputs is None:
                    self.server.replica.state("_computed_chat", payload)
                else:
                    # Local-only, immutable per-job receipt; never accept source IDs from a client.
                    refs = inputs.take(turn.job, turn.model, turn.text, state["result"])
                    self.server.replica.state("_computed_chat_with_sources", (*payload, refs))
                meta = getattr(self.server, "live_meta", None)
                if meta is not None:
                    meta.promote_job(turn.job, op_id, state["result"])
                finalize=getattr(self.server,"memory_flow_finalize",None)
                if callable(finalize):
                    try:finalize(turn.job,op_id,turn.text)
                    except Exception:pass
                turn.finish("done")
            elif status in _TERMINAL:
                turn.finish(status, state.get("error"))
            elif status in ("running", "queued"):
                turn.status = status
            else:
                turn.finish("failed", "compute_failed")
        except (_wire.TransportError, FileExistsError, sqlite3.Error, ValueError, KeyError, OSError):
            # No fallback and no orphan success displayed when the transaction fails.
            turn.finish("failed", "compute_not_saved")
        finally:
            if turn.status in _TERMINAL:
                vision = getattr(self.server, "vision_frames", None)
                if vision is not None:
                    vision.cancel_job(turn.job)

    def cancel(self, turn):
        if turn.status not in _TERMINAL:
            try:
                self.hub.cancel(turn.job)
            except ValueError:
                pass
            vision = getattr(self.server, "vision_frames", None)
            if vision is not None:
                vision.cancel_job(turn.job)
            turn.finish("cancelled")

    def sweep(self):
        owners = {s.id for s in self.server.sessions.values()}
        now = time.monotonic()
        for op, turn in list(self.turns.items()):
            if turn.owner not in owners:
                self.cancel(turn)
                del self.turns[op]
            elif turn.finished_at and now - turn.finished_at > 900:
                del self.turns[op]
            else:
                self.finish_pending(op, turn)

    def command(self, action, data, owner):
        from .web_store import _request, _uuid
        op = _uuid(data.get("op_id"), "invalid_op_id")
        turn = self.turns.get(op)
        if action == "compute/start":
            if set(data) != {"op_id", "text", "model"} or not isinstance(data["model"], str):
                raise ValueError("invalid_payload")
            model = data["model"]
            if not 1 <= len(model) <= 128 or not model.isascii() or not model.isprintable():
                raise ValueError("invalid_model")
            request = {"op_id": op, "text": data["text"]}
            _, clean, _ = _request("chat", request)
            digest = self.server.store.compute_key(model, data["text"])
            if turn:
                if turn.owner != owner or turn.digest != digest:
                    raise _Problem(409, "conflict")
            else:
                # Use the same anti-rollback guard as every existing replica read.
                with self.server.replica.lock:
                    self.server.replica._vector()
                    saved = self.server.store.compute_committed(op, digest)
                if len(self.turns) >= 256:
                    raise _Problem(429, "queue_full")
                turn = _Turn(owner, model, digest)
                if saved:
                    turn.finish("done")
                else:
                    try:
                        vision = getattr(self.server, "vision_frames", None)
                        if vision is None:
                            turn.job = self.hub.submit(model, clean["text"])
                        else:
                            turn.job = self.hub.submit(model, clean["text"], before_publish=lambda job: vision.bind_job(owner, op, job))
                    except ValueError as err:
                        code = err.args[0] if err.args else ""
                        if code == "model_offline":
                            raise _Problem(409, code) from None
                        if code == "queue_full":
                            raise _Problem(429, code) from None
                        raise
                    turn.text = data["text"]
                self.turns[op] = turn
        else:
            if set(data) != {"op_id"}:
                raise ValueError("invalid_payload")
            if turn is None or turn.owner != owner:
                raise _Problem(404, "not_found")
            if action == "compute/cancel":
                self.cancel(turn)
        self.finish_pending(op, turn)
        return {"op_id": op, "node": self.server.node, "model": turn.model,
                "status": turn.status, **({"error": turn.error} if turn.error else {})}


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
        self.compute = None
        self.voice = None
        super().__init__(("127.0.0.1", port), _Handler)
        self.authority = f"127.0.0.1:{self.server_port}"
        self.origin = "http://" + self.authority
        self.cookie_name = "amadeus_w1_" + str(self.server_port)

    def serve_forever(self, poll_interval=0.5):
        if self.replica is not None and not (self.compute and self.compute.standalone):
            self.replica.start()
        try:
            if self.compute:
                for worker in self.compute.workers:
                    worker.start()
            super().serve_forever(poll_interval=poll_interval)
        finally:
            if self.voice:
                with self.gate:
                    self.voice.stop()
            if self.compute:
                with self.gate:
                    self.sessions.clear()
                    self.compute.sweep()
                for worker in self.compute.workers:
                    worker.stop()
            if self.replica is not None:
                self.replica.stop()

    def service_actions(self):
        if self.compute or self.voice:
            with self.gate:
                self.prune(time.monotonic())
                if self.compute:
                    self.compute.sweep()
                if self.voice:
                    self.voice.sweep(check_text=True)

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

    def _reply(self, status, body, kind, *, cookie=None, avatar=False):
        self.close_connection = True
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        avatar_loaded = bool(self.server.voice and self.server.voice.media)
        policy = _AVATAR_CSP if avatar else _CSP + ("; frame-src 'self'; media-src blob:" if avatar_loaded else
                                                  "; media-src blob:" if self.server.voice else "")
        self.send_header("Content-Security-Policy", policy)
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "SAMEORIGIN" if avatar else "DENY")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        if cookie is not None:
            # Preserve the original loopback path; the separate HTTPS factory uses __Host-.
            age = _SESSION_AGE if cookie else 0
            cookie_scope = "Path=/; Secure" if getattr(self.server, "secure_cookie", False) else "Path=/api/"
            self.send_header("Set-Cookie", f"{self.server.cookie_name}={cookie}; {cookie_scope}; "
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
        if self.path.startswith(_AVATAR):
            if self.client_address[0] != "127.0.0.1" or not self.server.voice or not self.server.voice.media:
                raise _Problem(404, "not_found")
            with self.server.gate:
                self.server.prune(time.monotonic())
                self._session()
                entry = self.server.voice.media.get(self.path[len(_AVATAR):])
            if entry is None:
                raise _Problem(404, "not_found")
            kind, raw = entry
            self._reply(200, raw, kind, avatar=True)
            return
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
        if (self.path not in ("/api/session", "/api/state", "/api/devices", "/api/voice")
                and not (self.path == "/api/compute" and self.server.compute)):
            raise _Problem(404, "not_found")
        with self.server.gate:
            self.server.prune(time.monotonic())
            _, session = self._session()
            if self.path == "/api/session":
                answer = session.public(self.server.node)
            elif self.path == "/api/voice":
                answer = (self.server.voice.public() if self.server.voice else
                          {"node": self.server.node, "backend": "off", "avatar": False})
            elif self.path == "/api/compute":
                answer = self.server.compute.catalog()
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
        if self.path == _COMPUTE_ROUTE:
            if node.compute is None:
                raise _Problem(404, "not_found")
            envelope = self._body(limit=_COMPUTE_WIRE_MAX)
            if set(envelope) != {"backend", "source", "target", "payload"}:
                raise _Problem(400, "invalid_compute_payload")
            if envelope["backend"] != node.compute.backend:
                raise _Problem(409, "compute_backend_mismatch")
            try:
                with node.replica.lock:
                    node.replica._vector()
                    paired = node.replica.ledger.current
                    if (not paired.peer or envelope["source"] != paired.peer or
                            envelope["target"] != paired.identity):
                        raise _Problem(409, "wrong_replica")
                    result = node.compute.hub.exchange(envelope["payload"])
            except ValueError:
                raise _Problem(400, "invalid_compute_payload") from None
        else:
            result = node.replica.exchange(self._body(limit=_wire.WIRE_LIMIT))
        body = _wire.dumps(result)
        if len(body) > _wire.WIRE_LIMIT:
            raise _Problem(500, "transport_unavailable")
        self._reply(200, body, "application/json; charset=utf-8")

    def _post(self):
        if self.path == _wire.ROUTE or (self.path == _COMPUTE_ROUTE and self.server.compute):
            self._node_exchange()
            return
        action = self.path.removeprefix("/api/")
        possible = _ACTIONS | {"login", "logout", "revoke"}
        if self.server.compute:
            possible |= _COMPUTE_POST
        if self.server.voice:
            possible |= _VOICE_POST
            if self.server.voice.handoff is not None:
                possible |= _HANDOFF_POST
        if self.server.replica is not None:
            possible |= {"history"}
            if self.server.node == "pc" and not (self.server.compute and self.server.compute.standalone):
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
                        if action in _VOICE_POST or action in _HANDOFF_POST:
                            answer = self.server.voice.handle(action, data, session.id)
                        elif action in _COMPUTE_POST:
                            answer = self.server.compute.command(action, data, session.id)
                        elif self.server.replica is not None:
                            answer = self.server.replica.state(action, data)
                        else:
                            answer = self.server.store.apply(action, data)
                    except (_wire.TransportError, VoiceProblem):
                        raise
                    except FileExistsError:
                        raise _Problem(409, "conflict") from None
                    except KeyError:
                        raise _Problem(404, "not_found") from None
                    except ValueError as err:
                        code = err.args[0] if err.args and isinstance(err.args[0], str) else ""
                        raise _Problem(400, code if _CODE.fullmatch(code) else "invalid_payload") from None
            if self.server.compute and action in {"logout", "revoke", "login"}:
                self.server.compute.sweep()
            if self.server.voice and action not in _VOICE_POST | _HANDOFF_POST:
                self.server.voice.sweep(check_text=action in {"agenda", "delete"})
        self._json(200, answer, cookie=cookie)

    def _dispatch(self, handler):
        try:
            self._headers_ok()
            handler()
        except (_Problem, VoiceProblem) as err:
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


def make_server(db_path, password, port=0, *, node="local", peer=None, sync_token=None,
                compute_backend=None, compute_models=None, compute_bilingual=False,
                voice=None, voice_avatar=False, _server_factory=None, _replica_factory=None,
                _api_preview=False, _voice_backend=None):
    """Default is loopback; the dedicated PC HTTPS factory can override only the listener."""
    if type(port) is not int or not 0 <= port <= 65535:
        raise ValueError("invalid_port")
    if not isinstance(password, str) or not password.strip() or len(password.encode("utf-8")) > 1024:
        raise ValueError("invalid_password")
    if node not in ("local", "cloud", "pc") or node != "pc" and peer is not None:
        raise ValueError("invalid_node")
    if (compute_backend is not None and node == "local") or (compute_models is not None and compute_backend is None):
        raise ValueError("invalid_compute_configuration")
    if _api_preview:
        if (node != "pc" or peer is not None or sync_token is not None or voice_avatar or
                _server_factory is None or _replica_factory is None or compute_backend is None):
            raise ValueError("api_preview_requires_isolated_host")
        if voice == "api" and not all(callable(getattr(_voice_backend, name, None))
                                      for name in ("available", "synthesize")):
            raise ValueError("invalid_voice_configuration")
    if (voice not in (None, "mock", "f1") and not (_api_preview and voice == "api") or
            (voice == "api") != (_voice_backend is not None) or
            compute_bilingual and compute_backend is None):
        raise ValueError("invalid_voice_configuration")
    if voice_avatar and _server_factory is not None:
        raise ValueError("avatar_requires_loopback")
    standalone = node == "pc" and compute_backend is not None and peer is None
    peer_port = _wire.port_for(peer) if node == "pc" and not standalone else None
    if node != "local" and not standalone:
        _wire.validated_key(sync_token, password)
    try:
        server = (_server_factory or _Server)(port, password.encode("utf-8"))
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
            server.store = (_replica_factory or ReplicaStore)(db_path, node)
            server.replica = _wire.ReplicaTransport(server.store, db_path, node, sync_token, peer_port)
            if compute_backend is not None:
                server.compute = _Routing(server, compute_backend, compute_models, peer_port,
                                          bilingual=compute_bilingual or voice is not None,
                                          api_preview=_api_preview)
        if voice is not None or voice_avatar:
            from .web_voice_session import VoiceSessions
            server.voice = VoiceSessions(server, voice, voice_avatar, _ROOT,
                                         handoff_enabled=_server_factory is None and voice is not None,
                                         backend_override=_voice_backend)
    except BaseException:
        server.server_close()
        raise
    return server


def main(argv=None):
    parser = argparse.ArgumentParser(description="Amadeus 本机回环 Web：默认离线模拟；可选双节点同步与文字算力。")
    parser.add_argument("--db", required=True, help="独立 W1 数据库路径，请勿使用现有业务数据库")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--node", choices=("local", "cloud", "pc"), default="local")
    parser.add_argument("--peer", help="电脑节点的回环云地址")
    parser.add_argument("--compute", choices=("mock", "ollama"), help="明确启用电脑文字算力（默认关闭）")
    parser.add_argument("--compute-model", action="append", help="允许的准确模型名，可重复")
    parser.add_argument("--compute-bilingual", action="store_true", help="请求日语｜中文成对输出（不自动开启语音）")
    parser.add_argument("--voice", choices=("mock", "f1"), help="仅本机回环，用户主动启动语音")
    parser.add_argument("--voice-avatar", action="store_true", help="核对并显示本机角色，默认关闭")
    args = parser.parse_args(argv)
    try:
        server = make_server(args.db, os.environ.get("AMADEUS_WEB_PASSWORD"), args.port, node=args.node,
                             peer=args.peer, sync_token=os.environ.get("AMADEUS_SYNC_TOKEN"),
                             compute_backend=args.compute, compute_models=args.compute_model,
                             compute_bilingual=args.compute_bilingual, voice=args.voice,
                             voice_avatar=args.voice_avatar)
    except _ListenUnavailable:
        parser.exit(2, "无法绑定指定回环端口：请检查已有监听，或等待旧进程的连接释放。\n")
    except (ValueError, OSError, RuntimeError, sqlite3.Error):
        parser.exit(2, "无法启动：请核对 Web 口令、端口、隔离数据库及双节点配置。\n")
    with server:
        title = (f"Amadeus 文字算力（{args.node} / {args.compute}）" if args.compute
                 else "Amadeus W1 本机模拟" if args.node == "local" else f"Amadeus 双节点预览（{args.node}）")
        print(f"{title}：{server.origin}/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()

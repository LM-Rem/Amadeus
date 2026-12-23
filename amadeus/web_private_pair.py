"""Explicit W6 replica exchanges on a private, loopback-only mTLS port.

Synthetic preview only. No browser session, credentials, real data import, discovery
or background connection. The cloud accepts node exchanges; only the PC dials.
"""
from contextlib import closing
from http.client import HTTPException
from http.server import BaseHTTPRequestHandler
import re
import sqlite3
import ssl
from threading import Lock

from . import web_transport as wire
from .web_replica import ReplicaStore

HOST = "127.0.0.1"
ROUTE = "/_private/replica/exchange"
_TLS_FIELDS = {"ca", "cert", "key", "peer_sha256"}
_PROTOCOL_ERRORS = {"wrong_replica", "snapshot_rollback", "peer_invalid"}


class _PairStore(ReplicaStore):
    _application_id = 0x414D5031  # AMP1: never upgrade or open a W1, W6 or Host candidate.


def _settings(tls):
    if not isinstance(tls, dict) or set(tls) != _TLS_FIELDS:
        raise ValueError("invalid_pair_tls")
    return dict(tls)


def _body(headers, stream):
    lengths = headers.get_all("Content-Length", [])
    if (len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,7}", lengths[0])
            or not 1 <= int(lengths[0]) <= wire.WIRE_LIMIT
            or len(headers.get_all("Content-Type", [])) != 1
            or headers.get_content_type() != "application/json"
            or any(headers.get_all(h) for h in ("Content-Encoding", "Transfer-Encoding", "Expect"))):
        raise wire.TransportError("peer_invalid")
    raw = stream.read(int(lengths[0]))
    if len(raw) != int(lengths[0]):
        raise wire.TransportError("peer_invalid")
    try:
        return wire._loads(raw)
    except (ValueError, RecursionError):
        raise wire.TransportError("peer_invalid") from None


class PrivatePair(wire.ReplicaTransport):
    """A separately branded synthetic DB, W6's durable ledger and explicit TLS peer."""

    _store_type = _PairStore
    _exchange_route = ROUTE

    def __init__(self, db_path, node, *, peer_port=None, tls=None):
        if node not in {"pc", "cloud"}:
            raise ValueError("invalid_node")
        if (peer_port is None) != (tls is None) or (peer_port is not None and (
                node != "pc" or type(peer_port) is not int or not 1024 <= peer_port <= 65535)):
            raise ValueError("invalid_private_peer")
        self._client_tls = _settings(tls) if tls is not None else None
        self._single_flight = Lock()
        store = self._store_type(db_path, node)
        super().__init__(store, db_path, node, None, peer_port)
        self._vector()  # Refuse a stale local database before accepting any request.

    def start(self):
        raise ValueError("explicit_sync_required")

    def listener(self, *, port, tls):
        if self.node != "cloud":
            raise ValueError("cloud_listener_required")
        from . import web_private_tls
        return web_private_tls.make_server(_handler(self), host=HOST, port=port, **_settings(tls))

    def sync_once(self):
        if self.node != "pc" or self._client_tls is None or self.done.is_set():
            raise wire.TransportError("private_peer_not_configured")
        with self._single_flight:
            try:
                self._round()
            except wire.TransportError as exc:
                with self.lock:
                    self.active, self.contact, self.was_settled = "offline", 0.0, False
                    self.error = str(exc)
                raise
            # A poll needs only the durable watermarks, not the entire local conversation.
            with self.lock:
                return self._summary(*self._vector())

    def _request(self, outgoing):
        return wire._validate(self._post_peer(outgoing), "cloud", version=self._wire_version)

    def _post_peer(self, outgoing):
        from . import web_private_tls
        raw = wire.dumps(outgoing)
        if len(raw) > wire.WIRE_LIMIT:
            raise wire.TransportError("peer_invalid")
        try:
            with closing(web_private_tls.connect(host=HOST, port=self.peer_port, timeout=1.25,
                                                 **self._client_tls)) as conn:
                conn.request("POST", self._exchange_route, body=raw, headers={
                    "Content-Type": "application/json", "Connection": "close"})
                with closing(conn.getresponse()) as reply:
                    if reply.status in (401, 403):
                        raise wire.TransportError("peer_denied")
                    envelope = _body(reply.headers, reply)
                    if reply.status != 200:
                        code = envelope.get("error") if isinstance(envelope, dict) else None
                        raise wire.TransportError(code if isinstance(code, str) and code in
                                                  _PROTOCOL_ERRORS else "peer_invalid")
                    return envelope
        except wire.TransportError:
            raise
        except ssl.SSLError:
            raise wire.TransportError("peer_denied") from None
        except (OSError, HTTPException):
            raise wire.TransportError("peer_unreachable") from None
        except ValueError:
            raise wire.TransportError("peer_denied") from None


def _handler(pair):
    class ExchangeHandler(BaseHTTPRequestHandler):
        server_version = "AmadeusPrivatePair"
        sys_version = ""

        def log_message(self, *args):
            pass  # No certificate details, paths, payloads or access log.

        def _reply(self, status, obj):
            raw = wire.dumps(obj)
            if len(raw) > wire.WIRE_LIMIT:
                status, raw = 409, wire.dumps({"error": "peer_invalid"})
            self.close_connection = True
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Connection", "close")
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(raw)

        def _deny(self, status, code):
            # Read and discard a normal short body before closing TLS. On some OSes
            # closing with unread request bytes resets the connection mid-response.
            # Do not parse it, accept chunked/indefinite data or wait for larger bodies.
            sizes = self.headers.get_all("Content-Length", [])
            if (len(sizes) == 1 and re.fullmatch(r"[0-9]{1,4}", sizes[0])
                    and 0 < int(sizes[0]) <= 4096 and not self.headers.get_all("Transfer-Encoding")
                    and not self.headers.get_all("Expect")):
                self.rfile.read(int(sizes[0]))
            self._reply(status, {"error": code})

        def do_GET(self):
            self._deny(404, "not_found")

        do_HEAD = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = do_GET

        def do_POST(self):
            if self.path != pair._exchange_route:
                return self.do_GET()
            if self.headers.get_all("Host", []) != [f"{HOST}:{self.server.server_port}"]:
                return self._deny(403, "invalid_node_context")
            if any(self.headers.get_all(h) for h in ("Authorization", "Cookie", "Origin",
                       "Referer", "Sec-Fetch-Site", "Sec-Fetch-Mode", "X-CSRF-Token")):
                return self._deny(403, "invalid_node_context")
            try:
                envelope = _body(self.headers, self.rfile)
                response = pair.exchange(envelope)
            except wire.TransportError as exc:
                code = str(exc)
                return self._reply(409, {"error": code if code in _PROTOCOL_ERRORS else "peer_invalid"})
            except (sqlite3.Error, OSError):
                return self._reply(503, {"error": "unavailable"})
            self._reply(200, response)

    return ExchangeHandler

"""Explicit, loopback-only mTLS transport for the Web node pair, separate from browsers.

Importing this module has no effects. A caller must provide every identity and
endpoint before a socket is opened. No discovery, redirects, system trust,
browser cookies, stored credentials, private-LAN binding or plaintext option.
"""
from contextlib import contextmanager
from contextvars import ContextVar
from hashlib import sha256
from http.client import HTTPSConnection
from http.server import ThreadingHTTPServer
import math
import os
import re
from secrets import compare_digest
import socket
from socketserver import TCPServer
import ssl
from threading import BoundedSemaphore

from .p9_pilot import certificate_id, regular

_HOST = "127.0.0.1"
_FILE_LIMIT = 64 * 1024
_SERVER_TIMEOUT = 4.0
_MAX_CLIENTS = 8

# Only the installed formal cold-start loop asks to wait for a peer that
# has not completed its transport handshake. Ordinary callers keep their
# original error semantics, and all TLS/signature checks stay mandatory.
_cold_peer_connect_wait = ContextVar("cold_peer_connect_wait", default=False)


class ColdPeerUnavailable(ConnectionError):
    """TCP or TLS handshake ended without an authenticated peer."""


@contextmanager
def cold_peer_connect_wait():
    token = _cold_peer_connect_wait.set(True)
    try:
        yield
    finally:
        _cold_peer_connect_wait.reset(token)


def _endpoint(host, port, *, ephemeral):
    if (type(host) is not str or host != _HOST or type(port) is not int or
            not ((ephemeral and port == 0) or 1024 <= port <= 65535)):
        raise ValueError("explicit_loopback_endpoint_required")


def _credentials(ca, cert, key, peer_sha256, *, server):
    if type(peer_sha256) is not str or not re.fullmatch(r"[0-9A-Fa-f]{64}", peer_sha256):
        raise ValueError("explicit_peer_certificate_required")
    if any(value is None or value == "" for value in (ca, cert, key)):
        raise ValueError("explicit_tls_files_required")
    # The pilot already validates simple, bounded local files, including key
    # permissions on POSIX. Its single-PEM fingerprint is the enrolled leaf ID.
    ca, cert, key = (regular(ca, _FILE_LIMIT), regular(cert, 32768),
                     regular(key, _FILE_LIMIT, private=True))
    pin = peer_sha256.lower()
    own = certificate_id(cert)
    if len({ca, cert, key}) != 3 or compare_digest(own, pin):
        raise ValueError("distinct_local_and_peer_identities_required")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER if server else ssl.PROTOCOL_TLS_CLIENT)
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    ctx.options |= ssl.OP_NO_COMPRESSION
    ctx.verify_mode = ssl.CERT_REQUIRED
    if not server:
        ctx.check_hostname = True
        ctx.hostname_checks_common_name = False
    ctx.load_verify_locations(cafile=str(ca))
    # The explicit trust file is one CA, not a trust bundle or another leaf.
    anchor = certificate_id(ca)
    roots = ctx.get_ca_certs(binary_form=True)
    if (len(roots) != 1 or sha256(roots[0]).hexdigest() != anchor or
            anchor in (own, pin)):
        raise ValueError("one_explicit_ca_required")
    # No interactive passphrase prompt or system-wide root/secret-log import.
    ctx.load_cert_chain(str(cert), str(key), password=lambda: "")
    return ctx, pin


def _check_leaf(sock, pin):
    peer = sock.getpeercert(binary_form=True)
    if not peer or not compare_digest(sha256(peer).hexdigest(), pin):
        raise ssl.SSLCertVerificationError("paired_peer_certificate_required")


class _PeerServer(ThreadingHTTPServer):
    allow_reuse_address = False
    daemon_threads = True
    request_queue_size = _MAX_CLIENTS

    def __init__(self, port, handler, ctx, pin):
        self._ctx, self._pin = ctx, pin
        self._slots = BoundedSemaphore(_MAX_CLIENTS)
        super().__init__((_HOST, port), handler)

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        # HTTPServer usually reverse-resolves here. There is no hostname in this transport.
        TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address[:2]

    def verify_request(self, request, client_address):
        return client_address[0] == _HOST

    def process_request(self, request, client_address):
        if not self._slots.acquire(blocking=False):
            self.close_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._slots.release()

    def finish_request(self, request, client_address):
        request.settimeout(_SERVER_TIMEOUT)
        try:
            with self._ctx.wrap_socket(request, server_side=True) as secured:
                _check_leaf(secured, self._pin)
                super().finish_request(secured, client_address)
        except OSError:
            # Rejected certificate, closed peer or timed-out socket. No body
            # reaches the handler unless both chain and pinned identity matched.
            return

    def handle_error(self, request, client_address):
        # Do not log request bodies or credentials on handler errors.
        pass


class _PeerConnection(HTTPSConnection):
    def __init__(self, port, ctx, pin, timeout):
        super().__init__(_HOST, port, timeout=timeout, context=ctx)
        self._peer_port, self._pin = port, pin

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()

    def set_tunnel(self, *args, **kwargs):
        raise ValueError("tunnel_not_supported")

    def connect(self):
        # Opening and reopening both authenticate before HTTP writes; no resolver/proxy.
        raw = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        secured = None
        try:
            raw.settimeout(self.timeout)
            try:
                raw.connect((_HOST, self._peer_port))
                secured = self._context.wrap_socket(raw, server_hostname=_HOST)
            except (ConnectionRefusedError, ConnectionResetError,
                    ConnectionAbortedError, TimeoutError, ssl.SSLEOFError) as e:
                # SSH can accept the forwarded TCP socket before a peer starts
                # listening. A bare EOF/reset at this boundary conveys no trust.
                # Certificate errors and all other TLS alerts are NOT here.
                if _cold_peer_connect_wait.get():
                    raise ColdPeerUnavailable("cold_peer_transport_unavailable") from e
                raise
            if ("IP Address", _HOST) not in secured.getpeercert().get("subjectAltName", ()):
                raise ssl.SSLCertVerificationError("exact_loopback_ip_san_required")
            _check_leaf(secured, self._pin)
            self.sock = secured
        except BaseException:
            (secured if secured is not None else raw).close()
            raise


def make_server(handler, *, host, port, ca, cert, key, peer_sha256):
    """Return a bound but not started TLS-only HTTPServer; caller owns its lifecycle."""
    _endpoint(host, port, ephemeral=True)
    ctx, pin = _credentials(ca, cert, key, peer_sha256, server=True)
    return _PeerServer(port, handler, ctx, pin)


def connect(*, host, port, ca, cert, key, peer_sha256, timeout=3.0):
    """Connect and authenticate the server; the caller owns and must close the connection.

    Server-side admission is confirmed by a successful HTTP response, not merely
    by the client-side handshake (especially with TLS 1.3).
    """
    _endpoint(host, port, ephemeral=False)
    if type(timeout) not in (float, int) or not 0.05 <= timeout <= 10 or not math.isfinite(timeout):
        raise ValueError("bounded_timeout_required")
    ctx, pin = _credentials(ca, cert, key, peer_sha256, server=False)
    client = _PeerConnection(port, ctx, pin, timeout)
    client.connect()
    return client

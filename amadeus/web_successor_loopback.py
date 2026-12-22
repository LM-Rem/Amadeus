"""One controlled, synthetic-only HTTPS transaction for successor text or speech.

No API key, domain resolution for the provider, proxy, external transport or retries.
The billing target remains the canonical fixture workspace URL. Transport always speaks
TLS to literal 127.0.0.1 and checks the disposable fixture's certificate.
"""
import http.client
import math
import socket
import ssl
from threading import Event, Lock, Thread
from time import monotonic

ORIGIN = "https://ws-fixture.cn-beijing.maas.aliyuncs.com"
ROUTES = frozenset({"/api/v1/services/audio/tts/SpeechSynthesizer", "/compatible-mode/v1/chat/completions"})


class Stopped(ValueError):
    """Stable public outcome; never include account or response details."""


def _wire_headers(content_type):
    if content_type == "application/json":
        return {"Content-Type": "application/json", "Accept": "application/json"}
    if content_type == "text/event-stream":
        return {"Content-Type": "application/json", "Accept": "text/event-stream", "X-DashScope-SSE": "enable"}
    raise Stopped("invalid_fixture_route")


class _Control:
    def __init__(self, ledger, cancel, deadline):
        self._ledger, self._cancel, self._deadline = ledger, cancel, deadline
        self._lock = Lock()
        self._closed = False
        self._socket = self._ticket = None
        self.done = Event()
        self.output = None
        self.fault = "successor_failed"

    def is_set(self):
        return self._closed or self._cancel.is_set() or monotonic() >= self._deadline

    def check(self):
        if self.is_set():
            raise Stopped("successor_cancelled" if self._cancel.is_set() else "successor_failed")

    def remaining(self):
        self.check()
        return max(0.001, self._deadline-monotonic())

    def admit(self, target, body):
        with self._lock:
            self.check()
            try:
                self._ticket = self._ledger.admit(target, body)
            except Exception:
                raise Stopped("successor_denied") from None

    def bind_socket(self, sock):
        with self._lock:
            self.check()
            self._socket = sock

    def commit(self, value, usage, review):
        with self._lock:
            self.check()
            accepted = self._ledger.settle(self._ticket, usage, review=review)
            self._ticket = None  # already accounted, even if cancellation now hides the result
            if accepted is not True or review:
                raise Stopped("successor_review")
            self.check()
            self.output = value

    def abort(self):
        # Do not release the worker's slot here: an old connect/read may still be draining.
        with self._lock:
            self._closed = True
            sock, self._socket = self._socket, None
            if sock is not None:
                try: sock.shutdown(socket.SHUT_RDWR)
                except OSError: pass
            if self._ticket is not None:
                try:
                    self._ledger.fail(self._ticket)
                except Exception:
                    # No fabricated refund. A durable pending ticket also blocks another call.
                    pass
                self._ticket = None


class LoopbackTLS:
    def __init__(self, port, ca_pem):
        if type(port) is not int or not 1 <= port <= 65535 or type(ca_pem) is not str:
            raise ValueError("invalid_fixture_transport")
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        ctx.load_verify_locations(cadata=ca_pem)
        self._ctx, self._port = ctx, port

    def post(self, path, headers, body, *, control, max_bytes, content_type):
        # Validate at the socket boundary, not just at the outer application entry.
        if (type(control) is not _Control or type(path) is not str or path not in ROUTES
                or type(headers) is not dict or headers != _wire_headers(content_type)
                or type(body) is not bytes or not 0 < len(body) <= 100000
                or type(max_bytes) is not int or not 1 <= max_bytes <= 2*1024*1024):
            raise Stopped("invalid_fixture_route")
        control.check()
        conn = http.client.HTTPSConnection("127.0.0.1", self._port,
                                           context=self._ctx, timeout=control.remaining())
        try:
            conn.connect()
            control.bind_socket(conn.sock)
            control.check()
            # Never take provider credentials, arbitrary headers, or a destination from the caller.
            conn.request("POST", path, body=body, headers=_wire_headers(content_type))
            control.check()
            with conn.getresponse() as response:
                control.check()
                content = response.headers.get_all("Content-Type", [])
                if (response.status != 200 or len(content) != 1
                        or content[0].split(";", 1)[0].strip().lower() != content_type
                        or response.headers.get_all("Content-Encoding", ["identity"]) != ["identity"]):
                    raise Stopped("successor_response")
                sizes = response.headers.get_all("Content-Length", [])
                transfer = response.headers.get_all("Transfer-Encoding", [])
                if len(sizes) > 1 or (sizes and transfer) or transfer not in ([], ["chunked"]):
                    raise Stopped("successor_response")
                if sizes:
                    size = sizes[0]
                    if (not size.isascii() or not size.isdecimal() or len(size) > 10
                            or not 0 < int(size) <= max_bytes):
                        raise Stopped("successor_response")
                data = bytearray()
                while True:
                    control.check()
                    chunk = response.read1(min(16384, max_bytes + 1 - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
                    if len(data) > max_bytes:
                        raise Stopped("successor_response")
                if not data or (sizes and len(data) != int(sizes[0])):
                    raise Stopped("successor_response")
                control.check()
                return response.status, content[0], bytes(data)
        finally:
            conn.close()


def one_request(*, ledger, target, path, headers, body, transport, decode,
                content_type, max_bytes, timeout, cancel, slot):
    """Return only after a matched terminal receipt is durably settled.

    This entry only permits two compile-time paths and an in-memory trusted decoder.
    Caller supplies the same shared successor ledger used by its other modality.
    """
    # Strict #97 type checking occurs in each application entry; this is also a guard against a raw free path.
    from .web_successor_budget import SuccessorLedger
    if (type(ledger) is not SuccessorLedger or type(transport) is not LoopbackTLS or
            type(path) is not str or path not in ROUTES or target != ORIGIN + path or
            type(body) is not bytes or not 0 < len(body) <= 100000 or not callable(decode)
            or type(timeout) not in (int, float) or not math.isfinite(timeout) or not 0 < timeout <= 60
            or type(max_bytes) is not int or not 1 <= max_bytes <= 2*1024*1024
            or type(headers) is not dict or headers.get("Content-Type") != "application/json"
            or type(content_type) is not str or content_type not in ("application/json", "text/event-stream")
            or headers.get("Accept") != content_type
            or headers != _wire_headers(content_type)):
        raise Stopped("invalid_fixture_route")
    if cancel.is_set():
        raise Stopped("successor_cancelled")
    if not slot.acquire(blocking=False):
        raise Stopped("successor_busy")
    control = _Control(ledger, cancel, monotonic()+timeout)

    def work():
        try:
            control.admit(target, body)
            status, mime, raw = transport.post(path, _wire_headers(content_type), body, control=control,
                                                max_bytes=max_bytes, content_type=content_type)
            control.check()
            item = decode(status, mime, raw, control)
            if type(item) is not tuple or len(item) not in (2, 3):
                raise Stopped("successor_failed")
            value, receipt = item[:2]
            review = item[2] if len(item) == 3 else False
            if type(review) is not bool or (value is None and not review):
                raise Stopped("successor_failed")
            control.commit(value, receipt, review)
        except Stopped as exc:
            control.fault = str(exc) if str(exc) in ("successor_denied", "successor_cancelled", "successor_response", "successor_review") else "successor_failed"
        except Exception:
            control.fault = "successor_failed"  # Never expose upstream JSON/URLs/subtitles/tickets.
        finally:
            control.abort()
            slot.release()
            control.done.set()
    try:
        Thread(target=work, name="amadeus-fixture-successor", daemon=True).start()
    except Exception:
        slot.release()
        raise Stopped("successor_failed") from None
    while not control.done.wait(.025):
        if cancel.is_set() or monotonic() >= control._deadline:
            control.abort()
            raise Stopped("successor_cancelled" if cancel.is_set() else "successor_failed")
    if cancel.is_set() or monotonic() >= control._deadline:
        raise Stopped("successor_cancelled" if cancel.is_set() else "successor_failed")
    if control.output is None:
        raise Stopped(control.fault)
    return control.output


"""Synthetic P9 ledger protocol lab: explicit IPv4 loopback, no real records."""
import argparse
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path
from queue import Queue
import secrets
import socket
from tempfile import TemporaryDirectory
from threading import Thread, Timer
from time import monotonic
from urllib.parse import parse_qsl, urlsplit

from .p9_ledger import DB_NAME, DEVICES, MAX_EVENTS, MAX_PAGE, Ledger, LedgerError
from .p9_pairing import PairingController, PairingError


PREFIX = "/lab/p9/v0"
MAX_BODY = 4096
IO_TIMEOUT = 1.5
REJECT_DRAIN_LIMIT = 2 * MAX_BODY
REJECT_DRAIN_TIMEOUT = 0.25


class RequestError(Exception):
    def __init__(self, status, code):
        self.status, self.code = status, code


def _unique(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError("duplicate")
        obj[key] = value
    return obj


def _reject_constant(_):
    raise ValueError("nonstandard JSON")


class LabHTTP(HTTPServer):
    def get_request(self):
        conn, peer = super().get_request()
        conn.settimeout(IO_TIMEOUT)
        return conn, peer

    def finish_request(self, request, client_address):
        # Idle socket timeout alone doesn't bound slowly dripped headers.
        def expire():
            try:
                request.shutdown(socket.SHUT_RD)
            except OSError:
                pass
        watchdog = Timer(3.0,expire)
        watchdog.daemon = True
        watchdog.start()
        try:
            super().finish_request(request,client_address)
        finally:
            watchdog.cancel()

    def handle_error(self, request, client_address):
        # Do not print request data, credentials, traces or file paths.
        pass


class ExclusiveFixtureHTTP(LabHTTP):
    """Explicit recoverable workspace: never bind over another local service."""
    allow_reuse_address = False

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        return super().server_bind()


class Handler(BaseHTTPRequestHandler):
    server_version = "Amadeus-P9-Lab"
    protocol_prefix = PREFIX
    service_mode = "synthetic-loopback"
    sys_version = ""

    def log_message(self, *_):
        pass

    def send_error(self, code, message=None, explain=None):
        self._reply(code, {"error":"http_rejected"})

    def _reply(self, status, result):
        raw = json.dumps(result,ensure_ascii=True,separators=(",",":")).encode("ascii")
        self.close_connection = True
        self.send_response(status)
        self.send_header("Content-Type","application/json")
        self.send_header("Content-Length",str(len(raw)))
        self.send_header("Cache-Control","no-store")
        self.send_header("X-Content-Type-Options","nosniff")
        self.send_header("Connection","close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(raw)

    def _finish_rejected_upload(self):
        # Deliver the already-written response/FIN before discarding unread
        # upload bytes. A direct close with queued input can reset Windows TCP
        # before the client sees the status. This is not an application read.
        self.wfile.flush()
        self.connection.shutdown(socket.SHUT_WR)
        deadline = monotonic() + REJECT_DRAIN_TIMEOUT
        left = REJECT_DRAIN_LIMIT
        while left:
            remaining = deadline - monotonic()
            if remaining <= 0:
                break
            self.connection.settimeout(remaining)
            data = self.rfile.read1(left)
            if not data:
                break
            left -= len(data)

    def _one_header(self, name):
        values = self.headers.get_all(name,())
        if len(values) > 1:
            raise RequestError(400,"duplicate_header")
        return values[0] if values else None

    def _boundary(self):
        if (self.headers.get_all("Host",()) != [f"127.0.0.1:{self.server.server_port}"]
                or any(name in self.headers for name in ("Origin","Referer","Sec-Fetch-Site"))):
            raise RequestError(403,"local_origin_required")

    def _candidate(self):
        value = self._one_header("Authorization")
        if value is None or not value.startswith("Bearer ") or not value.isascii() or len(value) > 128:
            raise RequestError(401,"credential_required")
        return value[7:]

    def _device(self):
        candidate = self._candidate()
        device = None
        for name, token in self.server.tokens.items():
            if secrets.compare_digest(token,candidate):
                device = name
        if device is None or device in self.server.revoked or self.server.clock() >= self.server.deadline:
            raise RequestError(401,"credential_required")
        return device

    def _length(self, *, required=False):
        if "Transfer-Encoding" in self.headers:
            raise RequestError(400,"transfer_encoding_unsupported")
        value = self._one_header("Content-Length")
        if value is None:
            if required:
                raise RequestError(411,"content_length_required")
            return 0
        if not value.isascii() or not value.isdecimal() or len(value) > 8:
            raise RequestError(400,"invalid_content_length")
        size = int(value)
        if size > MAX_BODY:
            raise RequestError(413,"body_too_large")
        return size

    def _json(self, data):
        content_type = self._one_header("Content-Type") or ""
        if content_type.partition(";")[0].strip().lower() != "application/json":
            raise RequestError(415,"json_required")
        try:
            obj = json.loads(data.decode("utf-8"),object_pairs_hook=_unique,
                             parse_constant=_reject_constant)
        except (UnicodeError,ValueError,RecursionError) as exc:
            raise RequestError(400,"invalid_json") from exc
        if not isinstance(obj,dict):
            raise RequestError(400,"object_required")
        return obj

    @staticmethod
    def _sync_arguments(query):
        try:
            pairs = parse_qsl(query,keep_blank_values=True,strict_parsing=True,
                              encoding="utf-8",errors="strict",max_num_fields=3)
            value = _unique(pairs)
            if set(value) != {"epoch","after","limit"}:
                raise ValueError("fields")
            epoch = value["epoch"]
            if not epoch or len(epoch) > 128 or not epoch.isascii() or not epoch.isprintable():
                raise ValueError("epoch")
            counts = [value[key] for key in ("after","limit")]
            if not all(n.isascii() and n.isdecimal() and len(n) <= 19 for n in counts):
                raise ValueError("number")
            after, limit = map(int,counts)
            if after > MAX_EVENTS or not 1 <= limit <= MAX_PAGE:
                raise ValueError("range")
            return epoch, after, limit
        except (ValueError,UnicodeError) as exc:
            raise RequestError(400,"invalid_query") from exc

    def _ledger_result(self, ledger, route, path, raw, device):
        if route == "/checkpoint":
            obj = self._json(raw)
            if set(obj) != {"epoch"}:
                raise RequestError(400, "invalid_checkpoint")
            result = ledger.checkpoint(device, obj["epoch"])
            return 200, {**result, "lineage": self.server.lineage}
        if route == "/events":
            result = ledger.submit(device, self._json(raw))
            return (200 if result["replayed"] else 201), result
        if route == "/sync":
            return 200, ledger.sync(device, *self._sync_arguments(path.query))
        obj = self._json(raw)
        if set(obj) != {"epoch", "through"}:
            raise RequestError(400, "invalid_ack")
        return 200, ledger.ack(device, obj["epoch"], obj["through"])

    def _pair_result(self, route, raw):
        key = "invitation" if route == "/pair/claim" else "claim"
        obj = self._json(raw)
        if set(obj) != {key}:
            raise RequestError(400, "invalid_pairing_body")
        controller = self.server.pairing
        return 200, controller.claim(obj[key]) if key == "invitation" else controller.finish(obj[key])

    def _dispatch(self):
        unread_upload = (self.command == "POST"
                         and self.headers.get("Content-Length") not in (None, "0"))
        try:
            self._boundary()
            if len(self.path) > 512 or not self.path.startswith(self.protocol_prefix + "/"):
                raise RequestError(404,"path_unknown")
            path = urlsplit(self.path)
            if path.scheme or path.netloc or path.fragment:
                raise RequestError(404,"path_unknown")
            route = path.path[len(self.protocol_prefix):]
            routes = {"/health":"GET","/events":"POST","/sync":"GET","/sync/ack":"POST","/checkpoint":"POST"}
            pairing = self.server.pairing
            if pairing is not None:
                routes.update({"/pair/claim":"POST","/pair/finish":"POST"})
            expected = routes.get(route)
            if expected is None:
                raise RequestError(404,"path_unknown")
            if self.command != expected:
                raise RequestError(405,"method_not_allowed")
            if route != "/sync" and path.query:
                raise RequestError(400,"invalid_query")
            ledger = self.server.ledger
            if self.server.recoverable and self._one_header("X-Amadeus-Record-Class") not in (None, "synthetic-fixture"):
                raise RequestError(403, "fixture_data_only")
            if self.command == "GET" and self._length():
                raise RequestError(400,"body_not_allowed")
            if route == "/health":
                status, result = 200, {"epoch":ledger.epoch,"mode":self.service_mode}
            else:
                # Closing a Windows socket with unread POST bytes can reset
                # the connection before the client receives its 401.
                raw = b""
                if self.command == "POST":
                    size = self._length(required=True)
                    raw = self.rfile.read(size)
                    if len(raw) != size:
                        raise RequestError(400, "incomplete_body")
                    unread_upload = False
                if route in ("/pair/claim", "/pair/finish"):
                    status, result = self._pair_result(route, raw)
                else:
                    devices = (pairing.authorized(self._candidate(), route)
                               if pairing is not None else nullcontext(self._device()))
                    with devices as device:
                        status, result = self._ledger_result(ledger, route, path, raw, device)
        except (RequestError, LedgerError, PairingError) as exc:
            status, result = exc.status, {"error":exc.code}
        except TimeoutError:
            status, result = 408, {"error":"request_timeout"}
        except ValueError:
            status, result = 400, {"error":"invalid_request"}
        except Exception:
            status, result = 500, {"error":"lab_failure"}
        try:
            self._reply(status,result)
            # Only plain loopback sockets use TCP half-close. TLS pilot
            # connections retain their own shutdown behavior.
            if status >= 400 and unread_upload and type(self.connection) is socket.socket:
                self._finish_rejected_upload()
        except OSError:
            pass

    do_GET = do_POST = do_HEAD = do_OPTIONS = do_PUT = do_DELETE = do_PATCH = do_CONNECT = do_TRACE = _dispatch


@dataclass(frozen=True)
class RunningLab:
    port: int
    epoch: str
    tokens: dict[str, str]
    _revoked: set
    pair: object = None
    pairing: PairingController | None = None

    @property
    def lineage(self):
        return self.pair.cluster_id if self.pair else self.epoch

    def revoke(self, device):
        if device not in DEVICES:
            raise ValueError("unknown fixture")
        if self.pairing is not None:
            self.pairing.revoke(device)
        elif self.pair:
            self.pair.revoke(device)
        self._revoked.add(device)


@contextmanager
def running_lab(*, clock=monotonic, pair=None, node=None, pairing=None, _ledger=None, _port=0):
    """Start the serial HTTP and its SQLite connection on the same worker."""
    if pairing is not None and (not isinstance(pairing, PairingController) or pair is not None or node is not None):
        raise ValueError("explicit pairing is only enabled for the isolated single-node lab")
    if (_ledger is not None and pairing is None) or (_ledger is None and _port != 0):
        raise ValueError("only the named recoverable workspace uses a retained ledger or requested port")
    owner = pairing.session() if pairing is not None else nullcontext()
    with owner, (TemporaryDirectory(prefix="amadeus-p9-synthetic-")
                 if _ledger is None else nullcontext(None)) as temp:
        results = Queue(maxsize=1)
        def run():
            initialized = False
            try:
                filename = _ledger if _ledger is not None else Path(temp)/DB_NAME
                with (pair.open(node) if pair else Ledger(filename, require_existing=_ledger is not None)) as ledger:
                    service = ExclusiveFixtureHTTP if _ledger is not None else LabHTTP
                    with service(("127.0.0.1", _port), Handler) as server:
                        server.recoverable = _ledger is not None
                        tokens = {} if pairing is not None else {device:secrets.token_urlsafe(32) for device in DEVICES}
                        server.ledger, server.tokens, server.pairing = ledger, tokens, pairing
                        server.lineage = pair.cluster_id if pair else ledger.epoch
                        server.clock, server.deadline = clock, clock() + 3600
                        server.revoked = set()
                        ready = RunningLab(server.server_port,ledger.epoch,dict(tokens),server.revoked,pair,pairing)
                        results.put((server,ready))
                        initialized = True
                        server.serve_forever(poll_interval=.08)
            except Exception:
                if not initialized:
                    results.put((None,None))
        worker = Thread(target=run,name="p9-synthetic-loopback",daemon=True)
        worker.start()
        server, ready = results.get(timeout=8)
        if server is None:
            worker.join(3)
            raise RuntimeError("无法启动本机合成实验。")
        try:
            yield ready
        finally:
            server.shutdown()
            worker.join(4)
            if worker.is_alive():
                raise RuntimeError("本机实验没有在时限内完成关闭。")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--serve",action="store_true",help="keep the isolated loopback lab running in the foreground")
    mode.add_argument("--transfer", action="store_true", help="exercise both primary transfers and stale endpoints")
    args = parser.parse_args(argv)
    if args.transfer:
        from .p9_failover import exercise
        print(json.dumps(exercise()), flush=True)
        return 0
    try:
        with running_lab() as lab:
            if args.serve:
                print(json.dumps({"mode":"synthetic-loopback","host":"127.0.0.1","port":lab.port,
                                  "epoch":lab.epoch,"tokens":lab.tokens}),flush=True)
                print("临时合成实验；请勿共享令牌。按 Ctrl+C 退出并移除实验数据。",flush=True)
                from threading import Event
                while True:
                    Event().wait(1)
            else:
                from .p9_demo import replay
                print(json.dumps(replay(lab.port,lab.epoch,lab.tokens),ensure_ascii=False),flush=True)
    except KeyboardInterrupt:
        return 0
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


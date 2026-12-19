"""Synthetic P9 ledger protocol lab: explicit IPv4 loopback, no real records."""
import argparse
from contextlib import contextmanager
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
from queue import Queue
import secrets
import socket
from tempfile import TemporaryDirectory
from threading import Thread, Timer
from urllib.parse import parse_qsl, urlsplit

from .p9_ledger import DB_NAME, DEVICES, MAX_EVENTS, MAX_PAGE, Ledger, LedgerError


PREFIX = "/lab/p9/v0"
MAX_BODY = 4096
IO_TIMEOUT = 1.5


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


class Handler(BaseHTTPRequestHandler):
    server_version = "Amadeus-P9-Lab"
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

    def _one_header(self, name):
        values = self.headers.get_all(name,())
        if len(values) > 1:
            raise RequestError(400,"duplicate_header")
        return values[0] if values else None

    def _boundary(self):
        if (self.headers.get_all("Host",()) != [f"127.0.0.1:{self.server.server_port}"]
                or any(name in self.headers for name in ("Origin","Referer","Sec-Fetch-Site"))):
            raise RequestError(403,"local_origin_required")

    def _device(self):
        value = self._one_header("Authorization")
        if value is None or not value.startswith("Bearer ") or not value.isascii() or len(value) > 128:
            raise RequestError(401,"credential_required")
        candidate = value[7:]
        device = None
        for name, token in self.server.tokens.items():
            if secrets.compare_digest(token,candidate):
                device = name
        if device is None:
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

    def _json(self):
        size = self._length(required=True)
        content_type = self._one_header("Content-Type") or ""
        if content_type.partition(";")[0].strip().lower() != "application/json":
            raise RequestError(415,"json_required")
        try:
            data = self.rfile.read(size)
            if len(data) != size:
                raise ValueError("incomplete")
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

    def _dispatch(self):
        try:
            self._boundary()
            if len(self.path) > 512 or not self.path.startswith(PREFIX + "/"):
                raise RequestError(404,"path_unknown")
            path = urlsplit(self.path)
            if path.scheme or path.netloc or path.fragment:
                raise RequestError(404,"path_unknown")
            route = path.path[len(PREFIX):]
            expected = {"/health":"GET","/events":"POST","/sync":"GET","/sync/ack":"POST"}.get(route)
            if expected is None:
                raise RequestError(404,"path_unknown")
            if self.command != expected:
                raise RequestError(405,"method_not_allowed")
            if route != "/sync" and path.query:
                raise RequestError(400,"invalid_query")
            ledger = self.server.ledger
            if self.command == "GET" and self._length():
                raise RequestError(400,"body_not_allowed")
            if route == "/health":
                status, result = 200, {"epoch":ledger.epoch,"mode":"synthetic-loopback"}
            else:
                device = self._device()
                if route == "/events":
                    result = ledger.submit(device,self._json())
                    status = 200 if result["replayed"] else 201
                elif route == "/sync":
                    status, result = 200, ledger.sync(device,*self._sync_arguments(path.query))
                else:
                    obj = self._json()
                    if set(obj) != {"epoch","through"}:
                        raise RequestError(400,"invalid_ack")
                    status, result = 200, ledger.ack(device,obj["epoch"],obj["through"])
        except (RequestError,LedgerError) as exc:
            status, result = exc.status, {"error":exc.code}
        except TimeoutError:
            status, result = 408, {"error":"request_timeout"}
        except ValueError:
            status, result = 400, {"error":"invalid_request"}
        except Exception:
            status, result = 500, {"error":"lab_failure"}
        try:
            self._reply(status,result)
        except OSError:
            pass

    do_GET = do_POST = do_HEAD = do_OPTIONS = do_PUT = do_DELETE = do_PATCH = do_CONNECT = do_TRACE = _dispatch


@dataclass(frozen=True)
class RunningLab:
    port: int
    epoch: str
    tokens: dict[str, str]


@contextmanager
def running_lab():
    """Start the serial HTTP and its SQLite connection on the same worker."""
    with TemporaryDirectory(prefix="amadeus-p9-synthetic-") as temp:
        results = Queue(maxsize=1)
        def run():
            initialized = False
            try:
                with Ledger(Path(temp)/DB_NAME) as ledger:
                    with LabHTTP(("127.0.0.1",0),Handler) as server:
                        tokens = {device:secrets.token_urlsafe(32) for device in DEVICES}
                        server.ledger, server.tokens = ledger, tokens
                        ready = RunningLab(server.server_port,ledger.epoch,dict(tokens))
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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serve",action="store_true",help="keep the isolated loopback lab running in the foreground")
    args = parser.parse_args(argv)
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


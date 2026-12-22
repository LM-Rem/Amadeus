"""Trusted loopback and synthetic state through the actual host-candidate CLI."""
from base64 import b64decode
from contextlib import closing, contextmanager
from pathlib import Path
from queue import Empty, Queue
import os
import re
import sqlite3
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4

from amadeus import web_host_candidate as host
from amadeus.web_replica import ReplicaStore
from amadeus.web_store import WebStore
from tests.test_web_lan import _call, _NO_WINDOW, _OPENSSL, _ROOT


_PASS = "synthetic-host-only-passphrase"


class HostPolicyTests(TestCase):
    def test_requires_separate_password_before_opening_files(self):
        with patch.dict(os.environ, {"AMADEUS_WEB_PASSWORD": "w" * 20, "AMADEUS_PC_PASSWORD": "p" * 20,
                                     "AMADEUS_SYNC_TOKEN": "s" * 32}):
            for value in (None, "", " " * 30, "too-short", "w" * 20, "p" * 20, "s" * 32):
                with self.assertRaisesRegex(ValueError, "separate_host_password_required"):
                    host.make_server("unused-db", value, "unused-cert", "unused-key")

    def test_cli_has_no_interface_peer_or_real_model_argument(self):
        for options in (["--bind", "127.0.0.1"], ["--peer", "http://127.0.0.1:6789"],
                        ["--allow-lan"], ["--voice", "f1"], ["--compute", "ollama"], ["--voice-avatar"]):
            command = [sys.executable, "-B", "-X", "utf8", "-m", "amadeus.web_host_candidate",
                       "--db", "unused-db", "--cert", "unused-cert", "--key", "unused-key", *options]
            p = subprocess.run(command, cwd=_ROOT, capture_output=True, timeout=8, creationflags=_NO_WINDOW)
            self.assertEqual(p.returncode, 2)
            self.assertIn(b"unrecognized arguments", p.stderr)


@skipUnless(_OPENSSL, "needs an existing OpenSSL CLI for temporary test material")
class HostTlsTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory(prefix="amadeus-host-")))
        self.env = os.environ.copy()
        for key in ("AMADEUS_WEB_PASSWORD", "AMADEUS_SYNC_TOKEN", "AMADEUS_PC_PASSWORD",
                    "SSLKEYLOGFILE", "OPENSSL_CONF", "SSL_CERT_FILE", "SSL_CERT_DIR"):
            self.env.pop(key, None)
        self.env["AMADEUS_HOST_PASSWORD"] = _PASS
        self.cert = self.folder / "server.pem"
        self.key = self.folder / "private.pem"
        self.db = self.folder / "candidate.sqlite3"
        subprocess.run([_OPENSSL, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=Amadeus host fixture", "-addext", "subjectAltName=IP:127.0.0.1",
                        "-keyout", str(self.key), "-out", str(self.cert)],
                       env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       timeout=15, check=True, creationflags=_NO_WINDOW)
        self.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.ctx.load_verify_locations(cafile=str(self.cert))

    @contextmanager
    def running(self):
        args = [sys.executable, "-B", "-X", "utf8", "-m", "amadeus.web_host_candidate",
                "--db", str(self.db), "--cert", str(self.cert), "--key", str(self.key), "--port", "0"]
        with subprocess.Popen(args, cwd=_ROOT, env=self.env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, encoding="utf8", errors="replace", creationflags=_NO_WINDOW) as proc:
            queue = Queue(maxsize=1)
            reader = Thread(target=lambda: queue.put(proc.stdout.readline()), daemon=True)
            reader.start()
            try:
                try:
                    ready = queue.get(timeout=10)
                except Empty:
                    raise AssertionError("candidate did not announce its own socket") from None
                match = re.search(r"https://127\.0\.0\.1:(\d{1,5})/", ready)
                self.assertIsNotNone(match, ready)
                yield int(match[1])
            finally:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=5)
                reader.join(2)

    def client(self, port):
        code, headers, body = _call(port, self.ctx, "/api/login",
                                     {"password": _PASS, "device_name": "合成候选客户"})
        self.assertEqual(code, 200, body)
        self.assertTrue(body["host_candidate"])
        cookie = headers["Set-Cookie"].split("; ", 1)[0]
        self.assertTrue(cookie.startswith("__Host-amadeus_host_"))
        self.assertTrue({"Secure", "HttpOnly", "SameSite=Strict", "Path=/"} <=
                        set(headers["Set-Cookie"].split("; ")))

        def api(path, data=None, expected=200):
            code, _, reply = _call(port, self.ctx, path, data, cookie=cookie, csrf=body["csrf"])
            self.assertEqual(code, expected, reply)
            return reply
        return api

    def wait_for(self, f, pred):
        end = time.monotonic() + 8
        while True:
            value = f()
            if pred(value):
                return value
            if time.monotonic() >= end:
                self.fail(f"condition not met: {value!r}")
            time.sleep(.04)

    def test_existing_dataset_cannot_be_reused_either_way(self):
        with patch("socket.getfqdn", side_effect=AssertionError("unexpected reverse DNS")):
            with host.make_server(self.db, _PASS, self.cert, self.key) as service:
                self.assertEqual(service.server_address[0], "127.0.0.1")
                self.assertEqual(service.compute.standalone, True)
                self.assertIsNone(service.replica.peer_port)
                self.assertIsNone(service.voice.handoff)
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("PRAGMA application_id").fetchone()[0], 0x414D4831)
        with self.assertRaisesRegex(ValueError, "not_replica_database"):
            ReplicaStore(self.db, "pc")
        varied = [(self.folder / "w6.sqlite3", lambda p: ReplicaStore(p, "pc")),
                  (self.folder / "w1.sqlite3", WebStore)]
        for path, build in varied:
            build(path)
            old = path.read_bytes()
            with self.assertRaisesRegex(ValueError, "not_replica_database"):
                host.make_server(path, _PASS, self.cert, self.key)
            self.assertEqual(path.read_bytes(), old)

    def test_tls_permissions_and_supported_browser_only(self):
        with self.running() as port:
            with self.assertRaises(ssl.SSLCertVerificationError):
                _call(port, ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT), "/")
            for path in ("/", "/app.js", "/style.css"):
                self.assertEqual(_call(port, self.ctx, path)[0], 200)
            self.assertEqual(_call(port, self.ctx, "/api/state")[0], 401)
            login = {"password": _PASS, "device_name": "测试"}
            self.assertEqual(_call(port, self.ctx, "/api/login", login,
                                   headers={"Host": "wrong.example"})[0], 403)
            self.assertEqual(_call(port, self.ctx, "/api/login", login,
                                   headers={"Origin": "http://127.0.0.1"})[0], 403)
            a, b = self.client(port), self.client(port)
            for path in ("/_sync/exchange", "/internal/compute", "/api/sync", "/api/voice/handoff"):
                a(path, {}, expected=404)
            for path in ("/api/voice/avatar/", "/assets/live2d/", "/MANIFEST.json"):
                a(path, expected=404)
            a("/api/logout", {})
            a("/api/state", expected=401)
            self.assertEqual(b("/api/state")["messages"], [])
            self.assertNotIn("sync", b("/api/state"))

    def test_standalone_text_voice_agenda_and_reopen(self):
        with self.running() as port:
            a, b = self.client(port), self.client(port)
            self.wait_for(lambda: a("/api/compute"), lambda x: x["models"] == ["fixture-a", "fixture-b"])
            self.assertEqual(a("/api/voice"), {"node": "pc", "backend": "mock", "avatar": False})
            op = {"op_id": str(uuid4()), "model": "fixture-b", "text": "回环独立合成问答"}
            a("/api/compute/start", op)
            self.wait_for(lambda: a("/api/compute/status", {"op_id": op["op_id"]}),
                          lambda x: x["status"] == "done")
            before = b("/api/state")["messages"]
            self.assertIn("fixture-b", before[1]["text"])
            self.assertIn("｜", before[1]["text"])
            ticket = b("/api/voice/start", {"message_id": before[1]["id"]})
            for idx in range(ticket["part_count"]):
                request = {"ticket": ticket["ticket"], "index": idx}
                part = self.wait_for(lambda: b("/api/voice/next", request), lambda x: x["status"] == "ready")
                self.assertEqual(b64decode(part["wav"], validate=True)[:4], b"RIFF")
                b("/api/voice/ack", request)
            a("/api/agenda", {"op_id": str(uuid4()), "title": "合成日程", "date": "2027-01-02"})
        with self.running() as port:
            a = self.client(port)
            state = a("/api/state")
            self.assertEqual(state["messages"], before)
            self.assertEqual(state["agenda"][0]["title"], "合成日程")
            self.assertEqual(a("/api/compute/start", op)["status"], "done")
            self.assertEqual(a("/api/state")["messages"], before)

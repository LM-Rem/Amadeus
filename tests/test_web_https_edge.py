"""Opt-in actual nginx rehearsal on two private loopback sockets, plus offline checks."""
from contextlib import contextmanager
from http.client import HTTPSConnection
from http.server import BaseHTTPRequestHandler, HTTPServer
import importlib.util
import json
import os
from pathlib import Path
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
EDGE = ROOT / "deploy/https-edge/edge.py"
spec = importlib.util.spec_from_file_location("amadeus_edge_renderer", EDGE)
edge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(edge)
NGINX = os.environ.get("AMADEUS_TEST_NGINX") or shutil.which("nginx")
OPENSSL = shutil.which("openssl")


class OfflineChecks(unittest.TestCase):
    def test_pending_is_blocked_and_review_never_applies(self):
        fixture = EDGE.with_name("pending.example.json")
        report = subprocess.run([sys.executable, "-B", str(EDGE), "review", str(fixture)], capture_output=True)
        self.assertEqual(report.returncode, 2)
        self.assertIn("aliyun_filing", json.loads(report.stdout)["missing"])
        plan = json.loads(fixture.read_bytes())
        plan.update({k: True for k in edge.GATES})
        plan.update(domain="assistant.fixture.org", filing="accepted_for_aliyun", approved_listener="assistant.fixture.org:443/tcp")
        self.assertEqual(edge.readiness(plan), {"applied": False, "state": "ready_for_operator_review", "missing": []})
        proposed = edge.reviewed_candidate(plan, 18791)
        self.assertIn("listen 0.0.0.0:443 ssl;", proposed)
        self.assertNotIn("amadeus.test", proposed)
        self.assertIn('"https://assistant.fixture.org" "https://127.0.0.1:18791"', proposed)
        self.assertIn('add_header Strict-Transport-Security "max-age=300" always;', proposed)
        refused = subprocess.run([sys.executable, "-B", str(EDGE), "render-reviewed", str(fixture),
                                  "--upstream-port", "18791"], capture_output=True)
        self.assertEqual((refused.returncode, refused.stdout), (2, b""))
        for field, change in (("filing", "identity_only"), ("accounts_ready", False), ("approved_listener", "approved"),
                              ("domain", "amadeus.test"), ("domain", "demo.example.org")):
            self.assertEqual(edge.readiness({**plan, field: change})["state"], "blocked")
        for value in ("  test.com", "a..b", "localhost", "a.com;", "https://ok.com", "127.0.0.1"):
            with self.assertRaises(ValueError):
                edge.readiness({**plan, "domain": value})

    def test_fixed_listeners_and_contract(self):
        from amadeus.web_unified import _READ, _WRITE
        local_reads = {"/memory", "/memory.js", "/memory.css", "/api/memory/revision"}
        local_writes = {"/api/memory/prepare", "/api/memory/preview", "/api/memory/clear"}
        self.assertEqual(_READ - local_reads, set(edge.GET))
        self.assertEqual(_WRITE - local_writes, set(edge.POST))
        self.assertFalse((set(edge.GET) | set(edge.POST)) & (local_reads | local_writes))
        config = edge.render(17821, 17822)
        self.assertNotIn("@", config)
        self.assertEqual([s.strip() for s in config.splitlines() if s.strip().startswith("listen ")],
                         ["listen 127.0.0.1:17821 ssl default_server;", "listen 127.0.0.1:17821 ssl;"])
        for p in (22, 443, 65536, 17821, "17822;"):
            with self.assertRaises(ValueError):
                edge.render(17821, p)


def certs(directory, cn, name):
    subprocess.run([OPENSSL, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                    "-subj", f"/CN={cn}", "-addext", f"subjectAltName=DNS:{cn},IP:127.0.0.1",
                    "-keyout", f"{name}.key", "-out", f"{name}.crt"], cwd=directory, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=15)


class _LocalTLS(HTTPSConnection):
    """SNI+Host use the synthetic DNS name, TCP can only dial localhost."""
    def connect(self):
        self.sock = self._context.wrap_socket(socket.create_connection(("127.0.0.1", self.port), timeout=4),
                                              server_hostname=self.host)


def exchange(port, ctx, method="GET", path="/", headers=None, body=None, name="amadeus.test"):
    c = _LocalTLS(name, port, context=ctx, timeout=4)
    try:
        c.request(method, path, body=body, headers={} if headers is None else headers)
        r = c.getresponse()
        return r.status, dict(r.getheaders()), r.read()
    finally:
        c.close()


def freeport():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@contextmanager
def running_edge(work, upstream):
    port = freeport()
    text = subprocess.check_output([sys.executable, "-B", str(EDGE), "render-loopback",
                                    "--port", str(port), "--upstream-port", str(upstream)])
    (work / "nginx.conf").write_bytes(text)
    args = [str(NGINX), "-e", "stderr", "-p", str(work) + os.sep, "-c", "nginx.conf"]
    check = subprocess.run(args + ["-t"], cwd=work, capture_output=True, timeout=6)
    if check.returncode:
        raise AssertionError(check.stderr.decode(errors="replace"))
    proc = subprocess.Popen(args + ["-g", "daemon off; master_process off;"], cwd=work,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        ctx = ssl.create_default_context(cafile=str(work / "edge.crt"))
        for _ in range(100):
            if proc.poll() is not None:
                raise AssertionError(proc.stderr.read().decode(errors="replace"))
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.1):
                    break
            except OSError:
                time.sleep(0.02)
        else:
            raise AssertionError("isolated nginx failed to listen")
        yield port, ctx
    finally:
        if proc.poll() is None:
            proc.terminate()
        try:
            proc.communicate(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate(timeout=3)


@unittest.skipUnless(NGINX and OPENSSL and sys.platform.startswith("linux"), "separate Linux nginx binary and openssl required")
class ActualEdge(unittest.TestCase):
    def setUp(self):
        self.d = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="amadeus-edge51-rehearsal-")))
        certs(self.d, "amadeus.test", "edge")
        certs(self.d, "amadeus-upstream.internal", "upstream")
        shutil.copyfile(self.d / "upstream.crt", self.d / "upstream-ca.pem")

    def test_tls_forwarding_filters_and_limits(self):
        seen = []

        class Receiver(BaseHTTPRequestHandler):
            def do_GET(self):
                seen.append((self.command, self.path, {k.lower(): v for k, v in self.headers.items()}))
                self.send_response(200)
                self.send_header("Content-Length", "2")
                self.end_headers()
                self.wfile.write(b"ok")
            do_POST = do_GET
            def log_message(self, *args):
                pass

        srv = self.enterContext(HTTPServer(("127.0.0.1", 0), Receiver))
        upstream = srv.server_port
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(self.d / "upstream.crt", self.d / "upstream.key")
        srv.socket = tls.wrap_socket(srv.socket, server_side=True)
        th = threading.Thread(target=srv.serve_forever, daemon=True)
        th.start()
        self.addCleanup(th.join, 3)
        self.addCleanup(srv.shutdown)
        with running_edge(self.d, upstream) as (p, client):
            origin = f"https://amadeus.test:{p}"
            cookie_key = f"__Host-amadeus_unified_{upstream}"
            token = "A" * 43
            def call(method="GET", path="/", headers=None, body=None):
                return exchange(p, client, method, path, headers, body)
            code, headers, data = call()
            self.assertEqual((code, data), (200, b"ok"))
            self.assertEqual(headers["Cache-Control"], "no-store")
            self.assertIn("frame-ancestors 'none'", headers["Content-Security-Policy"])
            c = {"Origin": origin, "Cookie": f"other=private; {cookie_key}={token}; parent=omit",
                 "X-CSRF-Token": token, "Content-Type": "application/json", "Sec-Fetch-Site": "same-origin",
                 "Authorization": "Bearer fixture", "Forwarded": "for=192.0.2.1",
                 "X-Forwarded-For": "192.0.2.1", "X-Forwarded-Host": "other.test", "X-Extra": "omit"}
            self.assertEqual(call("POST", "/api/agenda", c, b"{}")[0], 200)
            out = seen[-1][2]
            self.assertEqual(out["host"], f"127.0.0.1:{upstream}")
            self.assertEqual(out["origin"], "https://" + out["host"])
            self.assertEqual(out["cookie"], cookie_key + "=" + token)
            self.assertEqual(out["x-csrf-token"], token)
            self.assertEqual(out["sec-fetch-site"], "same-origin")
            self.assertEqual(set(out) & {"authorization", "forwarded", "x-forwarded-for", "x-forwarded-host", "x-extra"}, set())
            call(headers={"Cookie": f"{cookie_key}={token}; {cookie_key}={token}"})
            self.assertNotIn("cookie", seen[-1][2])
            count = len(seen)
            for meth, path, head, status in (
                ("POST", "/api/agenda", {"Origin": "https://other.test"}, 403),
                ("POST", "/api/login", {}, 403),
                ("GET", "/api/state", {"Host": "other.test"}, 421),
                ("GET", "/api/%73tate", {}, 404),
                ("GET", "/api/state?x=1", {}, 404),
                ("GET", "/api/../api/state", {}, 404),
                ("POST", "/api/sync", {"Origin": origin}, 404),
                ("GET", "/api/STATE", {}, 404),
                ("GET", "/api/voice/claim", {}, 404),
                ("GET", "/admin", {}, 404),
                ("GET", "/memory", {}, 404),
                ("GET", "/api/memory/revision", {}, 404),
                ("POST", "/api/memory/preview", {"Origin": origin}, 404),
            ):
                with self.subTest(meth=meth, path=path):
                    self.assertEqual(call(meth, path, head)[0], status)
            self.assertEqual(call("POST", "/api/chat", c, b"x" * 32769)[0], 413)
            self.assertEqual(len(seen), count)
            for i in range(4):
                code = call("POST", "/api/login", {"Origin": origin, "X-Forwarded-For": f"192.0.2.{i+1}"},
                            b"{}")[0]
                self.assertEqual(code, 429 if i == 3 else 200)
            with self.assertRaises(ssl.SSLError):
                exchange(p, client, name="wrong.test")
        # Wrong independently trusted upstream cannot deliver data.
        shutil.copyfile(self.d / "edge.crt", self.d / "upstream-ca.pem")
        count = len(seen)
        with running_edge(self.d, upstream) as (p, ctx):
            self.assertEqual(exchange(p, ctx)[0], 502)
        self.assertEqual(len(seen), count)

    def test_unified_cloud_real_login_state_and_revocation(self):
        from uuid import uuid4
        from amadeus.web_unified import UnifiedPair, make_browser
        from tests.test_web_transport import _serve
        password = "synthetic-edge-check-not-a-real-password"
        pair = UnifiedPair(self.d / "cloud.sqlite3", "cloud")
        self.addCleanup(pair.stop)
        browser = self.enterContext(_serve(make_browser(pair, password, self.d / "upstream.crt", self.d / "upstream.key")))
        with running_edge(self.d, browser.server_port) as (p, ctx):
            origin = f"https://amadeus.test:{p}"
            self.assertIn(b"login-form", exchange(p, ctx)[2])
            self.assertEqual(exchange(p, ctx, path="/api/state")[0], 401)
            def send(path, value, cookie=None, csrf=None):
                headers = {"Content-Type": "application/json", "Origin": origin}
                if cookie: headers["Cookie"] = cookie
                if csrf: headers["X-CSRF-Token"] = csrf
                return exchange(p, ctx, "POST", "/api/" + path, headers, json.dumps(value).encode("utf-8"))
            code, h, data = send("login", {"password": password, "device_name": "edge synthetic"})
            self.assertEqual(code, 200)
            session = json.loads(data)
            self.assertTrue(session["unified_preview"])
            self.assertEqual(session["node"], "cloud")
            csrf = session["csrf"]
            offered = h["Set-Cookie"]
            cookie = offered.split(";", 1)[0]
            self.assertTrue(cookie.startswith("__Host-amadeus_unified_"))
            for attr in ("; Secure", "; HttpOnly", "SameSite=Strict", "Path=/"):
                self.assertIn(attr, offered)
            ag = {"op_id": str(uuid4()), "title": "Edge fixture", "date": "2035-05-01"}
            self.assertEqual(send("agenda", ag, cookie)[0], 403)
            self.assertEqual(send("agenda", ag, cookie, csrf)[0], 200)
            state = json.loads(exchange(p, ctx, path="/api/state", headers={"Cookie": cookie})[2])
            self.assertEqual(state["agenda"][0]["title"], ag["title"])
            self.assertEqual(send("logout", {}, cookie, csrf)[0], 200)
            self.assertEqual(exchange(p, ctx, path="/api/state", headers={"Cookie": cookie})[0], 401)

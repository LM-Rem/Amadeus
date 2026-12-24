"""Offline contract tests for pre-filing IPv4 high-port Nginx edge, plus opt-in real Nginx rehearsal."""
from contextlib import contextmanager
from http.client import HTTPSConnection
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
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
IP_EDGE = ROOT / "deploy/https-edge/ip_edge.py"
spec = importlib.util.spec_from_file_location("amadeus_ip_edge_renderer", IP_EDGE)
ip_edge = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ip_edge)
NGINX = os.environ.get("AMADEUS_TEST_NGINX") or shutil.which("nginx")
OPENSSL = shutil.which("openssl")


class OfflineIpEdgeChecks(unittest.TestCase):
    def test_render_public_ip_contract(self):
        # 47.92.0.1 is a globally routable IPv4 example value (not RFC 5737 TEST-NET which has is_global=False).
        conf = ip_edge.render_ip("47.92.0.1", 18443, 18779)
        self.assertNotIn("@", conf)
        self.assertIn("listen 0.0.0.0:18443 ssl default_server;", conf)
        self.assertIn("server_name 47.92.0.1;", conf)
        self.assertIn("47.92.0.1:18443 1;", conf)
        self.assertIn('"~^POST\\|.*\\|https://47.92.0.1:18443$" 1;', conf)
        self.assertIn('"~^POST\\|/api/live/pc-bridge/exchange\\|$" 1;', conf)
        self.assertIn('"https://47.92.0.1:18443" "https://127.0.0.1:18779";', conf)
        self.assertIn("__Host-amadeus_daily85_18779", conf)
        self.assertIn("proxy_set_header X-Amadeus-Submit $http_x_amadeus_submit;", conf)
        self.assertIn("proxy_ssl_name 127.0.0.1;", conf)
        self.assertIn("proxy_ssl_verify on;", conf)
        for route in ("/live[.]css", "/live[.]js", "/live-stage-frame", "/api/live-avatar-pack",
                      "/api/live/status", "/api/live/settings", "/api/live/asr", "/api/live/pc-bridge/exchange",
                      "/api/live/memory/query",
                      "/api/live/private/new", "/api/live/private/show",
                      "/api/live/private/speak", "/api/live/private/stop",
                      "/current76", "/current76[.]js", "/provider73", "/provider73[.]js",
                      "/api/current76/new", "/api/current76/show", "/api/current76/speak", "/api/current76/stop"):
            self.assertIn(route, conf)
        self.assertIn("location = /live-stage-frame", conf)
        self.assertIn("location = /api/live-avatar-pack", conf)
        self.assertIn("proxy_set_header If-None-Match $http_if_none_match;", conf)
        self.assertIn("location = /api/live/asr", conf)
        self.assertIn("client_max_body_size 2m;", conf)
        self.assertIn("location = /api/live/vision/frame", conf)
        self.assertIn("client_max_body_size 1m;", conf)
        self.assertIn("proxy_set_header X-Amadeus-Op $http_x_amadeus_op;", conf)
        self.assertIn("location = /api/live/pc-bridge/exchange", conf)
        self.assertIn("client_max_body_size 4m;", conf)
        self.assertIn('camera=(self), microphone=(self), geolocation=()', conf)
        self.assertIn("frame-src 'self'", conf)
        self.assertNotIn("ssl_reject_handshake", conf)
        self.assertNotIn("X-Forwarded", conf)

    def test_admin_is_explicit_exact_method_only(self):
        default=ip_edge.render_ip("47.92.0.1",18443)
        self.assertNotIn("/api/admin/",default)
        enabled=ip_edge.render_ip("47.92.0.1",18443,enable_admin=True)
        for path in ip_edge.ADMIN_GET:
            self.assertIn("~^GET "+path.replace(".","[.]")+" HTTP/1[.][01]$",enabled)
        for path in ip_edge.ADMIN_POST:
            self.assertIn("~^POST "+path+" HTTP/1[.][01]$",enabled)
        self.assertIn("location = /api/admin/stickers {",enabled)
        self.assertIn("client_max_body_size 3m;",enabled)
        self.assertIn("proxy_request_buffering off;",enabled)
        self.assertIn("/api/admin/unlock $binary_remote_addr;",enabled)
        self.assertNotIn("location /api/admin/",enabled)
        self.assertNotIn("X-Forwarded",enabled)

    def test_rejects_invalid_ips_and_ports(self):
        for bad_ip in ("127.0.0.1", "10.0.0.1", "192.168.1.1", "172.16.0.1", "203.0.113.1",
                       "0.0.0.0", "224.0.0.1", "::1", "not-an-ip", "47.92.0.1;", ""):
            with self.assertRaises(ValueError, msg=bad_ip):
                ip_edge.render_ip(bad_ip, 18443, 18779)
        for bad_port in (80, 443, 1023, 65536, 18779, "18443"):
            with self.assertRaises(ValueError, msg=str(bad_port)):
                ip_edge.render_ip("47.92.0.1", bad_port, 18779)
        with self.assertRaises(ValueError):
            ip_edge.render_ip("47.92.0.1", 18443, 18443, loopback_rehearsal=True)

    def test_cli_render_and_reject(self):
        ok = subprocess.run([sys.executable, "-B", str(IP_EDGE), "render-ip",
                             "--public-ip", "47.92.0.1", "--port", "18443"], capture_output=True, text=True)
        self.assertEqual(ok.returncode, 0)
        self.assertIn("listen 0.0.0.0:18443 ssl default_server;", ok.stdout)
        lo = subprocess.run([sys.executable, "-B", str(IP_EDGE), "render-loopback",
                             "--port", "18443", "--upstream-port", "18779"], capture_output=True, text=True)
        self.assertEqual(lo.returncode, 0)
        self.assertIn("listen 127.0.0.1:18443 ssl default_server;", lo.stdout)
        bad = subprocess.run([sys.executable, "-B", str(IP_EDGE), "render-ip",
                              "--public-ip", "127.0.0.1", "--port", "18443"], capture_output=True, text=True)
        self.assertEqual((bad.returncode, bad.stdout), (2, ""))


def _freeport():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _make_ip_cert(directory, name):
    subprocess.run([OPENSSL, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                    "-subj", "/CN=127.0.0.1", "-addext", "subjectAltName=IP:127.0.0.1",
                    "-keyout", f"{name}.key", "-out", f"{name}.crt"], cwd=directory, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=15)


@contextmanager
def _running_ip_edge(work, upstream_port, upstream_ca, *, enable_admin=False):
    port = _freeport()
    for sub in ("client-temp", "proxy-temp", "fastcgi-temp", "uwsgi-temp", "scgi-temp"):
        (work / sub).mkdir(mode=0o700, exist_ok=True)
    _make_ip_cert(work, "edge")
    shutil.copy2(upstream_ca, work / "upstream-ca.pem")
    (work / "nginx.conf").write_text(
        ip_edge.render_ip("127.0.0.1", port, upstream_port, loopback_rehearsal=True, enable_admin=enable_admin), encoding="utf-8"
    )
    proc = subprocess.Popen([NGINX, "-p", str(work), "-c", "nginx.conf", "-g", "daemon off;"],
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    try:
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError("nginx exited early: " + proc.stderr.read().decode("utf-8", "replace"))
            try:
                with socket.create_connection(("127.0.0.1", port), timeout=0.3):
                    break
            except OSError:
                time.sleep(0.05)
        yield port, ssl.create_default_context(cafile=str(work / "edge.crt"))
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=5)


@unittest.skipUnless(sys.platform.startswith("linux") and hasattr(os, "geteuid") and os.geteuid() != 0 and NGINX and OPENSSL,
                     "requires non-root Linux with nginx and openssl")
class LiveIpEdgeLoopbackTest(unittest.TestCase):
    def test_daily85_behind_real_nginx_ip_edge(self):
        from uuid import uuid4
        from amadeus import web_daily_provider85 as daily, web_provider_service as gate
        from tests.test_web_transport import _serve

        with tempfile.TemporaryDirectory(prefix="amadeus-ip-edge-") as tmp:
            root = Path(tmp)
            state, creds, edge_dir = root / "state", root / "creds", root / "edge"
            for d in (state, creds, edge_dir):
                d.mkdir(mode=0o700)
            gate.init(state)
            pw = "synthetic-ip-edge-password-105"
            (creds / "password").write_text(pw, encoding="utf-8")
            (creds / "password").chmod(0o600)
            _make_ip_cert(creds, "upstream")
            shutil.copy2(creds / "upstream.crt", creds / "cert.pem")
            shutil.copy2(creds / "upstream.key", creds / "key.pem")
            (creds / "cert.pem").chmod(0o600)
            (creds / "key.pem").chmod(0o600)
            with daily.open_service(state, creds, port=0) as srv, _serve(srv), \
                    _running_ip_edge(edge_dir, srv.server_port, creds / "cert.pem") as (port, ctx):
                def call(method, path, body=None, headers=None):
                    c = HTTPSConnection("127.0.0.1", port, context=ctx, timeout=5)
                    try:
                        c.request(method, path, body=None if body is None else json.dumps(body).encode(),
                                  headers={} if headers is None else headers)
                        r = c.getresponse()
                        return r.status, dict(r.getheaders()), r.read()
                    finally:
                        c.close()

                origin = f"https://127.0.0.1:{port}"
                self.assertEqual(call("GET", "/api/session")[0], 401)
                self.assertEqual(call("GET", "/", headers={"Host": f"evil.test:{port}"})[0], 421)
                self.assertEqual(call("POST", "/api/login", {"password": pw, "device_name": "bad"},
                                      {"Content-Type": "application/json", "Origin": "https://evil.test"})[0], 403)
                st, hdrs, raw = call("POST", "/api/login", {"password": pw, "device_name": "ip-edge"},
                                     {"Content-Type": "application/json", "Origin": origin})
                self.assertEqual(st, 200)
                cookie = hdrs["Set-Cookie"].split(";", 1)[0]
                self.assertTrue(cookie.startswith(f"__Host-amadeus_daily85_{srv.server_port}="))
                csrf = json.loads(raw)["csrf"]
                auth = {"Cookie": cookie, "Origin": origin, "X-CSRF-Token": csrf, "Content-Type": "application/json"}
                self.assertEqual(call("GET", "/current76", headers={"Cookie": cookie})[0], 200)
                turn = json.loads(call("POST", "/api/current76/new",
                                       {"op_id": str(uuid4()), "text": "合成测试", "confirm_current_text": True}, auth)[2])["turn"]
                for _ in range(50):
                    r = json.loads(call("POST", "/api/current76/show", {"turn": turn}, auth)[2])
                    if r["status"] == "done":
                        break
                    time.sleep(0.05)
                self.assertEqual(r["status"], "done")
                code, _, wav = call("POST", "/api/current76/speak",
                                    {"turn": turn, "index": 0, "consent": "send-reviewed-japanese-segment-once"}, auth)
                self.assertEqual(code, 200)
                self.assertTrue(wav.startswith(b"RIFF"))
                self.assertEqual(call("POST", "/api/logout", {}, auth)[0], 200)
                self.assertEqual(call("GET", "/api/session", headers={"Cookie": cookie})[0], 401)

"""Routine HTTP acceptance checks using transient loopback, fixtures and no user data."""
from contextlib import contextmanager, redirect_stderr, redirect_stdout, closing
from dataclasses import replace
from http.client import HTTPConnection
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from unittest.mock import patch

from amadeus import web


class _StoreDouble:
    def __init__(self):
        self.ops = []
        self.result = {"revision": 0, "messages": [], "agenda": []}
        self.error = None

    def state(self):
        return self.result

    def apply(self, name, data):
        self.ops.append((name, data))
        if self.error:
            raise self.error
        return {**self.result, "revision": len(self.ops)}


@contextmanager
def running(store):
    with patch.object(web, "_open_store", return_value=store):
        with web.make_server("unused-w1-fixture", "synthetic-password") as server:
            worker = Thread(target=server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
            worker.start()
            try:
                yield server
            finally:
                server.shutdown()
                worker.join(2)


class WebServerTest(TestCase):
    def setUp(self):
        self.store = _StoreDouble()
        self.server = self.enterContext(running(self.store))

    def call(self, verb, route, data=None, *, cookie=None, csrf=None, origin=False, headers=None, raw=None):
        h = dict(headers or {})
        if cookie is not None:
            h["Cookie"] = cookie
        if csrf is not None:
            h["X-CSRF-Token"] = csrf
        if origin:
            h["Origin"] = self.server.origin if origin is True else origin
        if data is not None:
            raw = json.dumps(data).encode()
            h["Content-Type"] = "application/json"
        with closing(HTTPConnection("127.0.0.1", self.server.server_port, timeout=3)) as c:
            c.request(verb, route, raw, h)
            r = c.getresponse()
            body = r.read()
            if r.headers.get_content_type() == "application/json":
                body = json.loads(body)
            return r.status, r.headers, body

    def login(self, name="测试浏览器", old=None):
        code, h, value = self.call("POST", "/api/login", {"password": "synthetic-password",
                                                         "device_name": name}, origin=True, cookie=old)
        self.assertEqual(code, 200, value)
        return h["Set-Cookie"].split(";", 1)[0], value, h

    def test_public_static_and_private_routes_have_explicit_boundaries(self):
        self.assertEqual(self.server.server_address[0], "127.0.0.1")
        with TemporaryDirectory() as folder, patch.object(web, "_ROOT", Path(folder)):
            for filename, _ in web._STATIC.values():
                (Path(folder) / filename).write_bytes(b"fixture")
            for url, (_, kind) in web._STATIC.items():
                code, h, b = self.call("GET", url)
                self.assertEqual((code, h["Content-Type"], b), (200, kind, b"fixture"))
                self.assertEqual(h["Cache-Control"], "no-store")
                self.assertIn("frame-ancestors 'none'", h["Content-Security-Policy"])
                self.assertIsNone(h["Access-Control-Allow-Origin"])
            nav = {"Sec-Fetch-Site": "cross-site", "Sec-Fetch-Mode": "navigate", "Sec-Fetch-Dest": "document"}
            self.assertEqual(self.call("GET", "/", headers=nav)[0], 200)
            self.assertEqual(self.call("GET", "/api/session", headers=nav)[0], 403)
            self.assertEqual(self.call("GET", "/unlisted.txt")[0], 404)
        for url in ("/api/state", "/api/devices", "/api/session"):
            self.assertEqual(self.call("GET", url)[::2], (401, {"error": "unauthorized"}))
        self.assertEqual(self.call("POST", "/api/chat", {}, origin=True)[0], 401)
        self.assertEqual(self.call("GET", "/api/state", headers={"Host": "not-local.example"})[0], 403)

    def test_cookie_rotation_two_sessions_csrf_and_device_revocation(self):
        first_cookie, first, h = self.login("桌面")
        self.assertEqual(set(first), {"csrf", "device_id", "device_name", "node"})
        self.assertEqual(first["node"], "local")
        self.assertIn("HttpOnly", h["Set-Cookie"])
        self.assertIn("SameSite=Strict", h["Set-Cookie"])
        self.assertNotIn("Domain=", h["Set-Cookie"])
        self.assertNotIn(first["csrf"], h["Set-Cookie"])
        renewed, second, _ = self.login("桌面新会话", old=first_cookie)
        self.assertNotEqual(first["csrf"], second["csrf"])
        self.assertEqual(self.call("GET", "/api/session", cookie=first_cookie)[0], 401)
        other, third, _ = self.login("手机")
        self.assertEqual(self.call("GET", "/api/session", cookie=other)[::2], (200, third))
        devices = self.call("GET", "/api/devices", cookie=renewed)[2]["devices"]
        self.assertEqual({(x["id"], x["name"], x["current"]) for x in devices},
                         {(second["device_id"], "桌面新会话", True), (third["device_id"], "手机", False)})
        for origin, csrf in ((False, second["csrf"]), ("http://other.example", second["csrf"]),
                             (True, third["csrf"]), (True, None)):
            self.assertEqual(self.call("POST", "/api/chat", {}, cookie=renewed, csrf=csrf, origin=origin)[0], 403)
        self.assertEqual(self.store.ops, [])
        ok = {"origin": True, "cookie": renewed, "csrf": second["csrf"]}
        self.assertEqual(self.call("POST", "/api/revoke", {"id": third["device_id"]}, **ok)[::2], (200, {"ok": True}))
        self.assertEqual(self.call("GET", "/api/state", cookie=other)[0], 401)
        self.assertEqual(self.call("POST", "/api/chat", {}, cookie=other, csrf=third["csrf"], origin=True)[0], 401)
        self.assertEqual(self.call("GET", "/api/devices", cookie=renewed)[2]["devices"],
                         [{"id": second["device_id"], "name": "桌面新会话", "current": True}])
        code, headers, _ = self.call("POST", "/api/logout", {}, **ok)
        self.assertEqual(code, 200)
        self.assertIn("Max-Age=0", headers["Set-Cookie"])
        self.assertEqual(self.call("GET", "/api/session", cookie=renewed)[0], 401)

    def test_login_window_expires_and_session_lifetime_is_bounded(self):
        data = {"password": "incorrect-fixture", "device_name": "测试"}
        for _ in range(web._LOGIN_LIMIT):
            self.assertEqual(self.call("POST", "/api/login", data)[0], 401)
        code, h, _ = self.call("POST", "/api/login", data)
        self.assertEqual((code, int(h["Retry-After"])), (429, web._LOGIN_WINDOW))
        with self.server.gate:
            self.server.failures.clear()
            self.server.failures.append(float("-inf"))
        cookie, session, _ = self.login()
        token = cookie.split("=", 1)[1]
        with self.server.gate:
            self.assertEqual(list(self.server.failures), [])
            self.server.sessions[token] = replace(self.server.sessions[token], expires=0)
        self.assertEqual(self.call("GET", "/api/session", cookie=cookie)[::2], (401, {"error": "unauthorized"}))
        new, me, _ = self.login()
        code, h, _ = self.call("POST", "/api/revoke", {"id": me["device_id"]},
                               cookie=new, csrf=me["csrf"], origin=True)
        self.assertEqual(code, 200)
        self.assertIn("Max-Age=0", h["Set-Cookie"])
        self.assertEqual(self.call("GET", "/api/state", cookie=new)[0], 401)

    def test_dispatch_error_contract_and_no_body_logging(self):
        stdout, stderr = StringIO(), StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            cookie, me, _ = self.login()
            ok = {"origin": True, "cookie": cookie, "csrf": me["csrf"]}
            payload = {"op_id": "synthetic", "text": "fixture-content-not-for-logs"}
            for i, action in enumerate(("chat", "agenda", "delete"), 1):
                code, h, state = self.call("POST", "/api/" + action, payload, **ok)
                self.assertEqual((code, state["revision"]), (200, i))
                self.assertEqual(self.store.ops[-1], (action, payload))
                self.assertEqual(h["Cache-Control"], "no-store")
            for err, status, expected in ((ValueError("invalid_date"), 400, "invalid_date"),
                                          (KeyError("fixture-content-not-for-logs"), 404, "not_found"),
                                          (FileExistsError("fixture-content-not-for-logs"), 409, "conflict"),
                                          (RuntimeError("fixture-content-not-for-logs"), 500, "internal_error")):
                self.store.error = err
                self.assertEqual(self.call("POST", "/api/chat", payload, **ok)[::2], (status, {"error": expected}))
            self.assertEqual(self.call("GET", "/api/state", cookie=cookie)[2], self.store.result)
        self.assertEqual((stdout.getvalue(), stderr.getvalue()), ("", ""))

    def test_content_type_size_and_object_shape(self):
        self.assertEqual(self.call("POST", "/api/login", headers={"Content-Type": "text/plain"}, raw=b"{}")[::2],
                         (415, {"error": "json_required"}))
        self.assertEqual(self.call("POST", "/api/login", data=["wrong-shape"])[0], 400)
        h = {"Content-Type": "application/json"}
        self.assertEqual(self.call("POST", "/api/login", raw=b"{", headers=h)[0], 400)
        self.assertEqual(self.call("POST", "/api/login", raw=b" " * (web._MAX_BODY + 1), headers=h)[::2],
                         (413, {"error": "request_too_large"}))
        self.assertEqual(self.call("POST", "/api/login", data={"password": "synthetic-password",
                              "device_name": "test"}, origin="http://unrelated.example")[0], 403)
        self.assertEqual(self.call("POST", "/api/unlisted", data={})[0], 404)
        self.assertEqual(self.call("DELETE", "/api/state")[0], 405)

    def test_header_rejections_do_not_wait_for_the_announced_body(self):
        checks = (
            ("/api/login", "text/plain", 2, 415, "json_required"),
            ("/api/login", "application/json", web._MAX_BODY + 1, 413, "request_too_large"),
            ("/api/chat", "application/json", 2, 401, "unauthorized"),
        )
        for route, content_type, size, status, error in checks:
            with self.subTest(status=status):
                # No body is sent: the client waits for a final result immediately after the headers.
                headers = {"Content-Type": content_type, "Content-Length": str(size)}
                self.assertEqual(self.call("POST", route, headers=headers, origin=True)[::2],
                                 (status, {"error": error}))
        self.assertEqual(self.store.ops, [])

    def test_factory_rejects_missing_password_before_opening_database(self):
        with patch.object(web, "_open_store") as opener:
            for port, password in ((0, None), (0, ""), (0, " "), (-1, "fixture"), (65536, "fixture")):
                with self.assertRaises(ValueError):
                    web.make_server("unused", password, port)
            opener.assert_not_called()

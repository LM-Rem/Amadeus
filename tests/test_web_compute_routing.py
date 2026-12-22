"""W2/W4 real loopback HTTP, synthetic models, isolated browser sessions and SQLite stores."""
from contextlib import closing, contextmanager, ExitStack
from http.client import HTTPConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Thread
import time
from unittest import TestCase
from uuid import uuid4

from amadeus import web, web_compute as compute


KEY = "fixture-only-w3-pair-secret-for-tests-52"
PASSWORD = "fixture-only-w3-password"


@contextmanager
def running(server):
    with server:
        t = Thread(target=server.serve_forever, kwargs={"poll_interval": .03}, daemon=True)
        t.start()
        try:
            yield server
        finally:
            server.shutdown()
            t.join(4)


class Browser:
    def __init__(self, server):
        self.server = server
        self.cookie = self.csrf = None

    def api(self, route, body=None, *, headers=None, expected=200):
        h = {}
        if self.cookie:
            h["Cookie"] = self.cookie
        raw = None
        if body is not None:
            h.update({"Origin": self.server.origin, "Content-Type": "application/json"})
            if self.csrf:
                h["X-CSRF-Token"] = self.csrf
            raw = json.dumps(body).encode()
        h.update(headers or {})
        with closing(HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)) as client:
            client.request("GET" if raw is None else "POST", route, raw, h)
            with closing(client.getresponse()) as response:
                code, data = response.status, json.loads(response.read())
                if code != expected:
                    raise AssertionError((route, code, data, expected))
                if route == "/api/login" and code == 200:
                    self.cookie = response.getheader("Set-Cookie").split(";", 1)[0]
                    self.csrf = data["csrf"]
                return data

    def login(self):
        self.api("/api/login", {"device_name": "合成浏览器", "password": PASSWORD})
        return self


def until(call, predicate, timeout=9):
    end = time.monotonic() + timeout
    while True:
        out = call()
        if predicate(out):
            return out
        if time.monotonic() > end:
            raise AssertionError(out)
        time.sleep(.035)


class ComputeRoutingTests(TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory()))

    def node(self, which, *, backend="mock", peer=None):
        return web.make_server(self.tmp / (which + ".sqlite"), PASSWORD, node=which,
                               peer=peer, sync_token=KEY, compute_backend=backend)

    def catalog(self, b):
        return until(lambda: b.api("/api/compute"), lambda c: c["models"] == ["fixture-a", "fixture-b"])

    def request(self, model="fixture-b"):
        return {"op_id": str(uuid4()), "model": model, "text": "合成短句，仅测试本次选定的文字路由。"}

    def completed(self, b, request):
        ref = {"op_id": request["op_id"]}
        b.api("/api/compute/start", request)
        result = until(lambda: b.api("/api/compute/status", ref), lambda r: r["status"] == "done")
        self.assertEqual(result["model"], request["model"])
        return result

    def test_cloud_persists_on_its_own_without_browser_poll_and_syncs_only_one_turn(self):
        with running(self.node("cloud")) as cloud, running(self.node("pc", peer=cloud.origin)) as pc:
            c, p = Browser(cloud).login(), Browser(pc).login()
            self.catalog(c)
            p.api("/api/sync", {"action": "pause"})
            ask = self.request()
            c.api("/api/compute/start", ask)
            # Connection can close after start. Server, not a browser status poll, commits.
            snapshot = until(lambda: c.api("/api/state"), lambda r: len(r["messages"]) == 2)
            self.assertIn("fixture-b", snapshot["messages"][1]["text"])
            self.assertEqual(p.api("/api/state")["messages"], [])
            self.assertEqual((cloud.store.head(), pc.store.head()), (1, 0))
            self.assertEqual(self.completed(c, ask)["node"], "cloud")
            c.api("/api/compute/start", dict(ask, model="fixture-a"), expected=409)
            p.api("/api/sync", {"action": "resume"})
            copied = until(lambda: p.api("/api/state"), lambda r: len(r["messages"]) == 2)
            self.assertEqual(copied["messages"], snapshot["messages"])
            self.assertEqual((cloud.store.head(), pc.store.head()), (1, 0))
        # Restart with no worker. Existing receipt survives, no generation or second append.
        with running(self.node("cloud")) as cloud:
            c = Browser(cloud).login()
            self.assertEqual(c.api("/api/compute")["models"], [])
            self.assertEqual(c.api("/api/compute/start", ask)["status"], "done")
            self.assertEqual(cloud.store.head(), 1)
            c.api("/api/compute/start", dict(ask, text="另一条合成回复"), expected=409)

    def test_cancel_and_logout_discard_work_and_never_append_late_results(self):
        with running(self.node("pc", backend=compute.MockComputeBackend(delay=1.2))) as pc:
            a, b = Browser(pc).login(), Browser(pc).login()
            self.catalog(a)
            ask = self.request()
            key = {"op_id": ask["op_id"]}
            a.api("/api/compute/start", ask)
            b.api("/api/compute/status", key, expected=404)
            b.api("/api/compute/cancel", key, expected=404)
            b.api("/api/compute/start", ask, expected=409)
            until(lambda: a.api("/api/compute/status", key), lambda r: r["status"] == "running")
            self.assertEqual(a.api("/api/compute/cancel", key)["status"], "cancelled")
            self.assertEqual(a.api("/api/compute/start", ask)["status"], "cancelled")
            other = self.request()
            a.api("/api/compute/start", other)
            a.api("/api/logout", {})
            time.sleep(1.6)
            self.assertEqual(b.api("/api/state")["messages"], [])
            self.assertEqual(pc.store.head(), 0)

    def test_registered_model_disappears_no_automatic_fallback(self):
        backend = compute.MockComputeBackend(delay=1.4)
        with running(self.node("cloud")) as cloud, running(self.node("pc", peer=cloud.origin, backend=backend)):
            browser = Browser(cloud).login()
            self.catalog(browser)
            ask = self.request()
            ref = {"op_id": ask["op_id"]}
            browser.api("/api/compute/start", ask)
            until(lambda: browser.api("/api/compute/status", ref), lambda r: r["status"] == "running")
            backend.set_ready(["fixture-a"])
            res = until(lambda: browser.api("/api/compute/status", ref), lambda r: r["status"] == "failed")
            self.assertEqual(res["model"], "fixture-b")
            self.assertEqual(browser.api("/api/state")["messages"], [])
            browser.api("/api/compute/start", self.request(), expected=409)
            self.assertEqual(browser.api("/api/compute")["models"], ["fixture-a"])

    def test_independent_pc_persists_and_old_routes_stay_explicit(self):
        with running(self.node("pc")) as pc:
            p = Browser(pc)
            p.api("/api/compute", expected=401)
            p.login()
            self.assertTrue(self.catalog(p)["standalone"])
            p.api("/api/sync", {"action": "now"}, expected=404)
            p.api("/api/compute/start", self.request(), headers={"X-CSRF-Token": "bad"}, expected=403)
            p.api("/api/compute/start", dict(self.request(), answer="伪造输出"), expected=400)
            self.assertEqual(self.completed(p, self.request("fixture-a"))["node"], "pc")
            old = p.api("/api/chat", {"op_id": str(uuid4()), "text": "老入口的合成日程列表"})
            self.assertEqual(len(old["messages"]), 4)
        with running(self.node("pc")) as restarted:
            self.assertEqual(len(Browser(restarted).login().api("/api/state")["messages"]), 4)
        with running(web.make_server(self.tmp / "w1.sqlite", PASSWORD)) as w1:
            old = Browser(w1).login()
            old.api("/api/compute", expected=404)
            old.api("/api/compute/start", self.request(), expected=404)
            self.assertEqual(len(old.api("/api/chat", {"op_id": str(uuid4()), "text": "旧单库合成测试"})["messages"]), 2)

    def test_pc_after_cloud_stops_keeps_its_selected_model_and_local_db(self):
        with ExitStack() as remote:
            cloud = remote.enter_context(running(self.node("cloud")))
            with running(self.node("pc", peer=cloud.origin)) as pc:
                c, p = Browser(cloud).login(), Browser(pc).login()
                self.catalog(c)
                remote.close()
                self.assertEqual(self.completed(p, self.request())["node"], "pc")
                view = p.api("/api/state")
                self.assertEqual(pc.store.head(), 1)
                self.assertIn("fixture-b", view["messages"][-1]["text"])
                self.assertEqual(view["sync"]["pending"], 1)

    def test_internal_route_accepts_only_matching_paired_backend(self):
        with running(self.node("cloud")) as cloud:
            c = Browser(cloud)
            packet = {"backend": "mock", "source": str(uuid4()), "target": cloud.store.identity(), "payload": {}}
            # No browser Origin for actual node requests. Use a machine client directly.
            def send(body, headers):
                with closing(HTTPConnection("127.0.0.1", cloud.server_port, timeout=3)) as conn:
                    conn.request("POST", "/internal/compute", json.dumps(body).encode(),
                                 {"Content-Type": "application/json", **headers})
                    with closing(conn.getresponse()) as response:
                        response.read()
                        return response.status
            self.assertEqual(send(packet, {}), 401)
            auth = {"Authorization": "Bearer " + KEY}
            self.assertEqual(send(dict(packet, backend="ollama"), auth), 409)
            self.assertEqual(send(packet, auth), 409)  # No matching W5/W6 pairing.
            c.login()
            c.api("/internal/compute", packet, headers=auth, expected=403)
            c.api("/api/compute/start", self.request(), expected=409)
            self.assertEqual(c.api("/api/state")["messages"], [])

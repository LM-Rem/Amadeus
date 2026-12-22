"""W2 synthetic outbound compute; never connect to the user's Ollama or store."""
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

from amadeus.web_compute import (ComputeHub, ComputeWorker, DEFAULT_OLLAMA_MODELS,
                                MOCK_MODELS, MockComputeBackend, OllamaComputeBackend)


def until(condition, limit=3):
    stop = time.monotonic() + limit
    while time.monotonic() < stop:
        val = condition()
        if val:
            return val
        time.sleep(.005)
    raise AssertionError("synthetic condition timed out")


class TestComputeHub(unittest.TestCase):
    def setUp(self):
        self.now, self.seq, self.instance = 0., 0, uuid4().hex
        self.hub = ComputeHub(MOCK_MODELS, clock=lambda: self.now, ttl=2, job_timeout=8, retention=3, capacity=4)

    def tick(self, **fields):
        self.seq += 1
        packet = dict(version=1, instance=self.instance, seq=self.seq, models=list(MOCK_MODELS),
                      active=None, finish=None, pull=True)
        return self.hub.exchange({**packet, **fields})

    def claim(self, prompt="合成：你好"):
        key = self.hub.submit(MOCK_MODELS[1], prompt)
        work = self.tick()["job"]
        self.assertEqual((key, MOCK_MODELS[1], prompt), (work["id"], work["model"], work["prompt"]))
        return key, {name: work[name] for name in ("id", "claim")}

    def test_models_claim_ack_lost_receipt_and_next_job(self):
        with self.assertRaisesRegex(ValueError, "model_offline"):
            self.hub.submit(MOCK_MODELS[1], "合成")
        self.tick()
        self.assertEqual(self.hub.catalog(), list(MOCK_MODELS))
        key, active = self.claim()
        self.assertEqual(self.hub.status(key), {"status": "running"})
        self.assertTrue(self.tick(pull=False, active=active)["keep"])
        for _ in range(2):
            self.assertTrue(self.tick(pull=False, active=active, finish={"result": "合成回应"})["finished"])
        self.assertEqual(self.hub.status(key), {"status": "done", "result": "合成回应"})
        self.assertIsNone(self.tick()["job"])
        self.now += 3.01
        with self.assertRaisesRegex(ValueError, "unknown_job"):
            self.hub.status(key)

    def test_cancel_unload_late_receipt_reconnect(self):
        self.tick()
        key, active = self.claim()
        self.assertEqual(self.hub.cancel(key), {"status": "cancelled"})
        self.assertFalse(self.tick(pull=False, active=active)["keep"])
        self.tick(pull=False, active=active, finish={"result": "不应写入"})
        self.assertEqual(self.hub.status(key), {"status": "cancelled"})
        key, active = self.claim()
        self.tick(models=[MOCK_MODELS[0]], pull=False, active=active, finish={"result": "已晚"})
        self.assertEqual(self.hub.catalog(), [MOCK_MODELS[0]])
        self.assertEqual(self.hub.status(key), {"status": "failed", "error": "model_offline"})
        self.tick()
        self.assertIsNone(self.tick()["job"])

    def test_drop_heartbeat_new_instance_no_reexecution_or_stale_result(self):
        self.tick()
        a, active = self.claim()
        b = self.hub.submit(MOCK_MODELS[0], "待处理样例")
        with self.assertRaisesRegex(ValueError, "worker_busy"):
            self.tick(instance=uuid4().hex)
        self.now = 2.01
        self.assertEqual(self.hub.catalog(), [])
        self.assertEqual(self.hub.status(a), self.hub.status(b))
        self.assertEqual(self.hub.status(a)["error"], "model_offline")
        self.instance = uuid4().hex
        self.assertIsNone(self.tick()["job"])
        self.tick(pull=False, active=active, finish={"result": "旧回包"})
        self.assertNotIn("result", self.hub.status(a))
        self.assertEqual(self.hub.catalog(), list(MOCK_MODELS))

    def test_lost_claim_is_not_resent_and_next_request_proceeds(self):
        self.tick()
        a, _unused = self.claim()
        b = self.hub.submit(MOCK_MODELS[0], "下一条合成")
        self.assertEqual(self.tick()["job"]["id"], b)
        self.assertEqual(self.hub.status(a), {"status": "failed", "error": "delivery_uncertain"})

    def test_configuration_and_wire_refuse_wrong_or_unbounded_data(self):
        self.tick()
        for bad in ("", "abc\t\x00", "甲" * 2001):
            with self.assertRaisesRegex(ValueError, "invalid_text"):
                self.hub.submit(MOCK_MODELS[0], bad)
        with self.assertRaisesRegex(ValueError, "invalid_model"):
            self.hub.submit("not-registered", "test")
        for fields in ({"seq": True}, {"version": 2}, {"finish": {"result": "unclaimed"}},
                       {"models": list(MOCK_MODELS) * 5}, {"models": ["not-registered"]},
                       {"active": {"id": []}}, {"extra": "no"}):
            with self.subTest(fields=fields), self.assertRaises(ValueError):
                self.tick(**fields)
        self.tick(models=[MOCK_MODELS[0]])
        with self.assertRaisesRegex(ValueError, "stale_exchange"):
            self.tick(seq=1)
        self.assertEqual(self.hub.catalog(), [MOCK_MODELS[0]])
        for _ in range(4):
            self.hub.submit(MOCK_MODELS[0], "sample")
        with self.assertRaisesRegex(ValueError, "queue_full"):
            self.hub.submit(MOCK_MODELS[0], "sample")

    def test_timeout_even_while_healthy_and_continuing_heartbeat(self):
        self.tick()
        key, active = self.claim()
        for n in range(1, 10):
            self.now = n
            self.tick(pull=False, active=active)
        self.assertEqual(self.hub.catalog(), list(MOCK_MODELS))
        self.assertEqual(self.hub.status(key), {"status": "failed", "error": "timeout"})


class TestComputeWorker(unittest.TestCase):
    def test_multiple_heartbeats_during_generation_unload_and_stop(self):
        backend = MockComputeBackend(delay=.3)
        hub = ComputeHub(MOCK_MODELS, ttl=.15)
        worker = ComputeWorker(backend, hub.exchange, MOCK_MODELS, interval=.01).start()
        self.addCleanup(worker.stop)
        until(lambda: len(hub.catalog()) == 2)
        a = hub.submit(MOCK_MODELS[1], "合成记号一")
        until(lambda: hub.status(a)["status"] == "done")
        self.assertIn(MOCK_MODELS[1], hub.status(a)["result"])
        self.assertNotIn(MOCK_MODELS[0], hub.status(a)["result"])
        b = hub.submit(MOCK_MODELS[0], "合成记号二")
        until(lambda: hub.status(b)["status"] == "running")
        backend.set_ready([MOCK_MODELS[1]])
        until(lambda: hub.catalog() == [MOCK_MODELS[1]])
        self.assertEqual(hub.status(b)["error"], "model_offline")
        worker.stop()
        self.assertEqual(hub.catalog(), [])
        self.assertEqual(hub.status(a)["status"], "done")

    def test_cancel_in_progress_and_do_not_leak_backend_errors(self):
        class Backend(MockComputeBackend):
            def __init__(self):
                super().__init__()
                self.started, self.stopped = Event(), Event()

            def generate(self, model, prompt, cancel_event):
                self.started.set()
                if prompt == "cancel":
                    if cancel_event.wait(2):
                        self.stopped.set()
                    return "should never be committed"
                raise RuntimeError("fixture-private-exception")
        backend = Backend()
        hub = ComputeHub(MOCK_MODELS)
        worker = ComputeWorker(backend, hub.exchange, MOCK_MODELS, interval=.01).start()
        self.addCleanup(worker.stop)
        until(hub.catalog)
        a = hub.submit(MOCK_MODELS[0], "cancel")
        self.assertTrue(backend.started.wait(2))
        hub.cancel(a)
        self.assertTrue(backend.stopped.wait(2))
        b = hub.submit(MOCK_MODELS[0], "fail")
        until(lambda: hub.status(b)["status"] == "failed")
        self.assertEqual(hub.status(a), {"status": "cancelled"})
        self.assertEqual(hub.status(b), {"status": "failed", "error": "generation_failed"})

    def test_controlled_loss_of_first_finish_ack_does_not_rerun(self):
        hub, calls, lost = ComputeHub(MOCK_MODELS), [], []
        class Backend(MockComputeBackend):
            def generate(self, *args):
                calls.append(args[0])
                return super().generate(*args)
        def send(packet):
            reply = hub.exchange(packet)
            if packet["finish"] and not lost:
                lost.append(True)
                raise ConnectionError("dropped synthetic receipt")
            return reply
        worker = ComputeWorker(Backend(delay=0), send, MOCK_MODELS, interval=.01).start()
        self.addCleanup(worker.stop)
        until(hub.catalog)
        key = hub.submit(MOCK_MODELS[0], "合成")
        until(lambda: hub.status(key)["status"] == "done")
        self.assertEqual(lost, [True])
        key2 = hub.submit(MOCK_MODELS[1], "下一条")
        until(lambda: hub.status(key2)["status"] == "done")
        self.assertEqual(calls, list(MOCK_MODELS))


class TestLoopbackOllamaFixture(unittest.TestCase):
    def setUp(self):
        owner = self
        self.primary = DEFAULT_OLLAMA_MODELS[0]
        self.alt = "synthetic:alternate"
        self.installed = {self.primary: "digest1", self.alt: "digest2", "not-allowed": "digest3"}
        self.resident = dict(self.installed)
        self.show = {self.primary: {"capabilities": ["completion"]}, self.alt: {"capabilities": ["embedding"]}}
        self.calls, self.chat_result = [], {}
        self.busy, self.release = Event(), Event()
        self.wait_for_cancel = False

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass
            def handle_req(self):
                data = json.loads(self.rfile.read(int(self.headers["Content-Length"]))) if self.command == "POST" else None
                owner.calls.append((self.path, data))
                if self.path in ("/api/tags", "/api/ps"):
                    src = owner.installed if self.path == "/api/tags" else owner.resident
                    body = {"models": [{"name": k, "digest": v} for k, v in src.items()]}
                elif self.path == "/api/show":
                    body = owner.show.get(data["model"], {})
                elif self.path == "/api/chat":
                    owner.busy.set()
                    if owner.wait_for_cancel:
                        owner.release.wait(3.)
                    body = owner.chat_result or {"done": True, "model": data["model"],
                                                 "message": {"role": "assistant", "content": "合成结果"}}
                else:
                    self.send_error(404)
                    return
                raw = json.dumps(body).encode()
                try:
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                except OSError:
                    pass
            do_GET = do_POST = handle_req

        srv = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.fixture_port = srv.server_port
        thread = Thread(target=srv.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
        thread.start()
        self.addCleanup(srv.server_close)
        self.addCleanup(thread.join, 1)
        self.addCleanup(srv.shutdown)
        self.addCleanup(self.release.set)
        p = patch("amadeus.web_compute._OLLAMA_PORT", srv.server_port)
        p.start()
        self.addCleanup(p.stop)
        self.backend = OllamaComputeBackend([self.primary, self.alt])

    def test_local_completion_only_exact_tag_single_message_and_no_pull(self):
        self.assertEqual(self.backend.models(), [self.primary])
        self.assertEqual(self.backend.generate(self.primary, "合成输入", Event()), "合成结果")
        chats = [d for r, d in self.calls if r == "/api/chat"]
        self.assertEqual(len(chats), 1)
        self.assertEqual(chats[0]["model"], self.primary)
        self.assertEqual(chats[0]["messages"][1:], [{"role": "user", "content": "合成输入"}])
        self.resident.pop(self.primary)
        with self.assertRaisesRegex(ValueError, "model_offline"):
            self.backend.generate(self.primary, "合成", Event())
        self.resident[self.primary] = "different"
        self.assertEqual(self.backend.models(), [])
        self.resident[self.primary] = self.installed.pop(self.primary)
        self.assertEqual(self.backend.models(), [])
        self.assertEqual({r for r, _ in self.calls}, {"/api/tags", "/api/ps", "/api/show", "/api/chat"})
        self.assertEqual(sum(r == "/api/chat" for r, _ in self.calls), 1)

    def test_real_voice_requests_a_structured_spoken_pair_without_thinking(self):
        self.backend.voice = True
        self.chat_result = {"done": True, "model": self.primary, "message": {
            "role": "assistant", "content": json.dumps({
                "ja": "窓辺で猫が寝ている。", "zh": "小猫在窗边睡觉。"}, ensure_ascii=False)}}
        answer = self.backend.generate(self.primary, "合成测试", Event())
        self.assertEqual(answer, "窓辺で猫が寝ている。｜小猫在窗边睡觉。")
        chat = [d for route, d in self.calls if route == "/api/chat"][-1]
        self.assertIs(chat["think"], False)
        self.assertEqual(set(chat["format"]["required"]), {"ja", "zh"})
        self.chat_result["message"]["content"] = '{"ja":"cat","zh":"小猫。"}'
        with self.assertRaisesRegex(ValueError, "generation_failed"):
            self.backend.generate(self.primary, "合成测试", Event())

    def test_remote_alias_and_unexpected_response_are_not_served(self):
        with self.assertRaisesRegex(ValueError, "invalid_models"):
            OllamaComputeBackend(["alias:cloud"])
        self.show[self.primary]["remote_host"] = "https://example.invalid"
        self.assertEqual(self.backend.models(), [])
        self.show[self.primary].pop("remote_host")
        for response in ({"done": False}, {"done": True, "model": self.alt},
                         {"done": True, "model": self.primary, "message": {"role": "assistant", "content": "甲"*2001}}):
            self.chat_result = response
            with self.assertRaisesRegex(ValueError, "generation_failed"):
                self.backend.generate(self.primary, "合成", Event())

    def test_cancel_closes_owned_request_and_serializes_generation(self):
        self.wait_for_cancel = True
        stop, failure = Event(), []
        def generate():
            try:
                self.backend.generate(self.primary, "合成", stop)
            except ValueError as e:
                failure.append(str(e))
        t = Thread(target=generate, daemon=True)
        t.start()
        self.assertTrue(self.busy.wait(2))
        with self.assertRaisesRegex(ValueError, "worker_busy"):
            self.backend.generate(self.primary, "另一路", Event())
        stop.set()
        t.join(1.)
        self.assertFalse(t.is_alive(), "cancellation should not wait for model to return")
        self.assertEqual(failure, ["cancelled"])


    def test_offline_pc_web_entry_uses_selected_ollama_fixture_and_stores_reply(self):
        # Actual CLI main in a new process. Substitute only the compiled-in
        # Ollama TCP port to avoid probing the operator's real model service.
        with TemporaryDirectory() as tmp:
            launcher = ("from amadeus import web_compute,web; web_compute._OLLAMA_PORT = "
                        + str(self.fixture_port) + "; web.main()")
            args = [sys.executable, "-B", "-X", "utf8", "-c", launcher, "--db", str(Path(tmp) / "w4.sqlite"),
                    "--node", "pc", "--port", "0", "--compute", "ollama",
                    "--compute-model", self.primary, "--compute-model", self.alt]
            env = {**os.environ, "AMADEUS_WEB_PASSWORD": "standalone-synthetic-password"}
            env.pop("AMADEUS_SYNC_TOKEN", None)
            with subprocess.Popen(args, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, encoding="utf-8") as child:
                try:
                    banner = child.stdout.readline()
                    match = re.search(r"http://127[.]0[.]0[.]1:([0-9]+)", banner)
                    self.assertIsNotNone(match, "CLI did not start expected loopback node")
                    port, cookie, csrf = int(match[1]), "", ""

                    def api(route, payload=None):
                        h = {"Cookie": cookie, "X-CSRF-Token": csrf}
                        data = None
                        if payload is not None:
                            data = json.dumps(payload).encode()
                            h.update({"Content-Type": "application/json", "Origin": f"http://127.0.0.1:{port}"})
                        conn = HTTPConnection("127.0.0.1", port, timeout=3.)
                        try:
                            conn.request("GET" if data is None else "POST", route, data, h)
                            with conn.getresponse() as res:
                                self.assertEqual(res.status, 200)
                                return json.loads(res.read()), res.getheader("Set-Cookie", "").split(";")[0]
                        finally:
                            conn.close()
                    login, cookie = api("/api/login", {"device_name": "合成电脑", "password": env["AMADEUS_WEB_PASSWORD"]})
                    csrf = login["csrf"]
                    until(lambda: api("/api/compute")[0]["models"] == [self.primary])
                    ident = str(uuid4())
                    api("/api/compute/start", {"op_id": ident, "model": self.primary, "text": "合成单轮"})
                    until(lambda: api("/api/compute/status", {"op_id": ident})[0]["status"] == "done", limit=6.)
                    turns = api("/api/state")[0]["messages"]
                    self.assertEqual([msg["role"] for msg in turns], ["user", "assistant"])
                    self.assertIn("合成结果", turns[1]["text"])
                    self.resident.clear()
                    until(lambda: api("/api/compute")[0]["models"] == [])
                    self.assertEqual(sum(r == "/api/chat" for r, d in self.calls), 1)
                finally:
                    child.terminate()
                    child.wait(timeout=5)


if __name__ == "__main__":
    unittest.main()

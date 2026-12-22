"""One HTTPS business store per node, no third preview DB or real provider."""
import base64
from contextlib import contextmanager, redirect_stderr, redirect_stdout
import io
import json
import os
from pathlib import Path
from queue import Queue
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase, skipUnless
from unittest.mock import patch
import wave

from amadeus import web_unified as u
from amadeus.web_cloud_budget import RequestBudget
from amadeus.web_cloud_text import CloudTextBackend
from amadeus.web_cloud_tts import CloudTTSBackend
from amadeus.web_private_pair import PrivatePair, ROUTE
from amadeus.web_voice import MockVoiceBackend
from research.clients.web_host_smoke import Client, make_certificate, operation_id, waiting
from tests.test_web_lan import _OPENSSL
from tests.test_web_private_tls import make_test_pair
from tests.test_web_transport import _serve


@skipUnless(_OPENSSL, "disposable local TLS identities require OpenSSL")
class UnifiedTests(TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory(prefix="amadeus-unified-")))
        folder = self.tmp / "browsers"
        folder.mkdir()
        self.cert, self.key = make_certificate(_OPENSSL, folder)
        self.client_tls = ssl.create_default_context(cafile=str(self.cert))
        self.password = "standalone-synthetic-browser-50"

    def browser(self, node, **args):
        server = self.enterContext(_serve(u.make_browser(node, self.password, self.cert, self.key, **args)))
        self.assertEqual(server.server_address[0], "127.0.0.1")
        c = Client(server.server_port, self.client_tls)
        session = c.login(self.password, "Browser " + node.node)
        self.assertTrue(session.get("unified_preview"))
        self.assertEqual(session["node"], node.node)
        self.assertIs(session["sync_controls"], args.get("auto_sync", False))
        return c

    def identity(self):
        folder = self.tmp / "paired-nodes"
        folder.mkdir()
        return make_test_pair(folder, _OPENSSL)

    def test_same_db_api_turn_audio_handoff_withdrawal_and_closed_routes(self):
        cloud = u.UnifiedPair(self.tmp / "cloud.db", "cloud")
        sc, pc_tls = self.identity()
        ep = self.enterContext(_serve(cloud.listener(port=0, tls=sc)))
        pc = u.UnifiedPair(self.tmp / "pc.db", "pc", peer_port=ep.server_port, tls=pc_tls)
        prompts, segments = [], []
        def llm(host, path, body, token, guard):
            prompts.append(json.loads(body))
            answer = json.dumps({"ja": "紙を使います。船を作ります。", "zh": "我们用纸。我们做船。"}, ensure_ascii=False)
            return json.dumps({"model": "fixture-api", "choices": [{"finish_reason": "stop", "message":
                {"role": "assistant", "content": answer}}]}).encode()
        text = CloudTextBackend(endpoint="https://offline.example.com/v1/chat/completions", model="fixture-api",
                                api_key="synthetic-value-not-uploaded", enabled=True, max_requests=1,
                                voice=True, transport=llm)
        tts = CloudTTSBackend(endpoint="https://offline.example.com/v1/audio/speech", model="mock",
                              voice="synthetic", api_key="synthetic-dummy", enabled=True, max_requests=3)
        def speech(ja, cancel):
            segments.append(ja)
            return MockVoiceBackend(delay=0).synthesize(ja, cancel)
        self.enterContext(patch.object(tts, "synthesize", side_effect=speech))
        budget = RequestBudget.create(self.tmp / "usage.db", daily=3, monthly=5)
        with self.assertRaisesRegex(ValueError, "persistent_budget_required"):
            u.make_browser(cloud, self.password, self.cert, self.key, text_api=text)
        a, p = self.browser(cloud, text_api=text, tts_api=tts, budget=budget), self.browser(pc)
        b = Client(a.port, self.client_tls)
        b.api("state", status=401)
        b.login(self.password, "second browser")
        self.assertEqual(a.call("/")[0:1], (200,))
        self.assertIn(b"login-form", a.call("/")[1])
        for route in ("/api/node", ROUTE, "/api/voice/avatar/"):
            self.assertEqual(a.call(route)[0], 404)
        a.api("sync", {"action": "now"}, status=404)
        self.assertEqual(a.api("voice"), {"backend": "api", "node": "cloud", "avatar": False, "handoff": True})

        ag = p.api("agenda", {"op_id": operation_id(), "title": "Fixture private agenda", "date": "2034-04-02"})["agenda"][0]
        for unused in range(3): pc.sync_once()
        self.assertEqual(a.api("state")["agenda"], [ag])
        waiting(lambda: a.api("compute")["models"] == ["fixture-api"], "API not ready")
        send = {"op_id": operation_id(), "model": "fixture-api", "text": "合成问题"}
        self.assertEqual(prompts, [])
        a.api("compute/start", send)
        waiting(lambda: a.api("compute/status", {"op_id": send["op_id"]})["status"] == "done", "no reply")
        a.api("compute/start", send)
        self.assertEqual(len(prompts), 1)
        self.assertNotIn(ag["title"], json.dumps(prompts, ensure_ascii=False))
        state = a.api("state")
        reply = next(m for m in state["messages"] if m["role"] == "assistant")
        self.assertEqual(p.api("state")["messages"], [])
        for unused in range(3): pc.sync_once()
        self.assertEqual(state["messages"], p.api("state")["messages"])
        self.assertEqual(a.api("state")["sync"]["pending"], 0)

        old = a.api("voice/start", {"message_id": reply["id"]})["ticket"]
        def part(who, ticket, i):
            q = {"ticket": ticket, "index": i}
            def get():
                res = who.api("voice/next", q)
                return res if res["status"] == "ready" else None
            return waiting(get, "no audio")
        fst = part(a, old, 0)
        self.assertEqual(fst["ja"], "紙を使います。")
        a.api("voice/ack", {"ticket": old, "index": 0})
        handle = b.api("voice/handoff", {"message_id": reply["id"]})
        self.assertEqual(b.api("voice/claim", handle)["status"], "waiting")
        self.assertTrue(a.api("voice/lease", {"ticket": old})["stop"])
        a.api("voice/stop", {"ticket": old, "handoff": True})
        claim = b.api("voice/claim", handle)
        self.assertEqual(claim["index"], 1)
        final = part(b, claim["ticket"], 1)
        self.assertEqual(final["ja"], "船を作ります。")
        with wave.open(io.BytesIO(base64.b64decode(final["wav"], validate=True))) as audio:
            self.assertEqual(audio.getnchannels(), 1)
            self.assertGreater(audio.getnframes(), 0)
        self.assertEqual(segments, ["紙を使います。", "船を作ります。"])
        self.assertEqual(RequestBudget(budget.path).usage()["remaining"], 0)
        a.api("voice/start", {"message_id": reply["id"]}, status=409)
        a.api("voice/lease", {"ticket": old}, status=404)
        b.api("voice/stop", {"ticket": claim["ticket"]})
        b.api("voice/next", {"ticket": claim["ticket"], "index": 1}, status=404)
        a.api("revoke", {"id": b.device})
        b.api("state", status=401)
        # Withdraw an agenda that a local, source-aware answer actually used.
        query = {"op_id": operation_id(), "text": "我的日程有哪些？"}
        before = a.api("chat", query)["messages"]
        self.assertIn(ag["title"], before[-1]["text"])
        p.api("delete", {"op_id": operation_id(), "id": ag["id"]})
        for unused in range(3): pc.sync_once()
        after = a.api("state")
        self.assertEqual(after["agenda"], [])
        self.assertNotIn(ag["title"], str(after["messages"]))
        self.assertIn(reply, after["messages"])
        self.assertEqual(after["messages"], p.api("state")["messages"])
        a.api("compute/start", send)
        self.assertEqual(a.api("chat", query)["messages"], after["messages"])
        self.assertEqual(len(prompts), 1)
        p.api("logout", {})

    def test_previous_preview_db_and_unconfigured_controls_refused(self):
        path = self.tmp / "old.db"
        PrivatePair(path, "cloud")
        with self.assertRaises((ValueError, RuntimeError)):
            u.UnifiedPair(path, "cloud")
        pair = u.UnifiedPair(self.tmp / "pc.db", "pc")
        with self.assertRaisesRegex(ValueError, "network"):
            u.make_browser(pair, self.password, self.cert, self.key, auto_sync=True)
        with self.assertRaisesRegex(ValueError, "backend"):
            u.make_browser(pair, self.password, self.cert, self.key, text_api=object())

    def test_cli_api_needs_existing_separate_budget_and_makes_no_probe(self):
        ledger = self.tmp / "api-counts.db"
        args = ["--node", "cloud", "--port", "0", "--db", str(self.tmp / "admission.db"),
                "--cert", str(self.cert), "--key", str(self.key), "--tts-api", "dashscope", "--text-api", "dashscope",
            "--no-local-memory"]
        env = {"AMADEUS_UNIFIED_PASSWORD": self.password, "AMADEUS_TTS_API_KEY": "disposable-key",
               "AMADEUS_TTS_ENABLED": "1", "AMADEUS_TTS_WORKSPACE": "synthetic-workspace",
               "AMADEUS_TTS_MAX_REQUESTS": "2", "AMADEUS_TTS_MODEL": "qwen3-tts-flash",
               "AMADEUS_TTS_VOICE": "Maia", "AMADEUS_LLM_ENABLED": "1", "AMADEUS_LLM_MAX_REQUESTS": "1",
               "AMADEUS_LLM_MODEL": "qwen-flash", "AMADEUS_LLM_API_KEY": "not-a-real-credential",
               "AMADEUS_LLM_ENDPOINT": "https://dashscope.aliyuncs.com/compatible-mode/v1/chat/completions"}
        with patch.dict(os.environ, env, clear=True), redirect_stderr(io.StringIO()):
            for extra in ([], ["--budget-ledger", str(ledger)]):
                with self.assertRaises(SystemExit) as raised:
                    u.main(args + extra)
                self.assertEqual(raised.exception.code, 2)
                self.assertFalse(ledger.exists())
            budget = RequestBudget.create(ledger, daily=1, monthly=3)
            called = []
            def inspect(server):
                self.assertEqual(server.compute.backend, "api")
                self.assertEqual(server.compute.workers[0].backend.models(), ["qwen-flash"])
                self.assertFalse(server.memory_sources)
                called.append(server.voice.public())
            with patch.object(u._Server, "serve_forever", inspect), redirect_stdout(io.StringIO()):
                u.main(args + ["--budget-ledger", str(ledger)])
            self.assertEqual(called, [{"backend": "api", "node": "cloud", "avatar": False, "handoff": True}])
            self.assertEqual(budget.usage()["remaining"], 1)

    @contextmanager
    def cli(self, node, *args):
        proc = subprocess.Popen([sys.executable, "-B", "-X", "utf8", "-m", "amadeus.web_unified",
            "--node", node, "--port", "0", "--db", str(self.tmp / (node + ".db")),
            "--cert", str(self.cert), "--key", str(self.key), *map(str, args)], stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, text=True, encoding="utf8",
            env={**os.environ, "AMADEUS_UNIFIED_PASSWORD": self.password, "PYTHONIOENCODING": "utf8"})
        try:
            line = Queue(maxsize=1)
            Thread(target=lambda: line.put(proc.stdout.readline()), daemon=True).start()
            title = line.get(timeout=12).strip()
            if not title:
                self.fail(f"startup failed: {proc.stderr.read(512)}")
            port = int(title.rsplit(":", 1)[1].rstrip("/"))
            c = Client(port, self.client_tls)
            self.assertEqual(c.call("/")[0], 200)
            c.login(self.password, node)
            yield c
        finally:
            if proc.poll() is None: proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill(); proc.wait(timeout=5)
            proc.stdout.close(); proc.stderr.close()

    def test_cli_pair_real_processes_pc_off_restart_resume_and_saved_browser_reply(self):
        sc, pc_conf = self.identity()
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]
        def config(c):
            return ["--node-port", port, "--node-ca", c["ca"], "--node-key", c["key"],
                    "--node-cert", c["cert"], "--peer-sha256", c["peer_sha256"]]
        with self.cli("cloud", *config(sc)) as a:
            waiting(lambda: "fixture-b" in a.api("compute")["models"], "mock not ready without PC")
            request = {"op_id": operation_id(), "model": "fixture-b", "text": "PC 未启动。"}
            a.api("compute/start", request)
            waiting(lambda: a.api("compute/status", {"op_id": request["op_id"]})["status"] == "done", "not saved")
            expected = a.api("state")["messages"]
            with self.cli("pc", *config(pc_conf)) as p:
                self.assertTrue(p.api("session")["sync_controls"])
                waiting(lambda: p.api("state")["messages"] == expected, "PC did not catch up")
                p.api("sync", {"action": "pause"})
                ag = p.api("agenda", {"op_id": operation_id(), "title": "纸舟", "date": "2034-01-07"})["agenda"]
                self.assertEqual(a.api("state")["agenda"], [])
                p.api("sync", {"action": "resume"})
                waiting(lambda: a.api("state")["agenda"] == ag, "return exchange missing")
        with self.cli("cloud") as restarted:
            self.assertEqual(restarted.api("state")["messages"], expected)
            self.assertEqual(restarted.api("state")["agenda"], ag)

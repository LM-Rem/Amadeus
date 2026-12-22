"""Loopback HTTPS integration with only synthetic API transports."""
import json
import os
from pathlib import Path
import shutil
import ssl
from tempfile import TemporaryDirectory
from threading import Thread
from unittest import TestCase
from unittest.mock import patch

from amadeus import web, web_api_preview, web_host_candidate
from amadeus.web_cloud_text import CloudTextBackend
from amadeus.web_cloud_tts import CloudTTSBackend
from amadeus.web_voice import MockVoiceBackend
from research.clients.web_host_smoke import Client, make_certificate, operation_id, waiting


class ApiPreviewTests(TestCase):
    def setUp(self):
        exe = shutil.which("openssl") or (r"D:\Code\Git\mingw64\bin\openssl.exe" if os.name == "nt" else "")
        if not exe or not Path(exe).is_file():
            self.skipTest("local OpenSSL required")
        self.tmp = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.cert, self.key = make_certificate(exe, self.tmp)
        self.trusted = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        self.trusted.load_verify_locations(cafile=str(self.cert))
        self.password = "synthetic-preview-only-passphrase"
        self.calls = []

    def adapter(self):
        def transport(host, path, body, token, guard):
            self.calls.append(json.loads(body))
            content = json.dumps({"ja": "こんにちは。", "zh": "你好。"}, ensure_ascii=False)
            return json.dumps({"model": "fixture-api", "choices": [{"finish_reason": "stop", "message": {"role": "assistant", "content": content}}]}).encode()
        return CloudTextBackend(endpoint="https://llm.example.com/v1/chat/completions", model="fixture-api",
                                api_key="not-a-real-secret", enabled=True, max_requests=1,
                                voice=True, transport=transport)

    def test_factory_refuses_unselected_and_wrong_db(self):
        db = self.tmp / "old.sqlite3"
        with self.assertRaisesRegex(ValueError, "explicit_api_preview_required"):
            web_api_preview.make_server(db, self.password, self.cert, self.key)
        with web_host_candidate.make_server(db, self.password, self.cert, self.key):
            pass
        with self.assertRaises((ValueError, OSError, RuntimeError)):
            web_api_preview.make_server(db, self.password, self.cert, self.key, text_api=self.adapter())
        with self.assertRaisesRegex(ValueError, "invalid_compute_backend"):
            web.make_server(self.tmp / "plain.sqlite3", self.password, node="pc", compute_backend="api")
        self.assertEqual(self.calls, [])

    def test_https_text_and_audio_share_one_explicit_instance(self):
        tts = CloudTTSBackend(endpoint="https://speech.example.com/v1/audio/speech", model="fixture-tts",
                              voice="fixture-voice", api_key="not-a-real-secret", enabled=True, max_requests=1)
        speech = []
        def synth(ja, cancel):
            speech.append(ja)
            return MockVoiceBackend(delay=0).synthesize(ja, cancel)
        # Mock the speech bytes; module-specific tests separately verify HTTP mapping and budget.
        with patch.object(tts, "synthesize", side_effect=synth), patch.object(tts, "available", side_effect=lambda: not speech):
            with web_api_preview.make_server(self.tmp / "api.sqlite3", self.password, self.cert, self.key,
                                             text_api=self.adapter(), tts_api=tts) as server:
                thread = Thread(target=server.serve_forever, daemon=True); thread.start()
                try:
                    c = Client(server.server_port, self.trusted)
                    c.api("session", status=401)
                    s = c.login(self.password, "合成 API 浏览器")
                    self.assertTrue(s["api_preview"] and s["host_candidate"])
                    def ready():
                        caps = c.api("compute")
                        return caps if caps.get("models") else None
                    self.assertEqual(waiting(ready, "API fixture route missing")["backend"], "api")
                    self.assertEqual(c.api("voice")["backend"], "api")
                    self.assertEqual(self.calls, [])
                    op = operation_id()
                    c.api("compute/start", {"op_id": op, "model": "fixture-api", "text": "合成测试你好"})
                    waiting(lambda: c.api("compute/status", {"op_id": op})["status"] == "done", "fixture not saved")
                    msg = next(row for row in c.api("state")["messages"] if row["role"] == "assistant")
                    self.assertIn("こんにちは", msg["text"])
                    self.assertEqual(len(self.calls), 1)
                    start = c.api("voice/start", {"message_id": msg["id"]})
                    self.assertEqual(start["part_count"], 1)
                    req = {"ticket": start["ticket"], "index": 0}
                    def ready_audio():
                        result = c.api("voice/next", req)
                        return result if result["status"] == "ready" else None
                    part = waiting(ready_audio, "fixture audio absent")
                    self.assertEqual(part["ja"], "こんにちは。")
                    self.assertEqual(c.api("voice")["backend"], "api", "last permitted part must drain")
                    c.api("voice/ack", req)
                    self.assertEqual(c.api("voice/next", {"ticket": start["ticket"], "index": 1})["status"], "done")
                    self.assertEqual(c.api("voice")["backend"], "off")
                    c.api("voice/start", {"message_id": msg["id"]}, status=409)
                    self.assertEqual(speech, ["こんにちは。"])
                    # No routes for arbitrary URLs or private node sync.
                    self.assertEqual(c.call("/api/node")[0], 404)
                    c.api("logout", {})
                finally:
                    server.shutdown(); thread.join(4)

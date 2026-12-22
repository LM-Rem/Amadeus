"""Web voice HTTP acceptance; generated tones and synthetic messages only."""
from base64 import b64decode
from contextlib import closing
from dataclasses import replace
from hashlib import sha256
from http.client import HTTPConnection
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4
import wave

from amadeus import avatar, web, web_voice
from tests.test_web_compute_routing import Browser, PASSWORD, running, until


class VoiceHttpTests(TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(TemporaryDirectory()))
        self.path = self.tmp / "pc.sqlite"

    def pc(self, **options):
        return web.make_server(self.path, PASSWORD, node="pc", compute_backend="mock", **options)

    def saved_answer(self, browser):
        op = {"op_id": str(uuid4()), "model": "fixture-b", "text": "合成输入，不含个人数据。"}
        until(lambda: browser.api("/api/compute"), lambda r: "fixture-b" in r["models"])
        browser.api("/api/compute/start", op)
        until(lambda: browser.api("/api/compute/status", {"op_id": op["op_id"]}),
              lambda r: r["status"] == "done")
        messages = browser.api("/api/state")["messages"]
        self.assertIn("｜", messages[-1]["text"])
        return messages[-1]["id"]

    def part(self, browser, ticket, index):
        return until(lambda: browser.api("/api/voice/next", {"ticket": ticket, "index": index}),
                     lambda r: r["status"] == "ready")

    def test_default_voice_off_and_f1_missing_retains_old_text(self):
        with running(web.make_server(self.tmp / "w1.sqlite", PASSWORD)) as off:
            b = Browser(off)
            self.assertEqual(b.api("/api/voice", expected=401), {"error": "unauthorized"})
            b.login()
            self.assertEqual(b.api("/api/voice"), {"backend": "off", "node": "local", "avatar": False})
            b.api("/api/voice/start", {"message_id": str(uuid4())}, expected=404)
        with patch.object(web_voice.F1VoiceBackend, "available", return_value=False):
            with running(self.pc(voice="f1")) as pc:
                b = Browser(pc).login()
                message = self.saved_answer(b)
                b.api("/api/voice/start", {"message_id": message}, expected=409)
                self.assertIn("｜", b.api("/api/state")["messages"][-1]["text"])

    def test_source_is_current_assistant_and_voice_does_not_add_history(self):
        with running(self.pc(voice="mock")) as pc:
            b = Browser(pc).login()
            eligible = self.saved_answer(b)
            old = b.api("/api/chat", {"op_id": str(uuid4()), "text": "旧入口合成测试，不要求双语。"})
            first_user = old["messages"][0]["id"]
            plain_answer = old["messages"][-1]["id"]
            b.api("/api/voice/start", {"message_id": first_user}, expected=404)
            b.api("/api/voice/start", {"message_id": str(uuid4())}, expected=404)
            b.api("/api/voice/start", {"message_id": eligible, "text": "任意测试内容"}, expected=400)
            b.api("/api/voice/start", {"message_id": plain_answer}, expected=400)
            b.api("/api/voice/start", {"message_id": eligible}, headers={"X-CSRF-Token": "bad"}, expected=403)
            ticket = b.api("/api/voice/start", {"message_id": eligible})["ticket"]
            self.part(b, ticket, 0)
            b.api("/api/voice/stop", {"ticket": ticket})
            self.assertEqual(b.api("/api/state")["messages"], old["messages"])
            self.assertEqual(pc.store.head(), 2)
            self.assertFalse((self.tmp / "voice.wav").exists())

    def test_ownership_contiguous_ack_duplicates_and_release(self):
        with running(self.pc(voice="mock")) as pc:
            a, b = Browser(pc).login(), Browser(pc).login()
            msg = self.saved_answer(a)
            start = a.api("/api/voice/start", {"message_id": msg})
            t, count = start["ticket"], start["part_count"]
            self.assertEqual(count, 3)
            self.assertEqual(b.api("/api/voice/start", {"message_id": msg}, expected=409)["error"], "voice_busy")
            b.api("/api/voice/stop", {"ticket": t}, expected=404)
            a.api("/api/voice/ack", {"ticket": t, "index": 0}, expected=409)
            a.api("/api/voice/next", {"ticket": t, "index": 1}, expected=409)
            for i in range(count):
                part = self.part(a, t, i)
                self.assertEqual(part, self.part(a, t, i))
                self.assertEqual(set(part), {"status", "ja", "zh", "wav"})
                with wave.open(BytesIO(b64decode(part["wav"], validate=True))) as f:
                    self.assertEqual((f.getnchannels(), f.getsampwidth(), f.getframerate()), (1, 2, 16000))
                    self.assertGreater(f.getnframes(), 0)
                self.assertEqual(a.api("/api/voice/ack", {"ticket": t, "index": i}), {"ok": True})
                self.assertEqual(a.api("/api/voice/ack", {"ticket": t, "index": i}), {"ok": True})
                old_expected = 409 if i < count - 1 else 404
                a.api("/api/voice/next", {"ticket": t, "index": i}, expected=old_expected)
            self.assertEqual(a.api("/api/voice/next", {"ticket": t, "index": count}), {"status": "done"})
            b.api("/api/voice/start", {"message_id": msg})

    def test_new_generation_logout_expiry_and_revoke_clear_stale_tickets(self):
        with running(self.pc(voice="mock")) as pc:
            a, b = Browser(pc).login(), Browser(pc).login()
            msg = self.saved_answer(a)
            first = a.api("/api/voice/start", {"message_id": msg})["ticket"]
            second = a.api("/api/voice/start", {"message_id": msg})["ticket"]
            a.api("/api/voice/next", {"ticket": first, "index": 0}, expected=404)
            a.api("/api/voice/stop", {"ticket": second})
            a.api("/api/voice/next", {"ticket": second, "index": 0}, expected=404)
            a.api("/api/voice/start", {"message_id": msg})
            a.api("/api/logout", {})
            token = b.api("/api/voice/start", {"message_id": msg})["ticket"]
            # Session expiry invalidates immediately, without browser cleanup.
            with pc.gate:
                name = b.cookie.split("=", 1)[1]
                pc.sessions[name] = replace(pc.sessions[name], expires=0)
            b.api("/api/voice/next", {"ticket": token, "index": 0}, expected=401)
            c, d = Browser(pc).login(), Browser(pc).login()
            t = c.api("/api/voice/start", {"message_id": msg})["ticket"]
            device = c.api("/api/session")["device_id"]
            d.api("/api/revoke", {"id": device})
            c.api("/api/voice/next", {"ticket": t, "index": 0}, expected=401)
            d.api("/api/voice/start", {"message_id": msg})

    def test_changed_visible_answer_cannot_continue_playing(self):
        with running(self.pc(voice="mock")) as pc:
            b = Browser(pc).login()
            msg = self.saved_answer(b)
            t = b.api("/api/voice/start", {"message_id": msg})["ticket"]
            original = pc.store.state()
            after = {**original, "messages": original["messages"][:-1]}
            # Use a source-view test double, not a different answer from the client.
            with patch.object(pc.store, "state", return_value=after):
                b.api("/api/voice/next", {"ticket": t, "index": 0}, expected=404)
            self.assertIsNone(pc.voice.current)
            b.api("/api/voice/start", {"message_id": msg})

    def test_avatar_map_is_opt_in_exact_verified_and_requires_session(self):
        root = self.tmp / "project"
        web_root = root / "clients/web"
        web_root.mkdir(parents=True)
        (root / "clients/live2d").mkdir()
        for filename in ("avatar.html", "avatar.js", "avatar.css", "../live2d/runtime-config.js"):
            (web_root / filename).write_bytes(b"fixture")
        for kind in ("runtime", "kurisu-new"):
            (root / "assets/live2d" / kind).mkdir(parents=True)
        key = "synthetic.model3.json"
        fixture = b'{"fixture":true}'
        (root / "assets/live2d/kurisu-new" / key).write_bytes(fixture)
        trusted = sha256(fixture).hexdigest()
        with patch.object(web, "_ROOT", web_root), patch.object(avatar, "RUNTIME", {}), \
                patch.object(avatar, "AI_POET", {key: trusted}), patch.object(avatar, "AI_POET_ENTRY", key):
            with running(self.pc(voice_avatar=True)) as pc:
                b = Browser(pc)
                url = "/api/voice/avatar/"
                b.api(url, expected=401)
                b.login()
                self.assertTrue(b.api("/api/voice")["avatar"])
                self.assertEqual(b.api(url + "model/model.model3.json"), {"fixture": True})
                b.api(url + "model/unlisted.json", expected=404)
                with closing(HTTPConnection("127.0.0.1", pc.server_port, timeout=3)) as conn:
                    conn.request("GET", url, headers={"Cookie": b.cookie})
                    response = conn.getresponse()
                    self.assertEqual(response.read(), b"fixture")
                    self.assertEqual(response.getheader("X-Frame-Options"), "SAMEORIGIN")
                    self.assertIn("frame-ancestors 'self'", response.getheader("Content-Security-Policy"))
            (root / "assets/live2d/kurisu-new" / key).write_bytes(b"changed")
            with running(self.pc(voice_avatar=True)) as pc:
                b = Browser(pc).login()
                self.assertFalse(b.api("/api/voice")["avatar"])
                b.api("/api/voice/avatar/", expected=404)

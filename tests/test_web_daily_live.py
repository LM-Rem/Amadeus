"""Offline tests for amadeus.web_daily_live: no local call-count caps, no disputed lockout."""
import json
import os
from pathlib import Path
import ssl
import sys
import tempfile
import time
import unittest
from uuid import uuid4

from amadeus import web_daily_live as live, web_provider_service as gate, web_voice
from research.clients.web_host_smoke import Client, make_certificate
from tests.test_web_lan import _OPENSSL
from tests.test_web_transport import _serve


class DailyLiveUnitChecks(unittest.TestCase):
    def test_unlimited_budget_never_blocks(self):
        b = live._UnlimitedBudget()
        for _ in range(10):
            b.reserve("text")
            b.reserve("tts")
        self.assertGreater(b.usage()["remaining"], 100000)

    def test_normalize_bilingual_aligns_mismatched_sentences_and_newlines(self):
        from amadeus import web_voice
        out = live._normalize_bilingual("あら、こんにちは。\n元気？", "哎呀，你好啊，精神吗？")
        parts = web_voice.prepare(out)
        self.assertGreaterEqual(len(parts), 1)
        out2 = live._normalize_bilingual("はい！そうです！わかりました。", "是的。")
        parts2 = web_voice.prepare(out2)
        self.assertGreaterEqual(len(parts2), 1)


@unittest.skipUnless(sys.platform.startswith("linux") and hasattr(os, "geteuid") and os.geteuid() != 0 and _OPENSSL,
                     "requires non-root Linux and OpenSSL")
class DailyLiveUnlimitedTests(unittest.TestCase):
    def test_exceeds_old_caps_and_recovers_after_upstream_error(self):
        with tempfile.TemporaryDirectory(prefix="amadeus-live-") as tmp:
            root = Path(tmp)
            state, creds = root / "state", root / "creds"
            for d in (state, creds):
                d.mkdir(mode=0o700)
            gate.init(state)
            pw = "synthetic-live-password-107"
            key = "sk-synthetic-fixture-key-1234567890"
            (creds / "password").write_text(pw, encoding="utf-8")
            (creds / "dashscope.key").write_text(key, encoding="utf-8")
            (creds / "provider-policy.json").write_text(
                json.dumps({"workspace": "llm-fixture107", "approvedIPv4": "47.94.20.201"}),
                encoding="utf-8",
            )
            cert, priv = make_certificate(_OPENSSL, root)
            (creds / "cert.pem").write_bytes(cert.read_bytes())
            (creds / "key.pem").write_bytes(priv.read_bytes())
            for f in creds.iterdir():
                f.chmod(0o600)

            calls = {"text": 0, "tts": 0, "fail_next_text": False}

            def text_transport(host, path, body, token, guard):
                calls["text"] += 1
                self.assertEqual(token, key)
                if calls["fail_next_text"]:
                    calls["fail_next_text"] = False
                    raise OSError("simulated_upstream_error")
                return json.dumps({
                    "model": "qwen-flash",
                    "choices": [{
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": json.dumps({"ja": "テストです。", "zh": "是测试。"}, ensure_ascii=False),
                        },
                    }],
                }).encode("utf-8")

            def speech_transport(ja, cancel_event):
                calls["tts"] += 1
                return web_voice.MockVoiceBackend(delay=0).synthesize(ja, cancel_event)

            with live.open_live_service(
                state, creds, port=0,
                text_transport=text_transport,
                speech_transport=speech_transport,
                verify_dns=False,
            ) as srv, _serve(srv):
                c = Client(srv.server_port, ssl.create_default_context(cafile=str(cert)))
                self.assertEqual(c.call("/live-stage-frame")[0], 401)
                self.assertEqual(c.call("/api/live-avatar-pack")[0], 401)
                root_html = c.call("/")[1]
                self.assertIn(b"stage-app", root_html)
                self.assertEqual(c.call("/live.css")[0], 200)
                self.assertEqual(c.call("/live.js")[0], 200)
                from http.client import HTTPSConnection
                c.login(pw, "live-device")
                self.assertEqual(c.call("/api/live-avatar-pack")[0], 404)
                av_dir = state / "private_avatar"
                av_dir.mkdir(mode=0o700)
                fake_pack = b"AMR86V1!" + b"\x00" * 160
                (av_dir / "role.av86").write_bytes(fake_pack)
                (av_dir / "role.av86").chmod(0o600)
                av_status, av_body, _ = c.call("/api/live-avatar-pack")
                self.assertEqual((av_status, av_body), (200, fake_pack))
                conn = HTTPSConnection("127.0.0.1", srv.server_port, context=ssl.create_default_context(cafile=str(cert)), timeout=5)
                try:
                    conn.request("GET", "/live-stage-frame", headers={"Cookie": c.cookie})
                    resp = conn.getresponse()
                    st_body = resp.read()
                    self.assertEqual(resp.status, 200)
                    self.assertIn(b"AMR86V1!", st_body)
                    self.assertEqual(resp.getheader("X-Frame-Options"), "SAMEORIGIN")
                    self.assertIn("sha256-", resp.getheader("Content-Security-Policy", ""))
                finally:
                    conn.close()
                js = c.call("/current76.js")[1]
                self.assertIn("无本地次数门禁".encode("utf-8"), js)
                self.assertIn(b"send-reviewed-japanese-segment-once", js)

                # 6 full text + speech turns (exceeds old DAILY=2 / MONTHLY=5 / PROCESS=2)
                for _ in range(6):
                    t = c.api("current76/new", {"op_id": str(uuid4()), "text": "你好", "confirm_current_text": True})["turn"]
                    for _w in range(50):
                        res = c.api("current76/show", {"turn": t})
                        if res["status"] == "done":
                            break
                        time.sleep(0.03)
                    self.assertEqual(res["status"], "done")
                    wav = c.api("current76/speak", {
                        "turn": t, "index": 0, "consent": "send-reviewed-japanese-segment-once",
                    })
                    self.assertTrue(wav.startswith(b"RIFF"))

                # Simulated failure does not lock out the next turn
                calls["fail_next_text"] = True
                t_fail = c.api("current76/new", {"op_id": str(uuid4()), "text": "失败一次", "confirm_current_text": True})["turn"]
                for _w in range(50):
                    r_fail = c.api("current76/show", {"turn": t_fail})
                    if r_fail["status"] not in ("queued", "running"):
                        break
                    time.sleep(0.03)
                self.assertNotEqual(r_fail["status"], "done")

                t_ok = c.api("current76/new", {"op_id": str(uuid4()), "text": "恢复", "confirm_current_text": True})["turn"]
                for _w in range(50):
                    r_ok = c.api("current76/show", {"turn": t_ok})
                    if r_ok["status"] == "done":
                        break
                    time.sleep(0.03)
                self.assertEqual(r_ok["status"], "done")
                self.assertEqual((calls["text"], calls["tts"]), (8, 6))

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

    def test_normalize_bilingual_sanitizes_zh_kana_and_unbalanced_brackets(self):
        # Katakana name アマデウス and stray kana inside zh
        out = live._normalize_bilingual("私はアマデウスよ。", "我是アマデウスの助手。")
        parts = web_voice.prepare(out)
        self.assertGreaterEqual(len(parts), 1)
        self.assertIn("Amadeus", parts[0].zh)
        self.assertFalse(web_voice._KANA.search(parts[0].zh))

        # Unbalanced brackets & >120-char ja truncated inside a quote
        long_ja = "えっと、「" + "テスト" * 45 + "」よ。"
        out2 = live._normalize_bilingual(long_ja, "嗯，这是一个很长的测试。")
        parts2 = web_voice.prepare(out2)
        self.assertEqual(len(parts2), 1)

        out3 = live._normalize_bilingual("こんにちは（テスト。", "你好（测试。")
        parts3 = web_voice.prepare(out3)
        self.assertEqual(len(parts3), 1)

    def test_decode_bilingual_payload_fences_lists_and_wrapper(self):
        tok = "sk-fixture-secret-token"
        # Fenced JSON with list fields
        raw1 = json.dumps({
            "model": "qwen-flash",
            "choices": [{
                "finish_reason": "stop",
                "message": {
                    "role": "assistant",
                    "content": "```json\n{\"ja\":[\"あら。\",\"こんにちは。\"],\"zh\":[\"哎呀。\",\"你好。\"],\"face\":\"smile\"}\n```",
                },
            }],
        }, ensure_ascii=False).encode("utf-8")
        ans1, face1 = live._decode_bilingual_payload(raw1, "qwen-flash", tok)
        self.assertEqual(face1, "smile")
        self.assertEqual(len(web_voice.prepare(ans1)), 2)

        # Single-key wrapper dict
        raw2 = json.dumps({
            "model": "qwen-flash",
            "choices": [{
                "finish_reason": "stop",
                "message": {
                    "role": "assistant",
                    "content": json.dumps({"reply": {"ja": "はい。", "zh": "是的。", "face": "shy"}}, ensure_ascii=False),
                },
            }],
        }, ensure_ascii=False).encode("utf-8")
        ans2, face2 = live._decode_bilingual_payload(raw2, "qwen-flash", tok)
        self.assertEqual(face2, "shy")
        self.assertEqual(ans2, "はい。｜是的。")

    def test_format_parse_diag_never_leaks_content(self):
        raw = json.dumps({
            "model": "qwen-flash",
            "choices": [{
                "finish_reason": "stop",
                "message": {
                    "role": "assistant",
                    "content": json.dumps({"ja": "秘密の数値2。", "zh": "私密アマデウス内容3。"}, ensure_ascii=False),
                },
            }],
        }, ensure_ascii=False).encode("utf-8")
        diag = live._format_parse_diag(raw, "qwen-flash", ValueError("invalid_voice_text"))
        self.assertIn("reason=invalid_voice_text", diag)
        self.assertIn("keys=ja:str,zh:str", diag)
        self.assertIn("zh_kana=True", diag)
        self.assertIn("num_eq=False", diag)
        for secret in ("秘密", "私密", "アマデウス", "内容"):
            self.assertNotIn(secret, diag)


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

    def test_memory_context_provenance_private_and_stateless(self):
        with tempfile.TemporaryDirectory(prefix="amadeus-live-mem-") as tmp:
            root = Path(tmp)
            state, creds = root / "state", root / "creds"
            for d in (state, creds):
                d.mkdir(mode=0o700)
            gate.init(state)
            pw = "synthetic-live-password-110"
            key = "sk-synthetic-fixture-key-1100000000"
            (creds / "password").write_text(pw, encoding="utf-8")
            (creds / "dashscope.key").write_text(key, encoding="utf-8")
            (creds / "provider-policy.json").write_text(
                json.dumps({"workspace": "llm-fixture110", "approvedIPv4": "47.94.20.201"}),
                encoding="utf-8",
            )
            cert, priv = make_certificate(_OPENSSL, root)
            (creds / "cert.pem").write_bytes(cert.read_bytes())
            (creds / "key.pem").write_bytes(priv.read_bytes())
            for f in creds.iterdir():
                f.chmod(0o600)

            seen_payloads = []

            def text_transport(host, path, body, token, guard):
                req = json.loads(body.decode("utf-8"))
                seen_payloads.append(req)
                return json.dumps({
                    "model": "qwen-flash",
                    "choices": [{
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": json.dumps({"ja": "了解したわ。", "zh": "我明白了。", "face": "smile"}, ensure_ascii=False),
                        },
                    }],
                }).encode("utf-8")

            def speech_transport(ja, cancel_event):
                return web_voice.MockVoiceBackend(delay=0).synthesize(ja, cancel_event)

            with live.open_live_service(
                state, creds, port=0,
                text_transport=text_transport,
                speech_transport=speech_transport,
                verify_dns=False,
            ) as srv, _serve(srv):
                c = Client(srv.server_port, ssl.create_default_context(cafile=str(cert)))
                self.assertEqual(c.call("/api/live/status")[0], 401)
                c.login(pw, "live-110")
                status_code, st, _ = c.call("/api/live/status")
                self.assertEqual(status_code, 200)
                self.assertEqual(st["stack"], "legacy-2026")
                self.assertEqual(st["text_model"], "qwen-flash")
                self.assertEqual(st["context_mode"], "memory")
                self.assertEqual(st["persona"], "kurisu-v5")

                # Add & reschedule agenda
                s1 = c.api("agenda", {"op_id": str(uuid4()), "title": "合成实验", "date": "2026-12-25"})
                aid = s1["agenda"][0]["id"]
                c.api("agenda", {"op_id": str(uuid4()), "id": aid, "title": "合成实验", "date": "2026-12-28"})

                # Turn 1 receives active agenda with original & current dates + returns meta
                t1 = c.api("current76/new", {"op_id": str(uuid4()), "text": "第一轮", "confirm_current_text": True})["turn"]
                for _w in range(50):
                    r1 = c.api("current76/show", {"turn": t1})
                    if r1["status"] == "done":
                        break
                    time.sleep(0.03)
                self.assertEqual(r1["status"], "done")
                self.assertEqual(r1["meta"]["face"], "smile")
                self.assertEqual(r1["meta"]["agenda_count"], 1)
                self.assertEqual(r1["meta"]["history_turns"], 0)
                self.assertIn("2026-12-28", seen_payloads[0]["messages"][0]["content"])
                self.assertIn("原定 2026-12-25", seen_payloads[0]["messages"][0]["content"])

                # Turn 2 receives Turn 1 history
                t2 = c.api("current76/new", {"op_id": str(uuid4()), "text": "第二轮", "confirm_current_text": True})["turn"]
                for _w in range(50):
                    r2 = c.api("current76/show", {"turn": t2})
                    if r2["status"] == "done":
                        break
                    time.sleep(0.03)
                self.assertEqual(r2["meta"]["history_turns"], 1)
                self.assertGreater(len(seen_payloads[1]["messages"]), 2)

                # Delete agenda and confirm provenance query never resurrects it
                c.api("delete", {"op_id": str(uuid4()), "id": aid})
                ev = c.api("live/memory/query", {"query": "合成实验"})
                self.assertEqual(ev["agenda"], [])

                # Private mode never modifies ReplicaStore revision or message count
                before_obj = c.call("/api/state")[1]
                pt = c.api("live/private/new", {"op_id": str(uuid4()), "text": "私密内容", "confirm_current_text": True})["turn"]
                for _w in range(50):
                    pr = c.api("live/private/show", {"turn": pt})
                    if pr["status"] == "done":
                        break
                    time.sleep(0.03)
                self.assertEqual(pr["status"], "done")
                self.assertTrue(pr["meta"]["private"])
                pwav = c.api("live/private/speak", {"turn": pt, "index": 0, "consent": "send-reviewed-japanese-segment-once"})
                self.assertTrue(pwav.startswith(b"RIFF"))
                after_obj = c.call("/api/state")[1]
                self.assertEqual(after_obj["revision"], before_obj["revision"])
                self.assertEqual(len(after_obj["messages"]), len(before_obj["messages"]))

                # Logout wipes private session immediately
                c.api("logout", {})
                self.assertEqual(len(srv.live_private._histories), 0)

    def test_successor_2027_stack_end_to_end(self):
        import base64
        with tempfile.TemporaryDirectory(prefix="amadeus-live-s27-") as tmp:
            root = Path(tmp)
            state, creds = root / "state", root / "creds"
            for d in (state, creds):
                d.mkdir(mode=0o700)
            gate.init(state)
            pw = "synthetic-live-password-2027"
            key = "sk-synthetic-fixture-key-2027000000"
            (creds / "password").write_text(pw, encoding="utf-8")
            (creds / "dashscope.key").write_text(key, encoding="utf-8")
            (creds / "provider-policy.json").write_text(
                json.dumps({
                    "workspace": "llm-fixture2027",
                    "approvedIPv4": "47.94.20.201",
                    "stack": "successor-2027",
                    "contextMode": "stateless",
                    "persona": "kurisu-v5",
                }),
                encoding="utf-8",
            )
            cert, priv = make_certificate(_OPENSSL, root)
            (creds / "cert.pem").write_bytes(cert.read_bytes())
            (creds / "key.pem").write_bytes(priv.read_bytes())
            for f in creds.iterdir():
                f.chmod(0o600)

            seen_req = []

            def text_transport(host, path, body, token, guard):
                seen_req.append(json.loads(body.decode("utf-8")))
                return json.dumps({
                    "model": "qwen3.8-flash",
                    "choices": [{
                        "finish_reason": "stop",
                        "message": {
                            "role": "assistant",
                            "content": json.dumps({"ja": "次世代テストです。", "zh": "是次代模型测试。", "face": "surprise"}, ensure_ascii=False),
                        },
                    }],
                }).encode("utf-8")

            def sse_transport(req, cancel_event):
                self.assertEqual(req.path, "/api/v1/services/audio/tts/SpeechSynthesizer")
                wav = web_voice.MockVoiceBackend(delay=0).synthesize("次世代テストです。", cancel_event)
                b64 = base64.b64encode(wav[44:]).decode("ascii")
                usage = {"input_tokens": 8, "output_tokens": 16, "total_tokens": 24, "characters": 8}
                frames = [
                    {"request_id": "s27", "output": {"type": "sentence-begin", "finish_reason": "null", "sentence": {"index": 0}, "audio": {"data": ""}}},
                    {"request_id": "s27", "output": {"type": "sentence-synthesis", "finish_reason": "null", "sentence": {"index": 0}, "audio": {"data": b64}}},
                    {"request_id": "s27", "output": {"type": "sentence-end", "finish_reason": "null", "sentence": {"index": 0}, "audio": {"data": ""}}, "usage": usage},
                    {"request_id": "s27", "output": {"finish_reason": "stop"}, "usage": usage},
                ]
                raw = b"".join(b"event:result\ndata:" + json.dumps(m).encode("utf-8") + b"\n\n" for m in frames)
                return 200, "text/event-stream", raw

            with live.open_live_service(
                state, creds, port=0,
                text_transport=text_transport,
                speech_transport=sse_transport,
                verify_dns=False,
            ) as srv, _serve(srv):
                c = Client(srv.server_port, ssl.create_default_context(cafile=str(cert)))
                c.login(pw, "s27-device")
                st = c.call("/api/live/status")[1]
                self.assertEqual(st["stack"], "successor-2027")
                self.assertEqual(st["text_model"], "qwen3.8-flash")
                self.assertEqual(st["tts_model"], "qwen-audio-3.1-tts-flash")
                self.assertEqual(st["context_mode"], "stateless")

                t = c.api("current76/new", {"op_id": str(uuid4()), "text": "你好", "confirm_current_text": True})["turn"]
                for _w in range(50):
                    r = c.api("current76/show", {"turn": t})
                    if r["status"] == "done":
                        break
                    time.sleep(0.03)
                self.assertEqual(r["status"], "done")
                self.assertEqual(r["meta"]["face"], "surprise")
                self.assertEqual(r["meta"]["model"], "qwen3.8-flash")
                self.assertEqual(seen_req[0]["model"], "qwen3.8-flash")
                self.assertIn("max_completion_tokens", seen_req[0])
                self.assertEqual(len(seen_req[0]["messages"]), 2)  # stateless: system + user only
                wav = c.api("current76/speak", {
                    "turn": t, "index": 0, "consent": "send-reviewed-japanese-segment-once",
                })
                self.assertTrue(wav.startswith(b"RIFF"))

    def test_settings_asr_pc_bridge_and_avatar_etag_304(self):
        from http.client import HTTPSConnection
        from threading import Thread
        with tempfile.TemporaryDirectory(prefix="amadeus-live-111-") as tmp:
            root = Path(tmp)
            state, creds = root / "state", root / "creds"
            for d in (state, creds):
                d.mkdir(mode=0o700)
            gate.init(state)
            pw = "synthetic-live-password-111"
            key = "sk-synthetic-fixture-key-1110000000"
            bridge_tok = "bridge-secret-token-111-0123456789abcdef"
            (creds / "password").write_text(pw, encoding="utf-8")
            (creds / "dashscope.key").write_text(key, encoding="utf-8")
            (creds / "pc-bridge.token").write_text(bridge_tok, encoding="utf-8")
            (creds / "provider-policy.json").write_text(
                json.dumps({"workspace": "llm-fixture111", "approvedIPv4": "47.94.20.201"}),
                encoding="utf-8",
            )
            cert, priv = make_certificate(_OPENSSL, root)
            (creds / "cert.pem").write_bytes(cert.read_bytes())
            (creds / "key.pem").write_bytes(priv.read_bytes())
            for f in creds.iterdir():
                f.chmod(0o600)
            av_dir = state / "private_avatar"
            av_dir.mkdir(mode=0o700)
            fake_pack = b"AMR86V1!" + b"\x11" * 160
            (av_dir / "role.av86").write_bytes(fake_pack)
            (av_dir / "role.av86").chmod(0o600)

            with live.open_live_service(state, creds, port=0, verify_dns=False) as srv, _serve(srv):
                ctx = ssl.create_default_context(cafile=str(cert))
                c = Client(srv.server_port, ctx)
                self.assertEqual(c.call("/api/live/settings")[0], 401)
                c.login(pw, "live-111")

                # 1. Avatar ETag + 304 Not Modified
                conn = HTTPSConnection("127.0.0.1", srv.server_port, context=ctx, timeout=5)
                try:
                    conn.request("GET", "/api/live-avatar-pack", headers={"Cookie": c.cookie})
                    r1 = conn.getresponse()
                    b1 = r1.read()
                    etag = r1.getheader("ETag")
                    self.assertEqual(r1.status, 200)
                    self.assertEqual(b1, fake_pack)
                    self.assertTrue(etag and etag.startswith('"'))
                finally:
                    conn.close()
                conn2 = HTTPSConnection("127.0.0.1", srv.server_port, context=ctx, timeout=5)
                try:
                    conn2.request("GET", "/api/live-avatar-pack", headers={"Cookie": c.cookie, "If-None-Match": etag})
                    r2 = conn2.getresponse()
                    b2 = r2.read()
                    self.assertEqual(r2.status, 304)
                    self.assertEqual(b2, b"")
                finally:
                    conn2.close()

                # 2. Settings write-only API key masking + auto_speak default True
                s0 = c.call("/api/live/settings")[1]
                self.assertTrue(s0["auto_speak"])
                updated = c.api("live/settings", {
                    "auto_speak": False,
                    "llm": {"provider": "deepseek", "model": "deepseek-chat", "api_key": "sk-user-secret-7788"},
                    "asr": {"provider": "pc_local", "model": "sensevoice-int8", "language": "auto"},
                })
                self.assertFalse(updated["auto_speak"])
                self.assertTrue(updated["llm"]["has_key"])
                self.assertEqual(updated["llm"]["key_hint"], "••••7788")
                self.assertNotIn("sk-user-secret-7788", json.dumps(updated))

                # 3. PC Bridge unauthorized rejected (401), authorized poll + ASR works
                def bridge_call(pkt, token):
                    bc = HTTPSConnection("127.0.0.1", srv.server_port, context=ctx, timeout=5)
                    try:
                        bc.request(
                            "POST", "/api/live/pc-bridge/exchange",
                            body=json.dumps(pkt).encode("utf-8"),
                            headers={"Authorization": "Bearer " + token, "Content-Type": "application/json"},
                        )
                        resp = bc.getresponse()
                        return resp.status, json.loads(resp.read().decode("utf-8"))
                    finally:
                        bc.close()

                inst = uuid4().hex
                hb = {
                    "version": 1, "instance": inst, "seq": 1, "node_name": "Test-PC",
                    "llm_models": ["gemma4:12b-it-q4_K_M"], "tts_voices": ["F1"], "asr_models": ["sensevoice-int8"],
                    "active": None, "finish": None, "pull": True,
                }
                self.assertEqual(bridge_call(hb, "wrong-token-123456789012345678")[0], 401)
                self.assertEqual(bridge_call(hb, bridge_tok)[0], 200)

                asr_out = {}
                def do_asr():
                    ac = HTTPSConnection("127.0.0.1", srv.server_port, context=ctx, timeout=10)
                    try:
                        ac.request(
                            "POST", "/api/live/asr",
                            body=b"\x01\x00" * 1600,
                            headers={
                                "Cookie": c.cookie, "Origin": f"https://127.0.0.1:{srv.server_port}",
                                "X-CSRF-Token": c.csrf, "Content-Type": "application/octet-stream",
                            },
                        )
                        resp = ac.getresponse()
                        asr_out["status"] = resp.status
                        asr_out["body"] = json.loads(resp.read().decode("utf-8"))
                    finally:
                        ac.close()

                t_asr = Thread(target=do_asr)
                t_asr.start()
                time.sleep(0.08)
                st_poll, job_reply = bridge_call({**hb, "seq": 2}, bridge_tok)
                self.assertEqual(st_poll, 200)
                self.assertEqual(job_reply["job"]["kind"], "asr")
                bridge_call({
                    **hb, "seq": 3, "pull": False,
                    "active": {"id": job_reply["job"]["id"], "claim": job_reply["job"]["claim"]},
                    "finish": {"result": {"text": "桥接语音识别成功"}},
                }, bridge_tok)
                t_asr.join(timeout=5)
                self.assertEqual(asr_out["status"], 200)
                self.assertEqual(asr_out["body"]["text"], "桥接语音识别成功")

    def test_vision_frame_gate_oneshot_and_headers(self):
        from http.client import HTTPSConnection
        with tempfile.TemporaryDirectory(prefix="amadeus-live-vis-") as tmp:
            root = Path(tmp)
            state, creds = root / "state", root / "creds"
            for d in (state, creds):
                d.mkdir(mode=0o700)
            gate.init(state)
            pw = "synthetic-live-password-113"
            key = "sk-synthetic-fixture-key-1130000000"
            (creds / "password").write_text(pw, encoding="utf-8")
            (creds / "dashscope.key").write_text(key, encoding="utf-8")
            (creds / "provider-policy.json").write_text(
                json.dumps({"workspace": "llm-fixture113", "approvedIPv4": "47.94.20.201"}),
                encoding="utf-8",
            )
            cert, priv = make_certificate(_OPENSSL, root)
            (creds / "cert.pem").write_bytes(cert.read_bytes())
            (creds / "key.pem").write_bytes(priv.read_bytes())
            for f in creds.iterdir():
                f.chmod(0o600)

            seen_custom = {}

            def custom_tx(url, method, headers, body, guard):
                seen_custom["doc"] = json.loads(body.decode("utf-8"))
                return 200, "application/json", json.dumps({
                    "choices": [{"message": {"content": '{"ja":"見えたわ。","zh":"我看到了。","face":"surprise"}'}}]
                }).encode("utf-8")

            with live.open_live_service(state, creds, port=0, verify_dns=False) as srv, _serve(srv):
                srv.custom_transport = custom_tx
                srv.live_text._custom_transport = custom_tx
                ctx = ssl.create_default_context(cafile=str(cert))
                c = Client(srv.server_port, ctx)

                # Verify Permissions-Policy includes camera=(self)
                conn = HTTPSConnection("127.0.0.1", srv.server_port, context=ctx, timeout=5)
                try:
                    conn.request("GET", "/")
                    resp = conn.getresponse()
                    resp.read()
                    self.assertIn("camera=(self)", resp.getheader("Permissions-Policy", ""))
                finally:
                    conn.close()

                c.login(pw, "vis-113")
                status0 = c.call("/api/live/status")[1]
                self.assertFalse(status0["llm_vision"])

                fake_jpeg = b"\xff\xd8\xff\xe0" + b"\x00" * 200
                def post_frame(body, op_id, ctype="image/jpeg", lane="ordinary"):
                    fc = HTTPSConnection("127.0.0.1", srv.server_port, context=ctx, timeout=5)
                    try:
                        fc.request(
                            "POST", "/api/live/vision/frame",
                            body=body,
                            headers={
                                "Cookie": c.cookie,
                                "Origin": f"https://127.0.0.1:{srv.server_port}",
                                "X-CSRF-Token": c.csrf,
                                "X-Amadeus-Op": op_id,
                                "X-Amadeus-Vision-Lane": lane,
                                "Content-Type": ctype,
                            },
                        )
                        r = fc.getresponse()
                        return r.status, json.loads(r.read().decode("utf-8"))
                    finally:
                        fc.close()

                # Text-only default model (qwen-flash) refuses vision frame upload with 409
                op_blocked = str(uuid4())
                self.assertEqual(post_frame(fake_jpeg, op_blocked)[0], 409)

                # Switch to vision-capable model (gpt-4o-mini) -> allowed
                upd = c.api("live/settings", {
                    "llm": {"provider": "openai", "model": "gpt-4o-mini", "api_key": "sk-vis-key-1234"},
                })
                self.assertTrue(upd["llm_vision"])
                self.assertTrue(c.call("/api/live/status")[1]["llm_vision"])

                # Invalid non-JPEG rejected
                self.assertEqual(post_frame(b"PNG!" + b"\x00" * 200, str(uuid4()))[0], 400)

                # Valid JPEG staged & consumed one-shot in private chat
                op_ok = str(uuid4())
                st_f, body_f = post_frame(fake_jpeg, op_ok, lane="private")
                self.assertEqual(st_f, 200)
                self.assertTrue(body_f["staged"])

                pt = c.api("live/private/new", {"op_id": op_ok, "text": "看看画面", "confirm_current_text": True})["turn"]
                for _ in range(50):
                    pr = c.api("live/private/show", {"turn": pt})
                    if pr["status"] == "done":
                        break
                    time.sleep(0.03)
                self.assertEqual(pr["status"], "done")
                self.assertTrue(pr["meta"]["vision"])
                user_content = seen_custom["doc"]["messages"][-1]["content"]
                self.assertIsInstance(user_content, list)
                self.assertEqual(user_content[1]["type"], "image_url")
                # Frame must be wiped after single-turn consume
                self.assertEqual(srv.vision_frames.pending_count(), 0)

                # Stage another frame and verify ordinary /api/current76/new + PCBridgeHub path
                bridge_tok = "bridge-vis-token-113-0123456789abcdef"
                srv.pc_bridge_token = bridge_tok
                inst = uuid4().hex
                hb = {
                    "version": 1, "instance": inst, "seq": 1, "node_name": "Vis-PC",
                    "llm_models": ["gemma4:12b-it-q4_K_M"],
                    "llm_vision_models": ["gemma4:12b-it-q4_K_M"],
                    "tts_voices": [], "asr_models": [],
                    "active": None, "finish": None, "pull": True,
                }
                def bridge_call(pkt):
                    bc = HTTPSConnection("127.0.0.1", srv.server_port, context=ctx, timeout=5)
                    try:
                        bc.request(
                            "POST", "/api/live/pc-bridge/exchange",
                            body=json.dumps(pkt).encode("utf-8"),
                            headers={"Authorization": "Bearer " + bridge_tok, "Content-Type": "application/json"},
                        )
                        r = bc.getresponse()
                        return r.status, json.loads(r.read().decode("utf-8"))
                    finally:
                        bc.close()
                self.assertEqual(bridge_call(hb)[0], 200)
                c.api("live/settings", {"llm": {"provider": "pc_local", "model": "gemma4:12b-it-q4_K_M", "vision": "auto"}})
                self.assertTrue(c.call("/api/live/status")[1]["llm_vision"])

                op_ord = str(uuid4())
                self.assertEqual(post_frame(fake_jpeg, op_ord)[0], 200)
                ord_turn = c.api("current76/new", {"op_id": op_ord, "text": "看看这是什么", "confirm_current_text": True})["turn"]
                job_reply = None
                for seq in range(2, 30):
                    st_p, rep = bridge_call({**hb, "seq": seq})
                    if st_p == 200 and rep.get("job"):
                        job_reply = rep["job"]
                        break
                    time.sleep(0.03)
                self.assertIsNotNone(job_reply)
                self.assertEqual(job_reply["kind"], "llm")
                self.assertTrue(job_reply["payload"].get("image_b64"))
                sys_prompt = job_reply["payload"]["messages"][0]["content"]
                self.assertNotIn("无相机、工具", sys_prompt)
                self.assertIn("用户确认的单张图片", sys_prompt)
                self.assertNotIn("开启视频通话并随消息确认附上一张摄像头图像", sys_prompt)
                bridge_call({
                    **hb, "seq": 40, "pull": False,
                    "active": {"id": job_reply["id"], "claim": job_reply["claim"]},
                    "finish": {"result": {"ja": "見えたわ。", "zh": "我看到了。", "face": "smile"}},
                })
                for _ in range(50):
                    orr = c.api("current76/show", {"turn": ord_turn})
                    if orr["status"] == "done":
                        break
                    time.sleep(0.03)
                self.assertEqual(orr["status"], "done")
                self.assertTrue(orr["meta"]["vision"])

                # Stage another frame and verify logout wipes it immediately
                op_lo = str(uuid4())
                self.assertEqual(post_frame(fake_jpeg, op_lo)[0], 200)
                c.api("logout", {})
                self.assertEqual(len(srv.vision_frames._staged), 0)

    def test_live_sessions_store_unit_hashes_expiry_password_and_symlink(self):
        from amadeus import web
        import secrets
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "live_sessions.json"
            pw1 = b"first-passkey-16chars-ok"
            pw2 = b"second-passkey-16chars-ok"
            store = live._LiveSessionStore(path, pw1, ttl_seconds=3600)
            raw_tok = secrets.token_urlsafe(32)
            tok_hash = live._hash_session_token(raw_tok)
            csrf = secrets.token_urlsafe(32)
            now_m, now_w = 100.0, 1700000000.0
            sessions = {
                tok_hash: web._Session("a" * 32, "Desk", csrf, now_m + 600),
                "b" * 64: web._Session("c" * 32, "Old", secrets.token_urlsafe(32), now_m - 5),
            }
            self.assertTrue(store.save(sessions, now_mono=now_m, now_wall=now_w))
            raw_disk = path.read_text("utf-8")
            self.assertNotIn(raw_tok, raw_disk)
            self.assertNotIn(pw1.decode("ascii"), raw_disk)
            self.assertIn(tok_hash, raw_disk)

            # Reload unexpired session only
            loaded = {}
            count = store.load_into(loaded, now_mono=200.0, now_wall=now_w + 10.0)
            self.assertEqual(count, 1)
            self.assertIn(tok_hash, loaded)
            self.assertAlmostEqual(loaded[tok_hash].expires - 200.0, 590.0, delta=0.5)

            # Password rotation invalidates persisted sessions
            rotated = live._LiveSessionStore(path, pw2, ttl_seconds=3600)
            after_rot = {}
            self.assertEqual(rotated.load_into(after_rot, now_mono=200.0, now_wall=now_w + 10.0), 0)
            self.assertEqual(after_rot, {})
            self.assertEqual(json.loads(path.read_text("utf-8"))["sessions"], [])

            # Symlink target must be refused (when OS permits symlink creation)
            sym = Path(tmp) / "sym_sessions.json"
            target = Path(tmp) / "target.json"
            target.write_text("keep", "utf-8")
            try:
                sym.symlink_to(target)
            except OSError:
                sym = None
            if sym is not None:
                sym_store = live._LiveSessionStore(sym, pw1, ttl_seconds=3600)
                self.assertFalse(sym_store.save(sessions, now_mono=now_m, now_wall=now_w))
                self.assertEqual(sym_store.load_into({}, now_mono=now_m, now_wall=now_w), 0)
                self.assertEqual(target.read_text("utf-8"), "keep")

    @unittest.skipUnless(sys.platform.startswith("linux") and os.geteuid() != 0 and _OPENSSL, "non-root Linux OpenSSL only")
    def test_live_sessions_persist_30_days_and_invalidate_on_revoke_logout_or_password_change(self):
        import stat
        from http.client import HTTPSConnection
        with tempfile.TemporaryDirectory(prefix="amadeus-live-sess-") as tmp:
            root = Path(tmp)
            state, creds = root / "state", root / "creds"
            for d in (state, creds):
                d.mkdir(mode=0o700)
            gate.init(state)
            pw1 = "live-session-pw-one-123456"
            pw2 = "live-session-pw-two-654321"
            (creds / "password").write_text(pw1, encoding="utf-8")
            (creds / "dashscope.key").write_text("sk-synth-key-only-for-session-test", encoding="utf-8")
            (creds / "provider-policy.json").write_text(
                json.dumps({"workspace": "llm-fixture114", "approvedIPv4": "47.94.20.201"}),
                encoding="utf-8",
            )
            cert, priv = make_certificate(_OPENSSL, root)
            (creds / "cert.pem").write_bytes(cert.read_bytes())
            (creds / "key.pem").write_bytes(priv.read_bytes())
            for f in creds.iterdir():
                f.chmod(0o600)

            def _login_raw(port, password, device_name):
                ctx = ssl.create_default_context(cafile=str(creds / "cert.pem"))
                conn = HTTPSConnection("127.0.0.1", port, context=ctx, timeout=5)
                try:
                    origin = f"https://127.0.0.1:{port}"
                    body = json.dumps({"device_name": device_name, "password": password}).encode("utf-8")
                    conn.request("POST", "/api/login", body=body, headers={
                        "Content-Type": "application/json", "Origin": origin,
                    })
                    res = conn.getresponse()
                    raw = res.read()
                    return res.status, res.getheader("Set-Cookie", ""), json.loads(raw.decode("utf-8"))
                finally:
                    conn.close()

            def _call_with_cookie(port, method, path, cookie_kv, body=None, csrf=None):
                ctx = ssl.create_default_context(cafile=str(creds / "cert.pem"))
                conn = HTTPSConnection("127.0.0.1", port, context=ctx, timeout=5)
                try:
                    headers = {"Cookie": cookie_kv}
                    data = None
                    if body is not None:
                        data = json.dumps(body).encode("utf-8")
                        headers["Content-Type"] = "application/json"
                        headers["Origin"] = f"https://127.0.0.1:{port}"
                    if csrf:
                        headers["X-CSRF-Token"] = csrf
                    conn.request(method, path, body=data, headers=headers)
                    res = conn.getresponse()
                    return res.status, json.loads(res.read().decode("utf-8"))
                finally:
                    conn.close()

            # Server #1: login two devices and inspect cookie + disk file
            with live.open_live_service(state, creds, port=0, verify_dns=False) as srv1, _serve(srv1):
                st1, set_c1, pub1 = _login_raw(srv1.server_port, pw1, "Desk-1")
                self.assertEqual(st1, 200)
                self.assertIn(f"Max-Age={live.SESSION_TTL_SECONDS}", set_c1)
                self.assertIn("HttpOnly", set_c1)
                self.assertIn("SameSite=Strict", set_c1)
                self.assertIn("Secure", set_c1)
                self.assertIn("Path=/", set_c1)
                self.assertTrue(set_c1.startswith("__Host-"))
                cookie1 = set_c1.split(";", 1)[0]
                raw_tok1 = cookie1.split("=", 1)[1]

                st2, set_c2, pub2 = _login_raw(srv1.server_port, pw1, "Phone-2")
                self.assertEqual(st2, 200)
                cookie2 = set_c2.split(";", 1)[0]

                sess_file = state / "live_sessions.json"
                self.assertTrue(sess_file.is_file())
                self.assertEqual(stat.S_IMODE(sess_file.lstat().st_mode), 0o600)
                disk = sess_file.read_text("utf-8")
                self.assertNotIn(raw_tok1, disk)
                self.assertNotIn(pw1, disk)

                # Wait: cookie name includes server port, so restart on the same port!
                saved_port = srv1.server_port

            # Server #2 (same port, same state): both sessions must survive restart
            with live.open_live_service(state, creds, port=saved_port, verify_dns=False) as srv2, _serve(srv2):
                self.assertEqual(_call_with_cookie(saved_port, "GET", "/api/session", cookie1)[0], 200)
                self.assertEqual(_call_with_cookie(saved_port, "GET", "/api/state", cookie1)[0], 200)
                self.assertEqual(_call_with_cookie(
                    saved_port, "POST", "/api/live/settings", cookie1,
                    body={"auto_speak": True}, csrf=pub1["csrf"],
                )[0], 200)
                # Revoke Phone-2 from Desk-1 (lookup id via /api/devices)
                st_dev, dev_doc = _call_with_cookie(saved_port, "GET", "/api/devices", cookie1)
                self.assertEqual(st_dev, 200)
                phone_id = next(d["id"] for d in dev_doc["devices"] if d["name"] == "Phone-2")
                self.assertEqual(_call_with_cookie(
                    saved_port, "POST", "/api/revoke", cookie1,
                    body={"id": phone_id}, csrf=pub1["csrf"],
                )[0], 200)

            # Server #3: Phone-2 stays dead, Desk-1 survives, then logout Desk-1
            with live.open_live_service(state, creds, port=saved_port, verify_dns=False) as srv3, _serve(srv3):
                self.assertEqual(_call_with_cookie(saved_port, "GET", "/api/session", cookie2)[0], 401)
                self.assertEqual(_call_with_cookie(saved_port, "GET", "/api/session", cookie1)[0], 200)
                self.assertEqual(_call_with_cookie(
                    saved_port, "POST", "/api/logout", cookie1,
                    body={}, csrf=pub1["csrf"],
                )[0], 200)

            # Server #4: Desk-1 stays dead after logout; login again then rotate password
            with live.open_live_service(state, creds, port=saved_port, verify_dns=False) as srv4, _serve(srv4):
                self.assertEqual(_call_with_cookie(saved_port, "GET", "/api/session", cookie1)[0], 401)
                st3, set_c3, _ = _login_raw(saved_port, pw1, "Desk-3")
                self.assertEqual(st3, 200)
                cookie3 = set_c3.split(";", 1)[0]

            # Rotate password on disk
            (creds / "password").write_text(pw2, encoding="utf-8")
            (creds / "password").chmod(0o600)

            # Server #5: cookie3 must be invalidated on startup due to password rotation
            with live.open_live_service(state, creds, port=saved_port, verify_dns=False) as srv5, _serve(srv5):
                self.assertEqual(_call_with_cookie(saved_port, "GET", "/api/session", cookie3)[0], 401)

"""Unit tests for amadeus.web_live_providers and amadeus.web_pc_bridge."""
from base64 import b64encode
import json
from pathlib import Path
import tempfile
from threading import Event, Thread
import time
import unittest
from uuid import uuid4

from amadeus import (
    web_live_preview as live_preview,
    web_live_providers as providers,
    web_pc_bridge as pc_bridge,
    web_voice,
)


class LiveProvidersUnitTests(unittest.TestCase):
    def test_ssrf_url_validator(self):
        self.assertEqual(
            providers.validate_remote_base_url("https://api.deepseek.com/v1/"),
            "https://api.deepseek.com/v1",
        )
        for bad in (
            "http://api.openai.com/v1",
            "https://127.0.0.1:8080/v1",
            "https://localhost/v1",
            "https://10.0.0.1/v1",
            "https://192.168.1.1/v1",
            "https://169.254.169.254/latest",
            "https://user:pass@api.openai.com/v1",
            "https://api.openai.com/v1?x=1",
            "https://mybox.local/v1",
        ):
            with self.assertRaises(ValueError, msg=bad):
                providers.validate_remote_base_url(bad)

    def test_settings_store_write_only_keys_and_masking(self):
        with tempfile.TemporaryDirectory(prefix="amadeus-set-") as tmp:
            p = Path(tmp) / "live_settings.json"
            s = providers.LiveSettingsStore(p)
            v0 = s.public_view()
            self.assertTrue(v0["auto_speak"])
            self.assertEqual(v0["llm"]["provider"], "server_default")
            self.assertFalse(v0["llm"]["has_key"])

            s.update({
                "auto_speak": False,
                "llm": {
                    "provider": "deepseek",
                    "base_url": "https://api.deepseek.com/v1",
                    "model": "deepseek-chat",
                    "api_key": "sk-secret-key-9876",
                },
            })
            view = s.public_view()
            self.assertFalse(view["auto_speak"])
            self.assertTrue(view["llm"]["has_key"])
            self.assertEqual(view["llm"]["key_hint"], "••••9876")
            self.assertNotIn("sk-secret-key-9876", json.dumps(view))

            # Updating model with empty api_key keeps existing key
            s.update({"llm": {"provider": "deepseek", "model": "deepseek-reasoner"}})
            self.assertEqual(s.get()["llm"]["api_key"], "sk-secret-key-9876")

            # Reloading from disk preserves state
            s2 = providers.LiveSettingsStore(p)
            self.assertEqual(s2.get()["llm"]["model"], "deepseek-reasoner")
            self.assertEqual(s2.get()["llm"]["api_key"], "sk-secret-key-9876")

            # Explicit clear_key removes it
            s2.update({"llm": {"provider": "deepseek", "clear_key": True}})
            self.assertFalse(s2.public_view()["llm"]["has_key"])

    def test_openai_chat_tts_and_asr_adapters(self):
        ev = Event()

        def chat_tx(url, method, headers, body, guard):
            self.assertTrue(url.endswith("/chat/completions"))
            raw = json.dumps({
                "choices": [{"message": {"content": "```json\n{\"ja\":\"テストよ。\",\"zh\":\"是测试。\",\"face\":\"shy\"}\n```"}}]
            }, ensure_ascii=False).encode("utf-8")
            return 200, "application/json", raw

        ans, face = providers.call_openai_chat(
            "https://api.deepseek.com/v1", "deepseek-chat", "sk-test-1234",
            [{"role": "user", "content": "hi"}], ev, transport=chat_tx,
        )
        self.assertEqual(ans, "テストよ。｜是测试。")
        self.assertEqual(face, "shy")

        sample_wav = web_voice.MockVoiceBackend(delay=0).synthesize("テスト。", ev)

        def tts_tx(url, method, headers, body, guard):
            self.assertTrue(url.endswith("/audio/speech"))
            return 200, "audio/wav", sample_wav

        out_wav = providers.call_openai_tts(
            "https://api.openai.com/v1", "gpt-4o-mini-tts", "alloy", "sk-test-1234",
            "テスト。", ev, transport=tts_tx,
        )
        self.assertTrue(out_wav.startswith(b"RIFF"))

        pcm16 = b"\x01\x00\x02\x00" * 1600

        def asr_tx(url, method, headers, body, guard):
            self.assertTrue(url.endswith("/audio/transcriptions"))
            self.assertIn("multipart/form-data", headers["Content-Type"])
            self.assertIn(b"RIFF", body)
            return 200, "application/json", json.dumps({"text": "你好世界"}, ensure_ascii=False).encode("utf-8")

        text = providers.call_openai_asr(
            "https://api.openai.com/v1", "whisper-1", "sk-test-1234", pcm16, ev,
            language="zh", transport=asr_tx,
        )
        self.assertEqual(text, "你好世界")

        def dash_asr_tx(url, method, headers, body, guard):
            doc = json.loads(body.decode("utf-8"))
            self.assertEqual(doc["model"], "qwen3-asr-flash")
            return 200, "application/json", json.dumps({"choices": [{"message": {"content": "こんにちは"}}]}).encode("utf-8")

        ja_text = providers.call_dashscope_asr(
            "https://dashscope.aliyuncs.com/compatible-mode/v1", "qwen3-asr-flash", "sk-test-1234",
            pcm16, ev, language="ja", transport=dash_asr_tx,
        )
        self.assertEqual(ja_text, "こんにちは")

    def test_pc_bridge_hub_llm_tts_asr_and_expiry(self):
        now = [100.0]
        hub = pc_bridge.PCBridgeHub(clock=lambda: now[0], ttl=8.0)
        self.assertFalse(hub.catalog()["online"])

        inst = uuid4().hex
        base_pkt = {
            "version": 1,
            "instance": inst,
            "seq": 1,
            "node_name": "Desk-PC",
            "llm_models": ["gemma4:12b-it-q4_K_M"],
            "tts_voices": ["F1", "kurisu"],
            "asr_models": ["sensevoice-int8"],
            "active": None,
            "finish": None,
            "pull": True,
        }
        hub.exchange(base_pkt)
        cat = hub.catalog()
        self.assertTrue(cat["online"])
        self.assertEqual(cat["llm_models"], ["gemma4:12b-it-q4_K_M"])

        # Dispatch LLM job & fulfill from worker poll
        outcome = {}
        ev = Event()
        t = Thread(target=lambda: outcome.setdefault("llm", hub.run_llm("gemma4:12b-it-q4_K_M", [{"role": "user", "content": "hi"}], ev)))
        t.start()
        time.sleep(0.05)
        poll = hub.exchange({**base_pkt, "seq": 2})
        self.assertEqual(poll["job"]["kind"], "llm")
        hub.exchange({
            **base_pkt, "seq": 3, "pull": False,
            "active": {"id": poll["job"]["id"], "claim": poll["job"]["claim"]},
            "finish": {"result": {"ja": "はい。", "zh": "是的。", "face": "smile"}},
        })
        t.join(timeout=2.0)
        self.assertEqual(outcome["llm"], ("はい。｜是的。", "smile"))

        # Dispatch TTS job
        sample_wav = web_voice.MockVoiceBackend(delay=0).synthesize("テスト。", ev)
        t2 = Thread(target=lambda: outcome.setdefault("tts", hub.run_tts("F1", "テスト。", ev)))
        t2.start()
        time.sleep(0.05)
        poll2 = hub.exchange({**base_pkt, "seq": 4})
        self.assertEqual(poll2["job"]["kind"], "tts")
        hub.exchange({
            **base_pkt, "seq": 5, "pull": False,
            "active": {"id": poll2["job"]["id"], "claim": poll2["job"]["claim"]},
            "finish": {"result": {"wav_b64": b64encode(sample_wav).decode("ascii")}},
        })
        t2.join(timeout=2.0)
        self.assertTrue(outcome["tts"].startswith(b"RIFF"))

        # Dispatch ASR job
        t3 = Thread(target=lambda: outcome.setdefault("asr", hub.run_asr(b"\x01\x00" * 1600, "auto", ev)))
        t3.start()
        time.sleep(0.05)
        poll3 = hub.exchange({**base_pkt, "seq": 6})
        self.assertEqual(poll3["job"]["kind"], "asr")
        hub.exchange({
            **base_pkt, "seq": 7, "pull": False,
            "active": {"id": poll3["job"]["id"], "claim": poll3["job"]["claim"]},
            "finish": {"result": {"text": "电脑识别完成"}},
        })
        t3.join(timeout=2.0)
        self.assertEqual(outcome["asr"], "电脑识别完成")

        # Heartbeat timeout marks PC offline
        now[0] += 10.0
        self.assertFalse(hub.catalog()["online"])

    def test_cmd_launchers_are_pure_ascii_crlf(self):
        repo_root = Path(__file__).resolve().parent.parent
        for name in ("Amadeus-PC-Bridge.cmd", "Amadeus-Live-Preview.cmd"):
            raw = (repo_root / name).read_bytes()
            self.assertTrue(raw.endswith(b"\r\n"), f"{name} must end with CRLF")
            self.assertTrue(all(b < 128 for b in raw), f"{name} must be pure ASCII")
            self.assertNotIn(b"\n", raw.replace(b"\r\n", b""), f"{name} must not contain bare LF")
            self.assertNotIn(b"chcp", raw.lower(), f"{name} must not change codepage mid-script")

    def test_pc_bridge_cli_config_resolution(self):
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory(prefix="amadeus-ca-") as tmp:
            ca = Path(tmp) / "test-ca.crt"
            ca.write_text("DUMMY", encoding="utf-8")
            cfg_path = Path(tmp) / "pc-bridge.json"
            good_tok = "t" * 28

            # Interactive prompts, trailing slash strip, quoted CA drag-and-drop path (decline save)
            inputs = iter(["https://example.test:18443/", f'  "{ca}"  ', "n"])
            args = SimpleNamespace(server="", token_env="AMADEUS_PC_BRIDGE_TOKEN", ca=None, interactive=True)
            srv, tok, ca_out = pc_bridge._resolve_cli_config(
                args, input_fn=lambda _p: next(inputs), secret_fn=lambda _p: good_tok, env={}, config_path=cfg_path,
            )
            self.assertEqual(srv, "https://example.test:18443")
            self.assertEqual(tok, good_tok)
            self.assertEqual(ca_out, str(ca))
            self.assertFalse(cfg_path.exists())

            # Env vars & CLI args skip prompts completely
            args_env = SimpleNamespace(server="", token_env="AMADEUS_PC_BRIDGE_TOKEN", ca=str(ca), interactive=True)
            def _fail(_p):
                raise AssertionError("should not prompt when env/args supplied")
            srv2, tok2, ca2 = pc_bridge._resolve_cli_config(
                args_env,
                input_fn=_fail,
                secret_fn=_fail,
                env={"AMADEUS_PC_BRIDGE_SERVER": "https://env.example:18443/", "AMADEUS_PC_BRIDGE_TOKEN": good_tok},
                config_path=cfg_path,
            )
            self.assertEqual((srv2, tok2, ca2), ("https://env.example:18443", good_tok, str(ca)))

            # Reject non-HTTPS server, short token, missing CA
            with self.assertRaises(SystemExit):
                pc_bridge._resolve_cli_config(
                    SimpleNamespace(server="http://example.test", token_env="T", ca=None, interactive=False),
                    env={"T": good_tok}, config_path=cfg_path,
                )
            with self.assertRaises(SystemExit):
                pc_bridge._resolve_cli_config(
                    SimpleNamespace(server="https://example.test", token_env="T", ca=None, interactive=False),
                    env={"T": "short"}, config_path=cfg_path,
                )
            with self.assertRaises(SystemExit):
                pc_bridge._resolve_cli_config(
                    SimpleNamespace(server="https://example.test", token_env="T", ca=str(Path(tmp) / "missing.crt"), interactive=False),
                    env={"T": good_tok}, config_path=cfg_path,
                )

    def test_pc_bridge_saved_config_dpapi_roundtrip_and_clear(self):
        import os
        from types import SimpleNamespace

        with tempfile.TemporaryDirectory(prefix="amadeus-bcfg-") as tmp:
            ca = Path(tmp) / "test-ca.crt"
            ca.write_text("DUMMY", encoding="utf-8")
            cfg_path = Path(tmp) / "pc-bridge.json"
            tok1 = "alpha-bridge-secret-token-1234567890"
            tok2 = "bravo-bridge-secret-token-0987654321"

            # Interactive save (pressing Enter accepts default [Y/n])
            inputs = iter(["https://example.test:18443", str(ca), ""])
            args = SimpleNamespace(server="", token_env="AMADEUS_PC_BRIDGE_TOKEN", ca=None, interactive=True)
            srv, tok, ca_out = pc_bridge._resolve_cli_config(
                args, input_fn=lambda _p: next(inputs), secret_fn=lambda _p: tok1, env={}, config_path=cfg_path,
            )
            self.assertEqual((srv, tok, ca_out), ("https://example.test:18443", tok1, str(ca)))
            self.assertTrue(cfg_path.is_file())
            raw_text = cfg_path.read_text("utf-8")
            if os.name == "nt":
                self.assertIn("token_dpapi_b64", raw_text)
                self.assertNotIn(tok1, raw_text)

            # Second launch loads saved config with zero prompts
            def _no_prompt(_p):
                raise AssertionError("saved config should eliminate prompts")
            srv2, tok2_loaded, ca2 = pc_bridge._resolve_cli_config(
                args, input_fn=_no_prompt, secret_fn=_no_prompt, env={}, config_path=cfg_path,
            )
            self.assertEqual((srv2, tok2_loaded, ca2), ("https://example.test:18443", tok1, str(ca)))

            # --reconfigure ignores saved config and overwrites it
            re_inputs = iter(["https://new.example:18443", str(ca), "y"])
            re_args = SimpleNamespace(
                server="", token_env="AMADEUS_PC_BRIDGE_TOKEN", ca=None, interactive=True, reconfigure=True,
            )
            srv3, tok3, ca3 = pc_bridge._resolve_cli_config(
                re_args, input_fn=lambda _p: next(re_inputs), secret_fn=lambda _p: tok2, env={}, config_path=cfg_path,
            )
            self.assertEqual((srv3, tok3, ca3), ("https://new.example:18443", tok2, str(ca)))
            self.assertEqual(pc_bridge._load_bridge_config(cfg_path)["token"], tok2)

            # Clear removes file cleanly
            self.assertTrue(pc_bridge._clear_bridge_config(cfg_path))
            self.assertFalse(cfg_path.exists())
            self.assertFalse(pc_bridge._clear_bridge_config(cfg_path))

    def test_preview_password_resolution(self):
        from types import SimpleNamespace

        pw = "p" * 16
        # From env var without prompting
        got = live_preview._resolve_preview_password(
            SimpleNamespace(interactive=True),
            secret_fn=lambda _p: (_ for _ in ()).throw(AssertionError("should not prompt")),
            env={"AMADEUS_PREVIEW_PASSWORD": pw},
        )
        self.assertEqual(got, pw)

        # From interactive prompt
        got2 = live_preview._resolve_preview_password(
            SimpleNamespace(interactive=True),
            secret_fn=lambda _p: pw,
            env={},
        )
        self.assertEqual(got2, pw)

        # Reject too-short password
        with self.assertRaises(SystemExit):
            live_preview._resolve_preview_password(
                SimpleNamespace(interactive=True),
                secret_fn=lambda _p: "short",
                env={},
            )

    def test_split_kurisu_chunks_and_executor_generate(self):
        short = "こんにちは、テストよ。"
        self.assertEqual(pc_bridge._split_kurisu_chunks(short, 88), [short])

        long_ja = "あいうえお、" * 20  # 120 chars
        chunks = pc_bridge._split_kurisu_chunks(long_ja, 88)
        self.assertGreaterEqual(len(chunks), 2)
        self.assertTrue(all(1 <= len(c) <= 90 for c in chunks))
        self.assertEqual("".join(chunks), long_ja.strip())

        class FakeKurisu:
            rate = 24000
            def __init__(self):
                self.calls = []
            def generate(self, text, cancel_event):
                self.calls.append(text)
                return [0.1, -0.1, 0.2, -0.2] * 600

        fake = FakeKurisu()
        ex = pc_bridge.LocalPCExecutor()
        ex._tts_cache["kurisu"] = fake
        wav = ex.run_tts("kurisu", long_ja, Event())
        self.assertEqual(len(fake.calls), len(chunks))
        self.assertEqual(fake.calls, chunks)
        self.assertTrue(wav.startswith(b"RIFF"))
        self.assertGreater(len(wav), 44)

    def test_local_executor_catalog_cache(self):
        now = [10.0]
        calls = {"llm": 0}
        ex = pc_bridge.LocalPCExecutor(catalog_ttl=10.0, clock=lambda: now[0])
        ex.discover_llm = lambda: (calls.__setitem__("llm", calls["llm"] + 1) or ["m1"])
        ex.discover_tts = lambda: ["kurisu"]
        ex.discover_asr = lambda: ["sensevoice-int8"]

        c1 = ex.catalog("Node-A")
        c2 = ex.catalog("Node-B")
        self.assertEqual(calls["llm"], 1)
        self.assertEqual(c1["node_name"], "Node-A")
        self.assertEqual(c2["node_name"], "Node-B")

        now[0] += 11.0
        ex.catalog("Node-B")
        self.assertEqual(calls["llm"], 2)

        ex.catalog("Node-B", refresh=True)
        self.assertEqual(calls["llm"], 3)

    def test_vision_capability_detection_and_multimodal_payloads(self):
        # Model name heuristics
        for ok in ("qwen3-vl-flash", "qwen-vl-max", "qwen3.5:4b", "gpt-4o-mini", "gpt-4o", "glm-4v-flash", "gemma4:12b-it-q4_K_M", "llava:7b"):
            self.assertTrue(providers.model_supports_vision(ok), ok)
        for bad in ("qwen-flash", "deepseek-chat", "qwen3-embedding:0.6b", "gpt-4o-mini-tts", "whisper-1", ""):
            self.assertFalse(providers.model_supports_vision(bad), bad)

        # Resolution with settings override and PC catalog
        self.assertFalse(providers.resolve_llm_vision({"llm": {"provider": "server_default", "vision": "auto"}}, "qwen-flash"))
        self.assertTrue(providers.resolve_llm_vision({"llm": {"provider": "custom", "model": "my-model", "vision": "on"}}, "qwen-flash"))
        self.assertFalse(providers.resolve_llm_vision({"llm": {"provider": "openai", "model": "gpt-4o", "vision": "off"}}, "qwen-flash"))
        self.assertTrue(providers.resolve_llm_vision(
            {"llm": {"provider": "pc_local", "model": "custom-vl:latest", "vision": "auto"}},
            "qwen-flash",
            pc_catalog={"online": True, "llm_models": ["custom-vl:latest"], "llm_vision_models": ["custom-vl:latest"]},
        ))
        self.assertFalse(providers.resolve_llm_vision(
            {"llm": {"provider": "pc_local", "model": "gemma4:12b-it-q4_K_M", "vision": "auto"}},
            "qwen-flash",
            pc_catalog={"online": False, "llm_models": [], "llm_vision_models": []},
        ))
        self.assertFalse(providers.resolve_llm_vision(
            {"llm": {"provider": "pc_local", "model": "gemma4:12b-it-q4_K_M", "vision": "auto"}},
            "qwen-flash",
            pc_catalog={"online": True, "bridge_vision_ready": False, "llm_models": ["gemma4:12b-it-q4_K_M"], "llm_vision_models": []},
        ))

        # OpenAI multimodal content array
        seen_body = {}
        def chat_tx(url, method, headers, body, guard):
            seen_body["doc"] = json.loads(body.decode("utf-8"))
            return 200, "application/json", json.dumps({
                "choices": [{"message": {"content": '{"ja":"見えるわ。","zh":"看到了。","face":"surprise"}'}}]
            }).encode("utf-8")

        providers.call_openai_chat(
            "https://api.openai.com/v1", "gpt-4o-mini", "sk-test-1234",
            [{"role": "user", "content": "这是什么？"}], Event(),
            image_b64="QUJD", transport=chat_tx,
        )
        content = seen_body["doc"]["messages"][-1]["content"]
        self.assertIsInstance(content, list)
        self.assertEqual(content[1]["type"], "image_url")
        self.assertEqual(content[1]["image_url"]["url"], "data:image/jpeg;base64,QUJD")

        # PC bridge embedding filter & vision models catalog
        ex = pc_bridge.LocalPCExecutor()
        ex._ollama_get = lambda route, timeout=1.5: {
            "models": [{"name": "qwen3-embedding:0.6b"}, {"name": "gemma4:12b-it-q4_K_M"}, {"name": "qwen3.5:4b"}]
        } if route == "/api/tags" else {"models": []}
        ex._ollama_post = lambda route, payload, timeout=2.0: {"capabilities": ["completion", "vision"]}
        cat = ex.catalog("Desk-PC", refresh=True)
        self.assertNotIn("qwen3-embedding:0.6b", cat["llm_models"])
        self.assertIn("gemma4:12b-it-q4_K_M", cat["llm_vision_models"])

        # PCBridgeHub propagates llm_vision_models and image_b64
        hub = pc_bridge.PCBridgeHub(clock=lambda: 10.0, ttl=8.0)
        inst = uuid4().hex
        pkt = {
            "version": 1, "instance": inst, "seq": 1, "node_name": "Desk-PC",
            "llm_models": ["gemma4:12b-it-q4_K_M"], "llm_vision_models": ["gemma4:12b-it-q4_K_M"],
            "tts_voices": [], "asr_models": [], "active": None, "finish": None, "pull": True,
        }
        hub.exchange(pkt)
        self.assertEqual(hub.catalog()["llm_vision_models"], ["gemma4:12b-it-q4_K_M"])
        self.assertTrue(hub.catalog()["bridge_vision_ready"])
        # Legacy bridge packet without llm_vision_models reports bridge_vision_ready=False
        legacy_pkt = {k: v for k, v in pkt.items() if k != "llm_vision_models"}
        hub.exchange({**legacy_pkt, "instance": uuid4().hex, "seq": 1})
        self.assertFalse(hub.catalog()["bridge_vision_ready"])
        hub.exchange({**pkt, "seq": 1, "instance": uuid4().hex})
        pkt["instance"] = hub._instance
        out = {}
        t = Thread(target=lambda: out.setdefault("r", hub.run_llm("gemma4:12b-it-q4_K_M", [{"role": "user", "content": "hi"}], Event(), image_b64="QUJD")))
        t.start()
        time.sleep(0.05)
        poll = hub.exchange({**pkt, "seq": 2})
        self.assertEqual(poll["job"]["payload"]["image_b64"], "QUJD")
        hub.exchange({
            **pkt, "seq": 3, "pull": False,
            "active": {"id": poll["job"]["id"], "claim": poll["job"]["claim"]},
            "finish": {"result": {"ja": "はい。", "zh": "是的。", "face": "smile"}},
        })
        t.join(timeout=2.0)
        self.assertEqual(out["r"], ("はい。｜是的。", "smile"))

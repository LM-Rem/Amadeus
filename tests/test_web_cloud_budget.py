"""Persistent attempt gate: temporary operator ledger, fake upstream, loopback only."""
from contextlib import closing
from datetime import datetime
import json
import multiprocessing as mp
import os
from pathlib import Path
import shutil
import sqlite3
import ssl
import subprocess
import sys
import tempfile
from threading import Event, Thread
import unittest
from unittest.mock import patch

from amadeus.web_cloud_budget import BudgetedTextBackend, BudgetedTTSBackend, RequestBudget
from amadeus.web_cloud_tts import CloudTTSBackend
from amadeus import web_api_preview
from amadeus.web_voice import MockVoiceBackend
from research.clients.web_host_smoke import Client, make_certificate, operation_id, waiting

_TEXT = dict(endpoint="https://text.example.invalid/v1/chat/completions", model="fixture",
             enabled=True, api_key="SYNTHETIC-DO-NOT-STORE", max_requests=20)
_TTS = dict(endpoint="https://speech.example.invalid/v1/audio/speech", model="fixture",
            voice="fixture", enabled=True, api_key="SYNTHETIC-DO-NOT-STORE", max_requests=20)


def compete(path, go, ready, result):
    ledger = RequestBudget(path)
    ready.put(True)
    if not go.wait(15):
        raise RuntimeError("barrier")
    n = 0
    for i in range(10):
        try:
            ledger.reserve(("text", "tts")[i % 2]); n += 1
        except ValueError as e:
            if str(e) != "budget_exhausted":
                raise
    result.put(n)


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.path = self.dir / "counter with #percent%.sqlite3"

    def ledger(self, daily=2, monthly=3):
        return RequestBudget.create(self.path, daily=daily, monthly=monthly)

    def test_never_creates_or_replaces_missing_existing_or_foreign_db(self):
        with self.assertRaises(ValueError):
            RequestBudget(self.path)
        self.assertFalse(self.path.exists())
        for d,m in ((True, 2), (0, 1), (4, 3), (1, 1_000_001)):
            with self.assertRaisesRegex(ValueError, "invalid_budget_limits"):
                self.ledger(d,m)
        self.assertFalse(self.path.exists())
        with closing(sqlite3.connect(self.path)) as db:
            db.execute("CREATE TABLE business (content TEXT)"); db.commit()
        before = self.path.read_bytes()
        with self.assertRaisesRegex(ValueError, "invalid_budget_ledger"):
            RequestBudget(self.path)
        with self.assertRaisesRegex(ValueError, "budget_create_failed"):
            self.ledger()
        self.assertEqual(self.path.read_bytes(), before)

    def test_cli_and_reopen_does_not_replenish(self):
        def cli(action, *args, ok=True):
            run = subprocess.run([sys.executable, "-B", "-m", "amadeus.web_cloud_budget",
                                  action, "--ledger", str(self.path), *args], capture_output=True,
                                 timeout=10, env={**os.environ, "PYTHONIOENCODING":"utf-8"})
            self.assertEqual(run.returncode, 0 if ok else 2, run.stderr)
            return json.loads(run.stdout) if ok else None
        self.assertEqual(cli("init", "--daily", "2", "--monthly", "3")["remaining"], 2)
        old = RequestBudget(self.path); old.reserve("text")
        new = RequestBudget(self.path); new.reserve("tts")
        self.assertEqual(cli("status")["remaining"], 0)
        with self.assertRaisesRegex(ValueError, "budget_exhausted"):
            old.reserve("text")
        cli("init", "--daily", "4", "--monthly", "8", ok=False)
        self.assertEqual(cli("status")["monthly_limit"], 3)
        self.path.unlink()
        with self.assertRaisesRegex(ValueError, "budget_unavailable"):
            old.reserve("text")
        self.assertFalse(self.path.exists())

    def test_midnight_shanghai_monthly_limit_and_clock_rollback(self):
        ledger = self.ledger(1, 2)
        def utc(s):
            return patch.object(ledger, "_now", return_value=datetime.fromisoformat(s + "+00:00"))
        with utc("2026-12-30T15:59:59"):
            ledger.reserve("text"); self.assertEqual(ledger.usage()["day"], "2026-12-30")
        with utc("2026-12-30T16:00:00"):
            ledger.reserve("tts")
            self.assertEqual(ledger.usage()["month_text"], 1)
            with self.assertRaisesRegex(ValueError, "budget_exhausted"):
                ledger.reserve("tts")
        with utc("2026-12-31T16:00:00"):
            self.assertEqual(ledger.usage()["month_tts"], 0)
            ledger.reserve("text")
        with utc("2026-12-31T15:59:59"), self.assertRaisesRegex(ValueError, "budget_clock_rollback"):
            ledger.reserve("text")

    def test_monthly_limit_holds_despite_new_daily_allowance(self):
        ledger = self.ledger(2, 2)
        for day in (1, 2):
            with patch.object(ledger, "_now", return_value=datetime.fromisoformat(f"2026-12-{day:02}T08:00:00+08:00")):
                ledger.reserve("text")
        with patch.object(ledger, "_now", return_value=datetime.fromisoformat("2026-12-03T08:00:00+08:00")):
            self.assertEqual(ledger.usage()["day_text"], 0)
            with self.assertRaisesRegex(ValueError, "budget_exhausted"):
                ledger.reserve("tts")

    def test_racing_processes_share_a_single_pool(self):
        ledger = self.ledger(11, 11)
        ctx = mp.get_context("spawn")
        go, ready, result = ctx.Event(), ctx.Queue(), ctx.Queue()
        procs = [ctx.Process(target=compete, args=(self.path, go, ready, result)) for _ in range(3)]
        for p in procs: p.start()
        try:
            for _ in procs: self.assertTrue(ready.get(timeout=15))
            go.set()
            counts = [result.get(timeout=15) for _ in procs]
        finally:
            go.set()
            for p in procs:
                p.join(5)
                if p.is_alive(): p.terminate(); p.join(5)
            ready.close(); result.close()
        self.assertTrue(all(p.exitcode == 0 for p in procs))
        self.assertEqual(sum(counts), 11)
        self.assertEqual(ledger.usage()["remaining"], 0)

    def test_provider_failure_spends_one_and_explicit_cancel_spends_none(self):
        ledger = self.ledger(1, 1)
        called = []
        def invalid(*args):
            called.append(True)
            return b"not a provider response"
        text = BudgetedTextBackend(budget=ledger, transport=invalid, **_TEXT)
        with self.assertRaises(TypeError):
            BudgetedTTSBackend(**_TTS)
        cancel = Event(); cancel.set()
        with self.assertRaisesRegex(ValueError, "cancelled"):
            text.generate("fixture", "SYNTHETIC-TEXT", cancel)
        cancel.clear()
        with self.assertRaisesRegex(ValueError, "generation_failed"):
            text.generate("fixture", "SYNTHETIC-TEXT", cancel)
        again = BudgetedTextBackend(budget=RequestBudget(self.path), transport=invalid, **_TEXT)
        with self.assertRaisesRegex(ValueError, "budget_exhausted"):
            again.generate("fixture", "SYNTHETIC-TEXT", cancel)
        self.assertEqual(called, [True])
        self.assertEqual(again.models(), ["fixture"])
        self.assertNotIn(b"SYNTHETIC", self.path.read_bytes())

    def test_wraps_provider_specific_subclass_and_refuses_double_binding(self):
        from amadeus.web_cloud_budget import wrap_text_backend, wrap_tts_backend
        from amadeus.web_cloud_text import CloudTextBackend

        class SyntheticJapaneseVoice(CloudTTSBackend):
            def synthesize(self, ja, cancel_event):
                return b"synthetic-audio-from-custom-implementation"
        budget = self.ledger()
        plain = SyntheticJapaneseVoice(**_TTS)
        guarded = wrap_tts_backend(plain, budget)
        self.assertIsInstance(guarded, CloudTTSBackend)
        self.assertEqual(guarded.synthesize("こんにちは。", Event()),
                         b"synthetic-audio-from-custom-implementation")
        text = wrap_text_backend(CloudTextBackend(**_TEXT), budget)
        self.assertIsInstance(text, CloudTextBackend)
        self.assertEqual(text.models(), ["fixture"])
        self.assertEqual(budget.usage()["day_tts"], 1)
        with self.assertRaisesRegex(ValueError, "invalid_budget_binding"):
            wrap_tts_backend(guarded, budget)
        with self.assertRaisesRegex(ValueError, "invalid_budget_binding"):
            wrap_text_backend(text, budget)
        with self.assertRaisesRegex(ValueError, "persistent_budget_required"):
            wrap_tts_backend(plain, None)

    def test_locked_ledger_fails_closed_without_entering_adapter(self):
        ledger = self.ledger()
        voice = BudgetedTTSBackend(budget=ledger, **_TTS)
        with closing(sqlite3.connect(self.path)) as other:
            other.execute("BEGIN EXCLUSIVE")
            with patch.object(CloudTTSBackend, "synthesize") as provider:
                self.assertFalse(voice.available())
                with self.assertRaisesRegex(ValueError, "budget_unavailable"):
                    voice.synthesize("こんにちは。", Event())
                provider.assert_not_called()
        self.assertEqual(ledger.usage()["remaining"], 2)

    def test_last_tts_segment_drains_through_browser_and_restart_stays_capped(self):
        openssl = shutil.which("openssl") or (r"D:\Code\Git\mingw64\bin\openssl.exe" if os.name == "nt" else None)
        if not openssl or not Path(openssl).is_file(): self.skipTest("local OpenSSL required")
        cert, key = make_certificate(openssl, self.dir)
        trust = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT); trust.load_verify_locations(cafile=str(cert))
        password = "private-synthetic-test-pw"
        ledger = self.ledger(2, 2)
        calls = []
        def text_wire(*args):
            calls.append("text")
            answer = json.dumps({"ja":"こんにちは。", "zh":"你好。"}, ensure_ascii=False)
            return json.dumps({"model":"fixture","choices":[{"finish_reason":"stop","message":{
                "role":"assistant","content":answer}}]}).encode()
        def fake_speech(_self, ja, cancel):
            calls.append("tts")
            return MockVoiceBackend(delay=0).synthesize(ja, cancel)
        from amadeus.web_cloud_budget import wrap_text_backend, wrap_tts_backend
        from amadeus.web_cloud_text import CloudTextBackend
        text = wrap_text_backend(CloudTextBackend(transport=text_wire, voice=True, **_TEXT), ledger)
        tts = wrap_tts_backend(CloudTTSBackend(**_TTS), ledger)
        with patch.object(CloudTTSBackend, "synthesize", fake_speech):
            with web_api_preview.make_server(self.dir/"api.sqlite3", password, cert, key,
                                             text_api=text, tts_api=tts) as server:
                thread = Thread(target=server.serve_forever, daemon=True); thread.start()
                try:
                    c = Client(server.server_port, trust); c.login(password, "合成预算客户端")
                    waiting(lambda: c.api("compute").get("models"), "no models")
                    op = operation_id()
                    c.api("compute/start", {"op_id":op, "model":"fixture", "text":"SYNTHETIC-TEXT"})
                    waiting(lambda: c.api("compute/status", {"op_id":op})["status"]=="done", "not saved")
                    msg = next(m for m in c.api("state")["messages"] if m["role"]=="assistant")
                    ticket = c.api("voice/start", {"message_id":msg["id"]})["ticket"]
                    req = {"ticket":ticket, "index":0}
                    waiting(lambda:c.api("voice/next",req)["status"]=="ready", "no audio")
                    self.assertEqual(c.api("voice")["backend"], "api")
                    c.api("voice/ack", req)
                    self.assertEqual(c.api("voice/next", {"ticket":ticket,"index":1})["status"], "done")
                    self.assertEqual(c.api("voice")["backend"], "off")
                    c.api("voice/start", {"message_id":msg["id"]}, status=409)
                finally:
                    server.shutdown(); thread.join(4)
        self.assertFalse(BudgetedTTSBackend(budget=RequestBudget(self.path), **_TTS).available())
        self.assertEqual(calls, ["text","tts"])
        self.assertNotIn(b"SYNTHETIC", self.path.read_bytes())

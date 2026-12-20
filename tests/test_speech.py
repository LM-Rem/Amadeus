from pathlib import Path
from threading import Event
import unittest
from unittest.mock import patch

from amadeus.__main__ import interact
from amadeus.core import Store
from amadeus.providers import Mock
from amadeus.playback import Speaker
from amadeus.speech import spoken, reading, JapaneseVoice


class Voice:
    rate = 44100

    def generate(self, text):
        return text


class SpeechTest(unittest.TestCase):
    def test_unavailable_style(self):
        with self.assertRaises(ValueError):
            JapaneseVoice("../unknown")

    def test_japanese_calendar(self):
        self.assertEqual(reading("面接は2026-12-19（土）です。"), "面接は2026年じゅうにがつ19日、どようびです。")
        self.assertEqual(reading("2027-01-04"), "2027年いちがつよっか")
        for text in ("2026-12-19（月）", "2027-02-29"):
            with self.assertRaises(ValueError):
                reading(text)

    def test_only_japanese(self):
        self.assertEqual(spoken("明日。｜明天。", "dual"), "明日。")
        for line, lang in (("未完成", "dual"), ("1｜2", "dual"), ("中文", "zh")):
            with self.assertRaises(ValueError):
                spoken(line, lang)

    def test_handoff_during_synthesis(self):
        started, release, done = Event(), Event(), Event()
        played, receipts = [], []

        class Slow(Voice):
            def generate(self, text):
                if text == "old":
                    started.set()
                    release.wait(3)
                return text

        def report(i, status):
            receipts.append((i, status))
            done.set()
        player = Speaker(report, Slow, lambda s, r, e: played.append(s))
        self.addCleanup(player.close)
        self.addCleanup(release.set)
        old = player.cancel()
        player.submit(old, 1, "old")
        player.submit(old, 2, "pending")
        self.assertTrue(started.wait(2))
        new = player.cancel()
        self.assertFalse(player.submit(old, 3, "late"))
        self.assertTrue(player.submit(new, 4, "new"))
        release.set()
        self.assertTrue(done.wait(2))
        self.assertEqual(played, ["new"])
        self.assertEqual(receipts, [(4, "drained")])

    def test_interrupt_playback(self):
        started, stopped = Event(), Event()
        receipts = []
        def sink(samples, rate, ticket):
            started.set()
            if ticket.wait(3):
                stopped.set()
        player = Speaker(lambda *r: receipts.append(r), Voice, sink)
        player.submit(player.cancel(), 1, "旧句")
        self.assertTrue(started.wait(2))
        player.close()
        self.assertTrue(stopped.is_set())
        self.assertFalse(receipts)

    def test_failed_output_has_no_success_receipt(self):
        done, receipts = Event(), []
        def fail(*args):
            raise OSError()
        def report(*args):
            receipts.append(args)
            done.set()
        faults = []
        player = Speaker(report, Voice, fail, on_failure=faults.append)
        self.addCleanup(player.close)
        ticket = player.cancel()
        player.submit(ticket, 1, "test")
        self.assertTrue(done.wait(2))
        self.assertEqual(receipts, [(1, "unavailable")])
        self.assertEqual(faults, [ticket])
        self.assertEqual(player.failure_receipts(ticket), frozenset())
        self.assertFalse(player.submit(ticket, 2, "no retry"))
        successor = player.cancel()
        self.assertIsNone(player.failure_receipts(ticket))
        self.assertIsNone(player.failure_receipts(successor))

    def test_selected_style_is_lazy(self):
        store = Store(":memory:")
        self.addCleanup(store.db.close)
        with patch("builtins.input", return_value="/quit"), patch("builtins.print"), \
             patch("amadeus.__main__.JapaneseVoice") as voice, patch("amadeus.__main__.Speaker") as player:
            interact(store, Mock(0), False, True, voice="F4")
            voice.assert_not_called()
            player.call_args.args[1]()
            voice.assert_called_once_with("F4")

    def test_transcript_cannot_send_or_execute(self):
        db = Store(":memory:")
        self.addCleanup(db.db.close)
        lines = ["/transcribe " + str(Path(__file__)), "/private", "你好", "/quit"]
        with patch("builtins.input", side_effect=lines), patch("builtins.print"), \
             patch("amadeus.__main__.Transcriber") as decoder, patch("amadeus.__main__.Speaker") as player:
            decoder.return_value.file.return_value = "/remember 测试 123"
            interact(db, Mock(0), False, True)
            decoder.return_value.file.assert_called_once()
            player.return_value.submit.assert_not_called()
        self.assertFalse(db.memory.versions("mock"))
        self.assertFalse(list(db.recent("mock")))

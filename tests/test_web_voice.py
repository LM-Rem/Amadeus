"""Synthetic waveform, sequencing, and F1 adapter tests; never open audio I/O."""
from array import array
from base64 import b64decode
import io
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
from unittest import TestCase
from unittest.mock import patch
import wave

from amadeus import web_voice as v
from amadeus.web_compute import MOCK_MODELS, MockComputeBackend


THREE = "紙の舟を作りました。青い旗を付けます。風の向きを見ます。｜我做了一只纸船。接着插上蓝旗。最后看看风的方向。"


def wait_for(condition, timeout=2.):
    end = monotonic() + timeout
    while monotonic() < end:
        result = condition()
        if result:
            return result
        sleep(.003)
    raise AssertionError("synthetic voice timed out")


def ready(ticket, index):
    def try_part():
        out = ticket.next(index)
        return out if out["status"] == "ready" else None
    return wait_for(try_part)


def decode(part):
    with wave.open(io.BytesIO(b64decode(part["wav"], validate=True)), "rb") as w:
        return w.getparams(), array("h", w.readframes(w.getnframes()))


class PrepareTests(TestCase):
    def test_part_alignment_and_original_punctuation(self):
        parts = v.prepare(THREE)
        self.assertEqual(len(parts), 3)
        self.assertEqual(parts[0], v.VoicePart("紙の舟を作りました。", "我做了一只纸船。"))
        self.assertEqual(parts[1].zh, "接着插上蓝旗。")
        self.assertEqual(parts[2].ja, "風の向きを見ます。")

    def test_nested_quotes_and_repeated_punctuation_dont_drift(self):
        parts = v.prepare("「何ですか？」と聞きました。次へ進みます！？｜“这是什么？”我问。接着往前走！？")
        self.assertEqual(len(parts), 2)
        self.assertIn("？」と", parts[0].ja)
        self.assertEqual(parts[1].zh, "接着往前走！？")

    def test_wrong_languages_numeric_disagreement_misalignment_and_limits(self):
        for text in (None, 42, "", "只说中文。", "これは日本語です。", "文字|中文", "英文｜English",
                     "これはひとつ。｜これはひとつ。", "あ。｜甲。乙。", "あ。\n｜甲。", "あ。｜甲。\x00",
                     "あ。｜甲。｜乙。", "「あ。｜甲。", "あ1。次2。｜甲2。乙1。",
                     # Matched overall digits but not within each Japanese/Chinese sentence group.
                     "あ12。次3。｜甲。乙12和3。",
                     "あ。" * (v.MAX_PARTS + 1) + "｜甲。" * (v.MAX_PARTS + 1),
                     "あ" * (v.MAX_PART_CHARS + 1) + "｜甲", "あ" * v.MAX_TEXT + "｜甲"):
            with self.subTest(text=str(text)[:50]), self.assertRaisesRegex(ValueError, "invalid_voice_text"):
                v.prepare(text)

    def test_explicit_bilingual_mock_compute_preserves_normal_default(self):
        for model in MOCK_MODELS:
            previous = MockComputeBackend(delay=0).generate(model, "合成输入", Event())
            self.assertIn("电脑合成预览", previous)
            with self.assertRaisesRegex(ValueError, "invalid_voice_text"):
                v.prepare(previous)
            tagged = MockComputeBackend(delay=0, voice=True).generate(model, "合成输入", Event())
            parts = v.prepare(tagged)
            self.assertEqual(len(parts), 3)
            self.assertIn(model, parts[0].ja)
            self.assertIn(model, parts[0].zh)


class VoiceTicketTests(TestCase):
    def test_first_ready_while_second_is_blocked_and_third_waits_for_ack(self):
        class Backend(v.MockVoiceBackend):
            def __init__(self):
                super().__init__(delay=0)
                self.second, self.third, self.release = Event(), Event(), Event()
            def synthesize(self, ja, cancel):
                if ja.startswith("青い"):
                    self.second.set()
                    self.release.wait(2.)
                elif ja.startswith("風"):
                    self.third.set()
                return super().synthesize(ja, cancel)
        b = Backend()
        ticket = v.VoiceTicket(b, v.prepare(THREE)).start()
        self.addCleanup(ticket.stop)
        self.addCleanup(b.release.set)
        self.assertTrue(b.second.wait(2))
        p = ticket.next(0)
        self.assertEqual(p["status"], "ready")
        self.assertEqual(p["zh"], "我做了一只纸船。")
        self.assertEqual(ticket.next(0), p)  # Lost HTTP read confirmation can retry safely.
        info, samples = decode(p)
        self.assertEqual(info[:3], (1, 2, 16000))
        self.assertAlmostEqual(len(samples)/16000, .52)
        self.assertEqual(max(map(abs, samples[:300])), 0)
        self.assertGreater(max(map(abs, samples)), 5000)
        b.release.set()
        wait_for(lambda: ticket._ready.get(1))
        self.assertFalse(b.third.wait(.05))
        with self.assertRaisesRegex(ValueError, "invalid_voice_index"):
            ticket.next(1)
        ticket.ack(0)
        ticket.ack(0)
        self.assertTrue(b.third.wait(2))
        with self.assertRaisesRegex(ValueError, "invalid_voice_index"):
            ticket.next(0)
        self.assertEqual(ready(ticket, 1)["ja"], "青い旗を付けます。")
        ticket.ack(1)
        self.assertEqual(ready(ticket, 2)["zh"], "最后看看风的方向。")
        ticket.ack(2)
        self.assertEqual(ticket.next(3), {"status": "done"})
        self.assertEqual(ticket._parts, ())
        self.assertEqual(ticket._ready, {})

    def test_late_block_is_dropped_and_previous_ready_audio_is_cleared(self):
        class Backend(v.MockVoiceBackend):
            def __init__(self):
                super().__init__(delay=0)
                self.began, self.release, self.native_done = Event(), Event(), Event()
            def synthesize(self, ja, cancel):
                if ja.startswith("青い"):
                    self.began.set()
                    self.release.wait(2.)
                    # Represents an ONNX graph already in flight that did not honour cancellation.
                    self.native_done.set()
                return super().synthesize(ja, Event())
        b = Backend()
        ticket = v.VoiceTicket(b, v.prepare(THREE)).start()
        self.addCleanup(ticket.stop)
        self.addCleanup(b.release.set)
        ready(ticket, 0)
        self.assertTrue(b.began.wait(2))
        ticket.stop()
        b.release.set()
        self.assertTrue(b.native_done.wait(2))
        ticket._worker.join(2)
        self.assertFalse(ticket._worker.is_alive())
        self.assertEqual(ticket._ready, {})
        for call in (ticket.start, lambda: ticket.next(0), lambda: ticket.ack(0)):
            with self.assertRaisesRegex(ValueError, "voice_cancelled"):
                call()

    def test_invalid_ack_never_skips_and_failed_backend_not_reported_as_done(self):
        class Backend(v.MockVoiceBackend):
            def synthesize(self, ja, cancel):
                return b"not a wav"
        ticket = v.VoiceTicket(Backend(), v.prepare(THREE)).start()
        self.addCleanup(ticket.stop)
        for index in (-1, True, -0.5, 1, 3, 4):
            with self.assertRaisesRegex(ValueError, "invalid_voice_index"):
                ticket.ack(index)
        with self.assertRaisesRegex(ValueError, "invalid_voice_index"):
            ticket.ack(0)
        ticket._worker.join(2)
        with self.assertRaisesRegex(ValueError, "voice_failed"):
            ticket.next(0)

    def test_no_private_native_exception_passed_to_next(self):
        class Backend(v.MockVoiceBackend):
            def synthesize(self, ja, cancel):
                raise RuntimeError("fixture-sensitive-native-message")
        ticket = v.VoiceTicket(Backend(), v.prepare(THREE)).start()
        self.addCleanup(ticket.stop)
        ticket._worker.join(2)
        with self.assertRaisesRegex(ValueError, "^voice_failed$"):
            ticket.next(0)

    def test_invalid_backend_wav_format_rejected(self):
        gt = v.MockVoiceBackend(delay=0).synthesize("こんにちは。", Event())
        for invalid in (gt[:3], gt[:-1], gt[:20] + b"\x03" + gt[21:],
                        gt[:22] + b"\x02" + gt[23:], gt[:36] + b"JUNK" + gt[40:]):
            with self.assertRaisesRegex(ValueError, "voice_failed"):
                v._checked_wav(invalid)


class F1AdapterTests(TestCase):
    def test_missing_assets_and_dependencies_do_not_load_engine(self):
        with TemporaryDirectory() as tmp, patch.object(v, "JapaneseVoice") as engine:
            backend = v.F1VoiceBackend(model_dir=tmp)
            with patch.object(v, "find_spec", return_value=object()):
                self.assertFalse(backend.available())
                with self.assertRaisesRegex(ValueError, "voice_unavailable"):
                    v.VoiceTicket(backend, v.prepare(THREE)).start()
                for name in v._MODEL_FILES:
                    p = Path(tmp) / name
                    p.parent.mkdir(exist_ok=True)
                    p.touch()
                self.assertTrue(backend.available())
                engine.assert_not_called()
            with patch.object(v, "find_spec", return_value=None):
                self.assertFalse(backend.available())
                engine.assert_not_called()

    def test_lazy_f1_pinned_constructor_and_handled_initialization_failure(self):
        with TemporaryDirectory() as tmp, patch.object(v, "JapaneseVoice", side_effect=OSError("native")) as engine:
            backend = v.F1VoiceBackend(model_dir=tmp)
            with patch.object(backend, "available", return_value=True):
                stop = Event()
                stop.set()
                with self.assertRaisesRegex(ValueError, "voice_cancelled"):
                    backend.synthesize("紙を折ります。", stop)
                engine.assert_not_called()
                with self.assertRaisesRegex(ValueError, "voice_unavailable"):
                    backend.synthesize("紙を折ります。", Event())
                engine.assert_called_once_with("F1", allow_cancel=True, model_dir=Path(tmp))

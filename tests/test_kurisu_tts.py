from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from amadeus.kurisu_tts import KurisuOrFixed, LocalKurisu
from amadeus.playback import Speaker, split_utterance
from amadeus.kurisu_voice_worker import REQUIRED, validate_model


class KurisuTests(unittest.TestCase):
    def test_opt_in_keeps_existing_launcher_exact(self):
        base = Path(__file__).resolve().parents[1]
        gemma = (base / "Amadeus-Gemma.cmd").read_text("ascii")
        ordinary = (base / "Amadeus-Live2D.cmd").read_text("ascii")
        new = (base / "Amadeus-Live2D-Kurisu.cmd").read_text("ascii")
        pilot = (base / "Amadeus-Live2D-KurisuPilot.cmd").read_text("ascii")
        model = "--model gemma4:12b-it-q4_K_M"
        self.assertEqual(pilot, gemma.replace(model, f"{model} --live2d --voice F1 --qwen-voice pilot"))
        self.assertNotIn("--qwen-voice", ordinary)
        self.assertEqual(new, gemma.replace(model, f"{model} --live2d --voice F1 --qwen-voice kurisu"))

    def test_cancel_terminates_only_owned_proc_and_never_delivers(self):
        v = LocalKurisu("kurisu")
        proc = v.process = Mock()
        proc.poll.return_value = None
        ticket = Event()
        ticket.set()
        self.assertIsNone(v._read(0, ticket))
        self.assertIsNone(v.process)
        proc.terminate.assert_called_once()
        proc.wait.assert_called_once()
        self.assertFalse(v.ready)

    def test_prefetch_prepares_without_playing_and_is_ticket_bound(self):
        ready, done = Event(), Event()
        spoken = []
        voice = SimpleNamespace(prime=lambda ticket: ready.set(),generate=lambda text:text,rate=24000)
        player = Speaker(lambda *a:done.set(),lambda:voice,lambda raw,*_:spoken.append(raw))
        try:
            old = player.ticket
            active = player.cancel()
            player.prepare_next(old)
            self.assertFalse(ready.wait(.1))
            player.prepare_next(active)
            self.assertTrue(ready.wait(2))
            self.assertFalse(spoken)
            self.assertTrue(player.submit(active,1,"短い文。"))
            self.assertTrue(done.wait(2))
            self.assertEqual(spoken,["短い文。"])
        finally:
            player.close()
        text="雨が止んで明るくなった。雲も少なくなっています。" * 4
        self.assertEqual("".join(split_utterance(text,40)),text)
        self.assertTrue(all(len(p)<=40 for p in split_utterance(text,40)))

    def test_runtime_fallback_once_preserves_rate_and_fixed_factory(self):
        notify = Mock()
        fixed = Mock(return_value=SimpleNamespace(rate=44100,generate=lambda _: ["F1"]))
        with patch("amadeus.kurisu_tts.LocalKurisu") as local:
            local.return_value.generate.side_effect = FileNotFoundError()
            v = KurisuOrFixed("amadeus",fixed,notify)
            self.assertEqual(v.generate_interruptible("あのね。", Event()), ["F1"])
            self.assertEqual(v.generate_interruptible("今日は。", Event()), ["F1"])
            notify.assert_called_once()
            fixed.assert_called_once()
            self.assertEqual(v.rate,44100)

    def test_manifest_cannot_whitelist_unknown_or_modified_components(self):
        with TemporaryDirectory() as tmp:
            p=Path(tmp)
            config={"tts_model_type":"custom_voice","talker_config":{"spk_id":{"kurisu":3000,
                                       "amadeus":3001,"phone":3002}}}
            manifest={}
            for n in REQUIRED:
                data=json.dumps(config).encode() if n=="config.json" else b"fixture"
                (p/n).write_bytes(data)
                manifest[n]=sha256(data).hexdigest()
            marker=p/"amadeus-runtime.json"
            marker.write_text(json.dumps({"profile":"ov-cpu-int4-int8-v1","sha256":manifest}),encoding="utf-8")
            validate_model(p)
            with self.assertRaisesRegex(ValueError, "file list"):
                validate_model(p, pilot=True)
            (p/"openvino_talker_model.bin").write_bytes(b"changed")
            with self.assertRaisesRegex(ValueError, "digest"):
                validate_model(p)
            manifest["../../arbitrary"]=manifest["config.json"]
            marker.write_text(json.dumps({"profile":"ov-cpu-int4-int8-v1","sha256":manifest}),encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "file list"):
                validate_model(p)

    def test_pilot_accepts_only_its_named_cpu_profile_and_speaker(self):
        with TemporaryDirectory() as tmp:
            p = Path(tmp)
            manifest = {}
            for name in REQUIRED:
                content = json.dumps({"tts_model_type": "custom_voice",
                                      "talker_config": {"spk_id": {"pilot": 3000}}}).encode() if name == "config.json" else b"fixture"
                (p / name).write_bytes(content)
                manifest[name] = sha256(content).hexdigest()
            (p / "amadeus-runtime.json").write_text(
                json.dumps({"profile": "ov-cpu-pilot-int8-v1", "sha256": manifest}), encoding="utf-8")
            validate_model(p, pilot=True)
            with self.assertRaisesRegex(ValueError, "file list"):
                validate_model(p)

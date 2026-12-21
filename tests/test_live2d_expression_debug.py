"""Debug-only expression controls and host/browser config; no real model or audio."""
from contextlib import closing
import http.client
from threading import Event
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from amadeus import avatar, desktop, local
from amadeus.model_debug import ExpressionDebug, ModelTrace, TracePanel


class DebugWindowTests(TestCase):
    def setUp(self):
        self.window = w = desktop.Window.__new__(desktop.Window)
        w.expression_debug = ExpressionDebug()
        w.avatar = Mock(expressions=True)
        w.avatar.expression_player.return_value = object()
        w.avatar.host.set_expression.return_value = 7
        w.avatar_model, w.avatar_preview = "auto", None
        w.avatar_expression_request = w.avatar_expression = None
        w.private = w.busy = w.stopped = w.bridge = w.voice_lab = w.qwen_voice = False
        w.recorder = None
        w.speaker = Mock()
        w.speaker.output_idle.return_value = True
        w.speaker.playing_index.return_value = None
        w.speaker.drained_for.return_value = frozenset()
        w.index = 2
        w.voiced = Mock(get=Mock(return_value=False))
        w.session = SimpleNamespace(provider=local.Ollama(local.GEMMA))
        w.action, w.stop_event, w.ticket = "send", Event(), Event()
        self.clock = self.enterContext(patch.object(desktop, "monotonic", return_value=100))

    def test_manual_works_muted_without_model_or_audio_and_expires(self):
        w = self.window
        w.preview_avatar_expression("smile")
        self.assertIn("smile #7", w.expression_debug.display())
        w.speaker.playing_index.assert_not_called()
        w.avatar.host.set_expression.assert_called_with("smile")
        self.clock.return_value = 103.9
        w.sync_avatar_preview()
        w.avatar.host.set_expression.assert_called_with("smile")
        self.clock.return_value = 104.0
        w.sync_avatar_preview()
        w.avatar.host.set_expression.assert_called_with("neutral")
        self.assertIsNone(w.avatar_preview)

    def test_manual_refuses_private_busy_missing_role_and_resets_on_replacement(self):
        w = self.window
        for gate in ("private", "busy"):
            with self.subTest(gate=gate), patch.object(w, gate, True):
                w.preview_avatar_expression("smile")
                w.avatar.host.set_expression.assert_not_called()
        w.preview_avatar_expression({"expression":"smile"})
        w.avatar.host.set_expression.assert_not_called()
        with patch.object(w.avatar.expression_player, "return_value", None):
            w.preview_avatar_expression("smile")
            self.assertIn("找不到", w.expression_debug.display())
            w.avatar.host.set_expression.assert_not_called()
        w.avatar.expression_player.return_value = object()
        w.preview_avatar_expression("shy")
        w.avatar.expression_player.return_value = object()
        w.sync_avatar_preview()
        w.avatar.host.set_expression.assert_called_with("neutral")

    def test_auto_note_distinguishes_waiting_for_voice_and_host_sent(self):
        w = self.window
        w.voiced.get.return_value = True
        w.avatar_expression_request = w.stop_event, w.ticket, w.avatar_expression_player()
        w.accept_avatar_expression(w.stop_event, "smile")
        self.assertIn("等待本轮日语朗读", w.expression_debug.display())
        w.sync_avatar_expression()
        w.avatar.host.set_expression.assert_not_called()
        w.speaker.playing_index.return_value = 0
        w.sync_avatar_expression()
        w.avatar.host.set_expression.assert_called_once_with("smile")
        self.assertIn("宿主已送出 smile #7", w.expression_debug.display())
        w.speaker.playing_index.return_value = None
        w.speaker.drained_for.return_value = frozenset({1, 2})
        self.clock.return_value = 101
        w.sync_avatar_expression()
        self.clock.return_value = 101.51
        w.sync_avatar_expression()
        self.assertIn("表情渐退", w.expression_debug.display())
        w.avatar.host.set_expression.assert_called_with("neutral", release=True)
        self.clock.return_value = 102
        w.sync_avatar_expression()
        self.assertIn("已归中", w.expression_debug.display())

    def test_brief_sentence_still_shows_and_long_gap_never_replays(self):
        w = self.window
        w.voiced.get.return_value = True
        w.avatar_expression_request = w.stop_event, w.ticket, w.avatar_expression_player()
        w.accept_avatar_expression(w.stop_event, "shy")
        w.speaker.drained_for.return_value = frozenset({1})
        w.sync_avatar_expression()  # A very short first output was already drained.
        w.avatar.host.set_expression.assert_called_once_with("shy")
        self.clock.return_value = 101.49
        w.sync_avatar_expression()
        self.assertIsNone(w.avatar_expression.releasing_until)
        self.clock.return_value = 101.51
        w.sync_avatar_expression()
        w.avatar.host.set_expression.assert_called_with("neutral", release=True)
        w.speaker.playing_index.return_value = 2
        self.clock.return_value = 102.0
        w.sync_avatar_expression()
        self.assertIsNone(w.avatar_expression)
        self.assertEqual(w.avatar.host.set_expression.call_count, 2)

    def test_short_final_block_does_not_hide_before_minimum_visible_hold(self):
        w = self.window
        w.index = 1
        w.voiced.get.return_value = True
        w.avatar_expression_request = w.stop_event, w.ticket, w.avatar_expression_player()
        w.accept_avatar_expression(w.stop_event, "smile")
        w.speaker.drained_for.return_value = frozenset({1})
        w.sync_avatar_expression()
        self.clock.return_value = 100.6
        w.sync_avatar_expression()
        w.avatar.host.set_expression.assert_called_once_with("smile")
        self.clock.return_value = 101.5
        w.sync_avatar_expression()
        w.avatar.host.set_expression.assert_called_with("neutral", release=True)

    def test_real_speaker_worker_holds_across_synthetic_tts_gap(self):
        from time import monotonic, sleep
        from amadeus.playback import Speaker

        second_synth = Event()
        release_synth = Event()
        first_sink, second_sink = Event(), Event()
        release_first, release_second = Event(), Event()

        class Voice:
            rate = 24000

            def generate(self, text):
                if text == "second":
                    second_synth.set()
                    if not release_synth.wait(4):
                        raise AssertionError("second synthesis fixture did not resume")
                    return [2]
                return [1]

        def sink(data, rate, stop):
            if data == [1]:
                first_sink.set()
                release_first.wait(4)
            else:
                second_sink.set()
                release_second.wait(4)

        w = self.window
        speaker = Speaker(lambda *_: None, factory=Voice, sink=sink)
        try:
            w.speaker = speaker
            w.ticket = speaker.cancel()
            w.voiced.get.return_value = True
            w.avatar_expression_request = w.stop_event, w.ticket, w.avatar_expression_player()
            self.assertTrue(speaker.submit(w.ticket, 1, "first"))
            self.assertTrue(speaker.submit(w.ticket, 2, "second"))
            w.accept_avatar_expression(w.stop_event, "shy")
            self.assertTrue(first_sink.wait(3))
            w.sync_avatar_expression()
            release_first.set()
            self.assertTrue(second_synth.wait(3))
            self.assertEqual(speaker.drained_for(w.ticket), frozenset({1}))
            self.assertIsNone(speaker.playing_index(w.ticket))
            self.clock.return_value = 100.9
            w.sync_avatar_expression()
            w.avatar.host.set_expression.assert_called_once_with("shy")
            release_synth.set()
            self.assertTrue(second_sink.wait(3))
            self.clock.return_value = 101.8
            w.sync_avatar_expression()
            w.avatar.host.set_expression.assert_called_once_with("shy")
            release_second.set()
            end = monotonic() + 3
            while 2 not in speaker.drained_for(w.ticket) and monotonic() < end:
                sleep(.01)
            self.assertIn(2, speaker.drained_for(w.ticket))
            w.sync_avatar_expression()
            self.clock.return_value = 102.31
            w.sync_avatar_expression()
            w.avatar.host.set_expression.assert_called_with("neutral", release=True)
        finally:
            for event in (release_first, release_second, release_synth):
                event.set()
            speaker.close()

    def test_auto_note_shows_voice_did_not_start(self):
        w = self.window
        w.voiced.get.return_value = True
        w.avatar_expression_request = w.stop_event, w.ticket, w.avatar_expression_player()
        w.accept_avatar_expression(w.stop_event, "smile")
        self.clock.return_value = 130
        w.sync_avatar_expression()
        self.assertIn("未观察到", w.expression_debug.display())
        self.assertNotIn("宿主已送出", w.expression_debug.display())


class HostDebugTests(TestCase):
    def test_debug_config_is_separate_and_uses_existing_readonly_revision(self):
        files = avatar.AvatarFiles({"runtime-config.js": b"fixture;"})
        files.expressions = True
        for enabled in (False, True):
            host = avatar.AvatarHost(files, expression_debug=enabled)
            try:
                with closing(http.client.HTTPConnection("127.0.0.1", host.server.server_port, timeout=2)) as conn:
                    def get(name):
                        conn.request("GET", f"/{host.token}/{name}")
                        response = conn.getresponse()
                        return response.status, response.read()
                    self.assertEqual(b"amadeusExpressionDebug" in get("runtime-config.js")[1], enabled)
                    self.assertEqual(host.set_expression("smile"), 1)
                    self.assertEqual(get("expression.json"), (200, b'[1,"smile"]'))
                    self.assertEqual(host.set_expression("smile"), 1)
                    self.assertEqual(host.set_expression("neutral", release=True), 2)
                    self.assertEqual(get("expression.json"), (200, b'[2,"neutral","release"]'))
                    self.assertEqual(host.set_expression("neutral", release=True), 2)
                    self.assertEqual(host.set_expression("neutral"), 3)
                    self.assertEqual(get("expression.json"), (200, b'[3,"neutral"]'))
                    self.assertEqual(host.set_expression("neutral", release=True), 3)
            finally:
                host.close()
        self.assertEqual(files["runtime-config.js"], b"fixture;")


class TraceControlsTests(TestCase):
    def test_real_tk_controls_dispatch_expression_motion_and_combo(self):
        try:
            root = desktop.tk.Tk()
        except desktop.tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(root.destroy)
        root.withdraw()
        clicked, abort, reset = Mock(), Mock(), Mock()
        panel = TracePanel(root, ModelTrace(), Mock(), expression=ExpressionDebug(),
                           preview=clicked, abort_preview=abort, reset=reset)
        panel.open()
        self.addCleanup(panel.close)
        panel.window.withdraw()
        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)
        buttons = {str(w["text"]):w for w in descendants(panel.window) if w.winfo_class() == "TButton"}
        face, motion = [w for w in descendants(panel.window) if w.winfo_class() == "TCombobox"]
        self.assertEqual(face["values"], ("neutral", *avatar.EXPRESSION_ASSETS))
        self.assertEqual(motion["values"], ("none", *avatar.MOTIONS))
        face.set("shy2")
        buttons["试播"].invoke()
        motion.set("random5")
        buttons["试播"].invoke()
        face.set("neutral")
        buttons["试播"].invoke()
        buttons["归中"].invoke()
        self.assertEqual([c.args for c in clicked.call_args_list],
                         [("shy2", "none"), ("shy2", "random5"), ("neutral", "random5"), ("neutral",)])
        buttons["清空本轮"].invoke()
        reset.assert_called_once()
        panel.close()
        abort.assert_called_once()

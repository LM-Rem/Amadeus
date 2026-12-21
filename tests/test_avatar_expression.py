"""Live2D expression checks with synthetic replies, software tickets, and loopback only."""
from contextlib import closing
import http.client
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock, patch

from amadeus import avatar, desktop, local
from amadeus.core import Refused
from amadeus.persona import LANG
from amadeus.session import Session


PLAIN = {"ja": "紙を折ってみよう。", "zh": "试试折纸吧。"}
PAIR = "紙を折ってみよう。｜试试折纸吧。"


class FakePackets:
    status = 200

    def __init__(self, content):
        self.content = content

    def close(self):
        pass

    def __iter__(self):
        raw = {"message": {"content": self.content}, "done": True}
        yield (json.dumps(raw) + "\n").encode()


class LocalExpressionTests(TestCase):
    def test_exact_optional_enum_keeps_the_existing_bilingual_gate(self):
        for value in ("smile", "surprise", "shy", "neutral", " Smile", "JOY",
                      {"file": "untrusted"}, ["smile"], True, None):
            raw = json.dumps({**PLAIN, "expression": value})
            expected = value if type(value) is str and value in avatar.EXPRESSIONS else "neutral"
            self.assertEqual(local._decode_reply(raw, ordinary_text=True, expression=True), (PAIR, expected))
            with self.assertRaises(Refused):
                local.decode_pair(raw, ordinary_text=True)
        self.assertEqual(local._decode_reply(json.dumps(PLAIN), expression=True), (PAIR, "neutral"))
        duplicate = json.dumps(PLAIN)[:-1] + ',"expression":"smile","expression":"shy"}'
        self.assertEqual(local._decode_reply(duplicate, expression=True), (PAIR, "neutral"))
        extra = json.dumps({**PLAIN, "path": "anything"})
        with self.assertRaises(Refused):
            local._decode_reply(extra, expression=True)
        repeated_text = json.dumps(PLAIN)[:-1] + ',"ja":"duplicate"}'
        with self.assertRaises(Refused):
            local._decode_reply(repeated_text, expression=True)
        with self.assertRaises(local.BilingualReplyRejected):
            local._decode_reply(json.dumps({**PLAIN, "ja": "not Japanese", "expression": "smile"}),
                                ordinary_text=True, expression=True)

    def test_motion_is_independent_and_optional(self):
        self.assertEqual(len(avatar.EXPRESSION_ASSETS), 10)
        self.assertEqual(len(avatar.MOTIONS), 15)
        for name in avatar.EXPRESSION_ASSETS:
            self.assertEqual(local._decode_reply(json.dumps({**PLAIN, "expression": name}),
                                                expression=True), (PAIR, name))
        for motion in avatar.MOTIONS:
            reply = json.dumps({**PLAIN, "motion": motion})
            self.assertEqual(local._decode_reply(reply, expression=True), (PAIR, ("neutral", motion)))
            with self.assertRaises(Refused):
                local.decode_pair(reply)
        for bad in ("none", "../shy.motion3.json", 2, {"id": "joy"}, ["joy"], None):
            self.assertEqual(local._decode_reply(json.dumps({**PLAIN, "expression": "joy", "motion": bad}),
                                                expression=True), (PAIR, "joy"))
        duplicate = json.dumps(PLAIN)[:-1] + ',"expression":"shy2","motion":"joy","motion":"anger"}'
        self.assertEqual(local._decode_reply(duplicate, expression=True), (PAIR, "shy2"))
        self.assertEqual(local._decode_reply(json.dumps({**PLAIN, "expression": ["bad"], "motion": "random5"}),
                                            expression=True), (PAIR, ("neutral", "random5")))

    def test_one_adapter_request_and_no_output_from_a_cancelled_or_unscoped_hint(self):
        model = local.Ollama(local.GEMMA)
        messages = [{"role": "system", "content": LANG["dual"]}, {"role": "user", "content": "纸"}]
        body = model.prepare_with_expression(messages)
        self.assertEqual(json.loads(body)["format"], local.EXPRESSION_PAIR)
        self.assertEqual(json.loads(model.prepare(messages))["format"], local.PAIR_SCHEMA)
        self.assertEqual(json.loads(local.Ollama().prepare_with_expression(messages))["format"], local.PAIR_SCHEMA)
        conn = Mock(sock=None)
        conn.getresponse.return_value = FakePackets(json.dumps({**PLAIN, "expression": "smile"}))
        stop = Event()
        text, hints = [], []
        with patch.object(local.http.client, "HTTPConnection", return_value=conn):
            model.stream_with_expression(body, text.append, hints.append, stop)
            conn.request.assert_called_once()
            self.assertEqual(text, [PAIR])
            self.assertEqual(hints, ["smile"])
            with self.assertRaises(Refused):
                model.stream(model.prepare(messages), text.append)
            stop.set()
            with self.assertRaises(KeyboardInterrupt):
                model.stream_with_expression(body, text.append, hints.append, stop)
            self.assertEqual(text, [PAIR])
            self.assertEqual(hints, ["smile"])
            self.assertEqual(conn.request.call_count, 2)
            conn.reset_mock()
            conn.getresponse.return_value = FakePackets(json.dumps({**PLAIN, "expression": "unknown"}))
            text.clear()
            hints.clear()
            model.stream_with_expression(body, text.append, hints.append, Event())
            conn.request.assert_called_once()
            self.assertEqual(text, [PAIR])
            self.assertEqual(hints, ["neutral"])

    def test_session_enqueues_only_an_accepted_turn_hint_and_never_persists_it(self):
        with TemporaryDirectory(prefix="amadeus-expression-fixture-") as directory:
            path = Path(directory) / "fixture.sqlite3"
            sessions = []
            requests = []
            def connect(*_args, **_options):
                conn = Mock(sock=None)
                def request(_verb, _path, body, _headers):
                    packet = json.loads(body)
                    requests.append(packet)
                    extra = {"expression": "surprise", "motion": "random5"} if packet["format"] == local.EXPRESSION_PAIR else {}
                    conn.getresponse.return_value = FakePackets(json.dumps({**PLAIN, **extra}))
                conn.request.side_effect = request
                return conn
            def collect(target):
                while True:
                    item = session.events.get(timeout=5)
                    if item == ("ready", target):
                        return
                    sessions.append(item)
            with patch.object(local.http.client, "HTTPConnection", side_effect=connect):
                session = Session(path, local.Ollama(local.GEMMA))
                try:
                    collect(None)
                    first = session.request("send", "看看桌上的那张普通白纸。", avatar_expression=True)
                    collect(first)
                    self.assertIn(("avatar_expression", (first, ("surprise", "random5"))), sessions)
                    self.assertIn(("line", PAIR), sessions)
                    sessions.clear()
                    second = session.request("send", "这是可以折叠的普通白纸。")
                    collect(second)
                    self.assertIn(("line", PAIR), sessions)
                    self.assertFalse(any(kind == "avatar_expression" for kind, _ in sessions))
                    sessions.clear()
                    collect(session.request("private"))
                    collect(session.request("send", "这是合成私密文本。", avatar_expression=True))
                    self.assertFalse(any(kind == "avatar_expression" for kind, _ in sessions))
                finally:
                    session.request("exit")
                    session.worker.join(5)
                self.assertFalse(session.worker.is_alive())
            self.assertEqual([p["format"] for p in requests], [local.EXPRESSION_PAIR, local.PAIR_SCHEMA])
            self.assertNotIn("surprise", json.dumps(requests[-1], ensure_ascii=False))
            self.assertNotIn(b"surprise", path.read_bytes())
            self.assertNotIn(b"random5", path.read_bytes())


class PlaybackExpressionTests(TestCase):
    def setUp(self):
        self.window = desktop.Window.__new__(desktop.Window)
        self.window.avatar_model = "auto"
        self.window.private = self.window.bridge = self.window.stopped = False
        self.window.qwen_voice = self.window.voice_lab = False
        self.window.voiced = Mock(get=Mock(return_value=True))
        self.window.session = SimpleNamespace(provider=local.Ollama(local.GEMMA))
        self.window.avatar = Mock(expressions=True, expression_player=Mock(return_value=object()))
        self.window.speaker = Mock(playing_index=Mock(return_value=None))
        self.window.ticket, self.window.stop_event = Event(), Event()
        self.window.action = "send"
        self.window.index = 2
        self.window.speaker.drained_for.return_value = frozenset()
        self.window.avatar_expression = None
        self.window.avatar_expression_request = (self.window.stop_event, self.window.ticket,
                                                 self.window.avatar_expression_player())
        self.clock = self.enterContext(patch.object(desktop, "monotonic", return_value=50))

    def test_queue_does_not_trigger_and_a_live_ticket_only_gets_one_pulse(self):
        self.window.accept_avatar_expression(self.window.stop_event, "smile")
        self.window.sync_avatar_expression()
        self.window.avatar.host.set_expression.assert_not_called()
        self.window.speaker.playing_index.return_value = 1
        self.window.sync_avatar_expression()
        self.window.avatar.host.set_expression.assert_called_once_with("smile")
        self.clock.return_value = 51.21
        self.window.speaker.playing_index.return_value = None
        self.window.speaker.drained_for.return_value = frozenset({1})
        self.window.sync_avatar_expression()
        self.window.avatar.host.set_expression.assert_called_once_with("smile")
        self.window.accept_avatar_expression(self.window.stop_event, "smile")
        self.window.speaker.playing_index.return_value = 2
        self.window.sync_avatar_expression()  # Subsequent PCM blocks never rearm the expression.
        self.window.ticket = Event()
        self.window.sync_avatar_expression()  # Manual retry/continuation has a new playback ticket.
        self.assertEqual([c.args for c in self.window.avatar.host.set_expression.call_args_list],
                         [("smile",), ("neutral",)])

    def test_motion_only_covers_short_reply_once_then_can_cancel(self):
        self.window.index = 1
        self.window.accept_avatar_expression(self.window.stop_event, ("neutral", "random2"))
        self.window.speaker.drained_for.return_value = frozenset({1})
        self.window.sync_avatar_expression()
        self.window.avatar.host.set_expression.assert_called_once_with("neutral", motion="random2")
        self.clock.return_value = 52
        self.window.sync_avatar_expression()
        self.window.avatar.host.set_expression.assert_called_once_with("neutral", motion="random2")
        self.clock.return_value = 53.2
        self.window.sync_avatar_expression()
        self.window.avatar.host.set_expression.assert_called_with("neutral", release=True)
        self.window.stop_event.set()
        self.window.sync_avatar_expression()
        self.window.avatar.host.set_expression.assert_called_with("neutral")
        self.assertIsNone(self.window.avatar_expression)

    def test_wrong_ticket_and_replaced_role_cannot_apply(self):
        self.window.speaker.playing_index.return_value = 1
        self.window.accept_avatar_expression(Event(), "shy")
        self.window.sync_avatar_expression()
        self.window.avatar.host.set_expression.assert_not_called()
        self.window.accept_avatar_expression(self.window.stop_event, "shy")
        self.window.avatar.expression_player.return_value = object()
        self.window.sync_avatar_expression()
        self.window.avatar.host.set_expression.assert_called_once_with("neutral")
        self.assertIsNone(self.window.avatar_expression)

    def test_stop_private_or_end_of_playback_clears_the_active_label(self):
        self.window.accept_avatar_expression(self.window.stop_event, "surprise")
        self.window.speaker.playing_index.return_value = 1
        self.window.sync_avatar_expression()
        self.window.speaker.playing_index.return_value = None
        self.window.speaker.drained_for.return_value = frozenset({1, 2})
        self.window.sync_avatar_expression()
        self.window.avatar.host.set_expression.assert_called_once_with("surprise")
        self.clock.return_value = 51.6
        self.window.sync_avatar_expression()
        self.window.avatar.host.set_expression.assert_called_with("neutral", release=True)
        self.window.stop_event.set()
        self.window.sync_avatar_expression()
        self.window.avatar.host.set_expression.assert_called_with("neutral")
        self.assertIsNone(self.window.avatar_expression)
        for boundary, value in (("private", True), ("stopped", True), ("avatar_model", "legacy"), ("bridge", True)):
            with self.subTest(boundary=boundary):
                with patch.object(self.window, boundary, value):
                    self.assertIsNone(self.window.avatar_expression_player())
        with patch.object(self.window.session, "provider", local.Ollama()):
            self.assertIsNone(self.window.avatar_expression_player())


class ExpressionRouteTests(TestCase):
    def get(self, host, endpoint):
        with closing(http.client.HTTPConnection("127.0.0.1", host.server.server_port, timeout=2)) as connection:
            connection.request("GET", f"/{host.token}/{endpoint}")
            response = connection.getresponse()
            raw = response.read()
            return response.status, json.loads(raw) if response.status == 200 else None

    def test_route_uses_only_supported_source_capability_and_never_changes_pose(self):
        old = avatar.AvatarHost({})
        self.addCleanup(old.close)
        self.assertEqual(self.get(old, "expression.json"), (404, None))
        files = avatar.AvatarFiles()
        files.expressions = True
        new = avatar.AvatarHost(files)
        self.addCleanup(new.close)
        self.assertEqual(self.get(new, "expression.json"), (200, [0, "neutral"]))
        new.set_expression("smile")
        new.set_expression("smile")
        self.assertEqual(self.get(new, "expression.json"), (200, [1, "smile"]))
        self.assertEqual(self.get(new, "pose.json"), (200, list(avatar.NEUTRAL)))
        new.set_expression({"expression": "surprise"})
        self.assertEqual(self.get(new, "expression.json"), (200, [2, "neutral"]))
        new.set_expression("shy")
        new.reset()
        self.assertEqual(self.get(new, "expression.json"), (200, [4, "neutral"]))
        new.set_expression("neutral_pose", motion="random1")
        self.assertEqual(self.get(new, "expression.json"), (200, [5, "neutral_pose", "play", "random1"]))
        new.set_expression("neutral", release=True)
        self.assertEqual(self.get(new, "expression.json"), (200, [6, "neutral", "release"]))
        new.reset()
        self.assertEqual(self.get(new, "expression.json"), (200, [7, "neutral"]))
        new.set_expression("joy", motion="../anything")
        self.assertEqual(self.get(new, "expression.json"), (200, [8, "joy"]))
        self.assertEqual(self.get(new, "pose.json"), (200, list(avatar.NEUTRAL)))

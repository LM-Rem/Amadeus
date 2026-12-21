"""Debug transport uses synthetic packets; no microphone, speaker or actual Ollama."""
import json
from pathlib import Path
import shlex
from tempfile import TemporaryDirectory
from threading import Event
import time
from unittest import TestCase
from unittest.mock import Mock, patch

from amadeus import desktop, local
from amadeus.core import Refused
from amadeus.model_debug import ModelTrace, TracePanel, EMPTY, NO_CALL, PARTIAL, RECEIVED
from amadeus.persona import LANG
from amadeus.session import Session


class FakePackets:
    status = 200

    def __init__(self, content):
        self.content = content

    def close(self):
        pass

    def __iter__(self):
        yield (json.dumps({"message":{"content":self.content},"done":True}) + "\n").encode()


MESSAGES = [{"role": "system", "content": "synthetic system\n" + LANG["dual"]},
            {"role": "user", "content": "尝试微笑一下。"}]
RAW = '{"ja":"少しだけね。","zh":"只笑一下哦。","expression":"smile"}'


class TraceTests(TestCase):
    def test_response_is_raw_and_single_request_even_when_the_bilingual_gate_rejects(self):
        trace = ModelTrace()
        model = local.Ollama(local.GEMMA, model_trace=trace)
        body = model.prepare_with_expression(MESSAGES)
        conn = Mock(sock=None)
        with patch.object(local.http.client, "HTTPConnection", return_value=conn):
            for raw in (RAW, '{ "broken": 1 }'):
                stop = Event()
                trace.arm(stop)
                conn.reset_mock()
                conn.getresponse.return_value = FakePackets(raw)
                if raw == RAW:
                    hints = []
                    model.stream_with_expression(body, Mock(), hints.append, stop)
                    self.assertEqual(hints, ["smile"])
                else:
                    with self.assertRaises(Refused):
                        model.stream_with_expression(body, Mock(), Mock(), stop)
                conn.request.assert_called_once_with("POST", "/api/chat", body, {"Content-Type":"application/json"})
                trace.finish(stop)
                self.assertEqual(trace.snapshot()[1:], (RECEIVED, body.decode(), raw))

    def test_disconnect_shows_partial_raw_without_relabeling_as_complete(self):
        class Partial(FakePackets):
            def __iter__(self):
                yield (json.dumps({"message":{"content":self.content}}) + "\n").encode()
        trace = ModelTrace()
        model = local.Ollama(local.GEMMA, model_trace=trace)
        stop = Event()
        trace.arm(stop)
        conn = Mock(sock=None)
        conn.getresponse.return_value = Partial('{"ja":')
        with patch.object(local.http.client, "HTTPConnection", return_value=conn), self.assertRaises(Refused):
            model.stream_with_expression(model.prepare_with_expression(MESSAGES), Mock(), Mock(), stop)
        trace.finish(stop)
        self.assertEqual(trace.snapshot()[1], PARTIAL)
        self.assertEqual(trace.snapshot()[3], '{"ja":')

    def test_new_round_clear_cancel_and_direct_answer_cannot_show_previous_raw(self):
        trace = ModelTrace()
        first, second, third = Event(), Event(), Event()
        trace.arm(first)
        self.assertTrue(trace.begin(first, b"first"))
        trace.arm(second)
        trace.receive(first, ["late"], True)
        trace.finish(second)
        self.assertEqual(trace.snapshot()[1:], (NO_CALL, None, None))
        trace.arm(third)
        self.assertTrue(trace.begin(third, b"third"))
        third.set()
        trace.clear()
        trace.receive(third, ["late"], True)
        trace.finish(third)
        self.assertEqual(trace.snapshot()[1:], (EMPTY, None, None))

    def test_private_session_does_not_send_or_keep_previous_trace(self):
        trace = ModelTrace()
        model = local.Ollama(local.GEMMA, model_trace=trace)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "test.sqlite3"
            conn = Mock(sock=None)
            conn.getresponse.return_value = FakePackets(RAW)
            with patch.object(local.http.client, "HTTPConnection", return_value=conn):
                session = Session(path, model, asr_root=None)
                def ready(stop):
                    while session.events.get(timeout=5) != ("ready", stop):
                        pass
                try:
                    ready(None)
                    ready(session.request("send", "尝试微笑一下。", avatar_expression=True))
                    self.assertEqual(trace.snapshot()[3], RAW)
                    ready(session.request("private"))
                    ready(session.request("send", "合成私密标记", avatar_expression=True))
                    self.assertEqual(trace.snapshot()[1:], (EMPTY, None, None))
                    conn.request.assert_called_once()
                finally:
                    session.request("exit")
                    session.worker.join(5)
            self.assertNotIn(b'"expression"', path.read_bytes())

    def test_debug_batch_selects_an_isolated_profile_and_rejects_phone(self):
        if desktop.os.name != "nt":
            self.skipTest("Windows source launcher")
        launcher = Path(__file__).resolve().parents[1] / "Amadeus-Live2D-Debug.cmd"
        command = next(line for line in launcher.read_text(encoding="utf-8").splitlines()
                       if line.lstrip().startswith('python -X'))
        args = shlex.split(command)[5:]
        service = Mock(port=11434)
        with TemporaryDirectory() as directory, patch.dict(desktop.os.environ, {"LOCALAPPDATA":directory}), \
             patch.object(desktop, "LocalOllama", return_value=service), patch.object(desktop.tk, "Tk"), \
             patch.object(desktop, "Session") as session, patch.object(desktop, "Window"):
            desktop.main(argv=args)
            path, provider = session.call_args.args
            self.assertEqual(path, Path(directory)/"Amadeus-Live2D-Debug"/"p1.sqlite3")
            self.assertIsInstance(provider.model_trace, ModelTrace)
            desktop.main(argv=args[:-1])
            path, provider = session.call_args.args
            self.assertEqual(path, Path(directory)/"Amadeus"/"p1.sqlite3")
            self.assertIsNone(provider.model_trace)
            self.assertEqual(service.start_for.call_count, 2)
            with self.assertRaises(SystemExit) as error:
                desktop.main(argv=args+["--phone"])
            self.assertEqual(error.exception.code, 2)
            self.assertEqual(service.start_for.call_count, 2)


class TracePanelTests(TestCase):
    def test_actual_tk_tabs_are_read_only_and_clear_immediately(self):
        try:
            root = desktop.tk.Tk()
        except desktop.tk.TclError as exc:
            self.skipTest(str(exc))
        self.addCleanup(root.destroy)
        root.withdraw()
        trace = ModelTrace()
        panel = TracePanel(root, trace, Mock())
        panel.open()
        self.addCleanup(panel.close)
        panel.window.withdraw()
        stop = Event()
        trace.arm(stop)
        trace.begin(stop, json.dumps({"messages": MESSAGES}, ensure_ascii=False).encode())
        trace.receive(stop, [RAW], True)
        until = time.monotonic() + 2
        while not panel.views[1].get("1.0", "end-1c") and time.monotonic() < until:
            root.update()
            time.sleep(.02)
        self.assertIn("synthetic system", panel.views[0].get("1.0", "end-1c"))
        self.assertEqual(panel.views[1].get("1.0", "end-1c"), RAW)
        self.assertEqual(str(panel.views[1]["state"]), "disabled")
        panel.clear()
        self.assertEqual([v.get("1.0", "end-1c") for v in panel.views], ["", ""])
        self.assertEqual(trace.snapshot()[1:], (EMPTY, None, None))

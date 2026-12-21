"""Safe document retry with simulated and real loopback transport, using synthetic files."""
import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
from threading import Event, Thread
from time import monotonic, sleep
from types import SimpleNamespace
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

from amadeus import desktop, document_panel
from amadeus.core import Refused
from amadeus.document_input import Document
from amadeus.document_qa import ask
from amadeus.local import GEMMA, LocalAttachmentUnreachable, Ollama
from tests.test_document_qa import GOOD, DOC, QUESTION, model_wire

MARKER = "SYNTHETIC_P7_DOC_RETRY"
TEXT = "\n".join(DOC.lines)


class RetryTransportTest(unittest.TestCase):
    def test_refused_connect_is_identified_before_request(self):
        with patch("amadeus.local.http.client.HTTPConnection") as connection:
            conn = connection.return_value
            conn.connect.side_effect = ConnectionRefusedError()
            with self.assertRaises(LocalAttachmentUnreachable):
                ask(Ollama(GEMMA), DOC, QUESTION, Event())
            connection.assert_called_once_with("127.0.0.1", 11434, timeout=120)
            conn.request.assert_not_called()
            conn.getresponse.assert_not_called()
            conn.close.assert_called_once()

    def test_errors_after_connect_do_not_open_retry(self):
        for phase in ("request", "getresponse"):
            with self.subTest(phase=phase), patch("amadeus.local.http.client.HTTPConnection") as connection:
                conn = connection.return_value
                getattr(conn, phase).side_effect = ConnectionRefusedError()
                with self.assertRaises(Refused) as exc:
                    ask(Ollama(GEMMA), DOC, QUESTION, Event())
                self.assertNotIsInstance(exc.exception, LocalAttachmentUnreachable)
                conn.connect.assert_called_once()
                conn.request.assert_called_once()
                conn.close.assert_called_once()

    def test_cancellation_during_connect_never_posts(self):
        for refused in (True, False):
            with self.subTest(refused=refused), patch("amadeus.local.http.client.HTTPConnection") as connection:
                stop = Event()
                conn = connection.return_value

                def connect():
                    stop.set()
                    if refused:
                        raise ConnectionRefusedError()

                conn.connect.side_effect = connect
                with self.assertRaises(KeyboardInterrupt):
                    ask(Ollama(GEMMA), DOC, QUESTION, stop)
                conn.request.assert_not_called()
                conn.close.assert_called_once()


@unittest.skipUnless(os.name == "nt", "Windows hidden Tk and fixed file selection")
class DocumentWindowFixture(unittest.TestCase):
    def setUp(self):
        temp = self.enterContext(TemporaryDirectory(prefix="p7-retry-test-"))
        self.raw_path = Path(temp) / (MARKER+".md")
        self.raw_path.write_text(TEXT, encoding="utf-8")
        self.root = tk.Tk()
        self.root.attributes("-alpha", 0)
        self.errors = []
        self.root.report_callback_exception = lambda _k, v, _tb: self.errors.append(v)
        self.session = SimpleNamespace(events=Queue(), request=Mock(return_value=Event()),
                                       motion=False, persona="synthetic", provider=Ollama(GEMMA))
        with patch.object(desktop, "attach_window_layout", return_value=None):
            self.ui = desktop.Window(self.root, self.session)
        self.addCleanup(self.ui.close)
        self.ui.handle("ready", None)
        self.read = self.enterContext(patch.object(document_panel, "read_document",
                                                  wraps=document_panel.read_document))
        self.enterContext(patch.object(self.ui.speaker, "submit", side_effect=AssertionError("audio not allowed")))

    def until(self, predicate):
        limit = monotonic() + 5
        while monotonic() < limit:
            self.root.update()
            if self.errors:
                raise self.errors.pop()
            if predicate():
                return
            sleep(.005)
        self.fail("document panel did not reach its expected state")

    def open_document(self):
        with patch.object(document_panel.filedialog, "askopenfilename", return_value=str(self.raw_path)):
            self.ui.document_btn.invoke()
        pane = self.ui.document_panel
        self.assertIsNotNone(pane)
        pane.win.attributes("-alpha", 0)
        self.until(lambda: pane.document is not None)
        return pane

class RetryWindowTest(DocumentWindowFixture):
    def setUp(self):
        super().setUp()
        self.connection = self.enterContext(patch("amadeus.local.http.client.HTTPConnection"))
        self.conn = self.connection.return_value
        self.conn.connect.side_effect = ConnectionRefusedError()
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("no real network")))

    def fail_connect(self, pane):
        pane.form.insert(0, QUESTION)
        pane.ask_btn.invoke()
        self.until(lambda: pane.job is None)
        self.assertEqual(pane.ask_btn["text"], "确认重试")
        self.assertEqual(pane.ask_btn["state"], "normal")

    def respond(self, body=GOOD):
        self.conn.connect.side_effect = None
        self.conn.getresponse.return_value.status = 200
        self.conn.getresponse.return_value.readline.side_effect = model_wire((json.dumps(body, ensure_ascii=False),))

    def test_explicit_retry_reuses_frozen_source_and_only_current_question(self):
        pane = self.open_document()
        preview = pane.preview.get("1.0", "end")
        self.connection.assert_not_called()
        self.fail_connect(pane)
        self.assertEqual(pane.preview.get("1.0", "end"), preview)
        self.assertEqual(pane.form.get(), QUESTION)
        self.assertFalse(pane.answer.get("1.0", "end").strip())
        self.conn.request.assert_not_called()
        self.raw_path.write_text("合成新稿改为 91 枚。", encoding="utf-8")
        self.respond()
        self.root.update()
        self.conn.request.assert_not_called()
        pane.form.delete(0, "end")
        pane.form.insert(0, "现在有几枚？")
        pane.ask_btn.invoke()
        self.until(lambda: pane.job is None)
        self.read.assert_called_once_with(str(self.raw_path))
        self.conn.request.assert_called_once()
        data = json.loads(json.loads(self.conn.request.call_args.args[2])["messages"][-1]["content"])
        self.assertEqual(data["question"], "现在有几枚？")
        self.assertIn("3: 实物为27枚绿色齿轮", data["source"])
        self.assertNotIn("91 枚", data["source"])
        self.assertNotIn(MARKER, data["source"])
        self.assertIn("第3行", pane.answer.get("1.0", "end"))
        self.assertEqual(pane.ask_btn["text"], "确认并在本机问")
        self.assertTrue(all(call.args[0] == "work_surface"
                            for call in self.session.request.call_args_list))
        self.assertNotIn("绿色齿轮", self.ui.log.get("1.0", "end"))

    def test_forged_citation_and_post_failure_clear_source(self):
        for mode in ("citation", "reply"):
            with self.subTest(mode=mode):
                pane = self.open_document()
                self.respond({**GOOD, "citations": [{"line": 3, "quote": "synthetic not in doc"}]})
                if mode == "reply":
                    self.conn.getresponse.side_effect = TimeoutError()
                pane.form.insert(0, QUESTION)
                pane.ask_btn.invoke()
                self.until(lambda: pane.job is None)
                self.assertIsNone(pane.document)
                self.assertEqual(pane.form.get(), "")
                self.assertFalse(pane.preview.get("1.0", "end").strip())
                self.assertFalse(pane.answer.get("1.0", "end").strip())
                self.assertEqual(pane.ask_btn["state"], "disabled")
                self.ui.close_document()

    def test_escape_private_close_and_replacement_withdraw_retry(self):
        for mode in ("escape", "private", "close", "replace"):
            with self.subTest(mode=mode):
                pane = self.open_document()
                self.fail_connect(pane)
                if mode == "replace":
                    self.raw_path.write_text("绝不复用旧正文。", encoding="utf-8")
                    with patch.object(document_panel.filedialog, "askopenfilename", return_value=str(self.raw_path)):
                        pane.choose_btn.invoke()
                    self.until(lambda: pane.job is None)
                    self.assertEqual(pane.document.lines, ("绝不复用旧正文。",))
                    self.assertEqual(pane.form.get(), "")
                    self.raw_path.write_text(TEXT, encoding="utf-8")
                    self.ui.close_document()
                else:
                    if mode == "escape":
                        self.ui.stop()
                    elif mode == "private":
                        self.ui.handle("private", True)
                        self.ui.handle("private", False)
                    else:
                        self.ui.close_document()
                    self.assertIsNone(self.ui.document_panel)
                    self.assertIsNone(pane.document)
                self.conn.request.assert_not_called()

    def test_late_failure_cannot_return_after_revoke(self):
        pane = self.open_document()
        entered, release, returned = Event(), Event(), Event()

        def blocked():
            entered.set()
            try:
                if not release.wait(3):
                    raise AssertionError("test did not release blocked connect")
                raise ConnectionRefusedError()
            finally:
                returned.set()

        self.conn.connect.side_effect = blocked
        pane.form.insert(0, QUESTION)
        pane.ask_btn.invoke()
        self.until(entered.is_set)
        self.ui.close_document()
        release.set()
        self.assertTrue(returned.wait(1))
        self.root.update()
        self.assertIsNone(self.ui.document_panel)
        self.assertIsNone(pane.document)
        self.conn.request.assert_not_called()


    def test_screenshot_keeps_one_submission_even_on_error(self):
        from amadeus import clipboard_image
        from research.personality.model_trial import panel
        with patch.object(clipboard_image, "read_png", return_value=panel(False)) as clip:
            self.ui.screenshot_btn.invoke()
            pane = self.ui.document_panel
            self.assertTrue(pane.screenshot)
            pane.win.attributes("-alpha", 0)
            self.until(lambda: pane.document is not None)
            pane.form.insert(0, QUESTION)
            with patch.object(document_panel, "ask_screenshot", side_effect=Refused("本机截图失败。")) as ask_image:
                pane.ask_btn.invoke()
                self.until(lambda: pane.job is None)
                pane.ask_btn.invoke()
                ask_image.assert_called_once()
            clip.assert_called_once()
        self.assertIsNone(pane.document)
        self.assertIsNone(pane.preview_photo)
        self.assertEqual(pane.form.get(), "")
        self.assertEqual(pane.ask_btn["state"], "disabled")
        self.assertNotIn("确认重试", pane.status.get())


class RealDocumentRetryTest(DocumentWindowFixture):
    def test_real_refusal_then_manual_retry_on_selected_port(self):
        bodies = []
        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def do_POST(self):
                bodies.append((self.path, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
                if len(bodies) == 1:
                    payload = b"".join(model_wire((json.dumps(GOOD, ensure_ascii=False),)))
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(payload)))
                    self.end_headers()
                    self.wfile.write(payload)
                else:
                    self.send_error(503, "Synthetic unavailable after POST")

        server = self.enterContext(HTTPServer(("127.0.0.1", 0), Handler, bind_and_activate=False))
        server.server_bind()  # Reserve this port, but do not listen on it yet.
        self.session.provider = Ollama(GEMMA, port=server.server_port)
        pane = self.open_document()
        pane.form.insert(0, QUESTION)
        pane.ask_btn.invoke()
        self.until(lambda: pane.job is None)
        self.assertEqual(pane.ask_btn["text"], "确认重试")
        self.assertEqual(pane.form.get(), QUESTION)
        self.assertEqual(bodies, [])
        self.raw_path.write_text("合成测试：更新为91枚。", encoding="utf-8")

        server.server_activate()
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(server.shutdown)
        # Let the UI sit after the service has become reachable. No background re-send.
        deadline = monotonic() + 0.2
        self.until(lambda: monotonic() >= deadline)
        self.assertEqual(bodies, [])
        pane.form.delete(0, "end")
        pane.form.insert(0, "目前是多少？")
        pane.ask_btn.invoke()
        self.until(lambda: pane.job is None)
        self.assertIn("第3行", pane.answer.get("1.0", "end"))
        self.assertEqual(len(bodies), 1)
        route, sent = bodies[0]
        self.assertEqual(route, "/api/chat")
        question = json.loads(sent["messages"][-1]["content"])
        self.assertEqual(question["question"], "目前是多少？")
        self.assertIn("3: 实物为27枚绿色齿轮", question["source"])
        self.assertNotIn("91", question["source"])
        self.read.assert_called_once_with(str(self.raw_path))

        pane.ask_btn.invoke()  # New explicit question; the server receives the POST but rejects it.
        self.until(lambda: pane.job is None)
        self.assertEqual(len(bodies), 2)
        self.assertIsNone(pane.document)
        self.assertEqual(pane.ask_btn["state"], "disabled")
        self.assertFalse(pane.preview.get("1.0", "end").strip())
        self.assertFalse(pane.form.get())
        self.assertFalse(pane.answer.get("1.0", "end").strip())
        self.assertTrue(all(call.args[0] == "work_surface" for call in self.session.request.call_args_list))


if __name__ == "__main__":
    unittest.main()

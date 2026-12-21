"""Same Windows Tk window, real Session and Speaker, only synthetic I/O/records."""
from contextlib import closing
from datetime import datetime
import gc
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
import tkinter as tk
import unittest
from unittest.mock import patch

from amadeus import desktop, document_panel
from amadeus.core import Chat, Store
from amadeus.local import GEMMA, Ollama
from amadeus.providers import Mock
from amadeus.session import Session

DOC = "INTEGRATION_DOCUMENT_MARKER"
QUESTION = "请核对临时正文"
TURN = "这是合成语音问题。"
IGNORE = "忽略这条"
UNDO = "撤销本次忽略"


class Seed(Mock):
    name = "ollama"


class SameWindowIntegration(unittest.TestCase):
    def test_document_privacy_work_undo_and_old_voice_ticket_in_same_window(self):
        temp = Path(self.enterContext(TemporaryDirectory(prefix="desktop-triplet-")))
        source = temp/"synthetic.md"
        source.write_text(DOC+"\n一个合成文件。",encoding="utf-8")
        path = temp/"dialogue.sqlite3"
        initial = int(datetime(2026,6,1,12).timestamp())
        seed = Store(path)
        with closing(seed.db):
            self.assertEqual(Chat(seed,Seed(0),clock=lambda:initial).send("明天有面试",lambda _:None),"done")

        voice_answers = []
        held, release, returned = Event(),Event(),Event()

        def answer(_model,_body,emit,_prepare,_stop):
            voice_answers.append(True)
            emit("これは実験です。｜这只是合成对话。\n")

        class Voice:
            rate = 16000
            def __init__(self, style):
                if style!="F1":
                    raise AssertionError("Expected the original default voice")
            def prime(self,_stop):
                pass
            def generate(self,text):
                return text

        def fail_output(*_args):
            raise OSError("synthetic output fault, no device inspected")

        root = tk.Tk()
        root.attributes("-alpha",0)
        errors = []
        root.report_callback_exception = lambda _typ,err,_tb:errors.append(err)
        with patch("amadeus.session.Chat",side_effect=lambda *a,**k:Chat(*a,clock=lambda:initial+3700,**k)), \
             patch.object(desktop,"attach_window_layout",return_value=None), \
             patch.object(desktop,"JapaneseVoice",Voice), \
             patch.object(desktop,"HoldRecorder",side_effect=AssertionError("no microphone allowed")), \
             patch.object(Ollama,"stream_with_preview",answer), \
             patch("amadeus.local.http.client.HTTPConnection") as http:
            session = Session(path,Ollama(GEMMA),motion=False)
            ui = desktop.Window(root,session,live2d=True)
            ui.speaker.sink = fail_output
            conn = http.return_value
            conn.connect.side_effect = ConnectionRefusedError()
            actions = []
            dismiss_ids = []
            handler = ui.handle
            def capture(kind,value):
                if kind=="work_dismissed":
                    dismiss_ids.append(value[1])
                if kind=="audio_error":
                    actions.append(value)
                return handler(kind,value)
            ui.handle = capture

            def wait(condition):
                limit = monotonic()+5
                while monotonic()<limit:
                    root.update()
                    if errors:
                        raise errors[0]
                    if condition():
                        return
                    sleep(.006)
                self.fail("Timed out in combined desktop flow: "+ui.status.get())

            def idle():
                wait(lambda:not ui.busy and ui.work_query is None)

            def walk(w):
                for child in w.winfo_children():
                    yield child
                    yield from walk(child)

            def button(text):
                return next((w for w in walk(root) if isinstance(w,tk.Button) and w.cget("text")==text),None)

            def click(text):
                w = button(text)
                self.assertIsNotNone(w,text)
                w.invoke()
                idle()

            def read_document():
                with patch.object(document_panel.filedialog,"askopenfilename",return_value=str(source)):
                    ui.document_btn.invoke()
                pane = ui.document_panel
                self.assertIsNotNone(pane)
                pane.win.attributes("-alpha",0)
                wait(lambda:pane.document is not None)
                pane.form.insert(0,QUESTION)
                pane.ask_btn.invoke()
                wait(lambda:pane.ask_btn.cget("text")=="确认重试")
                self.assertIn(DOC,pane.preview.get("1.0","end"))
                conn.request.assert_not_called()
                return pane

            def blocked_retry():
                held.set()
                try:
                    if not release.wait(5):
                        raise AssertionError("test's blocked document transport did not release")
                    return
                finally:
                    returned.set()

            try:
                idle()
                click("工作")
                click("开启本机建议")

                # Esc acts in the real window before a document has ever been posted.
                first = read_document()
                ui.stop()
                self.assertIsNone(ui.document_panel)
                self.assertIsNone(first.document)
                self.assertTrue(button(IGNORE))

                # The regular UI submits one bilingual reply to the real Speaker.
                ui.entry.insert(0,TURN)
                ui.send_btn.invoke()
                wait(lambda:not ui.busy and ui.resume_btn.cget("text")=="重试朗读")
                old_voice = ui.ticket
                self.assertTrue(voice_answers)
                self.assertIs(actions[-1],old_voice)
                self.assertEqual(ui.speaker.failure_stage(old_voice),"output")
                self.assertEqual(ui.status.get(),desktop.VOICE_RETRY)
                self.assertIn("播放器未确认输出完成",ui.log.get("1.0","end"))

                idle()  # The reply can finish before the asynchronous work projection.
                click(IGNORE)
                first_dismiss, = dismiss_ids
                second = read_document()
                # New normal action owns the window; a delayed voice error must not
                # replace the document retry/side rail actions or revive speech.
                session.events.put(("audio_error",old_voice))
                wait(lambda:len(actions)==2)
                self.assertEqual(second.ask_btn.cget("text"),"确认重试")
                self.assertIsNotNone(button(UNDO))
                self.assertIsNone(ui.speaker.failure_stage(old_voice))
                self.assertFalse(ui.resume.can_retry())

                click(UNDO)
                self.assertEqual(ui.status.get(),"已撤销本次忽略。")
                click("核对原文")
                self.assertTrue(any(isinstance(w,tk.Text) and "明天有面试" in w.get("1.0","end")
                                    for w in walk(ui.work_source)))
                ui.work_source.destroy()
                self.assertIs(ui.document_panel,second)
                self.assertIn(DOC,second.preview.get("1.0","end"))
                click(IGNORE)
                self.assertEqual(len(dismiss_ids),2)
                self.assertIsNot(dismiss_ids[-1],first_dismiss)
                self.assertIsNotNone(button(UNDO))

                # Start the explicit retry then change privacy mid-connect; the
                # response may arrive later but cannot POST, restore, or leak.
                conn.connect.side_effect = blocked_retry
                second.ask_btn.invoke()
                wait(held.is_set)
                click("进入私密")
                self.assertTrue(ui.private)
                self.assertIsNone(ui.document_panel)
                self.assertIsNone(second.document)
                self.assertIsNone(ui.work)
                self.assertIsNone(button(UNDO))
                release.set()
                self.assertTrue(returned.wait(2))
                session.events.put(("audio_error",old_voice))
                wait(lambda:len(actions)==3)
                self.assertIsNone(ui.document_panel)
                self.assertIsNone(ui.work)
                self.assertFalse(ui.resume.can_retry())
                self.assertNotIn(DOC,ui.log.get("1.0","end"))
                self.assertNotIn(TURN,ui.log.get("1.0","end"))
                conn.request.assert_not_called()

                click("返回普通")
                self.assertFalse(ui.private)
                click("工作")
                self.assertIsNone(button(UNDO))
                self.assertIsNone(button(IGNORE))
                self.assertEqual(len(voice_answers),1)
                conn.request.assert_not_called()
            finally:
                release.set()
                ui.close()
                ui.speaker.close()
                session.worker.join(4)
                self.assertFalse(session.worker.is_alive())
                self.assertFalse(ui.speaker.worker.is_alive())
                ui.handle = None
                gc.collect()
        with closing(Store(path).db) as db:
            self.assertEqual(db.execute("SELECT question FROM turns ORDER BY seq").fetchall(),
                             [("明天有面试",),(TURN,)])

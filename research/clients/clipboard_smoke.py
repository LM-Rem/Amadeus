"""Actual Windows Live2D client with synthetic clipboard; optional real Gemma."""
from base64 import b64decode
from contextlib import closing
import http.client
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
from unittest.mock import patch

from amadeus import clipboard_image, desktop, document_panel
from amadeus.core import Refused, cli_store
from research.personality.model_trial import panel


QUESTION = "读出顶部数字和较高柱的颜色及位置。只答数字、颜色、左或右。"
RESULT = ("27、赤色、左。", "27、红色、左。")
MARKER = "screenshot-synthetic-marker-24"


def run(real):
    repo = Path(__file__).resolve().parents[2]
    args = re.search(r"-m amadeus.desktop ([^\r\n]+)",
                     (repo/"Amadeus-Live2D.cmd").read_text("ascii"))[1].split()
    original, replacement = panel(False), panel(True)
    clipboard = [original]
    read = []
    actual, connection = desktop.Window, http.client.HTTPConnection
    posts, errors = [], []
    posted, cancelled = Event(), Event()

    class Trace(connection):
        def request(self, method, url, body=None, *args, **kwargs):
            super().request(method,url,body,*args,**kwargs)
            self.screenshot_request = method == "POST" and url == "/api/chat"
            if self.screenshot_request:
                posts.append((self.host, json.loads(body)))
                posted.set()

        def close(self):
            super().close()
            if getattr(self,"screenshot_request",False):
                cancelled.set()

    def image():
        read.append(True)
        content = clipboard[0]
        if isinstance(content,Exception):
            raise content
        return content

    def fixture(model,png,question,stop):
        assert png == original and question == QUESTION and not stop.is_set()
        return RESULT

    with TemporaryDirectory(prefix="amadeus-screenshot-check-") as directory:
        temp = Path(directory)
        path = temp/"Amadeus"/"p1.sqlite3"

        def launch(root,session,style,**options):
            root.withdraw()
            ui = actual(root,session,style,**options)
            assert Path(session.path)==path and ui.voiced.get()
            root.report_callback_exception = lambda _kind,value,_tb:errors.append(value)

            def until(predicate,timeout=8):
                limit = monotonic()+timeout
                while monotonic()<limit:
                    root.update()
                    if errors:
                        raise errors[0]
                    if predicate():
                        return
                    sleep(.006)
                raise AssertionError("screenshot smoke timed out")

            def counts():
                with closing(sqlite3.connect(path)) as db:
                    return tuple(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
                                 for table in ("turns","pictures","quote_links")) + (
                                     db.execute("SELECT position FROM backup_anchor").fetchone()[0],)

            def paste():
                before = len(read)
                ui.screenshot_btn.invoke()
                pane = ui.document_panel
                assert pane is not None and pane.screenshot
                pane.win.withdraw()
                until(lambda:pane.job is None)
                assert len(read)==before+1
                return pane

            def verify():
                closed = False
                entered, detached = Event(), Event()
                try:
                    until(lambda:not ui.busy)
                    assert len(read)==0 and not posts
                    assert ui.screenshot_btn["text"]=="贴截图" and ui.picture_btn is not None
                    ui.start("maintenance","BACKUP")
                    until(lambda:not ui.busy)
                    before = counts()
                    assert before == (0,0,0,0)
                    log = ui.log.get("1.0","end")

                    pane = paste()
                    assert pane.document == original and pane.preview_photo.width()==240
                    assert "480" in pane.status.get() and not posts
                    clipboard[0] = replacement
                    pane.form.insert(0,QUESTION)
                    pane.ask_btn.invoke()
                    assert pane.document is None
                    until(lambda:pane.job is None,120)
                    answer = pane.answer.get("1.0","end").strip()
                    assert all(word in answer for word in ("27","红","左")) and "45" not in answer, (
                        answer,pane.status.get())
                    assert pane.ask_btn["state"]=="disabled" and len(read)==1
                    assert len(posts)==int(real)
                    if real:
                        host, request = posts[0]
                        assert host=="127.0.0.1" and len(request["messages"])==2 and "tools" not in request
                        message = request["messages"][1]
                        assert message["content"]==QUESTION
                        assert [b64decode(x) for x in message["images"]]==[original]
                    ui.close_document()
                    assert pane.preview_photo is None and ui.document_panel is None

                    clipboard[0] = Refused("模拟不支持的剪贴板类型。")
                    pane = paste()
                    assert pane.document is None and pane.preview_photo is None and pane.ask_btn["state"]=="disabled"
                    ui.close_document()
                    clipboard[0] = original

                    pane = paste()
                    posted.clear()
                    cancelled.clear()
                    def held(_model,_png,_question,stop):
                        entered.set()
                        if stop.wait(5):
                            detached.set()
                        return RESULT
                    if real:
                        pane.form.insert(0,MARKER)
                        pane.ask_btn.invoke()
                        until(posted.is_set,20)
                        ui.stop()
                        until(cancelled.is_set,7)
                    else:
                        with patch.object(document_panel,"ask_screenshot",held):
                            pane.form.insert(0,MARKER)
                            pane.ask_btn.invoke()
                            until(entered.is_set)
                            ui.stop()
                            until(detached.is_set)
                    assert ui.document_panel is None and pane.document is None and pane.preview_photo is None and pane.job is None

                    pane = paste()
                    entered.clear()
                    detached.clear()
                    with patch.object(document_panel,"ask_screenshot",held):
                        pane.form.insert(0,MARKER)
                        pane.ask_btn.invoke()
                        until(entered.is_set)
                        ui.privacy.invoke()
                        until(lambda:ui.private and not ui.busy and detached.is_set())
                        assert ui.document_panel is None and pane.preview_photo is None
                        before_private = len(read)
                        ui.open_screenshot()
                        assert ui.screenshot_btn["state"]=="disabled" and len(read)==before_private
                    ui.privacy.invoke()
                    until(lambda:not ui.busy and not ui.private)
                    ui.start("maintenance","verify")
                    until(lambda:not ui.busy)
                    assert counts()==before and ui.log.get("1.0","end")==log
                    assert ui.speaker.readiness()[1]=="untested"

                    # Replacing a running screen snapshot also cancels the detached inference.
                    pane = paste()
                    entered.clear()
                    detached.clear()
                    with patch.object(document_panel,"ask_screenshot",held):
                        pane.form.insert(0,MARKER)
                        pane.ask_btn.invoke()
                        until(entered.is_set)
                        clipboard[0]=replacement
                        pane.choose_btn.invoke()
                        until(lambda:pane.job is None and detached.is_set())
                        assert pane.document==replacement and not pane.answer.get("1.0","end").strip()
                    ui.close()
                    closed = True
                    assert pane.document is None and pane.preview_photo is None and pane.job is None
                    print(f"screenshot UI: frozen PNG, 27 red left, one question, cancel/privacy/replace/close, real Gemma={real}",flush=True)
                except BaseException as exc:
                    errors.append(exc)
                finally:
                    if not closed:
                        ui.close()

            with patch.object(ui.avatar,"show",lambda:None), \
                    patch.object(ui.speaker,"submit",side_effect=AssertionError("screenshot requested speech")) as speech, \
                    patch.object(desktop.messagebox,"showinfo"):
                root.after(100,verify)
                root.mainloop()
                assert not speech.called
            root.mainloop=lambda:None
            return ui

        with patch.dict(os.environ,{"LOCALAPPDATA":str(temp)}), patch.object(sys,"argv",["desktop",*args]), \
                patch.object(http.client,"HTTPConnection",Trace), patch.object(desktop,"Window",launch), \
                patch.object(clipboard_image,"read_png",image), \
                patch.object(document_panel,"ask_screenshot",document_panel.ask_screenshot if real else fixture):
            if real:
                desktop.main()
            else:
                with patch.object(desktop.LocalOllama,"start",return_value=True):
                    desktop.main()
        if errors:
            raise errors[0]
        path.rename(temp/"replaced.sqlite")
        with cli_store(path,recover=True) as recovered:
            assert not recovered.recent("ollama")
            assert not recovered.timeline.find("ollama",MARKER)
            assert recovered.db.execute("SELECT count(*) FROM pictures").fetchone()[0]==0
            assert recovered.db.execute("SELECT count(*) FROM quote_links").fetchone()[0]==0
        print("screenshot restore: 0 turns / pictures / quote links; no timeline hit; system clipboard untouched",flush=True)


if __name__ == "__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--real",action="store_true")
    run(parser.parse_args().real)

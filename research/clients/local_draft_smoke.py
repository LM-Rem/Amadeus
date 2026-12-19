"""Windows ordinary local submit failure: editable unsent retry, never auto-send."""
from gc import collect
import os
from pathlib import Path
import re
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic,sleep
from unittest.mock import patch
from contextlib import closing

from amadeus import desktop
from amadeus.core import Refused
from amadeus.local import Ollama

LOCAL_FAILURE = "合成回环失败：没有有效回复。"
SUBMITTED = "请判断实验台上的纸该如何对折。"
NEW_DRAFT = "这句是还未发送的新草稿。"


def run():
    repo=Path(__file__).resolve().parents[2]
    args=re.search(r"-m amadeus.desktop ([^\r\n]+)",(repo/"Amadeus-Live2D.cmd").read_text("ascii"))[1].split()
    actual=desktop.Window
    entered, release=Event(),Event()
    fault=["failure"]
    errors=[]

    def send(_model,_request,emit,_preview,stop):
        entered.set()
        if fault[0]=="partial":
            emit("紙を半分に折ってみて。｜试着把纸对折。\n")
        if not release.wait(5):
            raise AssertionError("fixture was not released")
        if stop.is_set():
            raise KeyboardInterrupt()
        raise Refused(LOCAL_FAILURE)

    with TemporaryDirectory(prefix="amadeus-draft-failure-") as directory:
        path=Path(directory)/"Amadeus"/"p1.sqlite3"

        def launch(root,session,style,**options):
            root.withdraw()
            ui=actual(root,session,style,**options)
            assert Path(session.path)==path and style=="F1"
            ui.voiced.set(False)
            root.report_callback_exception=lambda _kind,value,_tb:errors.append(value)

            def until(condition, seconds=6):
                end=monotonic()+seconds
                while monotonic()<end:
                    root.update()
                    if errors:
                        raise errors[0]
                    if condition():
                        return
                    sleep(.008)
                raise AssertionError("local draft smoke timed out")

            def rows():
                with closing(sqlite3.connect(path)) as db:
                    return db.execute("SELECT question,status,answer FROM turns ORDER BY rowid").fetchall()

            def launch_turn(mode):
                fault[0]=mode
                entered.clear()
                release.clear()
                assert not ui.entry.get()
                ui.entry.insert(0,SUBMITTED)
                ui.send_btn.invoke()
                until(entered.is_set)

            def verify():
                try:
                    until(lambda:not ui.busy)
                    launch_turn("failure")
                    release.set()
                    until(lambda:not ui.busy)
                    assert ui.entry.get()==SUBMITTED and "草稿已放回" in ui.status.get()
                    assert rows()==[(SUBMITTED,"failed","")]
                    ui.entry.delete(0,"end")

                    launch_turn("failure")
                    ui.entry.insert(0,NEW_DRAFT)
                    release.set()
                    until(lambda:not ui.busy)
                    assert ui.entry.get()==NEW_DRAFT and len(rows())==2
                    ui.entry.delete(0,"end")

                    launch_turn("cancel")
                    ui.stop()
                    release.set()
                    until(lambda:not ui.busy)
                    assert not ui.entry.get() and rows()[-1]==(SUBMITTED,"stopped","")

                    launch_turn("partial")
                    until(lambda:"试着把纸对折" in ui.log.get("1.0","end"))
                    release.set()
                    until(lambda:not ui.busy)
                    assert not ui.entry.get() and rows()[-1][1]=="failed" and rows()[-1][2]

                    launch_turn("failure")
                    release.set()
                    until(lambda:not ui.busy)
                    assert ui.entry.get()==SUBMITTED
                    ui.privacy.invoke()
                    until(lambda:not ui.busy and ui.private)
                    assert not ui.entry.get() and ui.pending_local_draft is None and len(rows())==5
                    ui.privacy.invoke()
                    until(lambda:not ui.busy and not ui.private)
                    assert not ui.entry.get() and ui.pending_local_draft is None
                    assert all(q==SUBMITTED for q,_,_ in rows())
                    print("Live2D local draft: restore, protect new typing, Esc, partial, private, never auto-send OK",flush=True)
                except BaseException as exc:
                    errors.append(exc)
                finally:
                    release.set()
                    ui.close()
            with patch.object(ui.avatar,"show",lambda:None), \
                 patch.object(ui.speaker,"submit",side_effect=AssertionError("muted fixture should not speak")):
                root.after(100,verify)
                root.mainloop()
            root.mainloop=lambda:None
            return ui

        with patch.dict(os.environ,{"LOCALAPPDATA":directory}),patch.object(sys,"argv",["desktop",*args]), \
             patch.object(desktop,"Window",launch),patch.object(desktop.LocalOllama,"start",return_value=True), \
             patch.object(desktop,"JapaneseVoice",side_effect=Refused("试验不初始化固定声")), \
             patch.object(Ollama,"stream_with_preview",send):
            desktop.main()
        if errors:
            raise errors[0]
    collect()


if __name__=="__main__":
    run()

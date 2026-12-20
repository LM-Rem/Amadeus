"""Actual Windows .cmd parameters and Tk widgets, controlled local dialogue only."""
from contextlib import closing
from gc import collect
import json
import os
from pathlib import Path
import re
import sqlite3
from statistics import median
import sys
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
from unittest.mock import patch

from amadeus import desktop
from amadeus.core import Refused
from amadeus.local import Ollama

STAGED="新的合成草稿，请说纸灯边角。"
ANSWER="紙の角を揃えてみて。｜试着把纸的角对齐。\n"
GHOST="古い音が届きました。｜不应显示的旧回复。\n"


def run():
    repo=Path(desktop.__file__).resolve().parents[1]
    args=re.search(r"-m amadeus.desktop ([^\r\n]+)",(repo/"Amadeus-Live2D.cmd").read_text("ascii"))[1].split()
    actual=desktop.Window
    held={f"请讲讲纸张转向的方向（合成等待 {n}）。":Event() for n in "ABCDEF"}
    hold=list(held)
    starts={}
    requests=[]
    errors=[]
    closed=[]
    intervals=[]

    def provider(_self,body,emit,_preview,stop):
        question=json.loads(body)["messages"][-1]["content"]
        requests.append(question)
        starts[question]=monotonic()
        gate=held.get(question)
        if gate is not None:
            if not gate.wait(7):
                raise RuntimeError("Synthetic old round was not released")
            if stop.is_set():
                raise KeyboardInterrupt()
        emit(ANSWER)

    with TemporaryDirectory(prefix="amadeus-text-interrupt-") as directory:
        path=Path(directory)/"Amadeus"/"p1.sqlite3"

        def launch(root,session,style,**options):
            root.withdraw()
            ui=actual(root,session,style,**options)
            assert Path(session.path)==path and style=="F1" and options["live2d"]
            ui.voiced.set(False)
            root.report_callback_exception=lambda _kind,value,_tb:errors.append(value)

            def tick():
                root.update()
                if errors:
                    raise errors[0]

            def await_(condition,seconds=6):
                end=monotonic()+seconds
                while monotonic()<end:
                    tick()
                    if condition():
                        return
                    sleep(.005)
                raise AssertionError("text interruption smoke timed out: "+ui.status.get())

            def rows():
                with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=2)) as db:
                    return db.execute("SELECT question,status,answer FROM turns ORDER BY rowid").fetchall()

            def set_entry(text):
                ui.entry.delete(0,"end")
                ui.entry.insert(0,text)

            def start_old(text):
                assert not ui.busy and ui.text_interrupt is None
                set_entry(text)
                ui.send_btn.invoke()
                await_(lambda:text in starts and ui.busy)
                assert str(ui.send_btn.cget("state"))=="disabled"
                assert not ui.stop_event.is_set()
                return ui.stop_event

            def stage(next_text, shortcut=False):
                set_entry(next_text)
                assert ui.send_btn.cget("text")=="打断并发送"
                assert str(ui.send_btn.cget("state"))=="normal"
                # Plain Enter preserves its old behavior while the API is busy.
                ui.send()
                assert ui.text_interrupt is None and next_text not in starts
                if shortcut:
                    assert ui.entry.bind("<Control-Return>") and ui.interrupt_send()=="break"
                else:
                    ui.send_btn.invoke()
                assert ui.text_interrupt is not None and ui.stop_event.is_set()
                assert ui.entry.get()==next_text and str(ui.send_btn.cget("state"))=="disabled"
                ui.send_btn.invoke()
                ui.interrupt_send()
                assert next_text not in starts

            def verify():
                done=False
                try:
                    await_(lambda:not ui.busy)
                    for i,old in enumerate(hold[:3],1):
                        next_text=STAGED+f"（{i}）"
                        prior=start_old(old)
                        stage(next_text,shortcut=i==2)
                        assert ui.text_interrupt[0] is prior
                        if i==1:
                            # An unrelated completion and a queued older subtitle cannot run the handoff.
                            session.events.put(("ready",Event()))
                            session.events.put(("line",GHOST))
                            await_(lambda:session.events.empty())
                            assert ui.busy and ui.text_interrupt[0] is prior
                            assert "不应显示的旧回复" not in ui.log.get("1.0","end")
                            assert next_text not in starts
                        opened=monotonic()
                        held[old].set()
                        await_(lambda:next_text in starts and not ui.busy)
                        assert requests.count(next_text)==1 and not ui.entry.get()
                        intervals.append(1000*(starts[next_text]-opened))
                        assert rows()[-2][:2]==(old,"stopped")
                        assert rows()[-1][:2]==(next_text,"done") and "角对齐" in rows()[-1][2]

                    old=hold[3]
                    start_old(old)
                    edited="等我再改一下这张纸。"
                    stage(edited)
                    # Even editing back to the identical visible text requires a fresh explicit send.
                    set_entry("中途更改过。")
                    set_entry(edited)
                    held[old].set()
                    await_(lambda:not ui.busy and ui.text_interrupt is None)
                    assert requests.count(edited)==0 and ui.entry.get()==edited and "手动发送" in ui.status.get()
                    assert rows()[-1][:2]==(old,"stopped")
                    ui.send_btn.invoke()
                    await_(lambda:not ui.busy)
                    assert requests.count(edited)==1 and rows()[-1][:2]==(edited,"done")

                    old=hold[4]
                    start_old(old)
                    untouched="请留着这一句，不要发。"
                    stage(untouched)
                    ui.stop()
                    held[old].set()
                    await_(lambda:not ui.busy)
                    assert untouched not in starts and not ui.text_interrupt and ui.entry.get()==untouched
                    assert rows()[-1][:2]==(old,"stopped")
                    ui.privacy.invoke()
                    await_(lambda:not ui.busy and ui.private)
                    set_entry("仅内存夹具，不发送。")
                    assert ui.interrupt_send()=="break" and ui.text_interrupt is None
                    assert ui.send_btn.cget("text")=="发送  ↵"
                    ui.privacy.invoke()
                    await_(lambda:not ui.busy and not ui.private)
                    assert not ui.entry.get()

                    final=hold[5]
                    start_old(final)
                    staged_close="退出时不能发出这句。"
                    stage(staged_close)
                    ui.close()
                    closed.append((session,staged_close))
                    held[final].set()
                    done=True
                except BaseException as exc:
                    errors.append(exc)
                finally:
                    for gate in held.values():
                        gate.set()
                    if not done:
                        ui.close()

            with patch.object(ui.speaker,"submit",side_effect=AssertionError("test must not play audio")):
                root.after(100,verify)
                root.mainloop()
            root.mainloop=lambda:None
            return ui

        with patch.dict(os.environ,{"LOCALAPPDATA":directory}),patch.object(sys,"argv",["desktop",*args]), \
             patch.object(desktop,"Window",launch),patch.object(desktop.LocalOllama,"start",return_value=True), \
             patch.object(actual,"show_avatar",lambda _:None), \
             patch.object(desktop,"HoldRecorder",side_effect=AssertionError("test must not open the mic")), \
             patch.object(desktop,"JapaneseVoice",side_effect=Refused("synthetic run: omit audio")), \
             patch.object(Ollama,"stream_with_preview",provider):
            desktop.main()
        if errors:
            raise errors[0]
        session,staged_close=closed[0]
        session.worker.join(5)
        assert not session.worker.is_alive() and staged_close not in requests
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
            persisted=db.execute("select question,status from turns order by rowid").fetchall()
            assert len(persisted)==10 and persisted[-1]==(hold[5],"stopped")
        print("Original Live2D command, real Windows Tk: one-shot handoff, stale completion/subtitles, edit "
              "conflict, Esc, private and shutdown verified. Fake previous worker release to next provider entry "
              f"({len(intervals)} runs): {min(intervals):.1f}–{max(intervals):.1f} ms, median {median(intervals):.1f} ms.",
              flush=True)
    collect()


if __name__=="__main__":
    run()


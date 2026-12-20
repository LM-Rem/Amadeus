"""Original .cmd parameters, actual Windows Tk and Session, no network or audio I/O."""
from contextlib import closing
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

from amadeus import desktop
from amadeus.core import Refused
from amadeus.local import GEMMA, Ollama

ROWS = (
    ("紙の端を押さえて。","先按住纸边。"),
    ("次は右に回して。","然后向右转。"),
    ("角がそろったね。","纸角对齐了。"),
)
CANCEL = ("古い返事です。","这是旧字幕。")
FRESH = ("青い光が見えた。","看到蓝色的光了。")
LATE = ("遅れて届いた。","迟到的不该显示。")
SCRIPT={key:[tuple(item) for item in phrases] for key,phrases in (
    ("练习折纸。",ROWS),("等在中途打断。",(CANCEL,)),
    ("现在换到新一轮。",(FRESH,)),("只显示部分就出错。",(FRESH,)))}
AUTO_OFF_QUERY="只在以后说的也要显示吗？"


def wire(pair):
    return "｜".join(pair)+"\n"


def run():
    repo=Path(desktop.__file__).resolve().parents[1]
    args=re.search(r"-m amadeus.desktop ([^\r\n]+)",(repo/"Amadeus-Live2D.cmd").read_text("ascii"))[1].split()
    actual = desktop.Window
    steps = [Event() for _ in ROWS]
    release = Event()
    errors, sessions, spoken = [], [], []

    def wait_worker(event):
        if not event.wait(15):
            raise AssertionError("caption fixture was not released")

    def provider(_self,body,emit,_preview,stop):
        q=json.loads(body)["messages"][-1]["content"]
        if q=="练习折纸。":
            for passage,step in zip(SCRIPT[q],steps):
                emit(wire(passage))
                wait_worker(step)
            return
        if q==AUTO_OFF_QUERY:
            emit(wire(FRESH))
            return
        for passage in SCRIPT[q]:
            emit(wire(passage))
        if q=="等在中途打断。":
            wait_worker(release)
            assert stop.is_set()
            raise KeyboardInterrupt()
        if q=="只显示部分就出错。":
            raise Refused("注入的本机回复错误，不代表真实推理。")

    with TemporaryDirectory(prefix="amadeus-live-captions-") as directory:
        path=Path(directory)/"Amadeus"/"p1.sqlite3"

        def launch(root,session,style,**options):
            # Actual mapped Windows widgets without obscuring the user's desktop.
            root.attributes("-alpha",0.0)
            ui=actual(root,session,style,**options)
            assert Path(session.path)==path and style=="F1" and options["live2d"]
            assert session.provider.model==GEMMA and ui.voiced.get()
            sessions.append(session)
            captions=ui.captions
            root.report_callback_exception=lambda _kind,exc,_tb:errors.append(exc)

            def tick():
                root.update()
                if errors:
                    raise errors[0]

            def await_(condition,seconds=3):
                end=monotonic()+seconds
                while monotonic()<end:
                    tick()
                    if condition():
                        return
                    sleep(.006)
                raise AssertionError("caption state did not arrive: "+ui.status.get())

            def choose(mode):
                captions.choices[mode].invoke()
                tick()

            def send(q):
                assert not ui.busy
                ui.entry.insert(0,q)
                ui.send_btn.invoke()
                assert ui.busy

            def text():
                return captions.display.get()

            def vanish():
                assert not text() and captions._pair==("","") and captions.timer is None
                assert not captions.label.winfo_manager()

            def verify():
                try:
                    await_(lambda:not ui.busy and root.winfo_viewable())
                    assert captions.mode.get()=="zh" and captions.controls.winfo_ismapped()
                    vanish()
                    send("练习折纸。")
                    await_(lambda:text()==ROWS[0][1])
                    choose("ja")
                    assert text()==ROWS[0][0]
                    choose("both")
                    assert text()=="\n".join(reversed(ROWS[0]))
                    choose("off")
                    vanish()
                    steps[0].set()
                    await_(lambda:len(spoken)==2)
                    vanish()
                    choose("both")
                    vanish()  # neither retained nor queued while hidden
                    steps[1].set()
                    await_(lambda:text()=="\n".join(reversed(ROWS[2])))
                    steps[2].set()
                    await_(lambda:not ui.busy)
                    assert [s for _,_,s in spoken]==[ja for ja,_zh in ROWS]
                    assert text()=="\n".join(reversed(ROWS[2]))
                    await_(lambda:not text(),seconds=captions.DISPLAY_MS/1000+1)
                    vanish()
                    send("等在中途打断。")
                    await_(lambda:CANCEL[1] in text())
                    assert root.bind("<Escape>")
                    ui.stop()
                    session.events.put(("line",wire(LATE)))
                    await_(lambda:session.events.empty())
                    vanish()
                    assert LATE[1] not in ui.log.get("1.0","end")
                    release.set()
                    await_(lambda:not ui.busy)
                    send("现在换到新一轮。")
                    await_(lambda:not ui.busy and FRESH[1] in text())
                    assert CANCEL[1] not in text()
                    root.withdraw()
                    tick()
                    vanish()
                    root.deiconify()
                    await_(root.winfo_viewable)
                    vanish()
                    send("只显示部分就出错。")
                    await_(lambda:not ui.busy)
                    vanish()
                    send(AUTO_OFF_QUERY)
                    await_(lambda:not ui.busy and FRESH[1] in text())
                    ui.privacy.invoke()
                    vanish()
                    await_(lambda:not ui.busy and ui.private)
                    assert not captions.controls.winfo_ismapped() and not ui.voiced.get()
                    spoken_before=len(spoken)
                    send("私密合成测试。")
                    await_(lambda:not ui.busy)
                    vanish()
                    assert len(spoken)==spoken_before
                    ui.privacy.invoke()
                    await_(lambda:not ui.busy and not ui.private)
                    assert captions.controls.winfo_ismapped() and captions.mode.get()=="both"
                    vanish()
                    for _ticket,_index,speech in spoken:
                        assert speech in [ja for ja,_zh in (*ROWS,CANCEL,FRESH)]
                    assert len(spoken)==7
                except BaseException as exc:
                    errors.append(exc)
                finally:
                    for gate in (*steps,release):
                        gate.set()
                    ui.close()

            def no_device(ticket,index,line):
                spoken.append((ticket,index,line))
                return True

            with patch.object(ui.speaker,"submit",side_effect=no_device):
                root.after(100,verify)
                root.mainloop()
            root.mainloop=lambda:None
            return ui

        with patch.dict(os.environ,{"LOCALAPPDATA":directory}),patch.object(sys,"argv",["desktop",*args]), \
             patch.object(desktop,"Window",launch),patch.object(desktop.LocalOllama,"start",return_value=True), \
             patch.object(desktop,"Avatar",side_effect=OSError("no rendering process in a subtitle test")), \
             patch.object(desktop,"HoldRecorder",side_effect=AssertionError("test must not open the mic")), \
             patch.object(desktop,"JapaneseVoice",side_effect=Refused("synthetic run: omit audio")), \
             patch.object(Ollama,"stream_with_preview",provider):
            desktop.main()
        for session in sessions:
            session.worker.join(5)
            assert not session.worker.is_alive()
        if errors:
            raise errors[0]
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
            turns=db.execute("SELECT question,answer,status FROM turns ORDER BY rowid").fetchall()
        assert len(turns)==5 and turns[0][2]=="done" and turns[1][2]=="stopped"
        assert turns[0][1].splitlines()==[wire(line).strip() for line in ROWS]
        assert all("私密合成" not in q and LATE[1] not in a for q,a,_ in turns)
    print("Actual Windows Tk: four modes, hidden discard, expiration, interruption, fresh turn, "
          "window unmap, error, private/close, exact bilingual SQLite and unchanged Japanese queue verified.")


if __name__ == "__main__":
    run()

"""Exercise Esc during a real loopback HTTP request without playing or recording."""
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

from amadeus import desktop


def run():
    repo=Path(__file__).resolve().parents[2]
    args=re.search(r"-m amadeus.desktop ([^\r\n]+)",(repo/"Amadeus-Live2D.cmd").read_text("ascii"))[1].split()
    original, connection=desktop.Window,http.client.HTTPConnection
    posted=Event()
    errors=[]
    FIRST="空气里的水汽什么时候容易凝成水滴？请用完整的日语和中文回答。"
    SECOND="请简短解释玻璃为何透明。"

    class ObservedConnection(connection):
        def request(self, method, url, *a, **kw):
            super().request(method,url,*a,**kw)
            if method=="POST" and url=="/api/chat":
                posted.set()

    with TemporaryDirectory(prefix="amadeus-model-cancel-") as tmp:
        def launch(root,session,style,**options):
            root.withdraw()
            ui=original(root,session,style,**options)
            assert Path(session.path).is_relative_to(Path(tmp))
            ui.voiced.set(False)  # Neither prompt should open an output device.
            def until(condition, timeout):
                deadline=monotonic()+timeout
                while monotonic()<deadline:
                    root.update()
                    if condition():
                        return
                    sleep(.004)
                raise AssertionError("model cancellation smoke timed out")
            def activate(q):
                ui.entry.insert(0,q)
                ui.send_btn.invoke()
            def result(question):
                with closing(sqlite3.connect(session.path)) as database:
                    return database.execute("SELECT status,answer FROM turns WHERE question=?",(question,)).fetchone()
            def verify():
                try:
                    until(lambda:not ui.busy,8)
                    activate(FIRST)
                    until(posted.is_set,12)
                    t=monotonic()
                    ui.stop()
                    until(lambda:not ui.busy,3)
                    cancelled_ms=round((monotonic()-t)*1000,1)
                    row=result(FIRST)
                    assert row and row[0]=="stopped" and not row[1], "not cancelled before a valid reply"
                    activate(SECOND)
                    until(lambda:not ui.busy,125)
                    row=result(SECOND)
                    assert row and row[0]=="done" and "｜" in row[1]
                    assert ui.speaker.readiness()[1]=="untested"
                    print(json.dumps({"cancelled_before_reply_ms":cancelled_ms,"next_real_reply":"ok",
                                      "actual_audio_output":False}),flush=True)
                except BaseException as exc:
                    errors.append(exc)
                finally:
                    ui.close()
            with patch.object(ui.avatar,"show",lambda:None):
                root.after(120,verify)
                root.mainloop()
            root.mainloop=lambda:None
            return ui
        with patch.dict(os.environ, {"LOCALAPPDATA":tmp}), patch.object(sys,"argv",["desktop",*args]), \
                patch.object(http.client,"HTTPConnection",ObservedConnection), patch.object(desktop,"Window",launch):
            desktop.main()
        if errors:
            raise errors[0]


if __name__ == "__main__":
    run()


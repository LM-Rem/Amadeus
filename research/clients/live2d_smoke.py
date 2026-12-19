"""Synthetic Windows E2E. Uses local Gemma and plays short F1 test replies."""
from contextlib import closing
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep
import tkinter as tk
from unittest.mock import patch

from amadeus import desktop
from amadeus.avatar import command
from amadeus.local import GEMMA
from amadeus.persona import pair

ROOT = Path(__file__).resolve().parents[2]
FIRST = "雨が止んだあとに、水たまりが残るのはどうして？一文だけで。"
SECOND = "请用日语两句解释为什么会有彩虹，分别说说光的变化和彩虹出现的条件。"


def run():
    args = re.search(r"-m amadeus.desktop ([^\r\n]+)",
                     (ROOT / "Amadeus-Live2D.cmd").read_text("ascii"))[1].split()
    with TemporaryDirectory(prefix="amadeus-live2d-e2e-") as tmp:
        original, errors = desktop.Window, []

        def window(root, session, style, **options):
            root.withdraw()
            ui = original(root, session, style, **options)
            receipts, frames = Queue(), Queue()
            process = None
            actual_notify = ui.speaker.notify
            def receipt(i, status):
                receipts.put(status)
                actual_notify(i, status)
            ui.speaker.notify = receipt

            def launch():
                nonlocal process
                a = ui.avatar
                assert a is not None
                a.profile = TemporaryDirectory(prefix="amadeus-render-e2e-", ignore_cleanup_errors=True)
                argv = command(a.browser, a.profile.name, a.host.url, headless=True)
                argv[-1:-1] = ["--remote-debugging-port=0", "--window-size=540,700"]
                a.process = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                process = subprocess.Popen(["node", str(Path(__file__).with_name("live2d_probe.mjs")),
                                            a.profile.name, a.host.url], stdout=subprocess.PIPE,
                                            text=True, encoding="utf-8")
                def receive():
                    for line in process.stdout:
                        frames.put(json.loads(line))
                Thread(target=receive, daemon=True).start()

            def drive(predicate, seconds, why):
                until = monotonic() + seconds
                while monotonic() < until:
                    root.update()
                    if predicate():
                        return
                    sleep(.012)
                raise AssertionError(why)

            marks = []
            scope = Path(session.path)
            def latest():
                i, frame = len(marks), None
                while True:
                    try:
                        frame = frames.get_nowait()
                    except Empty:
                        return frame
                    if frame["error"]:
                        raise AssertionError(frame["error"])
                    marks.append(frame["mouth"])
                    if image := frame.get("image"):
                        png = tk.PhotoImage(data=image, master=root)
                        bright = 0
                        for x in range(png.width()//5, png.width()*4//5, 12):
                            for y in range(png.height()//5, png.height()*4//5, 12):
                                r,g,b = png.get(x,y)
                                bright += r > 122 and g > 34 and b > 25
                        assert bright > 20, f"expected visible character pixels, got {bright}"
                        assert "ParamMouthOpenY" in frame["params"]
                        timing["pixels"] = bright

            def send(q):
                ui.entry.insert(0, q)
                ui.send_btn.invoke()

            timing = {}
            def execute():
                try:
                    assert scope.is_relative_to(Path(tmp))
                    assert session.provider.model == GEMMA and style == "F1" and ui.voiced.get()
                    drive(lambda: not ui.busy, 12, "client busy at start")
                    drive(lambda: latest() and "pixels" in timing, 25, "avatar not rendered")
                    t = monotonic()
                    send(FIRST)
                    drive(lambda: not ui.busy, 130, "local Gemma no reply")
                    timing["first_reply_s"] = round(monotonic()-t, 2)
                    start = len(marks)
                    drive(lambda: (latest() is not None and max(marks[start:],default=0)>.11),
                          30, "no mouth movement from actual local audio")
                    timing["first_mouth_s"] = round(monotonic()-t, 2)
                    drive(lambda: not receipts.empty(), 20, "no device completion")
                    assert receipts.get_nowait() == "drained", "F1 playback failed"
                    def closed():
                        x = latest()
                        return x is not None and x["mouth"] < .03
                    drive(closed, 3, "mouth remained open after playback")
                    send(SECOND)
                    start = len(marks)
                    drive(lambda: (latest() is not None and max(marks[start:],default=0)>.11),
                          130, "second local reply did not reach audio")
                    # Invoke the same handler that the actual Esc button/key uses.
                    t = monotonic()
                    ui.stop()
                    drive(closed, 1.0, "Esc did not close the mouth")
                    timing["esc_closed_ms"] = round((monotonic()-t)*1000)
                    drive(lambda: not ui.busy, 4, "window still busy after Esc")
                    ui.privacy.invoke()
                    drive(lambda: not ui.busy and ui.private, 4, "cannot enter private mode")
                    assert not ui.voiced.get() and ui.library["state"] == "disabled"
                    with closing(sqlite3.connect(scope)) as conn:
                        reply = conn.execute("SELECT answer FROM turns WHERE question=? AND status='done'",
                                             (FIRST,)).fetchone()
                        assert reply and all(pair(reply[0]))
                    print("Live2D + local Gemma + F1", json.dumps(timing), flush=True)
                except BaseException as exc:
                    errors.append(exc)
                finally:
                    if process and process.poll() is None:
                        process.terminate()
                        process.wait(2)
                    if process:
                        process.stdout.close()
                    ui.close()

            with patch.object(ui.avatar, "show", launch):
                # The registered Tk callback resolves Avatar.show only when invoked.
                root.after(180, execute)
                root.mainloop()
            return ui
        # The test wrapper drives the same window while it is being created, then
        # supplies a no-op main loop to avoid re-entering a destroyed interpreter.
        def patched_window(root, session, style, **opts):
            ui = window(root, session, style, **opts)
            root.mainloop = lambda: None
            return ui
        with patch.dict(os.environ, {"LOCALAPPDATA": tmp}), patch.object(sys, "argv", ["desktop", *args]), \
                patch.object(desktop, "Window", patched_window):
            desktop.main()
        if errors:
            raise errors[0]


if __name__ == "__main__":
    run()

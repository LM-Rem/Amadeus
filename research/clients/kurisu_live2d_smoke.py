"""Hidden all-in-one CPU voice test. Plays short synthetic Japanese through the default device."""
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
from unittest.mock import patch

from amadeus import desktop
from amadeus.avatar import command
from amadeus.local import GEMMA

ROOT = Path(__file__).resolve().parents[2]
QUESTIONS = ("雨が止んだあとに、水たまりが残るのはどうして？一文だけで。",
             "雨粒に光が当たるとどうなる？短い日本語一文で。",
             "经历「观察」：已记下月光")


def run(*, pilot=False, fixture=False):
    launcher = "Amadeus-Live2D-KurisuPilot.cmd" if pilot else "Amadeus-Live2D-Kurisu.cmd"
    expected_voice = "pilot" if pilot else "kurisu"
    raw = (ROOT / launcher).read_text("ascii")
    args = re.search(r"-m amadeus.desktop ([^\r\n]+)", raw)[1].split()
    errors, voices, children = [], [], []
    real_window, real_voice = desktop.Window, desktop.KurisuOrFixed

    def voice(*a, **kw):
        instance = real_voice(*a, **kw)
        voices.append(instance)
        return instance

    with TemporaryDirectory(prefix="amadeus-kurisu-live2d-e2e-") as tmp:
        def window(root, session, style, **kw):
            root.withdraw()
            ui = real_window(root, session, style, **kw)
            if fixture:
                lines = iter(("分析は終わった。今から結果を確認するわ。｜分析完成了，现在确认结果。",
                              "遅くなったね。続きは明日でいいよ。｜有点晚了，明天再继续。",
                              "小さな違いも、見落とさないで。｜小差别也别忽略。"))
                session.provider.stream = lambda _body, emit: emit(next(lines))
            reports, frames = Queue(), Queue()
            process = None
            stats = {}
            original = ui.speaker.notify

            def receipt(i, status):
                reports.put(status)
                original(i, status)
            ui.speaker.notify = receipt

            def hidden_avatar():
                nonlocal process
                a = ui.avatar
                a.profile = TemporaryDirectory(prefix="amadeus-kurisu-render-", ignore_cleanup_errors=True)
                argv = command(a.browser, a.profile.name, a.host.url, headless=True)
                argv[-1:-1] = ["--remote-debugging-port=0", "--window-size=490,640"]
                a.process = subprocess.Popen(argv, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                process = subprocess.Popen(["node", str(Path(__file__).with_name("live2d_probe.mjs")),
                                            a.profile.name, a.host.url], stdout=subprocess.PIPE,
                                            text=True, encoding="utf-8")
                def read():
                    try:
                        for line in process.stdout:
                            f = json.loads(line)
                            frames.put((f["ready"], f["mouth"], f["error"]))
                    except (ValueError, OSError):
                        return
                Thread(target=read, daemon=True).start()

            def next_frame():
                r = None
                while True:
                    try:
                        r = frames.get_nowait()
                    except Empty:
                        return r
                    if r[2]:
                        raise AssertionError(r[2])

            def active_mouth():
                p = next_frame()
                return bool(p and p[1] > .11)

            def wait(predicate, seconds, why):
                end = monotonic() + seconds
                while monotonic() < end:
                    root.update()
                    if predicate():
                        return
                    sleep(.012)
                raise AssertionError(why)

            def send(text):
                ui.entry.insert(0, text)
                ui.send_btn.invoke()

            def exercise():
                try:
                    assert session.provider.model == GEMMA and style == "F1"
                    assert kw["qwen_voice"] == expected_voice and ui.voiced.get()
                    assert Path(session.path).is_relative_to(Path(tmp))
                    wait(lambda: ui.avatar is not None and (frame := next_frame()) and frame[0],
                         38, "no real Live2D")
                    wait(lambda: voices and voices[0].local.ready, 28, "no warm Kurisu CPU process")
                    actual = voices[0]
                    send(QUESTIONS[0])
                    wait(lambda: actual.local.synthesizing and not ui.busy, 125, "first Qwen synthesis did not start")
                    print("actual synthesis active; interrupting",flush=True)
                    first = actual.local.process
                    children.append(first)
                    started = monotonic()
                    ui.stop()
                    wait(lambda: first.poll() is not None and not actual.local.synthesizing, 3,
                         "Esc during synthesis left child running")
                    stats["escaped_synthesis_ms"] = round(1000*(monotonic()-started))
                    assert reports.empty() and not actual.has_fallback

                    print("esc synthesized cancelled",stats,flush=True)
                    sent = monotonic()
                    send(QUESTIONS[1])
                    wait(active_mouth, 55, "next real Kurisu speech never started")
                    second = actual.local.process
                    assert second and second.pid != first.pid and not actual.has_fallback and actual.rate == 24000
                    children.append(second)
                    stats["resumed_mouth_s"] = round(monotonic()-sent,2)
                    started = monotonic()
                    ui.stop()
                    wait(lambda: (row := next_frame()) is not None and row[1] < .035, 2,
                         "Esc during playback did not close actual mouth")
                    stats["escaped_playback_ms"] = round(1000*(monotonic()-started))
                    assert reports.empty()

                    sent = monotonic()
                    send(QUESTIONS[2])
                    wait(active_mouth, 125, "third turn failed after playback interrupt")
                    stats["third_mouth_s"] = round(monotonic()-sent,2)
                    wait(lambda: not reports.empty(), 40, "24 kHz output did not drain")
                    assert reports.get_nowait()=="drained" and not actual.has_fallback
                    assert actual.rate == 24000
                    with closing(sqlite3.connect(session.path)) as db:
                        assert db.execute("SELECT count(*) FROM turns WHERE status='done'").fetchone()[0] == 3
                    print("Kurisu Live2D + " + ("synthetic text fixture" if fixture else "Gemma") +
                          " + 24k actual audio",json.dumps(stats),flush=True)
                except BaseException as exc:
                    active = voices[0] if voices else None
                    print("isolated smoke status",ui.status.get(),ui.busy,ui.voiced.get(),
                          "fallback",bool(active and active.has_fallback),
                          "fallback-type", getattr(active,"last_error",None),
                          "worker-ready",bool(active and active.local.ready),
                          "synth",bool(active and active.local.synthesizing),
                          "reports",list(reports.queue),flush=True)
                    print(ui.log.get("1.0","end").strip(),flush=True)
                    errors.append(exc)
                finally:
                    if process:
                        if process.poll() is None:
                            process.terminate()
                            process.wait(2)
                        process.stdout.close()
                    ui.close()

            with patch.object(ui.avatar, "show", hidden_avatar):
                root.after(180, exercise)
                root.mainloop()
            root.mainloop = lambda: None
            return ui

        with patch.dict(os.environ, {"LOCALAPPDATA": tmp}), patch.object(sys,"argv",["desktop",*args]), \
                patch.object(desktop,"KurisuOrFixed",voice), patch.object(desktop,"Window",window):
            desktop.main()
        if errors:
            raise errors[0]
        assert all(p.poll() is not None for p in children)
        print("No own TTS child remains after closing the one-click client.",flush=True)


if __name__ == "__main__":
    import argparse
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--pilot", action="store_true")
    cli.add_argument("--fixture", action="store_true", help="Use synthetic text without claiming Gemma was tested")
    args = cli.parse_args()
    run(pilot=args.pilot, fixture=args.fixture)

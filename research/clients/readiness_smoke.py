"""Hidden Windows readiness smoke with disposable records and no audio."""
import argparse
from contextlib import closing
from pathlib import Path
import sqlite3
import re
from unittest.mock import patch
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic, sleep
import tkinter as tk

from amadeus import desktop
from amadeus.local import GEMMA
from amadeus.local_readiness import LocalReadiness, ReadinessJobs, inspect
from amadeus.providers import Mock
from amadeus.session import Session


class DelayedReply(Mock):
    name = "ollama"
    model = GEMMA

    def __init__(self, gate):
        super().__init__(0)
        self.gate = gate

    def stream(self, body, emit):
        if not self.gate.wait(6):
            raise RuntimeError("test reply release timeout")
        return super().stream(body,emit)


def run(real=False, launcher=False):
    old_released, old_started, answer = Event(), Event(), Event()
    modes = iter(("old","offline","current"))
    def reads(model):
        assert model == GEMMA
        kind=next(modes)
        if kind == "old":
            old_started.set()
            assert old_released.wait(4)
            return LocalReadiness("responsive",False,False)
        if kind == "offline":
            return LocalReadiness("unreachable")
        return LocalReadiness("responsive",True,False)

    with TemporaryDirectory(prefix="amadeus-readiness-") as tmp:
        path=Path(tmp)/"readiness.sqlite3"
        root=tk.Tk()
        root.withdraw()
        session=Session(path,DelayedReply(answer))
        if launcher:
            from amadeus.playback import Speaker
            command=Path("Amadeus-Live2D.cmd").read_text(encoding="ascii")
            flags=re.search(r"-m amadeus.desktop ([^\r\n]+)",command)[1].split()
            assert flags[:3] == ["--local","--model",GEMMA] and "--live2d" in flags
            style=flags[flags.index("--voice")+1]
            session.motion = True
            # Neither rendering startup nor audio/model warmups belong to the check.
            def no_warm_speaker(*args, **kwargs):
                kwargs["warmup"] = False
                return Speaker(*args, **kwargs)
            capture_patch = patch.object(session,"prepare_capture")
            avatar_patch = patch.object(desktop.Window,"show_avatar")
            capture = capture_patch.start()
            avatar = avatar_patch.start()
            try:
                with patch.object(desktop,"Speaker",side_effect=no_warm_speaker):
                    window=desktop.Window(root,session,style,live2d=True)
                window.voiced.set(False)
            except Exception:
                capture_patch.stop()
                avatar_patch.stop()
                raise
        else:
            window=desktop.Window(root,session)
        window.readiness_jobs=ReadinessJobs(reads)
        def wait(pred,timeout=5):
            end=monotonic()+timeout
            while monotonic()<end:
                root.update()
                if pred():
                    return
                sleep(.006)
            raise AssertionError("timed out waiting for readiness milestone")
        def rows():
            with closing(sqlite3.connect(path)) as database:
                return database.execute("SELECT count(*) FROM turns").fetchone()[0]
        try:
            wait(lambda:not window.busy)
            speaker=window.speaker.ticket
            window.readiness_btn.invoke()
            panel=window.readiness_panel
            panel.win.withdraw()
            wait(old_started.is_set)
            assert speaker is window.speaker.ticket and not window.busy and rows()==0
            window.privacy.invoke()
            wait(lambda:window.private and not window.busy)
            assert window.readiness_btn["state"]=="disabled"
            assert window.readiness_panel is None and not panel.win.winfo_exists()
            old_released.set()
            window.readiness_jobs.worker.join(2)
            assert window.readiness_jobs.take() is None and rows()==0
            window.privacy.invoke()
            wait(lambda:not window.private and not window.busy)
            window.readiness_btn.invoke()
            panel=window.readiness_panel
            panel.win.withdraw()
            wait(lambda:"未响应" in panel.model.get())
            assert rows()==0
            panel.button.invoke()
            wait(lambda:"已登记" in panel.model.get())
            assert "未驻留" in panel.model.get() and "未检查麦克风" in panel.features.get()
            assert rows()==0 and not window.voiced.get()
            if launcher:
                report = panel.features.get()
                assert "固定声 F1" in report and "SenseVoice" in report and "表现控制器" in report
                assert "角色浏览器" in report and "角色资源：摘要通过" in report, report
                assert avatar.call_count == 1  # startup idle hook only; refresh didn't reopen

            if real:
                window.close_readiness()
                window.readiness_jobs=ReadinessJobs(inspect)
                window.readiness_btn.invoke()
                panel=window.readiness_panel
                panel.win.withdraw()
                wait(lambda:"已响应" in panel.model.get(),5)
                assert "已登记" in panel.model.get(), panel.model.get()
                assert rows()==0
            window.close_readiness()
            window.entry.insert(0,"解释玻璃为什么透明。")
            window.send_btn.invoke()
            wait(lambda:window.status.get()==desktop.LOCAL_WAIT,4)
            window.stop()
            assert desktop.LOCAL_WAIT != window.status.get()
            answer.set()
            wait(lambda:not window.busy)
            assert window.status.get()=="已停止输出"
            assert window.speaker.readiness()==("idle","untested")
            print("readiness smoke OK; private, stale-result, recheck, wait-label, stop; real =",real)
        finally:
            old_released.set()
            answer.set()
            window.close()
            window.speaker.close()
            session.worker.join(2)
            if launcher:
                capture_patch.stop()
                avatar_patch.stop()


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--real",action="store_true",help="query current local Ollama using GET only")
    parser.add_argument("--launcher",action="store_true",help="use original Live2D launcher flags with model/audio/startup hooks isolated")
    args=parser.parse_args()
    run(args.real,args.launcher)


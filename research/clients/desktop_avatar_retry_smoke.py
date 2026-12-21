"""Original Windows Live2D flow with actual Tk, isolated synthetic host and process."""
from contextlib import closing
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
from tempfile import TemporaryDirectory
from threading import Event, current_thread
from time import monotonic, sleep
from unittest.mock import patch

from amadeus import avatar, desktop
from amadeus.capture import HoldRecorder
from amadeus.local import GEMMA
from amadeus.motion import Pose
from amadeus.readiness_panel import ReadinessPanel

DRAFT = "这句保留在输入框，不要送出。"
ANSWER = "紙を折ってみましょう。｜可以试着折纸。\n"
ROLE = {"index.html":b"only a synthetic role asset"}


def run():
    repo=Path(desktop.__file__).resolve().parents[1]
    args=re.search(r"-m amadeus.desktop ([^\r\n]+)",(repo/"Amadeus-Live2D.cmd").read_text("ascii"))[1].split()
    actual=desktop.Window
    requests, hosts, launch, reads, errors, finished = [], [], [], [], [], []
    held=Event()
    held.set()
    options={"files":False, "browser":False, "process":True}

    def inspect_files(*, model):
        assert model == "auto"
        reads.append(current_thread().name)
        if not held.wait(12):
            raise AssertionError("fixture assets timed out")
        if not options["files"]:
            raise FileNotFoundError("synthetic missing role")
        return ROLE

    def browser():
        if not options["browser"]:
            raise FileNotFoundError("synthetic missing browser")
        return Path("ISOLATED_FIXTURE_BROWSER.exe")

    class Host:
        def __init__(self, files):
            assert files is ROLE and not any(not h.closed for h in hosts)
            self.url="http://127.0.0.1:1/only-a-fixture/index.html"
            self.closed=False
            self.frames=0
            hosts.append(self)
        def reset(self):
            pass
        def update(self, pose):
            assert isinstance(pose,Pose)
            self.frames+=1
        def close(self):
            self.closed=True

    class Process:
        def __init__(self,args,**kwargs):
            assert args[0]=="ISOLATED_FIXTURE_BROWSER.exe" and args[-1].startswith("--app=http://127.0.0.1:")
            self.profile=Path(args[1].split("=",1)[1])
            self.running=True
            if not options["process"]:
                raise OSError("fixture process did not start")
            launch.append(self)
        def poll(self):
            return None if self.running else 0
        def terminate(self):
            self.running=False
        def wait(self, timeout):
            assert not self.running
            return 0

    class Controller:
        def pose(self,*_):
            return Pose()

    def provider(_self,body,emit,_preview,stop):
        requests.append(json.loads(body)["messages"][-1]["content"])
        emit(ANSWER)

    class EmptyInput:
        def __init__(self, _):
            pass
        def start(self):
            pass
        def abort(self):
            pass
        def close(self):
            pass

    class DormantVoice:
        rate=16000
        def generate(self, _):
            return []

    with TemporaryDirectory(prefix="amadeus-avatar-retry-smoke-") as tmp:
        path=Path(tmp)/"Amadeus"/"p1.sqlite3"
        def make(root,session,style,**requested):
            root.attributes("-alpha",0.0)
            ui=actual(root,session,style,**requested)
            assert style=="F1" and session.persona=="kurisu-v3" and session.provider.model==GEMMA
            assert Path(session.path)==path
            root.report_callback_exception=lambda _kind,exc,_tb:errors.append(exc)
            finished.append((session,ui.speaker))
            def wait(predicate,seconds=4):
                end=monotonic()+seconds
                while monotonic()<end:
                    root.update()
                    if errors:
                        raise errors[0]
                    if predicate():
                        return
                    sleep(.005)
                raise AssertionError(ui.avatar_btn.cget("text"))
            def retry():
                assert ui.avatar_btn.cget("text")=="重试角色"
                ui.avatar_btn.invoke()
                assert ui.avatar_retry is not None
            def chat(q):
                ui.entry.insert(0,q)
                ui.send_btn.invoke()
                wait(lambda:q in requests and not ui.busy)
            def state():
                return (ui.entry.get(),ui.session,ui.speaker,ui.speaker.sink,ui.voiced.get(),ui.speaker.ticket,ui.log.get("1.0","end"))
            def verify():
                closed=False
                try:
                    wait(lambda:not ui.busy and root.winfo_viewable())
                    assert not ui.avatar and not hosts
                    ui.voiced.set(False)
                    chat("合成独立对话，不是任何用户记录。")
                    ui.entry.insert(0,DRAFT)
                    before=state()

                    # Manual retry still refuses missing/mismatched materials.
                    options["browser"]=True
                    retry()
                    wait(lambda:ui.avatar_retry is None)
                    assert not hosts and not launch and state()[:6]==before[:6]

                    # A browser launch error after successful preflight becomes retryable.
                    options.update(files=True,process=False)
                    retry()
                    wait(lambda:ui.avatar_retry is None)
                    assert len(hosts)==1 and not launch and ui.avatar_launch_failed
                    assert not hosts[0].closed

                    # Worker may inspect while Tk handles text; repeat clicks
                    # cannot create a second worker or concurrent sidecar.
                    options["process"]=True
                    held.clear()
                    start=len(reads)
                    retry()
                    wait(lambda:len(reads)==start+1)
                    ui.show_avatar()
                    ui.avatar_btn.invoke()
                    assert len(reads)==start+1 and not launch
                    ui.entry.insert("end","保留后续编辑")
                    held.set()
                    wait(lambda:len(launch)==1 and hosts[-1].frames>=2)
                    assert hosts[0].closed and ui.avatar_btn.cget("text")=="打开角色"
                    assert state()[1:6]==before[1:6] and ui.entry.get()==DRAFT+"保留后续编辑"
                    assert "可以试着折纸" in state()[-1] and requests==["合成独立对话，不是任何用户记录。"]
                    ui.avatar_btn.invoke()
                    assert len(launch)==1

                    # Mark a prior browser dead, fail its normal reopen, then
                    # hold a new asset check while entering private mode.
                    launch[-1].terminate()
                    options["process"]=False
                    ui.avatar_btn.invoke()
                    assert ui.avatar_launch_failed
                    options["process"]=True
                    held.clear()
                    retry()
                    wait(lambda:len(reads)==4 and ui.avatar_worker.is_alive())
                    ui.privacy.invoke()
                    wait(lambda:ui.private and not ui.busy)
                    assert ui.avatar_retry is None and str(ui.avatar_btn.cget("state"))=="disabled"
                    held.set()
                    wait(lambda:not ui.avatar_worker.is_alive())
                    assert len(launch)==1 and len(hosts)==2
                    ui.privacy.invoke()
                    wait(lambda:not ui.private and not ui.busy)
                    ready=ReadinessPanel(ui)
                    ready.snapshot()
                    assert "点「重试角色」" in ready.features.get()
                    ready.close()
                    assert len(launch)==1

                    held.clear()
                    retry()
                    wait(lambda:len(reads)==5 and ui.avatar_worker.is_alive())
                    ui.press()  # empty synthetic input, no device or ASR
                    assert ui.recorder is not None and ui.avatar_retry is None
                    ui.release()
                    wait(lambda:not ui.recorder and not ui.busy)
                    held.set()
                    wait(lambda:not ui.avatar_worker.is_alive())
                    assert len(launch)==1 and len(hosts)==2

                    held.clear()
                    retry()
                    thread=ui.avatar_worker
                    wait(lambda:len(reads)==6 and thread.is_alive())
                    ui.close()
                    closed=True
                    held.set()
                    thread.join(3)
                    assert not thread.is_alive() and ui.avatar_retry_timer is None
                    assert len(launch)==1 and len(hosts)==2 and all(h.closed for h in hosts)
                except BaseException as exc:
                    errors.append(exc)
                finally:
                    held.set()
                    if not closed:
                        ui.close()
            root.after(80,verify)
            root.mainloop()
            root.mainloop=lambda:None
            return ui
        def temporary_profile(**kwargs):
            return TemporaryDirectory(dir=tmp,**kwargs)
        with patch.dict(os.environ,{"LOCALAPPDATA":tmp}),patch.object(sys,"argv",["desktop",*args]), \
             patch.object(desktop,"Window",make),patch.object(desktop,"Controller",Controller), \
             patch.object(desktop.LocalOllama,"start",return_value=True), \
             patch.object(desktop.Ollama,"stream_with_preview",provider), \
             patch.object(desktop,"JapaneseVoice",return_value=DormantVoice()), \
             patch.object(desktop.Session,"prepare_capture",return_value=None), \
             patch.object(desktop,"HoldRecorder",side_effect=lambda notify:HoldRecorder(notify,EmptyInput)), \
             patch.object(avatar,"find_browser",browser),patch.object(avatar,"load_files",inspect_files), \
             patch.object(avatar,"AvatarHost",Host),patch.object(avatar,"Popen",Process), \
             patch.object(avatar,"TemporaryDirectory",temporary_profile):
            desktop.main()
        if errors:
            raise errors[0]
        assert all(not session.worker.is_alive() and not speaker.worker.is_alive() for session,speaker in finished)
        assert launch and all(not pr.running and not pr.profile.exists() for pr in launch)
        assert len(reads)==6 and set(reads)=={"avatar-prepare"}
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
            result=db.execute("select question,status from turns").fetchall()
        assert result==[("合成独立对话，不是任何用户记录。","done")]
    print("Windows Tk: recover missing role/browser and failed launch in place; no duplicate hosts, "
          "unchanged draft/chat/voice, no late result after recording/private/close, and isolated cleanup verified.")


if __name__=="__main__":
    run()

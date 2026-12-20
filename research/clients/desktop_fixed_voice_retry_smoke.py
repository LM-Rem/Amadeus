"""Hidden native Windows Tk and real Speaker, with synthesized failure receipts only."""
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
from amadeus.local import GEMMA

LINES=(
    ("最初の折り目です。","这是第一道折痕。"),
    ("次は紙を返してね。","接着把纸翻过来。"),
    ("角をそろえましょう。","最后把纸角对齐。"),
)
A,B,C=(pair[0] for pair in LINES)
QUESTION="请讲解合成的折纸动作。"
INCOMPLETE="这一轮模拟生成中途失败。"
PRIVATE_PENDING="这一轮静音前出现故障。"
NEW="这是不同的合成问题。"
NEXT="准备切换到私密的公开问题。"


def run():
    repo=Path(desktop.__file__).resolve().parents[1]
    args=re.search(r"-m amadeus.desktop ([^\r\n]+)",(repo/"Amadeus-Live2D.cmd").read_text("ascii"))[1].split()
    Window=desktop.Window
    release=Event()
    device_entered=Event()
    requests,generated,played,engines,alerts,errors,threads=[],[],[],[],[],[],[]
    fault={"synthesis":B,"output":C,"block":None}
    def wire(pair):
        return "｜".join(pair)+"\n"

    def provider(_self,body,emit,_preview,stop):
        q=json.loads(body)["messages"][-1]["content"]
        requests.append(q)
        if q==QUESTION:
            emit(wire(LINES[0]))
            emit(wire(LINES[1]))
            assert release.wait(8)
            emit(wire(LINES[2]))
        else:
            emit(wire(LINES[0]))
            if q==INCOMPLETE:
                raise Refused("仅为合成模型故障")

    class Voice:
        rate=16000
        def __init__(self, style):
            assert style=="F1"
            engines.append(self)
            self.closed=False
        def prime(self, stop):
            pass
        def generate(self,text):
            generated.append((self,text))
            if fault["synthesis"]==text:
                fault["synthesis"]=None
                raise RuntimeError("合成固定声故障")
            return text
        def close(self):
            self.closed=True

    def sink(text, _rate, stop):
        if fault["output"]==text:
            fault["output"]=None
            raise OSError("合成声卡故障")
        if fault["block"]==text:
            fault["block"]=None
            device_entered.set()
            assert stop.wait(7)
        else:
            played.append(text)

    with TemporaryDirectory(prefix="amadeus-fixed-voice-retry-") as tmp:
        path=Path(tmp)/"Amadeus"/"p1.sqlite3"
        def create(root, session, style, **options):
            root.attributes("-alpha",0.0)
            ui=Window(root,session,style,**options)
            assert style=="F1" and options["live2d"] and session.provider.model==GEMMA and session.path==path
            assert ui.voiced.get()
            ui.speaker.sink=sink
            def fault_report(ticket):
                alerts.append(ticket)
                ui.speech_failed(ticket)
            ui.speaker.on_failure=fault_report
            threads.append((session,ui.speaker))
            root.report_callback_exception=lambda _kind,exc,_tb:errors.append(exc)

            def wait(pred,seconds=4):
                end=monotonic()+seconds
                while monotonic()<end:
                    root.update()
                    if errors:
                        raise errors[0]
                    if pred():
                        return
                    sleep(.006)
                raise AssertionError(f"{ui.status.get()} {ui.resume_btn.configure('text')} {requests!r} {played!r}")

            def send(q):
                ui.entry.insert(0,q)
                ui.send_btn.invoke()

            def retry_ready():
                return not ui.busy and ui.resume_btn.cget("text")=="重试朗读" and ui.resume_btn.cget("state")=="normal"

            def verify():
                try:
                    wait(lambda:not ui.busy)
                    send(QUESTION)
                    wait(lambda:ui.busy and ui.resume.failed)
                    original=ui.ticket
                    assert ui.speaker.failure_receipts(original)=={1} and played==[A]
                    assert alerts==[original] and engines[0].closed
                    assert ui.resume_btn.cget("state")=="disabled" and len(generated)==2
                    release.set()
                    wait(retry_ready)
                    assert [p[1] for p in ui.resume.remaining()]==[B,C]
                    assert requests==[QUESTION] and played==[A]

                    ui.resume_btn.invoke()
                    first_retry=ui.ticket
                    assert first_retry is not original
                    wait(lambda:len(alerts)==2 and retry_ready())
                    assert alerts[-1] is first_retry and ui.speaker.failure_receipts(first_retry)=={2}
                    assert played==[A,B] and len(engines)==2
                    assert [p[1] for p in ui.resume.remaining()]==[C]

                    fault["block"]=C
                    ui.resume_btn.invoke()
                    wait(device_entered.is_set)
                    assert not ui.resume.failed and not ui.busy
                    ui.stop()
                    assert ui.resume.paused and ui.resume_btn.cget("text")=="继续朗读"
                    ui.resume_btn.invoke()
                    wait(lambda:played==[A,B,C] and ui.speaker.drained_for(ui.ticket)=={3})
                    assert requests==[QUESTION]

                    send(NEW)
                    session.events.put(("audio_error",original))
                    session.events.put(("audio_error",first_retry))
                    wait(lambda:not ui.busy and played==[A,B,C,A])
                    assert ui.resume_btn.cget("text")=="继续朗读" and not ui.resume.failed

                    fault["output"]=A
                    send(INCOMPLETE)
                    wait(lambda:not ui.busy)
                    assert not ui.resume.failed and not retry_ready()

                    fault["output"]=A
                    send(PRIVATE_PENDING)
                    wait(retry_ready)
                    ui.voice.invoke()  # Turn off the real checkbox command.
                    assert not ui.resume.failed and not retry_ready()
                    ui.voice.invoke()

                    fault["output"]=A
                    send(NEXT)
                    wait(retry_ready)
                    private_ticket=ui.ticket
                    ui.privacy.invoke()
                    wait(lambda:not ui.busy and ui.private)
                    session.events.put(("audio_error",private_ticket))
                    wait(lambda:session.events.empty())
                    assert not ui.resume.failed and not ui.resume.blocks and ui.resume_btn.cget("state")=="disabled"
                    ui.privacy.invoke()
                    wait(lambda:not ui.private and not ui.busy)
                    assert ui.resume_btn.cget("state")=="disabled" and not ui.voiced.get()
                    assert requests==[QUESTION,NEW,INCOMPLETE,PRIVATE_PENDING,NEXT]
                except BaseException as exc:
                    errors.append(exc)
                finally:
                    release.set()
                    ui.close()

            root.after(80, verify)
            root.mainloop()
            root.mainloop=lambda:None
            return ui

        with patch.dict(os.environ,{"LOCALAPPDATA":tmp}),patch.object(sys,"argv",["desktop",*args]), \
             patch.object(desktop,"Window",create),patch.object(desktop.LocalOllama,"start",return_value=True), \
             patch.object(desktop,"Controller",side_effect=OSError("renderer intentionally absent")), \
             patch.object(desktop,"HoldRecorder",side_effect=AssertionError("no physical input")), \
             patch.object(desktop,"JapaneseVoice",Voice),patch.object(desktop.Ollama,"stream_with_preview",provider):
            desktop.main()
        if errors:
            raise errors[0]
        assert all(not session.worker.is_alive() and not player.worker.is_alive() for session,player in threads)
        assert all(engine.closed for engine in engines)
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
            turns=db.execute("select question,status from turns order by rowid").fetchall()
        assert [q for q,_ in turns]==requests
    print("Windows Tk: failed synthesis reinitializes same F1; failed device uses only undrained blocks. "
          "Wait for valid complete reply, explicit retries, old tickets, Esc/resume, next reply, mute, and private passed.")


if __name__=="__main__":
    run()

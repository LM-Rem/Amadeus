"""Windows Tk + real workers, injected provider, pointer, input, ASR and silent output."""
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

from amadeus import desktop, session as sessions
from amadeus.capture import HoldRecorder

DRAFT = "这句由合成转写留作草稿"
ANSWER = "折り目をつけてね。｜先折一道线。\n"


def run():
    if os.name != "nt":
        raise RuntimeError("Windows Tk hold test only")
    repo = Path(desktop.__file__).resolve().parents[1]
    args = re.search(r"-m amadeus.desktop ([^\r\n]+)", (repo/"Amadeus-Live2D.cmd").read_text("ascii"))[1].split()
    Window = desktop.Window
    requests, holds, live, errors, chunks, opened, device_closed = [], {}, [], [], [], [], []
    block_output = Event()
    entered_output = Event()
    block_output.set()
    gestures = {"held": True,"focus": True,"space": False}

    def provider(_self,body,emit,_preview,stop):
        q = json.loads(body)["messages"][-1]["content"]
        requests.append(q)
        if q in holds:
            gate, says = holds[q]
            if says:
                emit(ANSWER)
            if not gate.wait(12):
                raise AssertionError("fixture provider gate timed out")
            if stop.is_set():
                raise KeyboardInterrupt()
        if q not in holds or not holds[q][1]:
            emit(ANSWER)

    class SilentVoice:
        rate = 16000
        def generate(self, _):
            return None

    class FixtureStream:
        # A valid-size dummy buffer; any attempt to operate a real device is a test failure.
        def __init__(self, callback):
            self.callback = callback
            opened.append(self)
        def start(self):
            self.callback(b"\x80\x01"*4096,4096,None,False)
        def abort(self):
            pass
        def close(self):
            device_closed.append(self)

    def recognize(_decoder, pcm):
        assert len(pcm)==8192
        chunks.append(pcm)
        return DRAFT

    def output(_samples,_rate,ticket):
        entered_output.set()
        assert block_output.wait(10)
        assert ticket.is_set() or not holds

    with TemporaryDirectory(prefix="amadeus-hold-interrupt-") as temp:
        path=Path(temp)/"Amadeus"/"p1.sqlite3"
        def create(root,session,style,**options):
            root.attributes("-alpha",0.0)
            ui=Window(root,session,style,**options)
            assert style=="F1" and options["live2d"] and not ui.bridge and session.path==path
            ui.speaker.sink=output
            root.report_callback_exception=lambda _kind,exc,_tb:errors.append(exc)
            live.append((session,ui.speaker))

            def spin(condition,seconds=3):
                end=monotonic()+seconds
                while monotonic()<end:
                    root.update()
                    if errors:
                        raise errors[0]
                    if condition():
                        return
                    sleep(.006)
                raise AssertionError(ui.status.get())

            def tick(n=.09):
                until=monotonic()+n
                spin(lambda:monotonic()>=until)

            def send(i, *, voice=False, held=True):
                phrase=f"验证纸桥的第 {i} 个合成问题。"
                if held:
                    holds[phrase]=(Event(),voice)
                ui.entry.insert(0,phrase)
                ui.send_btn.invoke()
                if held:
                    spin(lambda:phrase in requests and ui.busy)
                return holds[phrase][0] if held else None

            def push():
                ui.talk.event_generate("<ButtonPress-1>",x=3,y=3)
                assert ui.voice_interrupt and ui.voice_interrupt_timer
                assert ui.talk.cget("text")=="松开取消" and ui.recorder is None

            def up():
                ui.talk.event_generate("<ButtonRelease-1>",x=3,y=3)

            def key_binding(sequence, type_):
                # Exercise the real Tk callback without raising/focusing a hidden
                # test window on the user's desktop. Only keyboard/focus state is injected.
                binding=ui.talk.bind(sequence)
                command=re.search(r"\[([^ ]+) ",binding)[1]
                return root.tk.call(command, 1,"??","??","??",32,0,0,"??",3,3,
                                    " ",0,"space",32,str(ui.talk),type_,3,3,"??")

            def key_down():
                gestures["space"]=True
                assert key_binding("<KeyPress-space>",2)=="break"

            def key_up():
                gestures["space"]=False
                assert key_binding("<KeyRelease-space>",3)=="break"

            def no_open(count):
                tick()
                assert len(opened)==count and ui.recorder is None

            def get_draft(first,finish=up):
                spin(lambda:ui.recorder is not None and "录音中" in ui.status.get())
                assert len(opened)==first
                finish()
                spin(lambda:not ui.busy and ui.entry.get()==DRAFT)
                assert len(device_closed)==first and chunks[-1]==b""
                assert DRAFT not in requests
                ui.entry.delete(0,"end")

            def verify():
                closed=False
                try:
                    spin(lambda:not ui.busy and root.winfo_viewable())
                    # Old reply is still generating and its old output is still draining.
                    block_output.clear()
                    gate = send(1,voice=True)
                    spin(entered_output.is_set)
                    assert ui.talk.cget("text")=="按住插话"
                    ui.entry.insert(0,"保留已输入的草稿")
                    ui.talk.event_generate("<ButtonPress-1>",x=3,y=3)
                    assert not ui.voice_interrupt and not ui.stop_event.is_set()
                    assert ui.entry.get()=="保留已输入的草稿"
                    ui.entry.delete(0,"end")
                    ui.press()
                    assert ui.voice_interrupt is None  # no press event, never stages
                    push()
                    session.events.put(("ready",Event()))
                    no_open(0)
                    assert ui.busy and not ui.voice_interrupt.ready
                    gate.set()
                    spin(lambda:ui.voice_interrupt is not None and ui.voice_interrupt.ready and not ui.busy)
                    no_open(0)  # ready is not the same as the actual output return
                    block_output.set()
                    get_draft(1)
                    ui.voiced.set(False)

                    # Different ways to cancel the still-held pending instruction.
                    for label in ("release","lost release","focus","esc","leave","minimize","timeout","draft"):
                        gate=send(label)
                        push()
                        if label=="release":
                            up()
                        elif label=="lost release":
                            gestures["held"]=False
                        elif label=="focus":
                            gestures["held"]=False
                            root.event_generate("<FocusOut>")
                        elif label=="esc":
                            ui.stop()
                        elif label=="leave":
                            ui.talk.event_generate("<Leave>",x=-1,y=-1)
                        elif label=="minimize":
                            root.withdraw()
                        elif label=="timeout":
                            ui.voice_interrupt.deadline=monotonic()-.01
                        elif label=="draft":
                            ui.entry.insert(0,"这句由用户自己编辑")
                            ui.entry.delete(0,"end")
                        spin(lambda:ui.voice_interrupt is None)
                        gestures["held"]=True
                        gate.set()
                        spin(lambda:not ui.busy)
                        if label=="minimize":
                            root.deiconify()
                            spin(root.winfo_viewable)
                        no_open(1)

                    # A reply's model is already ready, but audio is continuing.
                    block_output.clear()
                    entered_output.clear()
                    ui.voiced.set(True)
                    send("tail",held=False)
                    spin(lambda:entered_output.is_set() and not ui.busy)
                    push()
                    assert ui.voice_interrupt.ready
                    no_open(1)
                    ui.privacy.invoke()
                    spin(lambda:ui.private and not ui.busy)
                    block_output.set()
                    no_open(1)
                    ui.talk.event_generate("<ButtonPress-1>",x=3,y=3)
                    no_open(1)
                    ui.privacy.invoke()
                    spin(lambda:not ui.private and not ui.busy)
                    # Existing ordinary idle gesture still opens immediately.
                    ui.press()
                    get_draft(2)

                    assert not ui.entry.bind("<KeyPress-space>") and not root.bind("<KeyPress-space>")
                    gestures["space"]=True
                    key_binding("<FocusIn>",9)
                    key_down()
                    no_open(2)  # focus brought a held repeat from outside, not an explicit hold
                    key_up()
                    key_down()
                    spin(lambda:ui.keyboard_recorder and "录音中" in ui.status.get())
                    key_down()
                    up()  # mouse release must not finish keyboard recording
                    assert not ui.keyboard_recorder.release.is_set()
                    get_draft(3,key_up)

                    gate=send("keyboard cancelled")
                    key_down()
                    assert ui.voice_interrupt.keyboard
                    key_up()
                    gate.set()
                    spin(lambda:not ui.busy)
                    no_open(3)

                    gate=send("keyboard handoff")
                    key_down()
                    assert ui.voice_interrupt.keyboard and ui.recorder is None
                    ui.talk.event_generate("<Leave>",x=-1,y=-1)
                    no_open(3)  # pointer leaving is irrelevant to a focused keyboard press
                    gate.set()
                    get_draft(4,key_up)

                    # A late/unrouted release and a lost focus each discard the buffer.
                    for label in ("missing key-up","focus-out","esc"):
                        key_down()
                        spin(lambda:ui.keyboard_recorder is not None and "录音中" in ui.status.get())
                        if label=="missing key-up":
                            gestures["space"]=False
                        elif label=="focus-out":
                            gestures["focus"]=False
                            key_binding("<FocusOut>",10)
                        else:
                            ui.stop()
                        spin(lambda:ui.recorder is None)
                        gestures["focus"]=True
                        if label!="missing key-up":
                            key_down()  # auto-repeat cannot re-arm after cancellation
                            assert ui.recorder is None
                        key_up()
                        assert not ui.entry.get()

                    gate=send("close")
                    key_down()
                    assert ui.voice_interrupt.keyboard
                    ui.close()
                    closed=True
                    gate.set()
                    assert ui.voice_interrupt is None and ui.voice_interrupt_timer is None
                except BaseException as exc:
                    errors.append(exc)
                finally:
                    block_output.set()
                    for gate,_ in holds.values():
                        gate.set()
                    if not closed:
                        ui.close()

            root.after(80,verify)
            root.mainloop()
            root.mainloop=lambda:None
            return ui

        with patch.dict(os.environ,{"LOCALAPPDATA":temp}),patch.object(sys,"argv",["desktop",*args]), \
             patch.object(Window,"interrupt_held",lambda _:gestures["held"]), \
             patch.object(Window,"keyboard_focused",lambda _:gestures["focus"]), \
             patch.object(desktop,"space_held",lambda:gestures["space"]), \
             patch.object(desktop,"Window",create),patch.object(desktop.LocalOllama,"start",return_value=True), \
             patch.object(desktop,"Controller",side_effect=OSError("no browser or motion in the test")), \
             patch.object(desktop,"JapaneseVoice",return_value=SilentVoice()), \
             patch.object(desktop,"HoldRecorder",side_effect=lambda notify:HoldRecorder(notify,FixtureStream)), \
             patch.object(desktop.Ollama,"stream_with_preview",provider), \
             patch.object(sessions,"Transcriber",return_value=object()),patch.object(sessions,"recognize",recognize):
            desktop.main()
        if errors:
            raise errors[0]
        for session,speaker in live:
            assert not session.worker.is_alive() and not speaker.worker.is_alive()
        assert len(opened)==len(device_closed)==7 and len(chunks)==4
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True)) as db:
            turns=db.execute("SELECT question,status FROM turns ORDER BY rowid").fetchall()
        assert len(turns)==13 and all(q!=DRAFT for q,_ in turns)
        assert [status for _,status in turns].count("done")==1
    print("Actual .cmd parameters and Windows Tk: output and model stop fences, no post-release recording, "
          "focus/leave/minimize/Esc/timeout/draft/private/close, ordinary press and draft-only verified. "
          "Keyboard scope, repeat, mixed gestures, draft-only and cancel fences verified.")


if __name__=="__main__":
    run()

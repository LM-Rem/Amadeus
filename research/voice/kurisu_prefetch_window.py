"""Hidden Tk privacy/turn trace over the real 0.6B worker and paced Windows-output controller."""
import tempfile
import tkinter as tk
from pathlib import Path
from time import monotonic, sleep
from unittest.mock import patch

from amadeus import desktop
from amadeus.local import Ollama, GEMMA, decode_pair
from amadeus.motion import Output, IDLE
from amadeus.session import Session
from research.voice.kurisu_prefetch_probe import MEDIUM, SHORT, PacedDriver

class Fixture(Ollama):
    def stream_with_preview(self, messages, emit, preview, cancelled):
        assert preview is None
        if not cancelled.is_set():
            self.stream(messages, emit)

    def stream(self, messages, emit):
        import json
        req=json.loads(messages)
        ja=SHORT if "第三次" in req["messages"][-1]["content"] else MEDIUM
        emit(decode_pair(json.dumps({"ja":ja,"zh":"这是测试用合成答复。"})))

def main():
    rows=[]
    with tempfile.TemporaryDirectory(prefix="amadeus-qwen-gray-") as f:
        root=tk.Tk(); root.withdraw()
        provider=Fixture(GEMMA)
        session=Session(Path(f)/"fixture.sqlite3",provider,motion=True)
        def note(name,**fields):
            rows.append((name,monotonic(),fields))
        def override(c,**kwargs):
            return Output(c,driver=PacedDriver(note))
        def until(check,seconds=35):
            end=monotonic()+seconds
            while not check():
                if monotonic()>end:
                    raise RuntimeError("Tk fixture wait timed out")
                root.update()
                sleep(.008)
        def attempt(text):
            start=len(rows)
            ui.entry.insert(0,text)
            ui.send_btn.invoke()
            until(lambda:not ui.busy and any(row[0]=="signal" for row in rows[start:]))
            return start
        try:
            with patch.object(desktop,"Avatar",side_effect=OSError("No browser in isolated harness")), patch.object(desktop,"Output",side_effect=override):
                ui=desktop.Window(root,session,live2d=True,qwen_voice="pilot",qwen_prefetch=True)
            until(lambda:not ui.busy)
            a=attempt("第一次隔离测试，请说短句。")
            old=ui.ticket
            ui.stop()
            assert old.is_set() and not ui.speaker.drained_for(old)
            assert ui.avatar_output.frame(0,IDLE,None).mouth==0
            until(ui.speaker.output_idle)
            assert sum(r[0]=="callback_start" for r in rows[a:])==1
            a=attempt("第二次隔离测试，请说短句。")
            old=ui.ticket
            ui.privacy.invoke()
            until(lambda:ui.private and not ui.busy and ui.speaker.output_idle())
            assert old.is_set() and not ui.resume.blocks and not ui.voiced.get()
            assert ui.avatar_output.frame(0,IDLE,None).mouth==0
            assert sum(r[0]=="callback_start" for r in rows[a:])==1
            before=len(rows)
            ui.entry.insert(0,"这条私密测试不应朗读。")
            ui.send_btn.invoke()
            until(lambda:not ui.busy)
            assert len(rows)==before
            ui.privacy.invoke()
            until(lambda:not ui.private and not ui.busy)
            ui.voiced.set(True)
            a=attempt("第三次隔离测试，请说短句。")
            until(lambda:ui.speaker.drained_for(ui.ticket)=={1})
            assert sum(r[0]=="callback_start" for r in rows[a:])==1
            print("Tk + validated fake Ollama pair + real INT8 24k PCM: Esc, private cancellation, next turn OK.",flush=True)
        finally:
            ui.close() if "ui" in locals() else root.destroy()
            session.worker.join(4)
            if "ui" in locals():
                ui.speaker.close()

if __name__=="__main__":
    main()


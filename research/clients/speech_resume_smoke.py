"""Hidden Windows Tk + real session; --device plays two short synthetic Japanese lines."""
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from time import monotonic,sleep
from unittest.mock import patch
import tkinter as tk

from amadeus.core import Store
from amadeus.desktop import Window
from amadeus.phone import Bridge
from amadeus.playback import Speaker, output
from amadeus.providers import Mock
from amadeus.session import Session


class Voice:
    rate = 24000
    def generate(self,text):
        return text


class Replies(Mock):
    calls = 0
    def stream(self,messages,emit):
        self.calls += 1
        emit("最初は飛行機です。｜第一是飞机。\n次は鉄道です。｜第二是铁路。\n")


def main(device=False, linked=False):
    provider = Replies(0)
    played, second, finished = [], Event(), Event()
    generated = []
    if device:
        from amadeus.speech import JapaneseVoice
        class ActualVoice:
            def __init__(self):
                self.engine = JapaneseVoice("F1")
                self.rate = self.engine.rate
            def generate(self,text):
                generated.append(text)
                return self.engine.generate(text)
    else:
        ActualVoice=Voice

    def sink(samples,rate,stop):
        played.append(generated[-1] if device else samples)
        if len(played)==2:
            second.set()
        if device:
            output(samples,rate,stop)
        elif len(played)==2:
            assert stop.wait(5)
        if len(played)==3:
            finished.set()

    with TemporaryDirectory() as folder:
        path = Path(folder)/"talk.sqlite"
        root=tk.Tk()
        root.withdraw()
        with patch("amadeus.desktop.Speaker",lambda notify,_factory,**kwargs: Speaker(notify,ActualVoice,sink,**kwargs)):
            session=Session(path,provider)
            window=Window(root,session)
            if linked:
                with patch("amadeus.phone.Bridge", lambda link: Bridge(link, 0)):
                    window.enable_phone()

            def wait_until(predicate):
                end=monotonic()+(22 if device else 5)
                while monotonic()<end:
                    root.update()
                    if predicate():
                        return
                    sleep(.01)
                raise AssertionError("Windows replay event failed")

            def send():
                window.entry.insert(0,"两种运输方式分别是什么？")
                window.send()

            try:
                wait_until(lambda: not window.busy)
                window.voiced.set(True)
                send()
                wait_until(lambda: second.is_set() and not window.busy)
                if linked:
                    assert window.resume_btn["text"]=="接续朗读"
                else:
                    assert window.resume_btn["state"]=="disabled"
                if device:
                    sleep(.16)
                root.event_generate("<Escape>")
                # Withdrawn Tk has no focus; call the real bound handler as well.
                if not window.resume.paused:
                    window.stop()
                if linked:
                    assert window.bridge.link.cursor==1
                assert window.resume_btn["state"]=="normal"
                window.resume_btn.invoke()
                wait_until(finished.is_set)
                assert played[0] != played[1] and played[1]==played[2]
                assert provider.calls==1
                window.voiced.set(False)
                window.mute()
                window.stop()
                assert window.resume_btn["state"]=="disabled"
            finally:
                window.close()
                if window.bridge:
                    window.bridge.close()
                window.speaker.close()
                session.worker.join(5)
        store=Store(path)
        with closing(store.db):
            assert len(store.recent("mock"))==1
    print("Windows Tk: Esc after first drained block, resume remaining only, no re-request or added turn; " +
          ("real F1/Windows output device" if device else "silent synthetic output"))


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--device",action="store_true")
    parser.add_argument("--linked",action="store_true")
    options=parser.parse_args()
    main(options.device, options.linked)


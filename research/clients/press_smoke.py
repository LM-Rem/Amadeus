"""Hidden UI → synthetic PCM → real offline ASR. No audio device is opened."""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic
import tkinter as tk
from unittest.mock import patch
import numpy as np
import soundfile as sf

from amadeus.capture import HoldRecorder, RATE
from amadeus.desktop import Window
from amadeus.providers import Mock
from amadeus.session import Session
from research.voice.audition import ROOT, LINE
from research.voice.roundtrip import normalized


class Synthetic:
    def __init__(self, callback):
        self.callback = callback

    def start(self):
        pcm, rate = sf.read(ROOT / "F1.wav")
        samples = np.interp(np.arange(0,len(pcm),rate/RATE),np.arange(len(pcm)),pcm)
        raw = (samples * 32767).astype("<i2").tobytes()
        for offset in range(0,len(raw),640):
            block = raw[offset:offset+640]
            self.callback(block,len(block)//2,None,False)

    def abort(self):
        pass

    def close(self):
        pass


def run():
    with TemporaryDirectory() as tmp, patch("amadeus.desktop.HoldRecorder",
            side_effect=lambda notify: HoldRecorder(notify, Synthetic)) as record:
        root = tk.Tk()
        root.withdraw()
        session = Session(Path(tmp)/"test.db",Mock(0))
        window = Window(root,session)
        def wait(condition):
            until = monotonic()+25
            while not condition() and monotonic()<until:
                root.update()
            if not condition():
                raise RuntimeError(window.status.get())
        try:
            wait(lambda: not window.busy)
            window.press()
            wait(lambda: "录音中" in window.status.get())
            window.release()
            wait(lambda: not window.busy and window.recorder is None)
            draft = window.entry.get()
            if normalized(draft) != normalized(LINE):
                raise AssertionError(draft)
            window.press()
            record.assert_called_once()
            window.privacy.invoke()
            wait(lambda: not window.busy)
            window.press()
            record.assert_called_once()
            window.privacy.invoke()
            wait(lambda: not window.busy)
            if draft in window.log.get("1.0","end") or window.entry.get():
                raise AssertionError("draft retained")
            print("synthetic push-to-talk OK", draft)
        finally:
            window.close()
            window.speaker.close()
            session.worker.join(2)


if __name__ == "__main__":
    run()

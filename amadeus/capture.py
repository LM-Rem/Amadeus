"""One bounded push-to-talk gesture. The UI owns permission and cancellation."""
from threading import Event, Thread

RATE = 16000
BLOCK = RATE // 50
MAX_SECONDS = 60
MAX_BYTES = RATE * MAX_SECONDS * 2


def input_stream(callback):
    import sounddevice as sd
    return sd.RawInputStream(samplerate=RATE, blocksize=BLOCK, channels=1,
                             dtype="int16", callback=callback)


class HoldRecorder:
    def __init__(self, notify, factory=input_stream):
        self.notify = notify
        self.factory = factory
        self.release = Event()
        self.cancelled = Event()
        self.overflow = False
        self.data = bytearray()
        self.worker = Thread(target=self._run, name="hold-to-talk", daemon=True)

    def start(self):
        self.worker.start()

    def finish(self, cancel=False):
        if cancel:
            self.cancelled.set()
        self.release.set()

    def _append(self, data, frames, clock, status):
        if self.release.is_set():
            return
        if status or frames * 2 != len(data):
            self.overflow = True
            self.release.set()
            return
        room = MAX_BYTES - len(self.data)
        self.data.extend(bytes(data)[:room])
        if len(self.data) >= MAX_BYTES:
            self.release.set()

    def _run(self):
        error = ""
        try:
            if not self.release.is_set():
                stream = self.factory(self._append)
                try:
                    if not self.release.is_set():
                        stream.start()
                        self.notify("listening", self)
                        self.release.wait(MAX_SECONDS)
                        self.release.set()
                        stream.abort()
                finally:
                    stream.close()
            if self.overflow:
                error = "录音不连续，已丢弃，请重试。"
            elif len(self.data) < RATE // 2:
                error = "录音太短，请等到显示录音中再说话。"
        except Exception:
            error = "麦克风不可用，请检查本机权限、依赖和默认设备。"
        finally:
            self.release.set()
            if self.cancelled.is_set() or error:
                self.data.clear()
            self.notify("recorded", (self, error))


def recognize(decoder, pcm):
    import numpy as np
    if not RATE // 2 <= len(pcm) <= MAX_BYTES or len(pcm) % 2:
        raise ValueError("录音长度无效。")
    audio = np.frombuffer(pcm, dtype="<i2").astype("float32") / 32768.0
    if np.max(np.abs(audio)) < 0.002:
        return ""
    return decoder.decode(audio, RATE)

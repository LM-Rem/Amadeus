"""Single-owner local playback. A receipt means output drained, never user consent."""
from collections import deque
from threading import Condition, Event, Thread

from .speech import JapaneseVoice


def output(samples, rate, cancelled):
    import sounddevice as sd
    step = max(1, rate // 50)
    stream = sd.OutputStream(samplerate=rate, channels=1, dtype="float32",
                             blocksize=step, latency="low")
    try:
        stream.start()
        for offset in range(0, len(samples), step):
            if cancelled.is_set():
                stream.abort()
                return
            stream.write(samples[offset:offset + step])
        stream.stop()
    finally:
        stream.close()


class Speaker:
    """One producer per console. A new turn invalidates every older ticket."""
    def __init__(self, notify, factory=JapaneseVoice, sink=output):
        self.notify, self.factory, self.sink = notify, factory, sink
        self.condition = Condition()
        self.pending = deque()
        self.ticket = Event()
        self.closed = False
        self.worker = Thread(target=self._run, name="local-speech", daemon=True)
        self.worker.start()

    def cancel(self):
        with self.condition:
            self.ticket.set()
            self.pending.clear()
            self.ticket = Event()
            return self.ticket

    def submit(self, ticket, index, text):
        with self.condition:
            if self.closed or ticket is not self.ticket or ticket.is_set() or len(self.pending) >= 8:
                return False
            if not text.strip() or len(text) > 240:
                return False
            self.pending.append((ticket, index, text))
            self.condition.notify()
            return True

    def close(self):
        with self.condition:
            self.closed = True
            self.cancel()
            self.condition.notify()
        self.worker.join()

    def _run(self):
        voice = None
        while True:
            with self.condition:
                self.condition.wait_for(lambda: self.closed or self.pending)
                if self.closed:
                    return
                ticket, index, text = self.pending.popleft()
            try:
                if voice is None:
                    voice = self.factory()
                if ticket.is_set():
                    continue
                samples = voice.generate(text)
                if ticket.is_set():
                    continue
                self.sink(samples, voice.rate, ticket)
                status = "drained"
            except Exception:
                # Optional native adapters can raise library-specific errors.
                status = "unavailable"
            with self.condition:
                if not ticket.is_set():
                    if status == "unavailable":
                        self.pending.clear()
                        ticket.set()
                    self.notify(index, status)

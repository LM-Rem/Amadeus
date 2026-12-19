"""Single-owner local playback. A receipt means output drained, never user consent."""
from collections import deque
from threading import Condition, Event, Thread
import re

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


def split_utterance(text, limit=240):
    """Bound each synthesizer request; keep sentence punctuation and source order."""
    remain = text.strip()
    if not 0 < len(remain) <= 1200:
        return ()
    parts = []
    while len(remain) > limit:
        prefix = remain[:limit - min(20, limit//10)]
        strong = [m.end() for m in re.finditer(r"[。！？!?\n]", prefix) if m.end() >= limit//3]
        weak = [m.end() for m in re.finditer(r"[、，；; ]", prefix) if m.end() >= limit//2]
        end = strong[-1] if strong else weak[-1] if weak else len(prefix)
        parts.append(remain[:end].strip())
        remain = remain[end:].lstrip()
    if remain:
        parts.append(remain)
    return tuple(parts)


class Speaker:
    """One producer per console. A new turn invalidates every older ticket."""
    def __init__(self, notify, factory=JapaneseVoice, sink=output, *, warmup=False, segment=False, chunk_size=240):
        self.notify, self.factory, self.sink = notify, factory, sink
        self.warmup = warmup
        self.segment = segment
        if not 40 <= chunk_size <= 240:
            raise ValueError("朗读分段长度无效")
        self.chunk_size = chunk_size
        self.shutdown = Event()
        self.condition = Condition()
        self.pending = deque()
        self.prefetch = None
        self.ticket = Event()
        self.output_active = False
        self.closed = False
        self.worker = Thread(target=self._run, name="local-speech", daemon=True)
        self.worker.start()

    def cancel(self):
        with self.condition:
            self.ticket.set()
            self.pending.clear()
            self.prefetch = None
            self.ticket = Event()
            return self.ticket

    def stop_and_wait(self, ticket, timeout):
        """Invalidate this producer and wait for the output sink to return."""
        with self.condition:
            if ticket is not self.ticket:
                return False
            ticket.set()
            self.pending.clear()
            self.prefetch = None
            return self.condition.wait_for(lambda: not self.output_active, timeout) and ticket is self.ticket

    def prepare_next(self, ticket):
        """Optionally load an interruptible voice while text is still being generated."""
        with self.condition:
            if not self.closed and ticket is self.ticket and not ticket.is_set():
                self.prefetch = ticket
                self.condition.notify()

    def submit(self, ticket, index, text):
        with self.condition:
            if self.closed or ticket is not self.ticket or ticket.is_set() or len(self.pending) >= 8:
                return False
            parts = split_utterance(text, self.chunk_size) if self.segment else ((text,) if 0 < len(text) <= 240 and text.strip() else ())
            if not parts:
                return False
            self.pending.append((ticket, index, parts))
            self.condition.notify()
            return True

    def close(self):
        with self.condition:
            self.closed = True
            self.shutdown.set()
            self.cancel()
            self.condition.notify()
        self.worker.join()

    def _run(self):
        voice = None
        try:
            if self.warmup and not self.closed:
                try:
                    voice = self.factory()
                    # Prime without opening the audio device.
                    prime = getattr(voice, "prime", None)
                    if prime:
                        prime(self.shutdown)
                    else:
                        voice.generate("こんにちは。")
                except Exception:
                    close = getattr(voice, "close", None)
                    if close:
                        close()
                    voice = None
            while True:
                with self.condition:
                    self.condition.wait_for(lambda: self.closed or self.pending or self.prefetch)
                    if self.closed:
                        return
                    task = self.pending.popleft() if self.pending else None
                    prep, self.prefetch = self.prefetch, None
                if task is None:
                    if prep and not prep.is_set():
                        try:
                            if voice is None:
                                voice = self.factory()
                            prime = getattr(voice, "prime", None)
                            if prime:
                                prime(prep)
                        except Exception:
                            pass
                    continue
                ticket, index, parts = task
                try:
                    if voice is None:
                        voice = self.factory()
                    interruptible = getattr(voice, "generate_interruptible", None)
                    for text in parts:
                        if ticket.is_set():
                            break
                        samples = interruptible(text, ticket) if interruptible else voice.generate(text)
                        with self.condition:
                            if ticket.is_set():
                                break
                            self.output_active = True
                        try:
                            self.sink(samples, voice.rate, ticket)
                        finally:
                            with self.condition:
                                self.output_active = False
                                self.condition.notify_all()
                    status = "drained"
                except Exception:
                    status = "unavailable"
                with self.condition:
                    if not ticket.is_set():
                        if status == "unavailable":
                            self.pending.clear()
                            ticket.set()
                        self.notify(index, status)
        finally:
            close = getattr(voice, "close", None)
            if close:
                close()

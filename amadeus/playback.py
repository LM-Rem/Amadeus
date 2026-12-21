"""Single-owner local playback. A receipt means output drained, never user consent."""
from collections import deque
from dataclasses import dataclass, field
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


@dataclass
class SilentPreview:
    ticket: Event
    text: str
    quit: Event = field(default_factory=Event)
    started: bool = False
    samples: object = None


class GenerationFailed(Exception):
    pass


class Speaker:
    """One producer per console. A new turn invalidates every older ticket."""
    def __init__(self, notify, factory=JapaneseVoice, sink=output, *, warmup=False, segment=False, chunk_size=240,
                 on_failure=None, prefetch_parts=False):
        self.notify, self.factory, self.sink = notify, factory, sink
        self.on_failure = on_failure
        self.warmup = warmup
        self.segment = segment
        self.prefetch_parts = prefetch_parts
        if not 40 <= chunk_size <= 240:
            raise ValueError("朗读分段长度无效")
        self.chunk_size = chunk_size
        self.shutdown = Event()
        self.condition = Condition()
        self.pending = deque()
        self.prefetch = None
        self.preview = None
        self.ticket = Event()
        self.drained = set()
        self.failed_ticket = None
        self._failed_stage = None
        self.output_active = False
        self._playing = None
        self._voice_stage = "starting" if warmup else "idle"
        self._device_stage = "untested"
        self.closed = False
        self.worker = Thread(target=self._run, name="local-speech", daemon=True)
        self.worker.start()

    def playing_index(self, ticket):
        """Currently submitted to the output sink. This is not a drain receipt."""
        with self.condition:
            if self._playing and self._playing[0] is ticket and not ticket.is_set():
                return self._playing[1]

    def readiness(self):
        """Snapshot the existing worker without loading a voice or probing devices."""
        with self.condition:
            return self._voice_stage, self._device_stage

    def _voice_status(self, stage):
        with self.condition:
            self._voice_stage = stage

    def _make_voice(self):
        self._voice_status("starting")
        try:
            voice = self.factory()
        except Exception:
            self._voice_status("failed")
            raise
        self._voice_status("loaded")
        return voice

    def cancel(self):
        with self.condition:
            self.ticket.set()
            self.pending.clear()
            self.prefetch = None
            self.discard_preview(self.ticket)
            self.ticket = Event()
            self.drained.clear()
            self.failed_ticket = self._failed_stage = None
            return self.ticket

    def cancel_report(self, ticket, *, include_stopped=False):
        """Atomically snapshot completed blocks and cancel; never report old tickets."""
        with self.condition:
            valid = ticket is self.ticket and (include_stopped or not ticket.is_set())
            receipts = frozenset(self.drained) if valid else None
            return self.cancel(), receipts

    def drained_for(self, ticket):
        """A stopped producer retains its receipts until the ticket is replaced."""
        with self.condition:
            return frozenset(self.drained) if ticket is self.ticket else frozenset()

    def failure_receipts(self, ticket):
        """Receipts for a ticket stopped by an actual failure, not by cancellation."""
        with self.condition:
            if ticket is None or ticket is not self.ticket or ticket is not self.failed_ticket:
                return None
            return frozenset(self.drained)

    def failure_stage(self, ticket):
        """Report only the fixed category for the current failed ticket."""
        with self.condition:
            if ticket is not None and ticket is self.ticket and ticket is self.failed_ticket:
                return self._failed_stage

    def output_idle(self, ticket=None):
        """Non-blocking acknowledgement that no output sink still owns the device."""
        with self.condition:
            return (ticket is None or ticket is self.ticket) and not self.output_active

    def stop_and_wait(self, ticket, timeout):
        """Invalidate this producer and wait for the output sink to return."""
        with self.condition:
            if ticket is not self.ticket:
                return False
            ticket.set()
            self.pending.clear()
            self.prefetch = None
            self.discard_preview(ticket)
            return self.condition.wait_for(lambda: not self.output_active, timeout) and ticket is self.ticket

    def prepare_next(self, ticket):
        """Optionally load an interruptible voice while text is still being generated."""
        with self.condition:
            if not self.closed and ticket is self.ticket and not ticket.is_set():
                self.prefetch = ticket
                self.condition.notify()

    def prepare_phrase(self, ticket, text):
        """At most one bounded job; under no conditions is its raw result played."""
        if not text or len(text) > 68:
            return
        with self.condition:
            if not self.closed and ticket is self.ticket and not ticket.is_set() and self.preview is None and not self.pending:
                self.preview = SilentPreview(ticket,text)
                self.condition.notify()

    def discard_preview(self, ticket):
        with self.condition:
            if self.preview and self.preview.ticket is ticket:
                self.preview.quit.set()
                self.preview.samples = None
                self.preview = None

    def submit(self, ticket, index, text):
        with self.condition:
            if self.closed or ticket is not self.ticket or ticket.is_set() or len(self.pending) >= 8:
                return False
            parts = split_utterance(text, self.chunk_size) if self.segment else ((text,) if 0 < len(text) <= 240 and text.strip() else ())
            planned = ()
            if self.prefetch_parts:
                from .pipelined_voice import pilot_parts
                planned = pilot_parts(text)
                parts = planned or parts
            if not parts:
                return False
            if index == 1 and self.preview and self.preview.text != parts[0]:
                self.discard_preview(ticket)
            self.pending.append((ticket, index, parts, bool(planned)))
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
                    self._voice_status("loaded")
                except Exception:
                    self._voice_status("failed")
                    close = getattr(voice, "close", None)
                    if close:
                        close()
                    voice = None
            while True:
                with self.condition:
                    self.condition.wait_for(lambda: self.closed or self.pending or self.prefetch
                                            or (self.preview is not None and not self.preview.started))
                    if self.closed:
                        return
                    task = self.pending.popleft() if self.pending else None
                    prep, self.prefetch = self.prefetch, None
                    draft = self.preview
                    if task is None and draft is not None and not draft.started:
                        draft.started = True
                    elif task is None:
                        draft = None
                if task is None and draft is not None:
                    try:
                        if (voice and getattr(voice,"supports_fenced_preview",False) and not draft.quit.is_set()):
                            samples = voice.generate_interruptible(draft.text,draft.quit)
                            with self.condition:
                                if self.preview is draft and not draft.quit.is_set():
                                    draft.samples = samples
                    except Exception:
                        self.discard_preview(draft.ticket)
                    continue
                if task is None:
                    if prep and not prep.is_set():
                        try:
                            if voice is None:
                                voice = self._make_voice()
                            prime = getattr(voice, "prime", None)
                            if prime:
                                prime(prep)
                        except Exception:
                            pass
                    continue
                ticket, index, parts, planned = task
                fault = "load"
                try:
                    if voice is None:
                        voice = self._make_voice()
                    fault = None
                    interruptible = getattr(voice, "generate_interruptible", None)
                    def synth(text, stop):
                        try:
                            samples = interruptible(text, stop) if interruptible else voice.generate(text)
                            return samples, voice.rate
                        except Exception as exc:
                            raise GenerationFailed() from exc

                    def deliver(samples, rate):
                        nonlocal fault
                        with self.condition:
                            if ticket.is_set():
                                return
                            self.output_active = True
                            self._playing = ticket, index
                        try:
                            self.sink(samples, rate, ticket)
                            with self.condition:
                                if not ticket.is_set():
                                    self._device_stage = "drained"
                        except Exception:
                            fault = "output"
                            with self.condition:
                                if not ticket.is_set():
                                    self._device_stage = "failed"
                            raise
                        finally:
                            with self.condition:
                                self.output_active = False
                                self._playing = None
                                self.condition.notify_all()

                    if planned:
                        from .pipelined_voice import overlap
                        overlap(parts, ticket, synth, deliver)
                    else:
                        for position, text in enumerate(parts):
                            if ticket.is_set():
                                break
                            samples = None
                            if index == 1 and position == 0:
                                with self.condition:
                                    draft = self.preview
                                    if draft and draft.ticket is ticket and draft.text == text and not draft.quit.is_set():
                                        samples = draft.samples
                                    self.discard_preview(ticket)
                            if samples is None:
                                samples, rate = synth(text, ticket)
                            else:
                                rate = voice.rate
                            deliver(samples, rate)
                    status = "drained"
                except GenerationFailed:
                    fault = "synthesis"
                    if not ticket.is_set():
                        prior, voice = voice, None
                        self._voice_status("failed")
                        close = getattr(prior,"close",None)
                        if close:
                            try:
                                close()
                            except Exception:
                                pass
                    status = "unavailable"
                except Exception:
                    status = "unavailable"
                with self.condition:
                    if not ticket.is_set():
                        if status == "unavailable":
                            self.pending.clear()
                            self.failed_ticket, self._failed_stage = ticket, fault
                            ticket.set()
                            if self.on_failure:
                                self.on_failure(ticket)
                        else:
                            self.drained.add(index)
                        self.notify(index, status)
        finally:
            close = getattr(voice, "close", None)
            if close:
                close()

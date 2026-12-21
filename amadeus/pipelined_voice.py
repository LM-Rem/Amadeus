"""Explicit CPU speech experiment: independently synthesize one following clause."""
import re
from concurrent.futures import ThreadPoolExecutor
from threading import Event

from .kurisu_tts import LocalKurisu
from .voice_fast import OPEN, PUNCTUATION

FINAL = re.compile(r"(?:ます|です|ました|でした|しよう|だね|だよ|たよ|するわ|したわ|した|ている|できる|しておく)$")


def pilot_parts(text):
    """Prefer complete Japanese units. Return no plan for ambiguous text."""
    text = text.strip()
    if not 18 <= len(text) <= 160:
        return ()
    marks, quotes = [], []
    for i, ch in enumerate(text):
        if ch in OPEN:
            quotes.append(OPEN[ch])
        elif quotes and ch == quotes[-1]:
            quotes.pop()
        elif not quotes and (ch in PUNCTUATION or ch in "、，；;"):
            complete = ch in PUNCTUATION or ch in "；;" or FINAL.search(text[max(i - 8, 0):i])
            if complete and (i + 1 == len(text) or text[i + 1] not in PUNCTUATION):
                marks.append(i + 1)
    if quotes:
        return ()
    start, segments = 0, []
    for end in marks:
        if len(segments) == 2 or len(text) - end < 7:
            break
        if 9 <= end - start <= 40:
            segments.append(text[start:end].strip())
            start = end
    rest = text[start:].strip()
    if segments and 7 <= len(rest) <= 52:
        return (*segments, rest)
    return ()


class PrefetchPilot(LocalKurisu):
    """Same local pilot model. Fail visibly rather than switch voices mid-sentence."""

    def __init__(self):
        super().__init__("pilot")

    def prime(self, shutdown):
        self.warm(shutdown)

    def generate_interruptible(self, text, ticket):
        return self.generate(text, ticket)


class Fence:
    def __init__(self, ticket, abandon):
        self.ticket, self.abandon = ticket, abandon

    def is_set(self):
        return self.ticket.is_set() or self.abandon.is_set()


def overlap(parts, ticket, synth, deliver):
    """After receiving one result, start one subsequent synthesis before playing.

    One producer owns the voice until it joins. Late PCM cannot outlive this job;
    output remains on the caller's sole sink thread.
    """
    abandon = Event()
    fence = Fence(ticket, abandon)
    with ThreadPoolExecutor(max_workers=1, thread_name_prefix="pilot-synth") as producer:
        try:
            if fence.is_set():
                return
            future = producer.submit(synth, parts[0], fence)
            for i in range(len(parts)):
                result = future.result()
                if fence.is_set():
                    return
                if i + 1 < len(parts):
                    future = producer.submit(synth, parts[i + 1], fence)
                deliver(*result)
                if fence.is_set():
                    return
        finally:
            abandon.set()


"""Same-node Web speech preview. No audio devices, files, downloads or history."""
from array import array
from base64 import b64encode
from dataclasses import dataclass
from importlib.util import find_spec
import io
from math import isfinite, pi, sin
from pathlib import Path
import re
from struct import unpack_from
import sys
from threading import Condition, Event, Lock, Thread
from time import monotonic
import wave

from .persona import pair
from .speech import JapaneseVoice, TTS_DIR
from .voice_fast import OPEN, PUNCTUATION


MAX_TEXT = 960
MAX_PART_CHARS = 120
MAX_PARTS = 8
MAX_RATE = 48000
MAX_WAV_SECONDS = 16
MAX_WAV_BYTES = 44 + MAX_RATE * MAX_WAV_SECONDS * 2
_KANA = re.compile("[ぁ-ゖァ-ヺ]")
_HAN = re.compile("[\u3400-\u4dbf\u4e00-\u9fff]")
_CLOSE = frozenset(OPEN.values())
_MODEL_FILES = (
    "onnx/duration_predictor.onnx", "onnx/text_encoder.onnx", "onnx/vector_estimator.onnx",
    "onnx/vocoder.onnx", "onnx/tts.json", "onnx/unicode_indexer.json", "voice_styles/F1.json",
)
_PUBLIC_ERRORS = frozenset({"voice_unavailable", "voice_busy", "voice_failed", "voice_cancelled"})


@dataclass(frozen=True)
class VoicePart:
    ja: str
    zh: str


def _groups(text):
    # Voice fast-path punctuation/quotation policy; here retain all complete
    # boundaries so Japanese audio never exposes a different subtitle group.
    out, closing, start, at = [], [], 0, 0
    while at < len(text):
        ch = text[at]
        if ch in OPEN:
            closing.append(OPEN[ch])
        elif ch in _CLOSE:
            if not closing or closing.pop() != ch:
                raise ValueError("invalid_voice_text")
        elif ch in PUNCTUATION and not closing:
            end = at + 1
            while end < len(text) and text[end] in PUNCTUATION:
                end += 1
            out.append(text[start:end].strip())
            if len(out) > MAX_PARTS:
                raise ValueError("invalid_voice_text")
            start, at = end, end - 1
        at += 1
    if closing:
        raise ValueError("invalid_voice_text")
    if text[start:].strip():
        out.append(text[start:].strip())
    return out


def _valid_part(part):
    if type(part) is not VoicePart or not all(
        type(s) is str and 0 < len(s) <= MAX_PART_CHARS and
        s.strip() == s and s.isprintable() and "｜" not in s
        for s in (part.ja, part.zh)
    ):
        raise ValueError("invalid_voice_text")
    if not _KANA.search(part.ja) or not _HAN.search(part.zh) or _KANA.search(part.zh):
        raise ValueError("invalid_voice_text")
    try:
        pair(part.ja + "｜" + part.zh)
    except ValueError:
        raise ValueError("invalid_voice_text") from None


def prepare(text):
    """Conservatively accept only bounded, aligned ja｜zh sentence groups.

    Reuse the desktop pair's numeric consistency check for the entire turn
    and each aligned group. This is not a translation or semantic validator.
    """
    if type(text) is not str or not 0 < len(text) <= MAX_TEXT or not text.isprintable():
        raise ValueError("invalid_voice_text")
    try:
        ja, zh = pair(text)
    except ValueError:
        raise ValueError("invalid_voice_text") from None
    a, b = _groups(ja), _groups(zh)
    if not 0 < len(a) == len(b) <= MAX_PARTS:
        raise ValueError("invalid_voice_text")
    parts = tuple(VoicePart(*items) for items in zip(a, b))
    for part in parts:
        _valid_part(part)
    return parts


def _wav(rate, pcm):
    with io.BytesIO() as out:
        with wave.open(out, "wb") as writer:
            writer.setparams((1, 2, rate, 0, "NONE", "not compressed"))
            writer.writeframes(pcm)
        return out.getvalue()


def _checked_wav(wav):
    # Only the canonical RIFF produced by _wav is required. Reject alternate
    # codecs, channels, rates and metadata instead of passing them to a decoder.
    if (type(wav) is not bytes or not 44 < len(wav) <= MAX_WAV_BYTES or
            wav[:4] != b"RIFF" or wav[8:16] != b"WAVEfmt " or wav[36:40] != b"data"):
        raise ValueError("voice_failed")
    riff_size, = unpack_from("<I", wav, 4)
    fmt, codec, channels, rate, byte_rate, align, bits = unpack_from("<IHHIIHH", wav, 16)
    data, = unpack_from("<I", wav, 40)
    if (riff_size != len(wav) - 8 or fmt != 16 or codec != 1 or channels != 1 or
            not 8000 <= rate <= MAX_RATE or byte_rate != 2 * rate or align != 2 or bits != 16 or
            data != len(wav) - 44 or data % 2 or data > 2 * rate * MAX_WAV_SECONDS):
        raise ValueError("voice_failed")
    return wav


class MockVoiceBackend:
    """Audible test signal with silences and a contour, not spoken language."""
    def __init__(self, *, delay=.26):
        if type(delay) not in (int, float) or not isfinite(delay) or not 0 <= delay <= 10:
            raise ValueError("invalid_voice_config")
        self.delay = delay

    def available(self):
        return True

    def synthesize(self, ja, cancel_event):
        if cancel_event.wait(self.delay):
            raise ValueError("voice_cancelled")
        rate = 16000
        length = int(rate * .52)
        pitch = 300 + 20 * (sum(map(ord, ja)) % 5)
        pcm = array("h")
        for i in range(length):
            if i % 512 == 0 and cancel_event.is_set():
                raise ValueError("voice_cancelled")
            # Soft attacks/releases around two syllable-like bursts; audible
            # demo only, segmented so browser mouth motion is easy to observe.
            t = i / rate
            x = t if t < .23 else t - .26
            envelope = max(0., min(1., (x - .025) * 30, (.23 - x) * 28))
            tone = .8 * sin(2 * pi * pitch * t) + .2 * sin(4 * pi * pitch * t)
            pcm.append(int(12000 * envelope * tone))
        if sys.byteorder != "little":
            pcm.byteswap()
        return _wav(rate, pcm.tobytes())


class F1VoiceBackend:
    """Lazy processor for an existing installation, using the desktop F1."""
    def __init__(self, *, model_dir=None):
        self._model_dir = TTS_DIR if model_dir is None else Path(model_dir)
        self._engine = None
        self._lock = Lock()

    def available(self):
        try:
            return all(find_spec(name) is not None for name in ("supertonic", "onnxruntime", "numpy")) and all(
                (self._model_dir / name).is_file() for name in _MODEL_FILES)
        except (ValueError, OSError, ImportError):
            return False

    def synthesize(self, ja, cancel_event):
        if not self.available():
            raise ValueError("voice_unavailable")
        until = monotonic() + 3.
        while not self._lock.acquire(timeout=.05):
            if cancel_event.is_set():
                raise ValueError("voice_cancelled")
            if monotonic() >= until:
                raise ValueError("voice_busy")
        try:
            if cancel_event.is_set():
                raise ValueError("voice_cancelled")
            if self._engine is None:
                # JapaneseVoice sets auto_download=False and never initializes audio I/O.
                try:
                    self._engine = JapaneseVoice("F1", allow_cancel=True, model_dir=self._model_dir)
                except Exception:
                    raise ValueError("voice_unavailable") from None
            if cancel_event.is_set():
                raise ValueError("voice_cancelled")
            try:
                import numpy as np
                rate = self._engine.rate
                samples = self._engine.generate_interruptible(ja, cancel_event)
                if cancel_event.is_set():
                    raise ValueError("voice_cancelled")
                if (type(rate) is not int or not 8000 <= rate <= MAX_RATE or
                        not isinstance(samples, np.ndarray) or samples.ndim != 1 or
                        not 0 < len(samples) <= rate * MAX_WAV_SECONDS or not np.isfinite(samples).all()):
                    raise ValueError("voice_failed")
                pcm = (np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes()
                return _wav(rate, pcm)
            except Exception:
                raise ValueError("voice_cancelled" if cancel_event.is_set() else "voice_failed") from None
        finally:
            self._lock.release()


class VoiceTicket:
    """Bounded two-part look-ahead; a cancelled ticket cannot publish a late clip.

    Ownership, restart policy and session expiry belong to the server. No
    filesystem, shared playback state, or synchronous model call in next/ack.
    """
    def __init__(self, backend, parts):
        if type(parts) is not tuple or not 0 < len(parts) <= MAX_PARTS:
            raise ValueError("invalid_voice_text")
        for part in parts:
            _valid_part(part)
        self.backend, self.part_count = backend, len(parts)
        self._parts, self._ready = parts, {}
        self._condition, self._stop = Condition(), Event()
        self._worker, self._error = None, None
        self._head, self._delivered = 0, False

    def start(self):
        with self._condition:
            if self._stop.is_set():
                raise ValueError("voice_cancelled")
            if self._worker is None:
                if not self.backend.available():
                    raise ValueError("voice_unavailable")
                self._worker = Thread(target=self._produce, name="amadeus-web-voice", daemon=True)
                self._worker.start()
        return self

    def _produce(self):
        for index in range(self.part_count):
            with self._condition:
                self._condition.wait_for(lambda: self._stop.is_set() or index <= self._head + 1)
                if self._stop.is_set():
                    return
                ja = self._parts[index].ja
            try:
                wav = _checked_wav(self.backend.synthesize(ja, self._stop))
            except Exception as exc:
                code = exc.args[0] if isinstance(exc, ValueError) and len(exc.args) == 1 else None
                with self._condition:
                    if not self._stop.is_set():
                        self._error = (index, code if type(code) is str and code in _PUBLIC_ERRORS else "voice_failed")
                return
            with self._condition:
                if self._stop.is_set():
                    return
                self._ready[index] = wav
            # Do not retain an extra copy once the next iteration waits.
            del wav

    def _check(self, index):
        if self._stop.is_set():
            raise ValueError("voice_cancelled")
        if type(index) is not int or not 0 <= index <= self.part_count:
            raise ValueError("invalid_voice_index")

    def next(self, index):
        with self._condition:
            self._check(index)
            if index != self._head:
                raise ValueError("invalid_voice_index")
            if index == self.part_count:
                return {"status": "done"}
            if self._error is not None and self._error[0] == index:
                raise ValueError(self._error[1])
            wav = self._ready.get(index)
            if wav is None:
                return {"status": "waiting"}
            part = self._parts[index]
            encoded = b64encode(wav).decode("ascii")
            self._delivered = True
            return {"status": "ready", "ja": part.ja, "zh": part.zh, "wav": encoded}

    def ack(self, index):
        with self._condition:
            self._check(index)
            if index == self._head - 1:
                return
            if index != self._head or not self._delivered or index not in self._ready:
                raise ValueError("invalid_voice_index")
            self._ready.pop(index)
            self._head += 1
            self._delivered = False
            if self._head == self.part_count:
                self._parts = ()
            self._condition.notify_all()

    def stop(self):
        with self._condition:
            self._stop.set()
            self._ready.clear()
            self._parts, self._error = (), None
            self._condition.notify_all()

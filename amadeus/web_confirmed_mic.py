"""Input decoder shared by explicitly authorized local PC microphone endpoints.

This mixin does not expose routes, enable microphone permission or install recognizers.
Each local-only entry must separately enforce Origin, loopback and allowed methods.
"""
from array import array
import hmac
import re
import sys
import time

from . import web

_RATE = 16000
MAX_PCM = _RATE * 30 * 2


class ConfirmedMicMixin:
    def _mic_owner(self, *, csrf=False):
        with self.server.gate:
            self.server.prune(time.monotonic())
            token, session = self._session()
            provided = self.headers.get_all("X-CSRF-Token", [])
            if csrf and (len(provided) != 1 or not web._TOKEN.fullmatch(provided[0])
                         or not hmac.compare_digest(provided[0], session.csrf)):
                raise web._Problem(403, "invalid_csrf")
            return token

    def _confirmed_pcm(self):
        initial = self._mic_owner(csrf=True)
        decoder = self.server.transcriber
        if decoder is None:
            raise web._Problem(404, "local_asr_disabled")
        if self.headers.get_all("Content-Type", []) != ["application/octet-stream"]:
            raise web._Problem(415, "pcm16_mono_16000_required")
        lengths = self.headers.get_all("Content-Length", [])
        if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,12}", lengths[0]):
            raise web._Problem(400, "invalid_length")
        length = int(lengths[0])
        if length > MAX_PCM:
            raise web._Problem(413, "request_too_large")
        if length < 2 or length % 2:
            raise web._Problem(400, "invalid_pcm")
        if not self.server.mic_slot.acquire(blocking=False):
            raise web._Problem(429, "local_asr_busy")
        try:
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise web._Problem(400, "incomplete_request")
            self._body_read = True
            self._mic_owner(csrf=True)
            words = array("h")
            words.frombytes(raw)
            if sys.byteorder != "little":
                words.byteswap()
            samples = array("f", (v / 32768 for v in words))
            try:
                text = decoder(samples, _RATE)
            except Exception:
                raise web._Problem(503, "local_asr_failed") from None
            if not isinstance(text, str) or not text.strip() or len(text) > 2000:
                raise web._Problem(422, "no_usable_transcript")
            with self.server.gate:
                self.server.prune(time.monotonic())
                if initial not in self.server.sessions:
                    raise web._Problem(401, "unauthorized")
            self._json(200, {"draft": text.strip()})
        finally:
            self.server.mic_slot.release()

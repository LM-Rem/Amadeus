"""Optional server-only speech API. Import, construction and availability are offline.

The operator must explicitly supply the complete HTTPS speech endpoint and a
provider-supported model and voice. No implicit provider, fallback or retry.
Each admitted request may transmit one Japanese speech segment, nothing else.
"""
import http.client
import json
import math
import os
import re
import socket
import ssl
import threading
from time import monotonic
from urllib.parse import urlsplit

from .web_voice import MAX_PART_CHARS, MAX_WAV_BYTES, _checked_wav


_DNS_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")
_SPEECH_ROUTE = re.compile(r"(?:/[a-zA-Z0-9_-][a-zA-Z0-9._-]{0,63})*/audio/speech")


def _endpoint(value):
    if (type(value) is str and 0 < len(value) <= 512 and value.isascii()
            and all(33 <= ord(c) <= 126 for c in value)
            and value.startswith("https://") and not any(c in value for c in "?#\\")):
        try:
            url = urlsplit(value)
            name = url.hostname or ""
            labels = name.split(".")
            if (url.netloc.lower() in (name, name + ":443") and len(name) <= 253
                    and len(labels) >= 2 and all(_DNS_LABEL.fullmatch(s) for s in labels)
                    and re.fullmatch(r"[a-z]{2,63}", labels[-1])
                    and labels[-1] not in {"localhost", "local", "internal"}
                    and _SPEECH_ROUTE.fullmatch(url.path)):
                return name, 443, url.path
        except ValueError:
            pass
    raise ValueError("invalid_voice_config")


class _VoiceDetail(ValueError):
    """Per-request sanitized diagnostics. Never carry a worker exception/traceback."""
    def __init__(self, http_status, code):
        super().__init__("voice_failed")
        self.http_status, self.code = http_status, code


class _Request:
    """Own exactly one socket; never interrupt another request or join on DNS."""
    def __init__(self):
        self.aborted = threading.Event()
        self.done = threading.Event()
        self.sock = None
        self.wav = None
        self.detail = None
        self.admission = None  # optional attempt ticket, private to this one worker

    def abort(self):
        self.aborted.set()
        sock = self.sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
        self.fail_admission()

    def fail_admission(self):
        admission=self.admission
        if admission is not None:
            try: admission.fail()
            except Exception: pass  # durable pending also refuses further requests; never mask cleanup


class CloudTTSBackend:
    _parse_endpoint = staticmethod(_endpoint)
    _response_types = frozenset({"audio/wav", "audio/wave", "audio/x-wav"})
    _max_response = MAX_WAV_BYTES
    _min_response = 45
    _decode = staticmethod(_checked_wav)

    def _inspect_response(self, req, res, check):
        pass  # Opt-in provider diagnostics only; generic errors never read error bodies.

    def _admit_payload(self, host, port, path, payload, ja):
        """Optional trusted gate for the exact immutable outbound bytes, before DNS/TLS."""

    def _speech_request(self, ja):
        return ({"input": ja, "model": self._model, "voice": self._voice, "response_format": "wav"},
                {"Accept": "audio/wav"})

    def __init__(self, *, endpoint, model, voice, api_key, enabled=False, max_requests=0, timeout=20.):
        if enabled is not True or type(max_requests) is not int or not 1 <= max_requests <= 100:
            raise ValueError("invalid_voice_config")
        self._host, self._port, self._path = self._parse_endpoint(endpoint)
        if any(type(s) is not str or not 0 < len(s) <= 160 or not s.isprintable()
               or s.strip() != s for s in (model, voice)):
            raise ValueError("invalid_voice_config")
        if (type(api_key) is not str or not 0 < len(api_key) <= 4096
                or not api_key.isascii() or any(not (33 <= ord(c) <= 126) for c in api_key)):
            raise ValueError("invalid_voice_config")
        if type(timeout) not in (int, float) or not (0 < timeout <= 60 and math.isfinite(timeout)):
            raise ValueError("invalid_voice_config")
        self._model, self._voice, self._key, self._timeout = model, voice, api_key, timeout
        self._slot = threading.Lock()
        self._remaining = max_requests
        self._budget_lock = threading.Lock()

    @classmethod
    def from_env(cls, environ=None):
        env = os.environ if environ is None else environ
        count = env.get("AMADEUS_TTS_MAX_REQUESTS", "")
        if type(count) is not str or not (1 <= len(count) <= 3 and count.isascii() and count.isdecimal()):
            raise ValueError("invalid_voice_config")
        return cls(enabled=env.get("AMADEUS_TTS_ENABLED") == "1", max_requests=int(count),
                   endpoint=env.get("AMADEUS_TTS_ENDPOINT"), model=env.get("AMADEUS_TTS_MODEL"),
                   voice=env.get("AMADEUS_TTS_VOICE"), api_key=env.get("AMADEUS_TTS_API_KEY"))

    def available(self):
        """Configured, not a claim about credentials, entitlement or reachability."""
        with self._budget_lock:
            return self._remaining > 0

    def synthesize(self, ja, cancel_event):
        if cancel_event.is_set():
            raise ValueError("voice_cancelled")
        if (type(ja) is not str or not 0 < len(ja) <= MAX_PART_CHARS or
                not ja.isprintable() or not ja.strip() or "｜" in ja):
            raise ValueError("voice_failed")
        if not self._slot.acquire(blocking=False):
            raise ValueError("voice_busy")
        with self._budget_lock:
            if self._remaining <= 0:
                self._slot.release()
                raise ValueError("voice_unavailable")
            self._remaining -= 1  # an admitted attempt is never refunded, including on cancel
        req = _Request()
        deadline = monotonic() + self._timeout
        try:
            worker = threading.Thread(target=self._run, args=(req, ja, cancel_event, deadline),
                                      name="amadeus-cloud-speech", daemon=True)
            worker.start()
        except Exception:
            self._slot.release()
            raise ValueError("voice_failed") from None
        while True:
            if cancel_event.is_set():
                req.abort()
                raise ValueError("voice_cancelled")
            left = deadline - monotonic()
            if left <= 0:
                req.abort()
                raise ValueError("voice_failed")
            if req.done.wait(min(.025, left)):
                if cancel_event.is_set():
                    raise ValueError("voice_cancelled")
                if monotonic() >= deadline:
                    raise ValueError("voice_failed")
                if req.wav is None and req.detail is not None:
                    raise _VoiceDetail(*req.detail)
                if req.wav is None:
                    raise ValueError("voice_failed")
                return req.wav

    def _run(self, req, ja, cancel_event, deadline):
        conn = None

        def check():
            if req.aborted.is_set() or cancel_event.is_set() or monotonic() >= deadline:
                raise ValueError("voice_failed")

        try:
            check()
            body, response_headers = self._speech_request(ja)
            payload = json.dumps(body, ensure_ascii=False).encode("utf-8")
            host, port, path = self._host, self._port, self._path
            req.admission=self._admit_payload(host, port, path, payload, ja)
            check()
            # Direct TLS only: no proxy environment, redirects, automatic retry, or debug trace.
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.load_default_certs()  # Verify against OS CAs; never enable session-key debug logs.
            conn = http.client.HTTPSConnection(host, port, timeout=self._timeout,
                                               context=context)
            conn.set_debuglevel(0)
            check()
            conn.connect()
            req.sock = conn.sock  # keep reference even if Connection: close detaches conn.sock
            check()               # cancelled during resolution or the handshake: do not POST
            conn.request("POST", path, body=payload,
                         headers={**response_headers, "Content-Type": "application/json",
                                  "Authorization": "Bearer " + self._key})
            with conn.getresponse() as res:
                check()
                self._inspect_response(req, res, check)
                mime = res.getheader("Content-Type", "").partition(";")[0].strip().lower()
                enc = res.getheader("Content-Encoding", "identity").lower()
                size = res.getheader("Content-Length")
                tx = res.getheader("Transfer-Encoding", "").lower()
                if (res.status != 200 or mime not in self._response_types
                        or enc != "identity" or tx not in ("", "chunked") or (tx and size is not None)):
                    raise ValueError("voice_failed")
                if size is not None:
                    if not (size.isascii() and size.isdecimal() and len(size) <= 10
                            and self._min_response <= int(size) <= self._max_response):
                        raise ValueError("voice_failed")
                data = bytearray()
                while True:
                    check()
                    chunk = res.read1(min(16384, self._max_response + 1 - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
                    if len(data) > self._max_response:
                        raise ValueError("voice_failed")
                check()
                if size is not None and len(data) != int(size):
                    raise ValueError("voice_failed")
                raw=bytes(data)
                result=self._decode(raw)
                usage=req.admission.read_usage(raw) if req.admission is not None else None
            check()
            if req.admission is not None: req.admission.settle(usage)
            check()
            req.wav = result
        except _VoiceDetail as exc:
            # Keep only sanitized scalar values, and only if that request opted in.
            if req.detail is not None:
                req.detail = req.detail[0], exc.code
            req.wav = None
        except Exception:
            # No provider bodies, secrets, URLs, speech text or exceptions enter caller logs.
            req.wav = None
        finally:
            req.fail_admission()  # no-op if settled; unknown/cancelled responses never clear the hold
            try:
                if conn is not None:
                    conn.close()
            except Exception:
                pass
            finally:
                req.sock = None
                self._slot.release()
                req.done.set()

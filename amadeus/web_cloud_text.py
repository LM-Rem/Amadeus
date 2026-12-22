"""Opt-in single-model Chat Completions worker. No probe, retries, or disk access.

The endpoint, token and finite request allowance belong to the operator, not to
the browser. The allowance counts attempts per instance, not money. Restarting
resets it; a real deployment also needs provider-side spending controls.
"""
from http.client import HTTPSConnection, HTTPResponse
import io
import json
import re
import select
import socket
import ssl
from threading import Event, Lock, Thread
import time
from urllib.parse import urlsplit

from .web_compute import _names, _text


_LIMIT = 64 * 1024
_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\Z")
_PATH = re.compile(r"(?:/[a-zA-Z0-9_-][a-zA-Z0-9._-]{0,63})*/chat/completions\Z")
_GUIDE = "请用简短的纯文本回答。你只能回答本条消息，不能使用工具、日程或历史记录。"
_PAIR = ('只返回 JSON 对象，键为 ja（自然日语）、zh（对应简体中文）；两边逐句对应，'
         '句数和数字一致，使用句末标点；不用标签、换行和代码块。')


def _endpoint(value):
    if type(value) is str and value.isascii() and 0 < len(value) <= 512 and all(
            33 <= ord(c) <= 126 for c in value):
        try:
            p = urlsplit(value)
            name = p.hostname or ""
            labels = name.split(".")
            if (value.startswith("https://") and "?" not in value and "#" not in value
                    and p.netloc.lower() in (name, name + ":443") and 1 < len(labels)
                    and len(name) <= 253 and all(_LABEL.fullmatch(v) for v in labels)
                    and re.fullmatch(r"[a-z]{2,63}", labels[-1])
                    and labels[-1] not in ("localhost", "local", "internal")
                    and _PATH.fullmatch(p.path)):
                return name, p.path
        except ValueError:
            pass
    raise ValueError("invalid_cloud_text_config")


class _Guard:
    """Best-effort network shutdown plus a hard local caller deadline.

    A resolution/handshake not yet owning an observable socket may finish later.
    No POST is made after a late connect, and the one transport slot stays held
    until that attempt exits (no unbounded orphan thread pool).
    """
    def __init__(self, cancel, duration):
        self.cancel, self.deadline = cancel, time.monotonic() + duration
        self.lock, self.sock = Lock(), None

    def left(self):
        if self.cancel.is_set():
            raise ValueError("cancelled")
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise TimeoutError()
        return left

    def bind(self, sock):
        with self.lock:
            self.sock = sock
        self.left()

    def interrupt(self):
        with self.lock:
            sock = self.sock
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass


class _TLSBody(io.RawIOBase):
    """Poll individual TLS reads; Windows shutdown alone need not wake a blocking recv."""
    def __init__(self, sock, guard):
        super().__init__()
        self.sock, self.guard = sock, guard

    def makefile(self, mode):
        return io.BufferedReader(self)

    def readable(self):
        return True

    def readinto(self, target):
        while True:
            left = self.guard.left()
            try:
                return self.sock.recv_into(target)  # Also drains OpenSSL's buffered plaintext.
            except (ssl.SSLWantReadError, BlockingIOError):
                r, w = [self.sock], []
            except ssl.SSLWantWriteError:
                r, w = [], [self.sock]
            select.select(r, w, [], min(left, .04))


def _open_response(conn, guard):
    conn.sock.setblocking(False)
    response = HTTPResponse(_TLSBody(conn.sock, guard))
    try:
        response.begin()
        return response
    except BaseException:
        response.close()
        raise


def _https_post(host, path, body, token, guard):
    # http.client performs normal CA + hostname checks, never follows redirects
    # and does not pick up environment proxy settings. TLS completes before POST.
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_default_certs()  # Normal OS trust; do not enable SSLKEYLOGFILE debug output.
    conn = HTTPSConnection(host, 443, timeout=guard.left(), context=ctx)
    conn.set_debuglevel(0)
    try:
        conn.connect()
        sock = conn.sock
        guard.bind(sock)
        sock.settimeout(guard.left())
        conn.request("POST", path, body, {
            "Authorization": "Bearer " + token, "Content-Type": "application/json",
            "Accept": "application/json", "Accept-Encoding": "identity", "Connection": "close"})
        with _open_response(conn, guard) as response:
            guard.left()
            length = response.getheader("Content-Length")
            transfer = response.getheader("Transfer-Encoding")
            mime = (response.getheader("Content-Type") or "").split(";", 1)[0].strip().lower()
            if (response.status != 200 or mime != "application/json" or
                    (response.getheader("Content-Encoding") or "identity").lower() != "identity" or
                    (transfer is not None and (length is not None or transfer.strip().lower() != "chunked")) or
                    (length is not None and (not re.fullmatch(r"[0-9]{1,8}", length)
                                             or int(length) > _LIMIT))):
                raise ValueError("generation_failed")
            data = bytearray()
            while len(data) <= _LIMIT:
                guard.left()
                chunk = response.read1(min(8192, _LIMIT + 1 - len(data)))
                if not chunk:
                    break
                data.extend(chunk)
            if len(data) > _LIMIT or (length is not None and int(length) != len(data)):
                raise ValueError("generation_failed")
            return bytes(data)
    finally:
        conn.close()


class CloudTextBackend:
    """ComputeWorker backend. models() lists the configured route, not remote health."""
    def __init__(self, *, endpoint, model, api_key, enabled=False, max_requests=0,
                 voice=False, timeout=20., max_tokens=256, transport=None):
        if (enabled is not True or type(voice) is not bool or
                type(max_requests) is not int or not 1 <= max_requests <= 1000 or
                type(max_tokens) is not int or not 1 <= max_tokens <= 512 or
                type(timeout) not in (int, float) or not .05 <= timeout <= 60 or type(api_key) is not str or
                not 8 <= len(api_key) <= 1024 or not all("!" <= c <= "~" for c in api_key) or
                type(model) is not str or transport is not None and not callable(transport)):
            raise ValueError("invalid_cloud_text_config")
        _names([model])
        self._host, self._path = _endpoint(endpoint)
        self._model, self._token, self.voice = model, api_key, voice
        self._left, self._timeout, self._tokens = max_requests, timeout, max_tokens
        self._post = _https_post if transport is None else transport
        self._slot = Lock()

    def models(self):
        # Do not withdraw this route mid-flight: the hub invalidates an existing
        # claim on withdrawal. generate checks the hard allowance before dispatch.
        return [self._model]

    def _answer(self, raw):
        if type(raw) is not bytes or not 0 < len(raw) <= _LIMIT:
            raise ValueError()
        doc = json.loads(raw.decode("utf-8"))
        if (type(doc) is not dict or "error" in doc or doc.get("model") != self._model or
                type(doc.get("choices")) is not list or len(doc["choices"]) != 1):
            raise ValueError()
        choice = doc["choices"][0]
        if type(choice) is not dict or choice.get("finish_reason") != "stop":
            raise ValueError()
        msg = choice.get("message")
        if (type(msg) is not dict or msg.get("role") != "assistant" or
                any(msg.get(k) for k in ("tool_calls", "function_call", "refusal", "audio"))):
            raise ValueError()
        answer = _text(msg.get("content"))
        if self._token in answer:
            raise ValueError()
        if self.voice:
            from .local import decode_pair
            answer = _text(decode_pair(answer, ordinary_text=True))
        return answer

    def _request(self, model, prompt):
        req = {"model": model, "stream": False, "max_tokens": self._tokens, "n": 1,
               "messages": [{"role": "system", "content": _GUIDE + (_PAIR if self.voice else "")},
                            {"role": "user", "content": prompt}]}
        if self.voice:
            req["response_format"] = {"type": "json_object"}
        return req

    def generate(self, model, prompt, cancel_event):
        if type(model) is not str or model != self._model:
            raise ValueError("model_offline")
        prompt = _text(prompt)
        if cancel_event.is_set():
            raise ValueError("cancelled")
        req = self._request(model, prompt)
        body = json.dumps(req, ensure_ascii=False).encode()
        if not self._slot.acquire(False):
            raise ValueError("worker_busy")
        if self._left <= 0:
            self._slot.release()
            raise ValueError("generation_failed")
        self._left -= 1  # No refund after failed/ambiguous work and no automatic retry.
        guard, done, outcome = _Guard(cancel_event, self._timeout), Event(), {}

        def work():
            try:
                guard.left()
                raw = self._post(self._host, self._path, body, self._token, guard)
                guard.left()
                outcome["answer"] = self._answer(raw)
            except TimeoutError:
                outcome["error"] = "timeout"
            except Exception:
                outcome["error"] = "generation_failed"  # Never surface raw remote or library errors.
            finally:
                self._slot.release()
                done.set()

        try:
            Thread(target=work, daemon=True, name="amadeus-cloud-text").start()
        except RuntimeError:
            self._slot.release()
            raise ValueError("generation_failed") from None
        while True:
            try:
                wait = guard.left()
            except TimeoutError:
                guard.interrupt()
                raise ValueError("timeout") from None
            except ValueError:
                guard.interrupt()
                raise
            if done.is_set():
                if "answer" in outcome:
                    return outcome["answer"]
                raise ValueError(outcome.get("error", "generation_failed"))
            done.wait(min(.04, wait))

"""Transient PC text compute for the Web preview, independent of sync and audio.

One authenticated outbound poll stream per hub. Jobs are never reassigned, even
after a lost claim; no prompt, receipt or model answer is written by this layer.
The caller must authenticate the node exchange and scope job handles to a session.
"""
from dataclasses import dataclass
from http.client import HTTPConnection, HTTPException, HTTPResponse
import io
import json
import math
import re
import select
from threading import Event, Lock, RLock, Thread
import time
import unicodedata
from uuid import uuid4


MOCK_MODELS = ("fixture-a", "fixture-b")
DEFAULT_OLLAMA_MODELS = ("gemma4:12b-it-q4_K_M",)
_MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:/-]{0,95}\Z")
_HANDLE = re.compile(r"[0-9a-f]{32}\Z")
_ERRORS = frozenset(("model_offline", "worker_busy", "timeout", "generation_failed", "cancelled"))
_TERMINAL = frozenset(("done", "failed", "cancelled"))
_TEXT_LIMIT = 2000


def _names(values):
    if not isinstance(values, (list, tuple, set, frozenset)) or len(values) > 8:
        raise ValueError("invalid_models")
    if any(not isinstance(i, str) or not _MODEL.fullmatch(i) for i in values):
        raise ValueError("invalid_models")
    if len(set(values)) != len(values):
        raise ValueError("invalid_models")
    return frozenset(values)


def _text(value):
    if (type(value) is not str or not value.strip() or len(value) > _TEXT_LIMIT or
            any(unicodedata.category(c) in ("Cc", "Cs") and c not in "\r\n\t" for c in value)):
        raise ValueError("invalid_text")
    return value.strip()


def _handle(value):
    return isinstance(value, str) and _HANDLE.fullmatch(value) is not None


def _duration(value):
    return type(value) in (float, int) and math.isfinite(value) and value > 0


@dataclass
class _Job:
    model: str
    prompt: str
    deadline: float
    status: str = "queued"
    claim: str = ""
    result: str = ""
    error: str = ""
    forget: float = 0.


class ComputeHub:
    """At most one connected worker, a bounded queue and short-lived outcomes."""
    def __init__(self, allowed_models, *, clock=time.monotonic, ttl=5., job_timeout=90.,
                 retention=120., capacity=64):
        if (not all(_duration(t) for t in (ttl, job_timeout, retention)) or
                type(capacity) is not int or not 1 <= capacity <= 256):
            raise ValueError("invalid_compute_config")
        self.allowed = _names(allowed_models)
        self.clock, self.ttl, self.job_timeout = clock, ttl, job_timeout
        self.retention, self.capacity = retention, capacity
        self.lock = RLock()
        self.instance = None
        self.seq, self.expires = 0, 0.
        self.ready, self.jobs = frozenset(), {}

    def _finish(self, job, now, state, result="", error=""):
        job.status, job.result, job.error = state, result, error
        job.prompt, job.claim, job.forget = "", "", now + self.retention

    def _change(self, ready, now):
        for job in self.jobs.values():
            if job.status not in _TERMINAL and job.model not in ready:
                self._finish(job, now, "failed", error="model_offline")
        self.ready = ready

    def _sweep(self):
        now = self.clock()
        if now >= self.expires:
            self._change(frozenset(), now)
        for key, job in list(self.jobs.items()):
            if job.status in _TERMINAL:
                if now >= job.forget:
                    del self.jobs[key]
            elif now >= job.deadline:
                self._finish(job, now, "failed", error="timeout")
        return now

    def catalog(self):
        with self.lock:
            self._sweep()
            return sorted(self.ready)

    def submit(self, model, prompt, *, before_publish=None):
        with self.lock:
            now = self._sweep()
            if type(model) is not str or model not in self.allowed:
                raise ValueError("invalid_model")
            prompt = _text(prompt)
            if model not in self.ready:
                raise ValueError("model_offline")
            if len(self.jobs) >= self.capacity:
                raise ValueError("queue_full")
            key = uuid4().hex
            if before_publish is not None:
                before_publish(key)  # trusted local hook, before worker can observe the job
            self.jobs[key] = _Job(model, prompt, now + self.job_timeout)
            return key

    def _find(self, key):
        if not _handle(key) or key not in self.jobs:
            raise ValueError("unknown_job")
        return self.jobs[key]

    def status(self, key):
        with self.lock:
            self._sweep()
            job = self._find(key)
            out = {"status": job.status}
            if job.status == "done":
                out["result"] = job.result
            if job.status == "failed":
                out["error"] = job.error
            return out

    def cancel(self, key):
        with self.lock:
            now = self._sweep()
            job = self._find(key)
            if job.status not in _TERMINAL:
                self._finish(job, now, "cancelled")
            return self.status(key)

    def exchange(self, packet):
        # All fields are validated before refreshing a lease or accepting a result.
        if (type(packet) is not dict or set(packet) != {"version", "instance", "seq", "models",
                                                       "active", "finish", "pull"} or
                type(packet["version"]) is not int or packet["version"] != 1 or
                not _handle(packet["instance"]) or type(packet["seq"]) is not int or
                not 1 <= packet["seq"] < 2**63 or type(packet["pull"]) is not bool or
                type(packet["models"]) is not list):
            raise ValueError("invalid_compute_exchange")
        names = _names(packet["models"])
        if not names <= self.allowed:
            raise ValueError("invalid_models")
        active, finish = packet["active"], packet["finish"]
        if active is not None and (type(active) is not dict or set(active) != {"id", "claim"} or
                                   not all(_handle(v) for v in active.values())):
            raise ValueError("invalid_compute_exchange")
        if finish is not None:
            if (not active or type(finish) is not dict or set(finish) not in ({"result"}, {"error"}) or
                    "error" in finish and (type(finish["error"]) is not str or finish["error"] not in _ERRORS)):
                raise ValueError("invalid_compute_exchange")
            if "result" in finish:
                _text(finish["result"])
        if active is not None and packet["pull"]:
            raise ValueError("invalid_compute_exchange")
        with self.lock:
            now = self._sweep()
            if self.instance != packet["instance"]:
                if self.instance and now < self.expires and self.ready:
                    raise ValueError("worker_busy")
                self.seq, self.instance = 0, packet["instance"]
            if packet["seq"] <= self.seq:
                raise ValueError("stale_exchange")
            self.seq, self.expires = packet["seq"], now + self.ttl
            self._change(names, now)
            ack = {"keep": False, "finished": False, "job": None}
            if active:
                job = self.jobs.get(active["id"])
                matched = job and job.status == "running" and job.claim == active["claim"]
                if finish is not None:
                    if matched:
                        if "result" in finish:
                            self._finish(job, now, "done", result=_text(finish["result"]))
                        else:
                            self._finish(job, now, "failed", error=finish["error"])
                    # A late or repeated finish is retired, not re-applied.
                    ack["finished"] = True
                else:
                    ack["keep"] = bool(matched)
            elif packet["pull"]:
                # The sole worker reports idle on its next ordered poll: a previous
                # claim response was lost. Retire it rather than sending it twice.
                for outstanding in self.jobs.values():
                    if outstanding.status == "running":
                        self._finish(outstanding, now, "failed", error="delivery_uncertain")
                for key, job in self.jobs.items():
                    if job.status == "queued":
                        job.status, job.claim = "running", uuid4().hex
                        ack["job"] = {"id": key, "claim": job.claim, "model": job.model, "prompt": job.prompt}
                        job.prompt = ""
                        break
            return ack


class MockComputeBackend:
    """Two explicitly synthetic model identities. Does not contact a model or network."""
    def __init__(self, models=MOCK_MODELS, *, delay=.35, voice=False):
        if type(delay) not in (int, float) or not math.isfinite(delay) or not 0 <= delay <= 90:
            raise ValueError("invalid_compute_config")
        self.allowed, self.ready, self.delay = _names(models), _names(models), delay
        self.gate, self.generate_lock = Lock(), Lock()
        self.voice = voice is True

    def models(self):
        with self.gate:
            return sorted(self.ready)

    def set_ready(self, models):
        names = _names(models)
        if not names <= self.allowed:
            raise ValueError("invalid_models")
        with self.gate:
            self.ready = names

    def generate(self, model, prompt, cancel_event):
        _text(prompt)
        if not self.generate_lock.acquire(False):
            raise ValueError("worker_busy")
        try:
            if model not in self.models():
                raise ValueError("model_offline")
            if cancel_event.wait(self.delay):
                raise ValueError("cancelled")
            if model not in self.models():
                raise ValueError("model_offline")
            if self.voice:
                return ("これは合成デモ（" + model + "）です。紙の舟を作ります。風の向きを見ます。"
                        "｜这是合成演示（" + model + "）。我们做一只纸船。再看看风的方向。")
            return "【电脑合成预览：" + model + "】已收到这条文字。"
        finally:
            self.generate_lock.release()

# Literal host and fixed port: no environment URL, proxy, redirects or download API.
_OLLAMA_PORT = 11434
_REMOTE_KEYS = ("remote_model", "remote_host")


def _local_metadata(row):
    return type(row) is dict and not any(row.get(k) for k in _REMOTE_KEYS)


class _CancellableBody(io.RawIOBase):
    """Cooperative HTTPResponse file: closing a socket from another thread on
    Windows need not interrupt its pending blocking recv. Poll before each read."""
    def __init__(self, sock, cancel, until):
        super().__init__()
        self.sock, self.cancel, self.until = sock, cancel, until

    def readable(self):
        return True

    def readinto(self, buffer):
        while True:
            if self.cancel.is_set():
                raise ValueError("cancelled")
            remaining = self.until - time.monotonic()
            if remaining <= 0:
                raise ValueError("timeout")
            if select.select([self.sock], [], [], min(.05, remaining))[0]:
                return self.sock.recv_into(buffer)

    def makefile(self, mode):
        return io.BufferedReader(self)


class OllamaComputeBackend:
    """Only tags installed *and* resident with local, completion-capable metadata."""
    def __init__(self, allowed_models=DEFAULT_OLLAMA_MODELS, *, voice=False):
        self.allowed = _names(allowed_models)
        if any(m.lower().endswith((":cloud", "-cloud")) for m in self.allowed):
            raise ValueError("invalid_models")
        self._gate, self._generate = RLock(), Lock()
        self._known = {}
        self.voice = voice is True

    def _call(self, route, data, *, cancel=None):
        deadline = 70. if cancel is not None else 1.
        conn = HTTPConnection("127.0.0.1", _OLLAMA_PORT, timeout=deadline)
        try:
            if cancel is not None and cancel.is_set():
                raise ValueError("cancelled")
            body = None if data is None else json.dumps(data, ensure_ascii=False).encode("utf-8")
            conn.request("GET" if data is None else "POST", route, body,
                         {"Accept": "application/json", "Content-Type": "application/json",
                          "Connection": "close"})
            if cancel is not None:
                response = HTTPResponse(_CancellableBody(conn.sock, cancel, time.monotonic() + deadline))
            else:
                response = conn.getresponse()
            with response:
                if cancel is not None:
                    response.begin()
                if response.status != 200:
                    raise ValueError("generation_failed")
                # /api/show includes a potentially long tokenizer table on some models.
                limit = 2 * 1024 * 1024 if route == "/api/show" else 256 * 1024
                raw = response.read(limit + 1)
                if len(raw) > limit:
                    raise ValueError("generation_failed")
                value = json.loads(raw)
                if type(value) is not dict or "error" in value:
                    raise ValueError("generation_failed")
                return value
        except (OSError, HTTPException, UnicodeError, json.JSONDecodeError, RecursionError):
            raise ValueError("cancelled" if cancel is not None and cancel.is_set()
                             else "generation_failed") from None
        finally:
            conn.close()

    @staticmethod
    def _tags(doc):
        tags = doc.get("models")
        if type(tags) is not list:
            return {}
        return {row["name"]: row["digest"] for row in tags
                if _local_metadata(row) and isinstance(row.get("name"), str) and
                isinstance(row.get("digest"), str) and row["digest"]}

    def models(self):
        with self._gate:
            try:
                installed = self._tags(self._call("/api/tags", None))
                resident = self._tags(self._call("/api/ps", None))
            except ValueError:
                return []
            ready = []
            for model in sorted(self.allowed & installed.keys() & resident.keys()):
                digest = installed[model]
                if digest != resident[model]:
                    continue
                if self._known.get(model) != digest:
                    try:
                        info = self._call("/api/show", {"model": model, "verbose": False})
                    except ValueError:
                        continue
                    caps = info.get("capabilities")
                    if not _local_metadata(info) or not isinstance(caps, list) or "completion" not in caps:
                        continue
                    self._known[model] = digest
                ready.append(model)
            return ready

    def generate(self, model, prompt, cancel_event):
        prompt = _text(prompt)
        if not self._generate.acquire(False):
            raise ValueError("worker_busy")
        try:
            if cancel_event.is_set():
                raise ValueError("cancelled")
            if type(model) is not str or model not in self.models():
                raise ValueError("model_offline")
            guide = "请用简短的纯文本回答。你只能回答本条消息，没有工具、日程或历史记录访问权。"
            options = {}
            if self.voice:
                from .local import PAIR_SCHEMA
                guide += ("ja 写自然日语，zh 写对应的简体中文。两边用等量的简短句子，"
                          "逐句对应并用句号、问号或感叹号收尾；数字一致，不要标签、换行或代码块。")
                # Gemma can spend a short token budget entirely in thinking.
                # Reuse the desktop's explicit spoken-pair reply contract.
                options = {"think": False, "format": PAIR_SCHEMA}
            doc = self._call("/api/chat", {
                "model": model, "stream": False, "messages": [
                    {"role": "system", "content": guide},
                    {"role": "user", "content": prompt}],
                "options": {"num_predict": 256}, **options}, cancel=cancel_event)
            msg = doc.get("message")
            if (doc.get("model") != model or doc.get("done") is not True or type(msg) is not dict or
                    msg.get("role") != "assistant" or msg.get("tool_calls") or cancel_event.is_set()):
                raise ValueError("cancelled" if cancel_event.is_set() else "generation_failed")
            try:
                answer = _text(msg.get("content"))
                if self.voice:
                    from .core import Refused
                    from .local import decode_pair
                    try:
                        return _text(decode_pair(answer, ordinary_text=True))
                    except Refused:
                        raise ValueError("generation_failed") from None
                return answer
            except ValueError:
                raise ValueError("generation_failed") from None
        finally:
            self._generate.release()


@dataclass
class _Run:
    id: str
    claim: str
    model: str
    cancel: Event
    finish: dict | None = None
    thread: Thread | None = None


class ComputeWorker:
    """Poll outwards while a separate thread generates. No inbound PC model port."""
    def __init__(self, backend, send, allowed_models, *, interval=.45):
        if not _duration(interval):
            raise ValueError("invalid_compute_config")
        self.backend, self.send = backend, send
        self.allowed, self.interval = _names(allowed_models), interval
        self.instance, self.seq = uuid4().hex, 0
        self._lock, self._stop = RLock(), Event()
        self._poll_lock = Lock()
        self._run, self._thread = None, None

    def _generate(self, run, prompt):
        try:
            tracked_generate = getattr(self.backend, "generate_for_job", None)
            answer = _text(tracked_generate(run.id, run.model, prompt, run.cancel) if callable(tracked_generate)
                           else self.backend.generate(run.model, prompt, run.cancel))
            outcome = {"result": answer}
        except Exception as exc:
            code = exc.args[0] if isinstance(exc, ValueError) and len(exc.args) == 1 else None
            outcome = {"error": code if type(code) is str and code in _ERRORS else "generation_failed"}
        with self._lock:
            run.finish = {"error": "cancelled"} if run.cancel.is_set() else outcome

    def _one(self, closing=False):
        # A poll has a monotonic sequence even if its response is lost; no concurrent send().
        with self._poll_lock:
            if self._stop.is_set() and not closing:
                return
            try:
                names = frozenset() if closing else self.allowed & _names(self.backend.models())
            except Exception:
                names = frozenset()
            with self._lock:
                run = self._run
                if run and (closing or run.model not in names):
                    run.cancel.set()
                self.seq += 1
                packet = {"version": 1, "instance": self.instance, "seq": self.seq, "models": sorted(names),
                          "active": {"id": run.id, "claim": run.claim} if run else None,
                          "finish": run.finish if run else None, "pull": not closing and not run}
            try:
                reply = self.send(packet)
                if (type(reply) is not dict or set(reply) != {"keep", "finished", "job"} or
                        type(reply["keep"]) is not bool or type(reply["finished"]) is not bool):
                    raise ValueError("invalid_compute_exchange")
                job = reply["job"]
                if job is not None and (
                        not packet["pull"] or type(job) is not dict or set(job) != {"id", "claim", "model", "prompt"} or
                        not _handle(job["id"]) or not _handle(job["claim"]) or
                        type(job["model"]) is not str or job["model"] not in names):
                    raise ValueError("invalid_compute_exchange")
                if job is not None:
                    _text(job["prompt"])
                with self._lock:
                    if run:
                        if packet["finish"] is not None and reply["finished"]:
                            self._run = None
                        elif not reply["keep"] and packet["finish"] is None:
                            run.cancel.set()
                    elif job is not None and not self._stop.is_set():
                        run = _Run(job["id"], job["claim"], job["model"], Event())
                        run.thread = Thread(target=self._generate, args=(run, job["prompt"]),
                                            name="amadeus-pc-text", daemon=True)
                        self._run = run
                        run.thread.start()
            except Exception:
                # An ambiguous network handoff never causes a fresh execution. A
                # completed result can be acknowledged once after reconnecting.
                with self._lock:
                    if run and run.finish is None:
                        run.cancel.set()
                return

    def _loop(self):
        try:
            while not self._stop.is_set():
                self._one()
                if self._stop.wait(self.interval):
                    break
        finally:
            self._one(closing=True)

    def start(self):
        with self._lock:
            if self._stop.is_set():
                raise ValueError("worker_stopped")
            if self._thread is None:
                self._thread = Thread(target=self._loop, name="amadeus-pc-poll", daemon=True)
                self._thread.start()
        return self

    def stop(self):
        self._stop.set()
        with self._lock:
            run, thread = self._run, self._thread
            if run:
                run.cancel.set()
        if thread:
            thread.join(3.)
        if run and run.thread:
            run.thread.join(.5)

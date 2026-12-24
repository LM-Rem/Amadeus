"""Outbound PC local-model bridge exposing Ollama LLM, Supertonic/Kurisu TTS, and SenseVoice ASR.

The cloud server never connects inwards to the PC. The PC polls `POST /api/live/pc-bridge/exchange`
over verified HTTPS with a dedicated Bearer token (`pc-bridge.token`).
"""
import argparse
from array import array
from base64 import b64decode, b64encode
import ctypes
from dataclasses import dataclass, field
import getpass
from http.client import HTTPConnection, HTTPSConnection, HTTPException
import json
import os
from pathlib import Path
import re
import ssl
import stat
import sys
import tempfile
from threading import Event, Lock, Thread
import time
from urllib.parse import urlsplit
from uuid import uuid4

from . import web_live_context as live_ctx, web_voice

_REPO_ROOT = Path(__file__).resolve().parent.parent
_HANDLE = re.compile(r"[0-9a-f]{32}\Z")
_MAX_EXCHANGE_BYTES = 4 * 1024 * 1024


@dataclass
class _BridgeJob:
    id: str
    kind: str  # "llm" | "tts" | "asr"
    payload: dict
    cancel: Event
    required_instance: str = ""  # expanded-history disclosure must not move to a replacement PC
    done: Event = field(default_factory=Event)
    claim: str = ""
    status: str = "queued"
    result: dict | None = None
    error: str = ""


class PCBridgeHub:
    """Server-side hub matching one outbound PC worker with live LLM/TTS/ASR requests."""

    def __init__(self, *, clock=time.monotonic, ttl=8.0):
        self._clock = clock
        self._ttl = ttl
        self._lock = Lock()
        self._instance = None
        self._seq = 0
        self._expires = 0.0
        self._node_name = ""
        self._llm_models = []
        self._llm_vision_models = []
        self._bridge_vision_ready = False
        self._memory_plan_models = []
        self._history_window_models = []
        self._history_weights = {}
        self._tts_voices = []
        self._asr_models = []
        self._jobs = {}   # id -> _BridgeJob

    def _online_locked(self, now):
        return self._instance is not None and now < self._expires

    def catalog(self):
        with self._lock:
            now = self._clock()
            online = self._online_locked(now)
            return {
                "online": online,
                "node_name": self._node_name if online else "",
                "llm_models": list(self._llm_models) if online else [],
                "llm_vision_models": list(self._llm_vision_models) if online else [],
                "bridge_vision_ready": self._bridge_vision_ready if online else False,
                "memory_plan_ready": bool(self._memory_plan_models) and online,
                "history_window_models": list(self._history_window_models) if online else [],
                "memory_plan_models": list(self._memory_plan_models) if online else [],
                "tts_voices": list(self._tts_voices) if online else [],
                "asr_models": list(self._asr_models) if online else [],
            }

    def history_window_ticket(self, model):
        with self._lock:
            digest=self._history_weights.get(model)
            return (self._instance,digest) if self._online_locked(self._clock()) and digest else None

    def exchange(self, packet):
        """Process one poll/heartbeat/result packet from the authenticated PC worker."""
        required_keys = {"version", "instance", "seq", "node_name",
                         "llm_models", "tts_voices", "asr_models",
                         "active", "finish", "pull"}
        allowed_keys = required_keys | {"llm_vision_models", "memory_plan_models", "history_window_models", "history_window_weights"}
        if (type(packet) is not dict
                or not required_keys.issubset(packet)
                or not set(packet).issubset(allowed_keys)
                or packet["version"] != 1
                or not isinstance(packet["instance"], str) or not _HANDLE.fullmatch(packet["instance"])
                or type(packet["seq"]) is not int or packet["seq"] < 1
                or type(packet["pull"]) is not bool):
            raise ValueError("invalid_bridge_packet")
        for key in ("llm_models", "tts_voices", "asr_models"):
            vals = packet[key]
            if type(vals) is not list or len(vals) > 32 or any(type(x) is not str or not 1 <= len(x) <= 128 for x in vals):
                raise ValueError("invalid_bridge_catalog")
        memory_models = packet.get("memory_plan_models", [])
        if type(memory_models) is not list or len(memory_models) > 16:
            raise ValueError("invalid_bridge_catalog")
        if memory_models:
            from .web_memory_plan import local_model
            if any(not local_model(m) or m not in packet["llm_models"] for m in memory_models):
                raise ValueError("invalid_bridge_catalog")
        history_models = packet.get("history_window_models", [])
        if (type(history_models) is not list or len(history_models)>16
                or any(type(m) is not str or m not in memory_models for m in history_models)):
            raise ValueError("invalid_bridge_catalog")
        weights=packet.get("history_window_weights",{})
        if (type(weights) is not dict or any(m not in history_models or type(d) is not str
                or not re.fullmatch("[0-9a-f]{64}",d) for m,d in weights.items())):
            raise ValueError("invalid_bridge_catalog")
        vis_raw = packet.get("llm_vision_models", [])
        if type(vis_raw) is not list or len(vis_raw) > 32 or any(type(x) is not str or not 1 <= len(x) <= 128 for x in vis_raw):
            raise ValueError("invalid_bridge_catalog")
        node_name = str(packet["node_name"]).strip()[:64] if isinstance(packet["node_name"], str) else "PC"

        with self._lock:
            now = self._clock()
            if packet["instance"] != self._instance or packet["seq"] > self._seq:
                self._instance = packet["instance"]
                self._seq = packet["seq"]
            elif packet["seq"] < self._seq:
                raise ValueError("stale_bridge_seq")
            self._node_name = node_name
            self._llm_models = list(dict.fromkeys(packet["llm_models"]))
            self._bridge_vision_ready = "llm_vision_models" in packet
            self._memory_plan_models = list(dict.fromkeys(memory_models))
            self._history_weights = dict(weights)
            self._history_window_models = list(weights)
            self._llm_vision_models = list(dict.fromkeys(m for m in vis_raw if m in self._llm_models))
            self._tts_voices = list(dict.fromkeys(packet["tts_voices"]))
            self._asr_models = list(dict.fromkeys(packet["asr_models"]))
            closing = not packet["pull"] and not packet["active"] and not (
                self._llm_models or self._tts_voices or self._asr_models
            )
            self._expires = 0.0 if closing else now + self._ttl

            keep = False
            finished = False
            active = packet["active"]
            finish = packet["finish"]
            if type(active) is dict and set(active) == {"id", "claim"}:
                job = self._jobs.get(active["id"])
                if job is not None and job.claim == active["claim"]:
                    if job.kind=="local_history_llm" and (job.cancel.is_set()
                            or self._instance!=job.required_instance
                            or self._history_weights.get(job.payload["model"])!=job.payload["expected_weight"]):
                        job.status,job.error="failed","cancelled" if job.cancel.is_set() else "pc_model_offline"
                        self._jobs.pop(job.id,None)
                        job.done.set()
                    elif type(finish) is dict:
                        if "error" in finish and isinstance(finish["error"], str):
                            job.error = finish["error"][:64]
                            job.status = "failed"
                        elif "result" in finish and type(finish["result"]) is dict:
                            job.result = finish["result"]
                            job.status = "done"
                        else:
                            job.error = "invalid_result"
                            job.status = "failed"
                        job.done.set()
                        self._jobs.pop(job.id, None)
                        finished = True
                    elif not job.cancel.is_set():
                        keep = True

            next_job = None
            if packet["pull"]:
                for jid, job in list(self._jobs.items()):
                    if job.cancel.is_set():
                        job.status = "cancelled"
                        job.error = "cancelled"
                        job.done.set()
                        self._jobs.pop(jid, None)
                        continue
                    if job.status == "queued":
                        if job.kind == "local_history_llm" and (
                                job.required_instance != self._instance or
                                self._history_weights.get(job.payload["model"]) != job.payload["expected_weight"]):
                            job.status, job.error = "failed", "pc_model_offline"
                            job.done.set()
                            self._jobs.pop(jid, None)
                            continue
                        if job.kind == "memory_plan" and job.payload["model"] not in self._memory_plan_models:
                            job.status, job.error = "failed", "memory_plan_unavailable"
                            job.done.set()
                            self._jobs.pop(jid, None)
                            continue
                        job.claim = uuid4().hex
                        job.status = "running"
                        next_job = {
                            "id": job.id,
                            "claim": job.claim,
                            "kind": job.kind,
                            "payload": job.payload,
                        }
                        break

            return {"keep": keep, "finished": finished, "job": next_job,
                    "accept_memory_plan_catalog": True, "accept_local_window_catalog": True, "accept_local_window_weights": True}

    def _dispatch(self, kind, payload, cancel_event, timeout, *, history_ticket=None):
        with self._lock:
            if not self._online_locked(self._clock()):
                raise ValueError("pc_offline")
            if kind == "local_history_llm" and (not history_ticket or not self._history_weights.get(payload["model"])
                    or history_ticket != (self._instance,self._history_weights[payload["model"]])
                    or payload["expected_weight"] != history_ticket[1]):
                raise ValueError("pc_model_offline")
            if kind == "memory_plan" and payload.get("model") not in self._memory_plan_models:
                raise ValueError("memory_plan_unavailable")
            if kind == "llm" and payload.get("model") not in self._llm_models:
                raise ValueError("pc_model_offline")
            if kind == "tts" and payload.get("voice") not in self._tts_voices:
                raise ValueError("pc_voice_offline")
            if kind == "asr" and not self._asr_models:
                raise ValueError("pc_asr_offline")
            if len(self._jobs) >= 16:
                raise ValueError("pc_queue_full")
            job = _BridgeJob(id=uuid4().hex, kind=kind, payload=payload, cancel=cancel_event)
            if kind == "local_history_llm":
                job.required_instance = self._instance
            self._jobs[job.id] = job
        deadline = self._clock() + timeout
        try:
            while not job.done.wait(0.05):
                if cancel_event.is_set():
                    raise ValueError("cancelled")
                if self._clock() >= deadline:
                    raise ValueError("pc_timeout")
                with self._lock:
                    if not self._online_locked(self._clock()):
                        raise ValueError("pc_offline")
            if job.status != "done" or job.result is None:
                raise ValueError(job.error or "pc_failed")
            return job.result
        finally:
            with self._lock:
                self._jobs.pop(job.id, None)

    def run_llm_local_history(self, model, messages, cancel_event, *, qq_options=None, history_ticket=None):
        """Only a worker explicitly advertising the new draw/execute gate may receive this text."""
        from .qq_intent import normalize_options, parse_action
        if cancel_event.is_set():raise ValueError("cancelled")
        options=normalize_options(qq_options)
        if not history_ticket or len(history_ticket)!=2:raise ValueError("pc_model_offline")
        payload={"model":model,"messages":list(messages),"expected_weight":history_ticket[1]}
        if options is not None:payload["qq_options"]=options
        res=self._dispatch("local_history_llm",payload,cancel_event,90.0,history_ticket=history_ticket)
        if cancel_event.is_set():raise ValueError("cancelled")
        base=self._decode_llm(res,True)
        return (*base,parse_action(res.get("qq"),options)) if qq_options is not None else base

    def run_memory_plan(self, model, prompt, cancel_event, *, timeout=25.0):
        from . import web_memory_plan as plan
        if cancel_event.is_set() or not plan.local_model(model) or not plan.valid_prompt(prompt):
            return plan.empty()
        try:
            result = self._dispatch("memory_plan", {"model":model,"prompt":prompt}, cancel_event, timeout)
            return plan.empty() if cancel_event.is_set() else plan.parse_plan(result, prompt)
        except (ValueError, OSError, TimeoutError):
            return plan.empty()

    def run_llm_motion(self, model, messages, cancel_event, *, image_b64=None):
        return self.run_llm(model, messages, cancel_event, image_b64=image_b64, include_motion=True)

    def run_llm_qq(self, model, messages, cancel_event, *, qq_options, image_b64=None):
        from .qq_intent import normalize_options, parse_action
        if cancel_event.is_set():
            raise ValueError("cancelled")
        options = normalize_options(qq_options)
        payload = {"model": model, "messages": list(messages)}
        if options and (options["allow_voice"] or options["sticker_ids"]):
            payload["qq_options"] = options
        if image_b64:
            payload["image_b64"] = image_b64
        # Old workers still see a normal llm job and return their ordinary reply.
        res = self._dispatch("llm", payload, cancel_event, 90.0)
        if cancel_event.is_set():
            raise ValueError("cancelled")
        return (*self._decode_llm(res, True), parse_action(res.get("qq"), options))

    def run_llm(self, model, messages, cancel_event, *, timeout=90.0, image_b64=None, include_motion=False):
        payload = {"model": model, "messages": list(messages)}
        if image_b64:
            payload["image_b64"] = image_b64
        res = self._dispatch("llm", payload, cancel_event, timeout)
        return self._decode_llm(res, include_motion)

    @staticmethod
    def _decode_llm(res, include_motion):
        from . import web_daily_live as live
        if isinstance(res.get("ja"), str) and isinstance(res.get("zh"), str):
            answer = live._normalize_bilingual(res["ja"], res["zh"])
        elif isinstance(res.get("answer"), str):
            answer = res["answer"]
        else:
            raise ValueError("pc_invalid_llm_result")
        face = live_ctx.parse_face(res.get("face"))
        return (answer, face, live_ctx.parse_motion(res.get("motion"))) if include_motion else (answer, face)

    def run_tts(self, voice, ja, cancel_event, *, timeout=42.0):
        res = self._dispatch("tts", {"voice": voice, "text": ja}, cancel_event, timeout)
        b64 = res.get("wav_b64")
        if not isinstance(b64, str) or not b64:
            raise ValueError("pc_invalid_tts_result")
        return web_voice._checked_wav(b64decode(b64.encode("ascii"), validate=True))

    def run_asr(self, pcm_bytes, language, cancel_event, *, timeout=30.0):
        res = self._dispatch(
            "asr",
            {"pcm_b64": b64encode(pcm_bytes).decode("ascii"), "rate": 16000, "language": language or "auto"},
            cancel_event,
            timeout,
        )
        text = res.get("text")
        if not isinstance(text, str) or not text.strip() or len(text) > 2000:
            raise ValueError("no_usable_transcript")
        return text.strip()


def _split_kurisu_chunks(text, limit=88):
    """Split Japanese text into chunks <= limit chars so LocalKurisu.generate accepts every piece."""
    rest = (text or "").strip()
    if not rest:
        return []
    if len(rest) <= limit:
        return [rest]
    chunks = []
    pauses = ("、", "，", " ", "・")
    while len(rest) > limit:
        window = rest[:limit]
        cut = max(window.rfind(p) for p in pauses)
        if cut >= limit // 3:
            split_at = cut + 1
        else:
            split_at = limit
        piece = rest[:split_at].strip()
        if piece:
            chunks.append(piece)
        rest = rest[split_at:].strip()
    if rest:
        chunks.append(rest)
    return chunks


class LocalPCExecutor:
    """Executes Ollama LLM, Supertonic/Kurisu TTS, and SenseVoice ASR directly on the PC."""

    def __init__(self, *, ollama_port=11434, repo_root=None, catalog_ttl=10.0, clock=time.monotonic):
        self.ollama_port = int(ollama_port)
        self.root = Path(repo_root) if repo_root else _REPO_ROOT
        self._tts_cache = {}
        self._asr_cache = {}
        self._vision_caps = {}
        self._weight_candidates = {}
        self._weight_proofs = {}
        self._cat_cache = None
        self._cat_ts = 0.0
        self._cat_ttl = float(catalog_ttl)
        self._clock = clock
        self._lock = Lock()

    def _ollama_get(self, route, timeout=1.5):
        conn = HTTPConnection("127.0.0.1", self.ollama_port, timeout=timeout)
        try:
            conn.request("GET", route, headers={"Accept": "application/json", "Connection": "close"})
            resp = conn.getresponse()
            if resp.status != 200:
                return None
            return json.loads(resp.read(256 * 1024).decode("utf-8"))
        except Exception:
            return None
        finally:
            conn.close()

    def _ollama_post(self, route, payload, timeout=2.0):
        conn = HTTPConnection("127.0.0.1", self.ollama_port, timeout=timeout)
        try:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            conn.request("POST", route, body=body, headers={"Content-Type": "application/json", "Accept": "application/json", "Connection": "close"})
            resp = conn.getresponse()
            if resp.status != 200:
                return None
            return json.loads(resp.read(512 * 1024).decode("utf-8"))
        except Exception:
            return None
        finally:
            conn.close()

    def _check_ollama_vision(self, model):
        if model in self._vision_caps:
            return self._vision_caps[model]
        from .web_live_providers import model_supports_vision
        supported = None
        doc = self._ollama_post("/api/show", {"name": model})
        if isinstance(doc, dict):
            info = doc.get("model_info")
            if (model in self._weight_candidates and type(info) is dict
                    and isinstance(info.get("general.architecture"), str) and info["general.architecture"]
                    and not any(doc.get(k) for k in ("remote_model","remote_host","remote"))):
                self._weight_proofs[model] = self._weight_candidates[model]
            caps = doc.get("capabilities")
            if isinstance(caps, list):
                supported = any(str(c).lower() == "vision" for c in caps)
            if supported is None and isinstance(doc.get("model_info"), dict):
                if any("vision" in str(k).lower() or ".mm." in str(k).lower() for k in doc["model_info"]):
                    supported = True
        if supported is None:
            supported = model_supports_vision(model)
        self._vision_caps[model] = bool(supported)
        return self._vision_caps[model]

    def discover_llm(self):
        tags = self._ollama_get("/api/tags")
        ps = self._ollama_get("/api/ps")
        names = []
        # Existing discovery already reads tags, ps and show. The optional planning
        # feature only advertises verified, locally stored GGUF weights, not remote aliases.
        candidates = {}
        remote = set()
        rows = (tags or {}).get("models") if isinstance(tags,dict) else None
        for rec in rows if type(rows) is list else ():
            if type(rec) is not dict:
                continue
            name, digest, details = rec.get("name"), rec.get("digest"), rec.get("details")
            if type(name) is not str:
                continue
            if any(rec.get(k) for k in ("remote_model","remote_host","remote")):
                remote.add(name)
            if (type(digest) is str and re.fullmatch("[0-9a-f]{64}",digest) and type(details) is dict
                    and details.get("format") == "gguf" and type(rec.get("size")) is int and rec["size"] > 1024*1024):
                candidates[name] = digest
        for rec in (ps.get("models") or ()) if isinstance(ps,dict) else ():
            if type(rec) is dict and type(rec.get("name")) is str and any(
                    rec.get(k) for k in ("remote_model","remote_host","remote")):
                remote.add(rec["name"])
        for name in remote:
            candidates.pop(name,None)
        for name in set(candidates) | set(self._weight_candidates):
            if candidates.get(name) != self._weight_candidates.get(name):
                self._weight_proofs.pop(name,None)
                self._vision_caps.pop(name,None)
        self._weight_candidates = candidates
        for doc in (ps, tags):
            if isinstance(doc, dict) and isinstance(doc.get("models"), list):
                for row in doc["models"]:
                    name = row.get("name")
                    if (isinstance(name, str) and name
                            and not name.lower().endswith((":cloud", "-cloud"))
                            and "embed" not in name.lower()):
                        if name not in names:
                            names.append(name)
        return names[:16]

    def discover_tts(self):
        voices = []
        if (self.root / "models" / "supertonic-3").is_dir():
            voices.extend(["F1", "F2", "F3", "F4", "F5"])
        if (self.root / "build" / "kurisu-ov-cpu" / "amadeus-runtime.json").is_file():
            voices.extend(["kurisu", "amadeus", "phone"])
        if (self.root / "build" / "kurisu-pilot" / "ov-stable" / "cpu" / "amadeus-runtime.json").is_file():
            voices.append("pilot")
        return voices

    def discover_asr(self):
        d = self.root / "models" / "sensevoice"
        if (d / "model.int8.onnx").is_file() and (d / "tokens.txt").is_file():
            return ["sensevoice-int8"]
        return []

    def catalog(self, node_name="Local-PC", *, refresh=False):
        now = self._clock()
        if not refresh and self._cat_cache is not None and (now - self._cat_ts) < self._cat_ttl:
            return {
                "online": True,
                "node_name": node_name,
                "llm_models": list(self._cat_cache["llm_models"]),
                "llm_vision_models": list(self._cat_cache["llm_vision_models"]),
                "memory_plan_models": list(self._cat_cache["memory_plan_models"]),
                "memory_plan_ready": bool(self._cat_cache["memory_plan_models"]),
                "history_window_models": list(self._cat_cache["memory_plan_models"]),
                "tts_voices": list(self._cat_cache["tts_voices"]),
                "asr_models": list(self._cat_cache["asr_models"]),
            }
        llms = self.discover_llm()
        vision_llms = [m for m in llms if self._check_ollama_vision(m)]
        from .web_memory_plan import local_model
        data = {
            "memory_plan_models": [m for m in llms if local_model(m) and self._weight_proofs.get(m)
                                   and self._weight_proofs[m] == self._weight_candidates.get(m)],
            "llm_models": llms,
            "llm_vision_models": vision_llms,
            "tts_voices": self.discover_tts(),
            "asr_models": self.discover_asr(),
        }
        self._cat_cache = data
        self._cat_ts = now
        return {
            "online": True,
            "node_name": node_name,
            "llm_models": list(data["llm_models"]),
            "llm_vision_models": list(data["llm_vision_models"]),
            "memory_plan_models": list(data["memory_plan_models"]),
            "memory_plan_ready": bool(data["memory_plan_models"]),
            "history_window_models": list(data["memory_plan_models"]),
            "tts_voices": list(data["tts_voices"]),
            "asr_models": list(data["asr_models"]),
        }

    def run_llm_motion(self, model, messages, cancel_event, *, image_b64=None):
        return self.run_llm(model, messages, cancel_event, image_b64=image_b64, include_motion=True)

    def history_window_ticket(self, model):
        # The reference is frozen before constructing the wider history; never include message content.
        if self._cat_cache is None or self._clock()-self._cat_ts>=self._cat_ttl:return None
        digest=self._weight_proofs.get(model)
        if digest and digest==self._weight_candidates.get(model) and model in (self._cat_cache or {}).get("memory_plan_models",()):
            return ("local",digest)
        return None

    def run_memory_plan(self, model, prompt, cancel_event, *, timeout=25.0):
        """One independent loopback Ollama chat. Never discover/load/pull or fall back here."""
        from . import web_memory_plan as plan
        cache = self._cat_cache or {}
        if (cancel_event.is_set() or not plan.valid_prompt(prompt) or not plan.local_model(model)
                or model not in cache.get("memory_plan_models", ())
                or self._clock() - self._cat_ts >= self._cat_ttl):
            return plan.empty()
        body = json.dumps({"model":model, "stream":False, "think":False, "format":"json",
            "messages":[{"role":"system","content":plan.SYSTEM},{"role":"user","content":prompt}],
            "options":{"num_predict":200}}, ensure_ascii=False).encode("utf8")
        conn = HTTPConnection("127.0.0.1", self.ollama_port, timeout=timeout)
        try:
            if cancel_event.is_set():
                return plan.empty()
            conn.request("POST","/api/chat",body=body,headers={"Content-Type":"application/json","Connection":"close"})
            resp = conn.getresponse()
            if resp.status != 200 or cancel_event.is_set():
                return plan.empty()
            raw = resp.read(16385)
            if len(raw)>16384 or cancel_event.is_set():
                return plan.empty()
            doc = plan.strict_json(raw.decode("utf8"))
            if (type(doc) is not dict or doc.get("model") != model or doc.get("done") is not True
                    or doc.get("done_reason","stop") != "stop" or doc.get("error")):
                return plan.empty()
            msg = doc.get("message")
            if (type(msg) is not dict or msg.get("role") != "assistant" or msg.get("tool_calls")
                    or type(msg.get("content")) is not str or len(msg["content"])>4096):
                return plan.empty()
            out = plan.parse_plan(plan.strict_json(msg["content"]),prompt)
            return plan.empty() if cancel_event.is_set() else out
        except (OSError, ValueError, RecursionError, HTTPException):
            return plan.empty()
        finally:
            conn.close()

    def run_llm(self, model, messages, cancel_event, *, image_b64=None, include_motion=False):
        return self._request_llm(model, messages, cancel_event, image_b64, include_motion)

    def run_llm_qq(self, model, messages, cancel_event, *, qq_options, image_b64=None):
        from .qq_intent import normalize_options
        if cancel_event.is_set():
            raise ValueError("cancelled")
        opts = normalize_options(qq_options) or {"allow_voice": False, "sticker_ids": []}
        return self._request_llm(model, messages, cancel_event, image_b64, True, opts)

    def run_llm_local_history(self, model, messages, cancel_event, *, qq_options=None, history_ticket=None):
        from .web_memory_window import local_weight_identity
        # Metadata only; never pull weights or infer from conversation data in the preflight.
        if (cancel_event.is_set() or model not in (self._cat_cache or {}).get("memory_plan_models",())
                or self._clock()-self._cat_ts>=self._cat_ttl or not self._weight_proofs.get(model)
                or self._weight_proofs[model]!=self._weight_candidates.get(model)
                or history_ticket != ("local",self._weight_proofs[model])):
            raise ValueError("pc_model_offline")
        actual=local_weight_identity(model,self._ollama_get("/api/tags"),self._ollama_get("/api/ps"),
                                     self._ollama_post("/api/show",{"model":model,"verbose":False}))
        if actual!=history_ticket[1] or cancel_event.is_set():
            raise ValueError("pc_model_offline")
        from .web_memory_window import CONTEXT_LIMIT
        from .qq_intent import normalize_options
        opts=None if qq_options is None else normalize_options(qq_options) or {"allow_voice":False,"sticker_ids":[]}
        return self._request_llm(model,messages,cancel_event,None,True,opts,context_limit=CONTEXT_LIMIT)

    def _request_llm(self, model, messages, cancel_event, image_b64, include_motion, qq_options=None, *, context_limit=None):
        from . import web_daily_live as live
        conn = HTTPConnection("127.0.0.1", self.ollama_port, timeout=75.0)
        try:
            msg_list = [dict(m) for m in messages]
            if qq_options is not None:
                from .qq_intent import extend_prompt, parse_action
                extend_prompt(msg_list, qq_options)
            if image_b64 and msg_list and msg_list[-1].get("role") == "user":
                msg_list[-1]["images"] = [image_b64]
            body = json.dumps({
                "model": model,
                "stream": False,
                "think": False,
                "format": "json",
                "messages": msg_list,
                "options": {"num_predict":320,**({"num_ctx":context_limit} if context_limit else {})},
            }, ensure_ascii=False).encode("utf-8")
            if cancel_event.is_set():raise ValueError("cancelled")
            conn.request("POST", "/api/chat", body=body, headers={"Content-Type": "application/json", "Connection": "close"})
            resp = conn.getresponse()
            if resp.status != 200 or cancel_event.is_set():
                raise ValueError("ollama_failed")
            doc = json.loads(resp.read(256 * 1024).decode("utf-8"))
            content = doc.get("message", {}).get("content", "")
            from .web_live_providers import _strip_json_fences
            pair_obj = json.loads(_strip_json_fences(content))
            if qq_options is not None:
                action = parse_action(pair_obj.pop("qq", None) if type(pair_obj) is dict else None,
                                      qq_options)
            ja_raw, zh_raw, face_raw, motion_raw = live._extract_bilingual_fields(pair_obj, include_motion=True)
            face = live_ctx.parse_face(face_raw)
            answer = live._normalize_bilingual(ja_raw, zh_raw)
            if qq_options is not None:
                if cancel_event.is_set():
                    raise ValueError("cancelled")
                return answer, face, live_ctx.parse_motion(motion_raw), action
            return (answer, face, live_ctx.parse_motion(motion_raw)) if include_motion else (answer, face)
        finally:
            conn.close()

    def run_tts(self, voice, ja, cancel_event):
        if cancel_event.is_set():
            raise ValueError("cancelled")
        with self._lock:
            if voice in ("F1", "F2", "F3", "F4", "F5"):
                from .speech import JapaneseVoice
                eng = self._tts_cache.get(voice)
                if eng is None:
                    eng = JapaneseVoice(style=voice, model_dir=self.root / "models" / "supertonic-3")
                    self._tts_cache[voice] = eng
                samples = eng.generate(ja)
                rate = eng.rate
            elif voice in ("kurisu", "amadeus", "phone", "pilot"):
                from .kurisu_tts import LocalKurisu
                eng = self._tts_cache.get(voice)
                if eng is None:
                    eng = LocalKurisu(voice)
                    self._tts_cache[voice] = eng
                chunks = _split_kurisu_chunks(ja, 88)
                if not chunks:
                    raise ValueError("empty_tts_text")
                parts = []
                for chunk in chunks:
                    if cancel_event.is_set():
                        raise ValueError("cancelled")
                    part = eng.generate(chunk, cancel_event)
                    if part is None:
                        raise ValueError("cancelled")
                    parts.append(part)
                if len(parts) == 1:
                    samples = parts[0]
                elif hasattr(parts[0], "dtype") and hasattr(parts[0], "reshape"):
                    import numpy as np
                    samples = np.concatenate([np.asarray(p, dtype="float32").reshape(-1) for p in parts])
                else:
                    samples = []
                    for p in parts:
                        samples.extend(p)
                rate = eng.rate
            else:
                raise ValueError("unknown_local_voice")
        max_len = int(rate * web_voice.MAX_WAV_SECONDS)
        if hasattr(samples, "dtype") and hasattr(samples, "reshape"):
            import numpy as np
            arr = np.asarray(samples, dtype="float32").reshape(-1)[:max_len]
            raw_pcm = (np.clip(arr, -1.0, 1.0) * 32767.0).astype("<i2").tobytes()
        else:
            pcm = array("h", (max(-32768, min(32767, int(round(float(x) * 32767)))) for x in samples[:max_len]))
            if sys.byteorder != "little":
                pcm.byteswap()
            raw_pcm = pcm.tobytes()
        return web_voice._checked_wav(web_voice._wav(rate, raw_pcm))

    def run_asr(self, pcm_bytes, language, cancel_event):
        if cancel_event.is_set():
            raise ValueError("cancelled")
        lang = language if language in ("auto", "zh", "ja") else "auto"
        with self._lock:
            eng = self._asr_cache.get(lang)
            if eng is None:
                from .speech import Transcriber
                eng = Transcriber(language=lang, model_dir=self.root / "models" / "sensevoice")
                self._asr_cache[lang] = eng
            words = array("h")
            words.frombytes(pcm_bytes)
            if sys.byteorder != "little":
                words.byteswap()
            samples = array("f", (v / 32768.0 for v in words))
            text = eng.decode(samples, 16000)
        if not text:
            raise ValueError("no_usable_transcript")
        return text

    def execute_job(self, job, cancel_event):
        kind = job["kind"]
        payload = job["payload"]
        if kind == "local_history_llm":
            if type(payload) is not dict or set(payload) not in ({"model","messages","expected_weight"},{"model","messages","expected_weight","qq_options"}):
                raise ValueError("invalid_history_job")
            result=self.run_llm_local_history(payload["model"],payload["messages"],cancel_event,
                                              qq_options=payload.get("qq_options"),history_ticket=("local",payload["expected_weight"]))
            answer,face,motion=result[:3]
            ja,zh=answer.split("｜",1) if "｜" in answer else (answer,answer)
            return {"ja":ja,"zh":zh,"face":face,"motion":motion,**({"qq":result[3]} if len(result)==4 else {})}
        if kind == "memory_plan":
            from .web_memory_plan import empty
            if type(payload) is not dict or set(payload) != {"model","prompt"}:
                return empty()
            return self.run_memory_plan(payload["model"], payload["prompt"], cancel_event)
        if kind == "llm":
            args = payload["model"], payload["messages"], cancel_event
            if "qq_options" in payload:
                answer, face, motion, action = self.run_llm_qq(
                    *args, qq_options=payload["qq_options"], image_b64=payload.get("image_b64"))
                extra = {"qq": action}
            else:
                answer, face, motion = self.run_llm_motion(*args, image_b64=payload.get("image_b64"))
                extra = {}
            ja, zh = answer.split("｜", 1) if "｜" in answer else (answer, answer)
            return {"ja": ja, "zh": zh, "face": face, "motion": motion, **extra}
        if kind == "tts":
            wav = self.run_tts(payload["voice"], payload["text"], cancel_event)
            return {"wav_b64": b64encode(wav).decode("ascii")}
        if kind == "asr":
            pcm = b64decode(payload["pcm_b64"].encode("ascii"), validate=True)
            return {"text": self.run_asr(pcm, payload.get("language", "auto"), cancel_event)}
        raise ValueError("unknown_job_kind")


def _post_exchange(server_url, token, packet, ca_file=None, timeout=15.0):
    parts = urlsplit(server_url.rstrip("/"))
    if parts.scheme != "https" or not parts.hostname:
        raise ValueError("https_server_required")
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    if ca_file:
        ctx.load_verify_locations(cafile=ca_file)
    else:
        ctx.load_default_certs()
    conn = HTTPSConnection(parts.hostname, parts.port or 443, timeout=timeout, context=ctx)
    try:
        body = json.dumps(packet, ensure_ascii=False).encode("utf-8")
        conn.request(
            "POST",
            "/api/live/pc-bridge/exchange",
            body=body,
            headers={
                "Authorization": "Bearer " + token,
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Connection": "close",
            },
        )
        resp = conn.getresponse()
        raw = resp.read(_MAX_EXCHANGE_BYTES)
        if resp.status != 200:
            raise ValueError(f"bridge_http_{resp.status}")
        return json.loads(raw.decode("utf-8"))
    finally:
        conn.close()


def _dpapi_protect(raw_bytes):
    """Encrypt bytes with Windows DPAPI scoped to the current user account."""
    from ctypes import wintypes

    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB), wintypes.LPCWSTR, ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    buf = ctypes.create_string_buffer(raw_bytes, len(raw_bytes))
    blob_in = _DATA_BLOB(len(raw_bytes), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = _DATA_BLOB()
    # CRYPTPROTECT_UI_FORBIDDEN = 0x1
    if not crypt32.CryptProtectData(ctypes.byref(blob_in), "AmadeusPCBridge", None, None, None, 0x1, ctypes.byref(blob_out)):
        raise OSError(ctypes.get_last_error(), "dpapi_protect_failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        if blob_out.pbData:
            kernel32.LocalFree(ctypes.cast(blob_out.pbData, ctypes.c_void_p))


def _dpapi_unprotect(cipher_bytes):
    """Decrypt bytes previously protected with Windows DPAPI for the current user account."""
    from ctypes import wintypes

    class _DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DATA_BLOB), ctypes.POINTER(wintypes.LPWSTR), ctypes.POINTER(_DATA_BLOB),
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DATA_BLOB),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    buf = ctypes.create_string_buffer(cipher_bytes, len(cipher_bytes))
    blob_in = _DATA_BLOB(len(cipher_bytes), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    blob_out = _DATA_BLOB()
    if not crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, None, None, None, 0x1, ctypes.byref(blob_out)):
        raise OSError(ctypes.get_last_error(), "dpapi_unprotect_failed")
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        if blob_out.pbData:
            kernel32.LocalFree(ctypes.cast(blob_out.pbData, ctypes.c_void_p))


def _default_config_path(env=None):
    env = os.environ if env is None else env
    if os.name == "nt":
        base = env.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return Path(base) / "Amadeus" / "pc-bridge.json"
    base = env.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    return Path(base) / "amadeus" / "pc-bridge.json"


def _save_bridge_config(path, server, token, ca):
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "posix":
        try:
            os.chmod(target.parent, 0o700)
        except OSError:
            pass
        doc = {"version": 1, "server": server, "ca": ca or "", "token": token}
    else:
        cipher = _dpapi_protect(token.encode("utf-8"))
        doc = {
            "version": 1,
            "server": server,
            "ca": ca or "",
            "token_dpapi_b64": b64encode(cipher).decode("ascii"),
        }
    fd, tmp = tempfile.mkstemp(prefix=".pc-bridge-", suffix=".tmp", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fp:
            json.dump(doc, fp, ensure_ascii=False, indent=2)
            fp.flush()
            os.fsync(fp.fileno())
        if os.name == "posix":
            os.chmod(tmp, 0o600)
        os.replace(tmp, target)
        if os.name == "posix":
            os.chmod(target, 0o600)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return target


def _load_bridge_config(path):
    target = Path(path)
    if not target.is_file():
        return None
    if os.name == "posix":
        try:
            if stat.S_IMODE(target.stat().st_mode) & 0o077:
                return None
        except OSError:
            return None
    try:
        doc = json.loads(target.read_text("utf-8"))
    except (OSError, ValueError):
        return None
    if type(doc) is not dict or doc.get("version") != 1:
        return None
    server = doc.get("server")
    ca = doc.get("ca") or ""
    if not isinstance(server, str) or not isinstance(ca, str):
        return None
    if os.name == "nt":
        b64_cipher = doc.get("token_dpapi_b64")
        if not isinstance(b64_cipher, str) or not b64_cipher:
            return None
        try:
            token = _dpapi_unprotect(b64decode(b64_cipher.encode("ascii"), validate=True)).decode("utf-8").strip()
        except Exception:
            return None
    else:
        raw_tok = doc.get("token")
        if not isinstance(raw_tok, str):
            return None
        token = raw_tok.strip()
    if not server.strip() or len(token) < 24:
        return None
    return {"server": server.strip(), "token": token, "ca": ca.strip()}


def _clear_bridge_config(path):
    target = Path(path)
    if not target.exists():
        return False
    target.unlink()
    return True


def _resolve_cli_config(args, *, input_fn=input, secret_fn=getpass.getpass, env=None, config_path=None):
    env = os.environ if env is None else env
    reconfigure = bool(getattr(args, "reconfigure", False))
    no_saved = bool(getattr(args, "no_saved", False))
    cfg_arg = getattr(args, "config", None)
    cfg_path = Path(config_path) if config_path else (Path(cfg_arg) if cfg_arg else _default_config_path(env))
    saved = None if (reconfigure or no_saved) else _load_bridge_config(cfg_path)
    banner_shown = False
    used_saved = False
    prompted_any = False

    def _show_banner():
        nonlocal banner_shown
        if not banner_shown:
            print("Amadeus 电脑端本地模型桥接（Ollama LLM + Supertonic/Kurisu TTS + SenseVoice ASR）", flush=True)
            banner_shown = True

    server = (args.server or "").strip() or env.get("AMADEUS_PC_BRIDGE_SERVER", "").strip()
    if not server and saved:
        server = saved["server"]
        used_saved = True
    if not server and (args.interactive or reconfigure):
        _show_banner()
        prompted_any = True
        server = input_fn("请输入服务器 HTTPS 地址 (例如 https://<服务器地址>:18443): ").strip()
    server = server.rstrip("/")
    if not server:
        raise SystemExit("未输入服务器 HTTPS 地址，已取消。")
    if not server.startswith("https://") or not urlsplit(server).hostname:
        raise SystemExit("服务器地址必须以 https:// 开头。")

    token = env.get(args.token_env, "").strip()
    if not token and saved:
        token = saved["token"]
        used_saved = True
    if not token and (args.interactive or reconfigure):
        _show_banner()
        prompted_any = True
        token = secret_fn("请输入 pc-bridge.token 桥接令牌（输入不回显，粘贴后回车）: ").strip()
    if len(token) < 24:
        raise SystemExit(f"请设置至少 24 位的环境变量 {args.token_env}，或在交互模式下输入至少 24 位令牌。")

    ca = (args.ca or "").strip() or env.get("AMADEUS_PC_BRIDGE_CA", "").strip()
    if not ca and saved and saved.get("ca"):
        ca = saved["ca"]
        used_saved = True
    elif not ca and not saved and (args.interactive or reconfigure):
        _show_banner()
        prompted_any = True
        ca = input_fn("可选 CA 证书路径（可直接拖入 .crt 文件，留空使用系统信任）: ")
    elif not ca and reconfigure:
        _show_banner()
        prompted_any = True
        ca = input_fn("可选 CA 证书路径（可直接拖入 .crt 文件，留空使用系统信任）: ")
    ca = ca.strip().strip('"').strip("'").strip()
    if ca and not Path(ca).is_file():
        raise SystemExit(f"找不到 CA 证书文件：{ca}")

    if used_saved and not prompted_any:
        label = "已加载本机加密保存的桥接配置" if os.name == "nt" else "已加载本机保存的桥接配置（0600）"
        print(f"{label}（如需修改请加 --reconfigure，清除请加 --clear-saved）", flush=True)

    if prompted_any and (args.interactive or reconfigure):
        ans = input_fn("是否加密保存到本机用户目录（不进入代码仓库），下次打开直接启动？[Y/n]: ").strip().lower()
        if ans == "" or ans.startswith("y") or ans.startswith("是"):
            out_path = _save_bridge_config(cfg_path, server, token, ca)
            mode_tip = "Windows DPAPI 当前用户加密" if os.name == "nt" else "POSIX 0600 仅当前用户可读"
            print(f"已保存配置到 {out_path}（{mode_tip}，不包含于 Git 仓库）。", flush=True)

    return server, token, ca or None


def main(argv=None):
    parser = argparse.ArgumentParser(description="Amadeus 电脑端本地模型出站桥接（Ollama + Supertonic/Kurisu + SenseVoice）")
    parser.add_argument("--server", default="", help="云服务器 HTTPS 根地址，例如 https://<服务器地址>:18443")
    parser.add_argument("--token-env", default="AMADEUS_PC_BRIDGE_TOKEN", help="存放桥接令牌的环境变量名")
    parser.add_argument("--ca", help="可选自建根证书路径（如 Amadeus-ECS-CA.crt）")
    parser.add_argument("--ollama-port", type=int, default=11434)
    parser.add_argument("--node-name", default=os.environ.get("COMPUTERNAME") or "My-PC")
    parser.add_argument("--interactive", action="store_true", help="缺少参数时交互式输入服务器地址、桥接令牌和可选 CA 证书")
    parser.add_argument("--reconfigure", action="store_true", help="重新输入并更新本机保存的桥接配置")
    parser.add_argument("--clear-saved", action="store_true", help="删除本机已保存的桥接配置并退出")
    parser.add_argument("--no-saved", action="store_true", help="本次忽略本机已保存配置")
    parser.add_argument("--config", help="自定义配置文件路径（默认存在用户本地数据目录，不在仓库内）")
    args = parser.parse_args(argv)

    cfg_path = Path(args.config) if args.config else _default_config_path()
    if args.clear_saved:
        removed = _clear_bridge_config(cfg_path)
        print(f"已删除本机保存的桥接配置：{cfg_path}" if removed else f"未找到已保存的桥接配置：{cfg_path}", flush=True)
        return 0
    if args.reconfigure:
        args.interactive = True

    server, token, ca_file = _resolve_cli_config(args, config_path=cfg_path)

    executor = LocalPCExecutor(ollama_port=args.ollama_port)
    instance = uuid4().hex
    seq = 0
    send_window_catalog = False
    send_plan_catalog = False  # negotiate additively; an old hub rejects unknown packet keys
    lock = Lock()
    active_job = {"ref": None, "cancel": None, "finish": None, "thread": None}

    def run_job(job, cancel_ev):
        try:
            res = executor.execute_job(job, cancel_ev)
            with lock:
                active_job["finish"] = {"result": res}
            if job.get("kind") == "llm":
                img_b64 = (job.get("payload") or {}).get("image_b64")
                kb = (len(img_b64) * 3 / 4 / 1024) if isinstance(img_b64, str) and img_b64 else 0.0
                print(f"bridge_job_ok kind=llm vision={bool(img_b64)} img_kb={kb:.1f}", flush=True)
            else:
                print(f"bridge_job_ok kind={job.get('kind')}", flush=True)
        except Exception as exc:
            print(f"bridge_job_error kind={job.get('kind')} type={type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
            with lock:
                active_job["finish"] = {"error": type(exc).__name__}

    print(f"Amadeus PC Bridge 已启动：{args.node_name} -> {server}", flush=True)
    cat = executor.catalog(args.node_name, refresh=True)
    print(f"发现本地模型：LLM={cat['llm_models']} TTS={cat['tts_voices']} ASR={cat['asr_models']}", flush=True)
    try:
        while True:
            seq += 1
            cat = executor.catalog(args.node_name)
            with lock:
                ref = active_job["ref"]
                fin = active_job["finish"]
            packet = {
                "version": 1,
                "instance": instance,
                "seq": seq,
                "node_name": args.node_name,
                "llm_models": cat["llm_models"],
                "llm_vision_models": cat["llm_vision_models"],
                "tts_voices": cat["tts_voices"],
                "asr_models": cat["asr_models"],
                "active": {"id": ref["id"], "claim": ref["claim"]} if ref else None,
                "finish": fin,
                "pull": ref is None,
            }
            if send_plan_catalog:
                packet["memory_plan_models"] = cat.get("memory_plan_models",[])
                if send_window_catalog:
                    packet["history_window_models"] = cat.get("history_window_models",[])
                    packet["history_window_weights"] = {m:executor._weight_proofs[m] for m in
                        packet["history_window_models"] if m in executor._weight_proofs}
            try:
                reply = _post_exchange(server, token, packet, ca_file=ca_file)
                send_plan_catalog = reply.get("accept_memory_plan_catalog") is True
                send_window_catalog = reply.get("accept_local_window_weights") is True
                with lock:
                    if reply.get("finished") and active_job["finish"] is not None:
                        active_job["ref"] = None
                        active_job["cancel"] = None
                        active_job["finish"] = None
                    elif not reply.get("keep") and active_job["cancel"] is not None:
                        active_job["cancel"].set()
                    job = reply.get("job")
                    if job and active_job["ref"] is None:
                        cancel_ev = Event()
                        active_job["ref"] = job
                        active_job["cancel"] = cancel_ev
                        active_job["finish"] = None
                        t = Thread(target=run_job, args=(job, cancel_ev), daemon=True, name="pc-bridge-job")
                        active_job["thread"] = t
                        t.start()
            except Exception as exc:
                send_plan_catalog = send_window_catalog = False
                print(f"bridge_poll_warn: {exc}", file=sys.stderr, flush=True)
                time.sleep(1.5)
                continue
            time.sleep(0.5)
    except KeyboardInterrupt:
        try:
            seq += 1
            _post_exchange(server, token, {
                "version": 1, "instance": instance, "seq": seq, "node_name": args.node_name,
                "llm_models": [], "tts_voices": [], "asr_models": [],
                "active": None, "finish": None, "pull": False,
            }, ca_file=ca_file)
        except Exception:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

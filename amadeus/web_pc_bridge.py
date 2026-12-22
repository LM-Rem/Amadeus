"""Outbound PC local-model bridge exposing Ollama LLM, Supertonic/Kurisu TTS, and SenseVoice ASR.

The cloud server never connects inwards to the PC. The PC polls `POST /api/live/pc-bridge/exchange`
over verified HTTPS with a dedicated Bearer token (`pc-bridge.token`).
"""
import argparse
from array import array
from base64 import b64decode, b64encode
from dataclasses import dataclass, field
import getpass
from http.client import HTTPConnection, HTTPSConnection
import json
import os
from pathlib import Path
import re
import ssl
import sys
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
                "tts_voices": list(self._tts_voices) if online else [],
                "asr_models": list(self._asr_models) if online else [],
            }

    def exchange(self, packet):
        """Process one poll/heartbeat/result packet from the authenticated PC worker."""
        required_keys = {"version", "instance", "seq", "node_name",
                         "llm_models", "tts_voices", "asr_models",
                         "active", "finish", "pull"}
        allowed_keys = required_keys | {"llm_vision_models"}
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
                    if type(finish) is dict:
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
                        job.claim = uuid4().hex
                        job.status = "running"
                        next_job = {
                            "id": job.id,
                            "claim": job.claim,
                            "kind": job.kind,
                            "payload": job.payload,
                        }
                        break

            return {"keep": keep, "finished": finished, "job": next_job}

    def _dispatch(self, kind, payload, cancel_event, timeout):
        with self._lock:
            if not self._online_locked(self._clock()):
                raise ValueError("pc_offline")
            if kind == "llm" and payload.get("model") not in self._llm_models:
                raise ValueError("pc_model_offline")
            if kind == "tts" and payload.get("voice") not in self._tts_voices:
                raise ValueError("pc_voice_offline")
            if kind == "asr" and not self._asr_models:
                raise ValueError("pc_asr_offline")
            if len(self._jobs) >= 16:
                raise ValueError("pc_queue_full")
            job = _BridgeJob(id=uuid4().hex, kind=kind, payload=payload, cancel=cancel_event)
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

    def run_llm(self, model, messages, cancel_event, *, timeout=90.0, image_b64=None):
        from . import web_daily_live as live
        payload = {"model": model, "messages": list(messages)}
        if image_b64:
            payload["image_b64"] = image_b64
        res = self._dispatch("llm", payload, cancel_event, timeout)
        if isinstance(res.get("ja"), str) and isinstance(res.get("zh"), str):
            answer = live._normalize_bilingual(res["ja"], res["zh"])
        elif isinstance(res.get("answer"), str):
            answer = res["answer"]
        else:
            raise ValueError("pc_invalid_llm_result")
        return answer, live_ctx.parse_face(res.get("face"))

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
                "tts_voices": list(self._cat_cache["tts_voices"]),
                "asr_models": list(self._cat_cache["asr_models"]),
            }
        llms = self.discover_llm()
        vision_llms = [m for m in llms if self._check_ollama_vision(m)]
        data = {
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
            "tts_voices": list(data["tts_voices"]),
            "asr_models": list(data["asr_models"]),
        }

    def run_llm(self, model, messages, cancel_event, *, image_b64=None):
        from . import web_daily_live as live
        conn = HTTPConnection("127.0.0.1", self.ollama_port, timeout=75.0)
        try:
            msg_list = [dict(m) for m in messages]
            if image_b64 and msg_list and msg_list[-1].get("role") == "user":
                msg_list[-1]["images"] = [image_b64]
            body = json.dumps({
                "model": model,
                "stream": False,
                "think": False,
                "format": "json",
                "messages": msg_list,
                "options": {"num_predict": 320},
            }, ensure_ascii=False).encode("utf-8")
            conn.request("POST", "/api/chat", body=body, headers={"Content-Type": "application/json", "Connection": "close"})
            resp = conn.getresponse()
            if resp.status != 200 or cancel_event.is_set():
                raise ValueError("ollama_failed")
            doc = json.loads(resp.read(256 * 1024).decode("utf-8"))
            content = doc.get("message", {}).get("content", "")
            from .web_live_providers import _strip_json_fences
            pair_obj = json.loads(_strip_json_fences(content))
            ja_raw, zh_raw, face_raw = live._extract_bilingual_fields(pair_obj)
            face = live_ctx.parse_face(face_raw)
            return live._normalize_bilingual(ja_raw, zh_raw), face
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
        if kind == "llm":
            answer, face = self.run_llm(
                payload["model"], payload["messages"], cancel_event,
                image_b64=payload.get("image_b64"),
            )
            ja, zh = answer.split("｜", 1) if "｜" in answer else (answer, answer)
            return {"ja": ja, "zh": zh, "face": face}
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


def _resolve_cli_config(args, *, input_fn=input, secret_fn=getpass.getpass, env=None):
    env = os.environ if env is None else env
    banner_shown = False

    def _show_banner():
        nonlocal banner_shown
        if not banner_shown:
            print("Amadeus 电脑端本地模型桥接（Ollama LLM + Supertonic/Kurisu TTS + SenseVoice ASR）", flush=True)
            banner_shown = True

    server = (args.server or "").strip() or env.get("AMADEUS_PC_BRIDGE_SERVER", "").strip()
    if not server and args.interactive:
        _show_banner()
        server = input_fn("请输入服务器 HTTPS 地址 (例如 https://<服务器地址>:18443): ").strip()
    server = server.rstrip("/")
    if not server:
        raise SystemExit("未输入服务器 HTTPS 地址，已取消。")
    if not server.startswith("https://") or not urlsplit(server).hostname:
        raise SystemExit("服务器地址必须以 https:// 开头。")

    token = env.get(args.token_env, "").strip()
    if not token and args.interactive:
        _show_banner()
        token = secret_fn("请输入 pc-bridge.token 桥接令牌（输入不回显，粘贴后回车）: ").strip()
    if len(token) < 24:
        raise SystemExit(f"请设置至少 24 位的环境变量 {args.token_env}，或在交互模式下输入至少 24 位令牌。")

    ca = (args.ca or "").strip() or env.get("AMADEUS_PC_BRIDGE_CA", "").strip()
    if not ca and args.interactive:
        _show_banner()
        ca = input_fn("可选 CA 证书路径（可直接拖入 .crt 文件，留空使用系统信任）: ")
    ca = ca.strip().strip('"').strip("'").strip()
    if ca and not Path(ca).is_file():
        raise SystemExit(f"找不到 CA 证书文件：{ca}")

    return server, token, ca or None


def main(argv=None):
    parser = argparse.ArgumentParser(description="Amadeus 电脑端本地模型出站桥接（Ollama + Supertonic/Kurisu + SenseVoice）")
    parser.add_argument("--server", default="", help="云服务器 HTTPS 根地址，例如 https://<服务器地址>:18443")
    parser.add_argument("--token-env", default="AMADEUS_PC_BRIDGE_TOKEN", help="存放桥接令牌的环境变量名")
    parser.add_argument("--ca", help="可选自建根证书路径（如 Amadeus-ECS-CA.crt）")
    parser.add_argument("--ollama-port", type=int, default=11434)
    parser.add_argument("--node-name", default=os.environ.get("COMPUTERNAME") or "My-PC")
    parser.add_argument("--interactive", action="store_true", help="缺少参数时交互式输入服务器地址、桥接令牌和可选 CA 证书")
    args = parser.parse_args(argv)

    server, token, ca_file = _resolve_cli_config(args)

    executor = LocalPCExecutor(ollama_port=args.ollama_port)
    instance = uuid4().hex
    seq = 0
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
            try:
                reply = _post_exchange(server, token, packet, ca_file=ca_file)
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

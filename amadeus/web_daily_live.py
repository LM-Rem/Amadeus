"""Single-user live Beijing Bailian entry without local call-count caps or soft-ledger holds.

Keeps loopback-only binding, login auth, __Host- cookie, CSRF, pinned workspace IP egress,
and explicit per-turn / per-segment user confirmation. Spending is managed by the owner
in the Bailian console budget settings.

Supports:
- Dual model stacks via optional provider-policy.json `stack`:
  - `legacy-2026` (default): `qwen-flash` + `qwen3-tts-flash / Maia`
  - `successor-2027`: `qwen3.8-flash` + `qwen-audio-3.1-tts-flash / longanhuan_v3.1`
- Optional `contextMode`: `memory` (default, bounded verified multi-turn + active agenda) or `stateless`
- Optional `persona`: persona card ID (default `kurisu-v5`)
- RAM-only private turns (`/api/live/private/*`) that never touch SQLite
- Read-only provenance query (`/api/live/memory/query`) and runtime telemetry (`/api/live/status`)
"""
from base64 import b64encode
from collections import OrderedDict
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
import hmac
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import re
import sqlite3
import ssl
import stat
import sys
from threading import Event, Lock, Thread
import time
import unicodedata
from uuid import NAMESPACE_URL, uuid5
import zlib

from . import (
    persona as persona_mod,
    web,
    web_cloud_text,
    web_current_speech as current,
    web_live_context as live_ctx,
    web_live_providers as providers,
    web_pc_bridge as pc_bridge,
    web_provider_profile85 as profile,
    web_provider_service as gate,
    web_qwen_audio31 as audio31,
    web_unified as unified,
    web_voice,
)
from .web_cloud_budget import RequestBudget
from .web_dashscope_text import DashScopeTextBackend
from .web_dashscope_tts import DashScopeTTSBackend
from .web_store import _text, _uuid

PORT = 18779
_MAX_TEXT_BATCH = 1000
_MAX_TTS_BATCH = 100
_MAX_AVATAR_BYTES = 12 * 1024 * 1024
_ROUTE_OLD = "本机模拟音，不向任何供应商发送。".encode("utf-8")
_ROUTE_NEW = "北京百炼 · qwen3-tts-flash · Maia 日语（自控预算，无本地次数门禁）。".encode("utf-8")
_CONSENT_OLD = "仅同意这段显示的日语原文，本次占用一次语音请求".encode("utf-8")
_CONSENT_NEW = "同意仅将此段日语发送给北京百炼（Maia），无本地次数上限。".encode("utf-8")

STACKS = {
    "legacy-2026": {
        "text_model": "qwen-flash",
        "tts_model": "qwen3-tts-flash",
        "tts_voice": "Maia",
    },
    "successor-2027": {
        "text_model": "qwen3.8-flash",
        "tts_model": audio31.MODEL,
        "tts_voice": audio31.VOICE,
    },
}
CONTEXT_MODES = ("memory", "stateless")
_LIVE_GET = ("/live.css", "/live.js", "/live-stage-frame", "/api/live-avatar-pack", "/api/live/status", "/api/live/settings")
_LIVE_POST = (
    "/api/live/memory/query",
    "/api/live/private/new",
    "/api/live/private/show",
    "/api/live/private/speak",
    "/api/live/private/stop",
    "/api/live/settings",
    "/api/live/asr",
    "/api/live/vision/frame",
)
_PC_BRIDGE_PATH = "/api/live/pc-bridge/exchange"
_AVATAR_ETAG_CACHE = {}
_MAX_VISION_BYTES = 512 * 1024
_MAX_VISION_FRAMES = 4
_VISION_TTL = 30.0
_VISION_SYSTEM_NOTE = (
    "【实时画面授权】用户本轮主动开启了视频通话并随消息附上了一张当前摄像头画面截图，"
    "请结合画面内容自然回应，但不要编造画面里看不到的细节。"
)


class _VisionFrameStore:
    """Ephemeral RAM-only JPEG frame buffer for one-shot multimodal chat turns.

    Frames are never written to disk or SQLite and are wiped immediately on consume,
    logout, device revoke, or TTL expiry.
    """

    def __init__(self, *, max_frames=_MAX_VISION_FRAMES, ttl=_VISION_TTL, clock=time.monotonic):
        self._max = max_frames
        self._ttl = ttl
        self._clock = clock
        self._lock = Lock()
        self._staged = OrderedDict()     # (owner, op_id) -> (expires, bytes)
        self._by_prompt = OrderedDict()  # prompt_hash -> (expires, owner, bytes)

    def _prune_locked(self, now):
        for k in [k for k, (exp, _) in self._staged.items() if now >= exp]:
            self._staged.pop(k, None)
        for k in [k for k, (exp, _, _) in self._by_prompt.items() if now >= exp]:
            self._by_prompt.pop(k, None)

    def stage(self, owner, op_id, jpeg_bytes):
        if (type(jpeg_bytes) is not bytes
                or not 128 <= len(jpeg_bytes) <= _MAX_VISION_BYTES
                or not jpeg_bytes.startswith(b"\xff\xd8\xff")):
            raise ValueError("invalid_jpeg_frame")
        with self._lock:
            now = self._clock()
            self._prune_locked(now)
            key = (owner, op_id)
            self._staged[key] = (now + self._ttl, jpeg_bytes)
            self._staged.move_to_end(key)
            while len(self._staged) > self._max:
                self._staged.popitem(last=False)

    def attach_prompt(self, owner, op_id, prompt):
        if not isinstance(op_id, str) or not isinstance(prompt, str):
            return False
        ph = live_ctx._prompt_hash(prompt)
        with self._lock:
            now = self._clock()
            self._prune_locked(now)
            item = self._staged.pop((owner, op_id), None)
            if item is None:
                return False
            exp, data = item
            self._by_prompt[ph] = (exp, owner, data)
            self._by_prompt.move_to_end(ph)
            while len(self._by_prompt) > self._max:
                self._by_prompt.popitem(last=False)
            return True

    def take_for_prompt(self, prompt):
        if not isinstance(prompt, str):
            return None
        ph = live_ctx._prompt_hash(prompt)
        with self._lock:
            now = self._clock()
            self._prune_locked(now)
            item = self._by_prompt.pop(ph, None)
            if item is None:
                return None
            return item[2]

    def drop_owner(self, owner):
        with self._lock:
            for k in [k for k in self._staged if k[0] == owner]:
                self._staged.pop(k, None)
            for k in [k for k, (_, ow, _) in self._by_prompt.items() if ow == owner]:
                self._by_prompt.pop(k, None)

    def sweep(self, alive_owners):
        alive = set(alive_owners)
        with self._lock:
            self._prune_locked(self._clock())
            for k in [k for k in self._staged if k[0] not in alive]:
                self._staged.pop(k, None)
            for k in [k for k, (_, ow, _) in self._by_prompt.items() if ow not in alive]:
                self._by_prompt.pop(k, None)


@dataclass(frozen=True)
class LivePolicy:
    mode: str
    workspace: str
    ip: str
    cap_fen: int
    valid_until: date
    stack: str = "legacy-2026"
    context_mode: str = "memory"
    persona: str = live_ctx.DEFAULT_PERSONA

    @property
    def text_model(self):
        return STACKS[self.stack]["text_model"]

    @property
    def tts_model(self):
        return STACKS[self.stack]["tts_model"]

    @property
    def tts_voice(self):
        return STACKS[self.stack]["tts_voice"]

    @property
    def host(self):
        return self.workspace + ".cn-beijing.maas.aliyuncs.com"

    @property
    def address(self):
        return self.ip


class _UnlimitedBudget(RequestBudget):
    """In-memory no-op RequestBudget satisfying current.mount without touching budget.sqlite3."""

    def __init__(self):
        pass

    def usage(self):
        return {
            "daily_limit": 999999,
            "monthly_limit": 999999,
            "day_text": 0,
            "day_tts": 0,
            "month_text": 0,
            "month_tts": 0,
            "remaining": 999999,
        }

    def reserve(self, kind):
        if kind not in ("text", "tts"):
            raise ValueError("invalid_budget_kind")


def _clean_text(s):
    s = re.sub(r"[\r\n\t]+", " ", str(s)).replace("｜", " ")
    s = re.sub(r" +", " ", s).strip()
    return "".join(ch for ch in s if ch.isprintable())


_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*\Z", re.S | re.I)
_BRACKETS = frozenset(web_voice.OPEN) | frozenset(web_voice._CLOSE)
_SAFE_TOKEN_RE = re.compile(r"[A-Za-z0-9_.:-]{1,32}\Z")
_SAFE_KEY_RE = re.compile(r"[A-Za-z0-9_-]{1,24}\Z")


def _strip_json_fences(text):
    m = _FENCE_RE.match(text or "")
    return m.group(1) if m else text


def _extract_bilingual_fields(pair_obj):
    if type(pair_obj) is not dict:
        raise ValueError("bad_bilingual_json")
    if not ("ja" in pair_obj and "zh" in pair_obj) and len(pair_obj) == 1:
        only_val = next(iter(pair_obj.values()))
        if type(only_val) is dict and "ja" in only_val and "zh" in only_val:
            pair_obj = only_val

    def _as_str(val):
        if type(val) is str:
            return val
        if type(val) is list and val and all(type(x) is str for x in val):
            return "".join(val)
        raise ValueError("bad_bilingual_json")

    return _as_str(pair_obj.get("ja")), _as_str(pair_obj.get("zh")), pair_obj.get("face")


def _sanitize_zh_kana(zh):
    cand = zh.replace("アマデウス", "Amadeus")
    if web_voice._KANA.search(cand):
        stripped = re.sub(r"[ぁ-ゖァ-ヺー]+", "", cand)
        stripped = re.sub(r" +", " ", stripped).strip()
        if web_voice._HAN.search(stripped):
            cand = stripped
    return cand


def _strip_brackets(s):
    return "".join(ch for ch in s if ch not in _BRACKETS)


def _flatten_sentence(s, comma, max_len):
    s = s.strip()
    # Replace internal sentence-ending punctuation so web_voice._groups sees 1 coherent segment.
    inner = re.sub(r"[。！？!?]+", comma, s).rstrip(comma + " 、，")
    if len(inner) >= max_len:
        inner = inner[:max_len - 1].rstrip(comma + " 、，")
    if not inner:
        return ""
    out = inner + "。"
    try:
        web_voice._groups(out)
    except ValueError:
        inner = _strip_brackets(inner).rstrip(comma + " 、，")
        if len(inner) >= max_len:
            inner = inner[:max_len - 1].rstrip(comma + " 、，")
        out = (inner + "。") if inner else ""
    return out


def _try_merge_align(ja, zh):
    try:
        ja_parts = web_voice._groups(ja)
        zh_parts = web_voice._groups(zh)
        if ja_parts and zh_parts:
            if len(ja_parts) > len(zh_parts):
                n = len(zh_parts)
                ja_parts = ja_parts[:n - 1] + ["".join(ja_parts[n - 1:])]
            elif len(zh_parts) > len(ja_parts):
                n = len(ja_parts)
                zh_parts = zh_parts[:n - 1] + ["".join(zh_parts[n - 1:])]
            candidate = f"{''.join(ja_parts)}｜{''.join(zh_parts)}"
            web_voice.prepare(candidate)
            return candidate
    except ValueError:
        pass
    return None


def _normalize_bilingual(ja, zh):
    ja, zh = _clean_text(ja), _clean_text(zh)
    if not ja or not zh:
        raise ValueError("invalid_voice_text")
    direct = f"{ja}｜{zh}"
    try:
        web_voice.prepare(direct)
        return direct
    except ValueError:
        pass
    zh_clean = _sanitize_zh_kana(zh)
    if zh_clean != zh:
        try:
            cand = f"{ja}｜{zh_clean}"
            web_voice.prepare(cand)
            return cand
        except ValueError:
            pass
    # Try aligning sentence groups by merging trailing segments on the longer side.
    merged = _try_merge_align(ja, zh_clean)
    if merged is not None:
        return merged
    ja_nb, zh_nb = _strip_brackets(ja), _strip_brackets(zh_clean)
    if ja_nb and zh_nb and (ja_nb != ja or zh_nb != zh_clean):
        try:
            cand = f"{ja_nb}｜{zh_nb}"
            web_voice.prepare(cand)
            return cand
        except ValueError:
            pass
        merged = _try_merge_align(ja_nb, zh_nb)
        if merged is not None:
            return merged
    # Fallback: collapse into a single aligned bilingual segment within MAX_PART_CHARS.
    ja_one = _flatten_sentence(ja, "、", web_voice.MAX_PART_CHARS)
    zh_one = _flatten_sentence(zh_clean, "，", web_voice.MAX_PART_CHARS)
    if ja_one and not web_voice._KANA.search(ja_one):
        stem = ja_one.rstrip("。！？!?")[:web_voice.MAX_PART_CHARS - 2]
        ja_one = stem + "よ。"
    if zh_one and not web_voice._HAN.search(zh_one):
        zh_one = "好的，" + zh_one[:web_voice.MAX_PART_CHARS - 3]
    candidate = f"{ja_one}｜{zh_one}"
    web_voice.prepare(candidate)
    return candidate


def _decode_bilingual_payload(raw, expected_model, token, *, allow_face=True):
    if type(raw) is not bytes or not 0 < len(raw) <= web_cloud_text._LIMIT:
        raise ValueError("bad_size")
    doc = json.loads(raw.decode("utf-8"))
    if (type(doc) is not dict or "error" in doc or doc.get("model") != expected_model
            or type(doc.get("choices")) is not list or len(doc["choices"]) != 1):
        raise ValueError("bad_envelope")
    choice = doc["choices"][0]
    if type(choice) is not dict or choice.get("finish_reason") != "stop":
        raise ValueError("bad_finish")
    msg = choice.get("message")
    if (type(msg) is not dict or msg.get("role") != "assistant"
            or any(msg.get(k) for k in ("tool_calls", "function_call", "refusal", "audio"))):
        raise ValueError("bad_message")
    content = msg.get("content")
    if not isinstance(content, str) or token in content:
        raise ValueError("bad_content")
    pair_obj = json.loads(_strip_json_fences(content))
    ja_raw, zh_raw, face_raw = _extract_bilingual_fields(pair_obj)
    face = live_ctx.parse_face(face_raw) if allow_face else "neutral"
    answer = _normalize_bilingual(ja_raw, zh_raw)
    return answer, face


def _format_parse_diag(raw, expected_model, exc):
    """Privacy-safe structural diagnostic summary (never logs prompts, replies, or tokens)."""
    raw_reason = str(exc.args[0]) if getattr(exc, "args", None) and type(exc.args[0]) is str else type(exc).__name__
    reason = raw_reason if _SAFE_TOKEN_RE.fullmatch(raw_reason) else type(exc).__name__
    has_err = model_match = finish = None
    keys = "none"
    ja_len = zh_len = 0
    ja_kana = zh_han = zh_kana = num_eq = None
    try:
        doc = json.loads(raw.decode("utf-8"))
        if type(doc) is dict:
            has_err = "error" in doc
            model_match = doc.get("model") == expected_model
            choices = doc.get("choices")
            ch = choices[0] if isinstance(choices, list) and choices else {}
            if type(ch) is dict:
                fr = ch.get("finish_reason")
                finish = fr if isinstance(fr, str) and _SAFE_TOKEN_RE.fullmatch(fr) else type(fr).__name__
                msg = ch.get("message")
                content = msg.get("content") if type(msg) is dict else None
                if isinstance(content, str):
                    p = json.loads(_strip_json_fences(content))
                    if type(p) is dict:
                        safe_keys = [
                            f"{k}:{type(v).__name__}"
                            for k, v in list(p.items())[:6]
                            if type(k) is str and _SAFE_KEY_RE.fullmatch(k)
                        ]
                        keys = ",".join(safe_keys) if safe_keys else "non_ascii"
                        try:
                            ja_s, zh_s, _ = _extract_bilingual_fields(p)
                            ja_len, zh_len = len(ja_s), len(zh_s)
                            ja_kana = bool(web_voice._KANA.search(ja_s))
                            zh_han = bool(web_voice._HAN.search(zh_s))
                            zh_kana = bool(web_voice._KANA.search(zh_s))
                            nums_ja = re.findall(r"[+-]?\d+(?:\.\d+)?", unicodedata.normalize("NFKC", ja_s))
                            nums_zh = re.findall(r"[+-]?\d+(?:\.\d+)?", unicodedata.normalize("NFKC", zh_s))
                            num_eq = nums_ja == nums_zh
                        except Exception:
                            pass
    except Exception:
        pass
    return (
        f"type={type(exc).__name__} reason={reason} has_err={has_err} model_match={model_match} "
        f"finish={finish} keys={keys} ja_len={ja_len} zh_len={zh_len} "
        f"ja_kana={ja_kana} zh_han={zh_han} zh_kana={zh_kana} num_eq={num_eq}"
    )


class _LiveText(DashScopeTextBackend):
    """Beijing chat backend supporting legacy-2026 (qwen-flash) and successor-2027 (qwen3.8-flash)."""

    def __init__(self, p, api_key, *, transport=None, context_provider=None, meta_store=None):
        self.profile = p
        self._stack = getattr(p, "stack", "legacy-2026")
        self._context_mode = getattr(p, "context_mode", "memory")
        self._persona = getattr(p, "persona", live_ctx.DEFAULT_PERSONA)
        self._target_model = STACKS[self._stack]["text_model"]
        self._context_provider = context_provider
        self._meta_store = meta_store
        self._active_ctx = None
        self._active_prompt = None
        # DashScopeTextBackend.__init__ validates qwen-flash/qwen-plus; initialize safely then override target model.
        super().__init__(
            endpoint="https://" + p.host + "/compatible-mode/v1/chat/completions",
            model="qwen-flash",
            api_key=api_key,
            enabled=True,
            max_requests=_MAX_TEXT_BATCH,
            max_tokens=320,
            timeout=20.0,
            transport=transport if transport is not None else self._logged_post,
        )
        self._model = self._target_model

    def _logged_post(self, host, path, body, token, guard):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.load_default_certs()
        conn = HTTPSConnection(host, 443, timeout=guard.left(), context=ctx)
        conn.set_debuglevel(0)
        try:
            conn.connect()
            sock = conn.sock
            guard.bind(sock)
            sock.settimeout(guard.left())
            conn.request("POST", path, body, {
                "Authorization": "Bearer " + token,
                "Content-Type": "application/json",
                "Accept": "application/json",
                "Accept-Encoding": "identity",
                "Connection": "close",
            })
            with web_cloud_text._open_response(conn, guard) as response:
                guard.left()
                status = response.status
                length = response.getheader("Content-Length")
                transfer = response.getheader("Transfer-Encoding")
                mime = (response.getheader("Content-Type") or "").split(";", 1)[0].strip().lower()
                enc = (response.getheader("Content-Encoding") or "identity").strip().lower()
                if (status != 200 or mime != "application/json" or enc not in ("identity", "gzip")
                        or (transfer is not None and (length is not None or transfer.strip().lower() != "chunked"))
                        or (length is not None and (not re.fullmatch(r"[0-9]{1,8}", length)
                                                    or int(length) > web_cloud_text._LIMIT))):
                    err_code = None
                    if status != 200 and mime in ("application/json", "application/problem+json"):
                        try:
                            sample = json.loads(response.read1(2048))
                            if isinstance(sample, dict):
                                e = sample.get("error")
                                if isinstance(e, dict) and isinstance(e.get("code"), str):
                                    err_code = e["code"][:48]
                                elif isinstance(sample.get("code"), str):
                                    err_code = sample["code"][:48]
                        except Exception:
                            pass
                    print(
                        f"live_text_http_status status={status} mime={mime} enc={enc} "
                        f"te={transfer} cl={length} err={err_code}",
                        file=sys.stderr, flush=True,
                    )
                    raise ValueError("generation_failed")
                data = bytearray()
                while len(data) <= web_cloud_text._LIMIT:
                    guard.left()
                    chunk = response.read1(min(8192, web_cloud_text._LIMIT + 1 - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
                if len(data) > web_cloud_text._LIMIT or (length is not None and int(length) != len(data)):
                    print(f"live_text_http_truncated got={len(data)} cl={length}", file=sys.stderr, flush=True)
                    raise ValueError("generation_failed")
                raw = bytes(data)
                if enc == "gzip":
                    dec = zlib.decompressobj(16 + zlib.MAX_WBITS)
                    raw = dec.decompress(raw, web_cloud_text._LIMIT + 1)
                    if len(raw) > web_cloud_text._LIMIT or dec.unconsumed_tail or not dec.eof:
                        raise ValueError("generation_failed")
                return raw
        except ValueError:
            raise
        except Exception as exc:
            print(f"live_text_http_error type={type(exc).__name__}", file=sys.stderr, flush=True)
            raise
        finally:
            conn.close()

    def _build_messages(self, ctx, prompt, *, image_b64=None, for_ollama=False):
        sys_text = ctx.system_prompt
        if image_b64:
            sys_text = sys_text.replace(
                "无相机、工具、文件或联网检索权限。",
                "无工具、文件或联网检索权限（本轮仅可见用户主动附上的单张摄像头画面）。",
            )
            sys_text = sys_text + "\n" + _VISION_SYSTEM_NOTE
        messages = [{"role": "system", "content": sys_text}]
        messages.extend(ctx.history_messages)
        if image_b64 and not for_ollama:
            messages.append({
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
                ],
            })
        else:
            messages.append({"role": "user", "content": prompt})
        return messages

    def _take_vision_b64(self, prompt):
        store = getattr(self, "_vision_frames", None)
        if store is None:
            return None
        raw = store.take_for_prompt(prompt)
        if raw:
            print(f"live_vision_consumed bytes={len(raw)}", file=sys.stderr, flush=True)
            return b64encode(raw).decode("ascii")
        return None

    def _request(self, model, prompt):
        ctx = self._context_provider(prompt) if callable(self._context_provider) else None
        self._active_ctx = ctx
        self._active_prompt = prompt
        image_b64 = getattr(self, "_active_image_b64", None)
        if ctx is not None:
            messages = self._build_messages(ctx, prompt, image_b64=image_b64)
        else:
            frame = super()._request(model, prompt)
            messages = frame["messages"]
            if image_b64:
                messages[0]["content"] = messages[0]["content"] + "\n" + _VISION_SYSTEM_NOTE
                messages[-1]["content"] = [
                    {"type": "text", "text": prompt},
                    {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
                ]
        req = {
            "model": self._model,
            "stream": False,
            "enable_thinking": False,
            "enable_search": False,
            "n": 1,
            "response_format": {"type": "json_object"},
            "messages": messages,
        }
        if self._stack == "successor-2027":
            req["max_completion_tokens"] = self._tokens
        else:
            req["max_tokens"] = self._tokens
        return req

    def _meta_from_ctx(self, ctx, face):
        if ctx is None:
            return {
                "face": face,
                "scene": None,
                "history_turns": 0,
                "agenda_count": 0,
                "sources": [],
                "model": self._model,
                "stack": self._stack,
                "context_mode": self._context_mode,
                "private": False,
            }
        return {
            "face": face,
            "scene": ctx.scene,
            "history_turns": ctx.history_turns,
            "agenda_count": ctx.agenda_count,
            "sources": list(ctx.sources),
            "model": self._model,
            "stack": self._stack,
            "context_mode": ctx.context_mode,
            "private": ctx.private,
        }

    def _answer(self, raw):
        try:
            answer, face = _decode_bilingual_payload(raw, self._model, self._token, allow_face=True)
            if self._meta_store is not None and self._active_prompt is not None:
                self._meta_store.put(self._active_prompt, answer, self._meta_from_ctx(self._active_ctx, face))
            return answer
        except Exception as exc:
            print(f"live_text_parse_error {_format_parse_diag(raw, self._model, exc)}", file=sys.stderr, flush=True)
            raise

    def generate(self, model, prompt, cancel_event):
        with self._slot:
            self._left = _MAX_TEXT_BATCH
            self._active_ctx = None
            self._active_prompt = None
            self._active_image_b64 = None
        image_b64 = self._take_vision_b64(prompt)
        settings_store = getattr(self, "_settings_store", None)
        if settings_store is not None:
            cfg = settings_store.get()["llm"]
            prov = cfg.get("provider", "server_default")
            if prov != "server_default":
                ctx = self._context_provider(prompt) if callable(self._context_provider) else None
                if ctx is not None:
                    messages = self._build_messages(ctx, prompt, image_b64=image_b64, for_ollama=(prov == "pc_local"))
                elif image_b64 and prov != "pc_local":
                    messages = [
                        {"role": "system", "content": _VISION_SYSTEM_NOTE},
                        {"role": "user", "content": [
                            {"type": "text", "text": prompt},
                            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
                        ]},
                    ]
                elif image_b64:
                    messages = [{"role": "system", "content": _VISION_SYSTEM_NOTE}, {"role": "user", "content": prompt}]
                else:
                    messages = [{"role": "user", "content": prompt}]
                answer, face = self._dispatch_override(prov, cfg, messages, cancel_event, image_b64=image_b64)
                if self._meta_store is not None:
                    meta = self._meta_from_ctx(ctx, face)
                    meta["model"] = cfg.get("model") or prov
                    meta["provider"] = prov
                    meta["vision"] = bool(image_b64)
                    self._meta_store.put(prompt, answer, meta)
                return answer
        self._active_image_b64 = image_b64
        try:
            return super().generate(model, prompt, cancel_event)
        finally:
            self._active_image_b64 = None

    def _dispatch_override(self, prov, cfg, messages, cancel_event, *, image_b64=None):
        if prov == "pc_local":
            model = cfg.get("model", "")
            local_exec = getattr(self, "_local_pc_executor", None)
            if local_exec is not None:
                return local_exec.run_llm(model, messages, cancel_event, image_b64=image_b64)
            hub = getattr(self, "_pc_bridge", None)
            if hub is None:
                raise ValueError("pc_offline")
            return hub.run_llm(model, messages, cancel_event, image_b64=image_b64)
        base_url = cfg.get("base_url") or providers.PROVIDER_PRESETS["llm"].get(prov, {}).get("base_url", "")
        model = cfg.get("model") or providers.PROVIDER_PRESETS["llm"].get(prov, {}).get("model", "")
        api_key = cfg.get("api_key", "")
        transport = getattr(self, "_custom_transport", None)
        return providers.call_openai_chat(
            base_url, model, api_key, messages, cancel_event,
            max_tokens=self._tokens, timeout=self._timeout, image_b64=image_b64, transport=transport,
        )

    def generate_ephemeral(self, prompt, ephemeral_turns, cancel_event):
        """Generate a RAM-only private reply without touching ReplicaStore or TurnMetaStore."""
        if cancel_event.is_set():
            raise ValueError("cancelled")
        image_b64 = self._take_vision_b64(prompt)
        ctx = live_ctx.build_private_context(ephemeral_turns, prompt, persona_version=self._persona)
        settings_store = getattr(self, "_settings_store", None)
        if settings_store is not None:
            cfg = settings_store.get()["llm"]
            prov = cfg.get("provider", "server_default")
            if prov != "server_default":
                msgs = self._build_messages(ctx, prompt, image_b64=image_b64, for_ollama=(prov == "pc_local"))
                answer, face = self._dispatch_override(prov, cfg, msgs, cancel_event, image_b64=image_b64)
                meta = self._meta_from_ctx(ctx, face)
                meta["model"] = cfg.get("model") or prov
                meta["provider"] = prov
                meta["vision"] = bool(image_b64)
                return answer, meta
        req = {
            "model": self._model,
            "stream": False,
            "enable_thinking": False,
            "enable_search": False,
            "n": 1,
            "response_format": {"type": "json_object"},
            "messages": self._build_messages(ctx, prompt, image_b64=image_b64),
        }
        if self._stack == "successor-2027":
            req["max_completion_tokens"] = self._tokens
        else:
            req["max_tokens"] = self._tokens
        body = json.dumps(req, ensure_ascii=False).encode("utf-8")
        if not self._slot.acquire(False):
            raise ValueError("worker_busy")
        guard, done, outcome = web_cloud_text._Guard(cancel_event, self._timeout), Event(), {}

        def work():
            try:
                guard.left()
                raw = self._post(self._host, self._path, body, self._token, guard)
                guard.left()
                try:
                    answer, face = _decode_bilingual_payload(raw, self._model, self._token, allow_face=True)
                except Exception as exc:
                    print(f"live_private_text_parse_error {_format_parse_diag(raw, self._model, exc)}", file=sys.stderr, flush=True)
                    raise
                outcome["result"] = (answer, self._meta_from_ctx(ctx, face))
            except TimeoutError:
                outcome["error"] = "timeout"
            except Exception:
                outcome["error"] = "generation_failed"
            finally:
                self._slot.release()
                done.set()

        try:
            Thread(target=work, daemon=True, name="amadeus-live-private-text").start()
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
                if "result" in outcome:
                    return outcome["result"]
                raise ValueError(outcome.get("error", "generation_failed"))
            done.wait(min(0.04, wait))


class _LiveSpeech(DashScopeTTSBackend):
    """Beijing qwen3-tts-flash / Maia backend with per-process cap refreshed and no ledger hold."""

    def __init__(self, p, api_key, *, transport=None):
        self.profile = p
        self._transport = transport
        super().__init__(
            workspace=p.workspace,
            model="qwen3-tts-flash",
            voice="Maia",
            api_key=api_key,
            enabled=True,
            max_requests=_MAX_TTS_BATCH,
            timeout=20.0,
            diagnostics=True,
        )

    def synthesize(self, ja, cancel_event):
        with self._slot:
            self._remaining = _MAX_TTS_BATCH
        if self._transport is not None:
            return self._transport(ja, cancel_event)
        try:
            return super().synthesize(ja, cancel_event)
        except Exception as exc:
            status = getattr(exc, "http_status", None)
            code = getattr(exc, "code", None)
            print(f"live_tts_error status={status} code={code}", file=sys.stderr, flush=True)
            raise


class _LiveSuccessorSpeech:
    """Beijing qwen-audio-3.1-tts-flash / longanhuan_v3.1 backend reusing web_qwen_audio31 codec."""

    def __init__(self, p, api_key, *, transport=None, timeout=20.0):
        self.profile = p
        self._key = api_key
        self._transport = transport
        self._timeout = timeout
        self._slot = Lock()

    def _https_sse_post(self, req, guard):
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.load_default_certs()
        conn = HTTPSConnection(req.host, 443, timeout=guard.left(), context=ctx)
        conn.set_debuglevel(0)
        try:
            conn.connect()
            sock = conn.sock
            guard.bind(sock)
            sock.settimeout(guard.left())
            headers = dict(req.headers)
            headers["Authorization"] = "Bearer " + self._key
            headers["Accept-Encoding"] = "identity"
            headers["Connection"] = "close"
            conn.request("POST", req.path, req.body, headers)
            with web_cloud_text._open_response(conn, guard) as response:
                guard.left()
                status = response.status
                ctype = response.getheader("Content-Type") or ""
                data = bytearray()
                while len(data) <= audio31.MAX_BODY:
                    guard.left()
                    chunk = response.read1(min(16384, audio31.MAX_BODY + 1 - len(data)))
                    if not chunk:
                        break
                    data.extend(chunk)
                if len(data) > audio31.MAX_BODY:
                    raise audio31.ProtocolError("limit")
                return status, ctype, bytes(data)
        finally:
            conn.close()

    def synthesize(self, ja, cancel_event):
        if cancel_event.is_set():
            raise ValueError("cancelled")
        req = audio31.build_request(self.profile.workspace, ja)
        if not self._slot.acquire(False):
            raise ValueError("voice_busy")
        guard = web_cloud_text._Guard(cancel_event, self._timeout)
        try:
            if self._transport is not None:
                status, ctype, body = self._transport(req, cancel_event)
            else:
                status, ctype, body = self._https_sse_post(req, guard)
            result = audio31.decode_response(status, ctype, body, cancelled=cancel_event)
            return result.wav
        except Exception as exc:
            print(f"live_tts31_error type={type(exc).__name__}", file=sys.stderr, flush=True)
            raise ValueError("voice_unavailable") from None
        finally:
            self._slot.release()


def _read_workspace_policy(creds):
    """Validate workspace, approvedIPv4, and optional stack/contextMode/persona fields."""
    cfg = json.loads(gate.credential(creds, "provider-policy.json", 2048), object_pairs_hook=gate.unique)
    if type(cfg) is not dict:
        profile.denied()
    workspace = cfg.get("workspace")
    addr = cfg.get("approvedIPv4")
    if (type(workspace) is not str or not 1 <= len(workspace) <= 63
            or not profile.WORKSPACE.fullmatch(workspace)):
        profile.denied()
    ip_text = profile._ip(addr)
    stack = cfg.get("stack", "legacy-2026")
    if type(stack) is not str or stack not in STACKS:
        profile.denied()
    context_mode = cfg.get("contextMode", "memory")
    if type(context_mode) is not str or context_mode not in CONTEXT_MODES:
        profile.denied()
    persona_id = cfg.get("persona", live_ctx.DEFAULT_PERSONA)
    if type(persona_id) is not str or persona_id not in persona_mod.CARDS:
        profile.denied()
    return LivePolicy(
        mode="soft-text-tts",
        workspace=workspace,
        ip=ip_text,
        cap_fen=500,
        valid_until=date(2099, 12, 31),
        stack=stack,
        context_mode=context_mode,
        persona=persona_id,
    )


def _live_ui_root():
    local = Path(__file__).resolve().parent / "live_ui"
    if local.is_dir():
        return local
    return web._ROOT.parent / "live_ui"


def _stage_frame():
    ui_root = _live_ui_root()
    pins = (web._ROOT.parent / "avatar86" / "pins.json").read_bytes()
    code = (ui_root / "stage.js").read_bytes().replace(b"__PINS__", pins).replace(b"\r\n", b"\n")
    if b"</script" in code.lower():
        raise web._Problem(500, "stage_frame_invalid")
    tag = b64encode(sha256(code).digest()).decode("ascii")
    policy = (
        "default-src 'none'; sandbox allow-scripts; base-uri 'none'; frame-ancestors 'self'; "
        "form-action 'none'; style-src 'unsafe-inline'; img-src blob: data:; connect-src blob:; "
        f"script-src 'sha256-{tag}' blob: 'unsafe-eval'; worker-src 'none'; object-src 'none'"
    )
    html = (ui_root / "stage.html").read_bytes().replace(b"__SCRIPT__", code)
    return html, policy


def _avatar_pack_available(avatar_pack):
    try:
        return (
            avatar_pack is not None
            and avatar_pack.is_file()
            and not avatar_pack.is_symlink()
            and 0 < avatar_pack.stat().st_size <= _MAX_AVATAR_BYTES
        )
    except OSError:
        return False


def _avatar_etag(avatar_pack):
    """Return strong quoted SHA-256 ETag cached by (path, mtime_ns, size)."""
    try:
        st = avatar_pack.stat()
        key = (str(avatar_pack), st.st_mtime_ns, st.st_size)
        cached = _AVATAR_ETAG_CACHE.get(key)
        if cached is not None:
            return cached
        digest = sha256(avatar_pack.read_bytes()).hexdigest()
        etag = f'"{digest}"'
        if len(_AVATAR_ETAG_CACHE) > 16:
            _AVATAR_ETAG_CACHE.clear()
        _AVATAR_ETAG_CACHE[key] = etag
        return etag
    except OSError:
        return None


class _DynamicLiveSpeech:
    """Routes TTS calls by live settings (server default, PC local bridge, DashScope, OpenAI-compatible)."""

    def __init__(self, default_backend, settings_store, *, pc_bridge_hub=None, local_exec=None, custom_transport=None):
        self._default = default_backend
        self._settings = settings_store
        self._pc_bridge = pc_bridge_hub
        self._local_exec = local_exec
        self._custom_transport = custom_transport

    def synthesize(self, ja, cancel_event):
        cfg = self._settings.get()["tts"] if self._settings is not None else {"provider": "server_default"}
        prov = cfg.get("provider", "server_default")
        if prov == "server_default":
            return self._default.synthesize(ja, cancel_event)
        try:
            if prov == "pc_local":
                voice = cfg.get("voice") or "F1"
                if self._local_exec is not None:
                    return self._local_exec.run_tts(voice, ja, cancel_event)
                if self._pc_bridge is None:
                    raise ValueError("pc_offline")
                return self._pc_bridge.run_tts(voice, ja, cancel_event)
            if prov == "dashscope_tts":
                return providers.call_dashscope_custom_tts(
                    cfg.get("model", "qwen3-tts-flash"),
                    cfg.get("voice", "Maia"),
                    cfg.get("api_key", ""),
                    ja,
                    cancel_event,
                    transport=self._custom_transport,
                )
            base_url = cfg.get("base_url") or providers.PROVIDER_PRESETS["tts"].get(prov, {}).get("base_url", "")
            model = cfg.get("model") or providers.PROVIDER_PRESETS["tts"].get(prov, {}).get("model", "")
            voice = cfg.get("voice") or providers.PROVIDER_PRESETS["tts"].get(prov, {}).get("voice", "alloy")
            return providers.call_openai_tts(
                base_url, model, voice, cfg.get("api_key", ""), ja, cancel_event,
                transport=self._custom_transport,
            )
        except Exception as exc:
            raw_reason = str(exc.args[0]) if getattr(exc, "args", None) and type(exc.args[0]) is str else type(exc).__name__
            reason = raw_reason if _SAFE_TOKEN_RE.fullmatch(raw_reason) else type(exc).__name__
            print(
                f"live_tts_override_error provider={prov} type={type(exc).__name__} reason={reason}",
                file=sys.stderr, flush=True,
            )
            raise


def _live_status_payload(server, avatar_pack):
    p = server.live_policy
    revision, agenda_count, history_turns = None, 0, 0
    try:
        if p.context_mode == "memory":
            info = live_ctx.query_memory_evidence(server.replica, "", max_agenda=128, max_turns=128)
            revision = info["revision"]
            agenda_count = len(info["agenda"])
            history_turns = len(info["turns"])
        else:
            st = server.replica.state()
            revision = st.get("revision")
            agenda_count = len(st.get("agenda", ()))
            history_turns = len(st.get("messages", ())) // 2
    except Exception:
        pass
    avail = _avatar_pack_available(avatar_pack)
    settings_store = getattr(server, "live_settings", None)
    snap = settings_store.get() if settings_store is not None else {
        "auto_speak": True,
        "llm": {"provider": "server_default", "model": ""},
        "tts": {"provider": "server_default", "voice": ""},
        "asr": {"provider": "pc_local", "model": "sensevoice-int8"},
    }
    hub = getattr(server, "pc_bridge", None)
    pc_cat = hub.catalog() if hub is not None else {"online": False, "node_name": "", "llm_models": [], "llm_vision_models": [], "tts_voices": [], "asr_models": []}
    local_exec = getattr(server, "local_pc_executor", None)
    if not pc_cat["online"] and local_exec is not None:
        pc_cat = local_exec.catalog()
    llm_vision = providers.resolve_llm_vision(snap, p.text_model, pc_catalog=pc_cat)
    return {
        "stack": p.stack,
        "text_model": snap["llm"]["model"] if snap["llm"]["provider"] != "server_default" and snap["llm"]["model"] else p.text_model,
        "tts_model": snap["tts"]["model"] if snap["tts"]["provider"] != "server_default" and snap["tts"]["model"] else p.tts_model,
        "tts_voice": snap["tts"]["voice"] if snap["tts"]["provider"] != "server_default" and snap["tts"]["voice"] else p.tts_voice,
        "context_mode": p.context_mode,
        "persona": p.persona,
        "avatar_hosted": avail,
        "avatar_etag": _avatar_etag(avatar_pack) if avail else None,
        "revision": revision,
        "agenda_count": agenda_count,
        "history_turns": history_turns,
        "auto_speak": snap["auto_speak"],
        "llm_provider": snap["llm"]["provider"],
        "llm_vision": llm_vision,
        "tts_provider": snap["tts"]["provider"],
        "asr_provider": snap["asr"]["provider"],
        "pc_online": pc_cat["online"],
        "pc_catalog": pc_cat,
    }


def _record_prompt(server, op_id, prompt):
    store = server.live_prompts
    with server.gate:
        store[op_id] = prompt
        store.move_to_end(op_id)
        while len(store) > 64:
            store.popitem(last=False)


def _lookup_meta(server, op_id):
    prompt = server.live_prompts.get(op_id)
    if prompt is None:
        return None
    mid = str(uuid5(NAMESPACE_URL, "amadeus:w6:" + op_id + ":assistant"))
    try:
        messages = server.replica.state()["messages"]
    except Exception:
        return None
    if messages and messages[-1]["id"] == mid and messages[-1]["role"] == "assistant":
        return server.live_meta.get(prompt, messages[-1]["text"])
    return None


def _label_handler(base_cls, *, avatar_pack=None):
    ui_root = _live_ui_root()
    static_map = {
        "/": ("index.html", "text/html; charset=utf-8"),
        "/live.css": ("live.css", "text/css; charset=utf-8"),
        "/live.js": ("live.js", "text/javascript; charset=utf-8"),
    }

    class _LiveHandler(base_cls):
        def _headers_ok(self):
            if self.command == "GET" and self.path in _LIVE_GET:
                web._Handler._headers_ok(self)
                if (self.client_address[0] != "127.0.0.1"
                        or self.server.server_address[0] != "127.0.0.1"
                        or any(h.lower() == "forwarded" or h.lower().startswith("x-forwarded-") for h in self.headers)):
                    raise web._Problem(404, "not_found")
                return
            if self.command == "POST" and self.path == _PC_BRIDGE_PATH:
                web._Handler._headers_ok(self)
                if (self.client_address[0] != "127.0.0.1"
                        or self.server.server_address[0] != "127.0.0.1"
                        or any(h.lower() == "forwarded" or h.lower().startswith("x-forwarded-") for h in self.headers)):
                    raise web._Problem(404, "not_found")
                return
            if self.command == "POST" and self.path in _LIVE_POST:
                web._Handler._headers_ok(self)
                if (self.client_address[0] != "127.0.0.1"
                        or self.server.server_address[0] != "127.0.0.1"
                        or any(h.lower() == "forwarded" or h.lower().startswith("x-forwarded-") for h in self.headers)):
                    raise web._Problem(404, "not_found")
                if self.headers.get_all("Origin", []) != [self.server.origin]:
                    raise web._Problem(403, "invalid_origin")
                return
            return super()._headers_ok()

        def _get(self):
            if self.path in static_map and (ui_root / static_map[self.path][0]).is_file():
                name, kind = static_map[self.path]
                return self._reply(200, (ui_root / name).read_bytes(), kind)
            if self.path == "/live-stage-frame":
                with self.server.gate:
                    self.server.prune(time.monotonic())
                    self._session()
                body, self._frame_policy = _stage_frame()
                return self._reply(200, body, "text/html; charset=utf-8")
            if self.path == "/api/live-avatar-pack":
                with self.server.gate:
                    self.server.prune(time.monotonic())
                    self._session()
                if _avatar_pack_available(avatar_pack):
                    etag = _avatar_etag(avatar_pack)
                    self._avatar_etag = etag
                    inm = self.headers.get("If-None-Match", "")
                    if etag and inm and any(tag.strip() in (etag, f"W/{etag}", "*") for tag in inm.split(",")):
                        self.send_response(304)
                        self.send_header("Cache-Control", "no-store")
                        self.send_header("ETag", etag)
                        self._avatar_etag = None
                        self.end_headers()
                        return
                    return self._reply(200, avatar_pack.read_bytes(), "application/octet-stream")
                return self._json(404, {"error": "avatar_pack_not_found"})
            if self.path == "/api/live/status":
                with self.server.gate:
                    self.server.prune(time.monotonic())
                    self._session()
                    payload = _live_status_payload(self.server, avatar_pack)
                return self._json(200, payload)
            if self.path == "/api/live/settings":
                with self.server.gate:
                    self.server.prune(time.monotonic())
                    self._session()
                    hub = getattr(self.server, "pc_bridge", None)
                    pc_cat = hub.catalog() if hub is not None else None
                    local_exec = getattr(self.server, "local_pc_executor", None)
                    if (pc_cat is None or not pc_cat["online"]) and local_exec is not None:
                        pc_cat = local_exec.catalog()
                    view = self.server.live_settings.public_view(pc_catalog=pc_cat, default_model=self.server.live_policy.text_model)
                return self._json(200, view)
            return super()._get()

        def _post_live_settings(self):
            with self.server.gate:
                self._owner()
            data = self._body(limit=16384)
            with self.server.gate:
                self._owner()
                try:
                    self.server.live_settings.update(data)
                except ValueError as exc:
                    raise web._Problem(400, str(exc)) from None
                hub = getattr(self.server, "pc_bridge", None)
                pc_cat = hub.catalog() if hub is not None else None
                local_exec = getattr(self.server, "local_pc_executor", None)
                if (pc_cat is None or not pc_cat["online"]) and local_exec is not None:
                    pc_cat = local_exec.catalog()
                return self._json(200, self.server.live_settings.public_view(pc_catalog=pc_cat, default_model=self.server.live_policy.text_model))

        def _post_live_vision_frame(self):
            with self.server.gate:
                owner = self._owner()
                snap = self.server.live_settings.get()
                hub = getattr(self.server, "pc_bridge", None)
                pc_cat = hub.catalog() if hub is not None else None
                local_exec = getattr(self.server, "local_pc_executor", None)
                if (pc_cat is None or not pc_cat["online"]) and local_exec is not None:
                    pc_cat = local_exec.catalog()
                can_vision = providers.resolve_llm_vision(snap, self.server.live_policy.text_model, pc_catalog=pc_cat)
            if not can_vision:
                raise web._Problem(409, "vision_not_supported")
            ctype = (self.headers.get("Content-Type") or "").split(";", 1)[0].strip().lower()
            if ctype != "image/jpeg":
                raise web._Problem(415, "jpeg_required")
            try:
                op_id = _uuid(self.headers.get("X-Amadeus-Op", ""), "invalid_op_id")
            except ValueError:
                raise web._Problem(400, "invalid_op_id") from None
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,8}", lengths[0]):
                raise web._Problem(400, "invalid_length")
            length = int(lengths[0])
            if not 128 <= length <= _MAX_VISION_BYTES:
                raise web._Problem(413 if length > _MAX_VISION_BYTES else 400, "invalid_frame_size")
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise web._Problem(400, "incomplete_request")
            self._body_read = True
            with self.server.gate:
                if self._owner() != owner:
                    raise web._Problem(401, "unauthorized")
                try:
                    self.server.vision_frames.stage(owner, op_id, raw)
                except ValueError as exc:
                    raise web._Problem(400, str(exc)) from None
            print(f"live_vision_staged bytes={len(raw)}", file=sys.stderr, flush=True)
            return self._json(200, {"staged": True, "bytes": len(raw)})

        def _post_live_asr(self):
            with self.server.gate:
                self._owner()
            if self.headers.get_all("Content-Type", []) != ["application/octet-stream"]:
                raise web._Problem(415, "pcm16_mono_16000_required")
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,8}", lengths[0]):
                raise web._Problem(400, "invalid_length")
            length = int(lengths[0])
            if length > providers.MAX_PCM_BYTES:
                raise web._Problem(413, "request_too_large")
            if length < 2 or length % 2:
                raise web._Problem(400, "invalid_pcm")
            slot = self.server.mic_slot
            if not slot.acquire(False):
                raise web._Problem(429, "asr_busy")
            try:
                raw = self.rfile.read(length)
                if len(raw) != length:
                    raise web._Problem(400, "incomplete_request")
                self._body_read = True
                with self.server.gate:
                    self._owner()
                    cfg = self.server.live_settings.get()["asr"]
                prov = cfg.get("provider", "pc_local")
                lang = cfg.get("language", "auto")
                model = cfg.get("model") or providers.PROVIDER_PRESETS["asr"].get(prov, {}).get("model", "")
                cancel_ev = Event()
                try:
                    if prov == "pc_local":
                        local_exec = getattr(self.server, "local_pc_executor", None)
                        hub = getattr(self.server, "pc_bridge", None)
                        if local_exec is not None:
                            text = local_exec.run_asr(raw, lang, cancel_ev)
                        elif hub is not None:
                            text = hub.run_asr(raw, lang, cancel_ev)
                        else:
                            raise ValueError("pc_offline")
                    elif prov == "dashscope_asr":
                        base_url = cfg.get("base_url") or providers.PROVIDER_PRESETS["asr"]["dashscope_asr"]["base_url"]
                        text = providers.call_dashscope_asr(
                            base_url, model, cfg.get("api_key", ""), raw, cancel_ev,
                            language=lang, transport=getattr(self.server, "custom_transport", None),
                        )
                    else:
                        base_url = cfg.get("base_url") or providers.PROVIDER_PRESETS["asr"].get(prov, {}).get("base_url", "")
                        text = providers.call_openai_asr(
                            base_url, model, cfg.get("api_key", ""), raw, cancel_ev,
                            language=lang, transport=getattr(self.server, "custom_transport", None),
                        )
                except ValueError as exc:
                    code = str(exc)
                    status = 503 if code in ("pc_offline", "pc_asr_offline") else 409
                    raise web._Problem(status, code) from None
                except Exception:
                    raise web._Problem(503, "asr_failed") from None
                return self._json(200, {"text": text, "provider": prov, "model": model})
            finally:
                slot.release()

        def _post_pc_bridge(self):
            expected = getattr(self.server, "pc_bridge_token", "")
            if not expected or len(expected) < 24:
                raise web._Problem(404, "not_found")
            auth = self.headers.get("Authorization", "")
            if not auth.startswith("Bearer "):
                raise web._Problem(401, "unauthorized")
            provided = auth[7:].strip()
            if not hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8")):
                raise web._Problem(401, "unauthorized")
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,8}", lengths[0]):
                raise web._Problem(400, "invalid_length")
            length = int(lengths[0])
            if not 2 <= length <= pc_bridge._MAX_EXCHANGE_BYTES:
                raise web._Problem(413, "request_too_large")
            raw = self.rfile.read(length)
            if len(raw) != length:
                raise web._Problem(400, "incomplete_request")
            self._body_read = True
            try:
                packet = json.loads(raw.decode("utf-8"))
                reply = self.server.pc_bridge.exchange(packet)
            except (ValueError, UnicodeError):
                raise web._Problem(400, "invalid_bridge_packet") from None
            return self._json(200, reply)

        def _post_live_memory(self):
            with self.server.gate:
                self._owner()
            data = self._body(limit=4096)
            if type(data) is not dict or set(data) != {"query"}:
                raise web._Problem(400, "invalid_payload")
            with self.server.gate:
                self._owner()
                try:
                    out = live_ctx.query_memory_evidence(self.server.replica, data["query"])
                except ValueError as exc:
                    if str(exc) == "stale_local_context":
                        raise web._Problem(409, "stale_local_context") from None
                    raise web._Problem(400, "invalid_query") from None
            return self._json(200, out)

        def _post_live_private(self):
            act = self.path[len("/api/live/private/"):]
            with self.server.gate:
                owner = self._owner()
            data = self._body(limit=16384)
            mgr = self.server.live_private
            with self.server.gate:
                if self._owner() != owner:
                    raise web._Problem(401, "unauthorized")
                try:
                    if act == "new":
                        if isinstance(data, dict) and isinstance(data.get("op_id"), str) and isinstance(data.get("text"), str):
                            try:
                                self.server.vision_frames.attach_prompt(owner, _uuid(data["op_id"], "invalid_op_id"), data["text"].strip())
                            except ValueError:
                                pass
                        reply = mgr.new(owner, data, self.server.live_text.generate_ephemeral)
                    elif act == "show":
                        if type(data) is not dict or set(data) != {"turn"}:
                            raise web._Problem(400, "invalid_payload")
                        reply = mgr.show(owner, data["turn"])
                    elif act == "stop":
                        reply = mgr.stop(owner, data)
                    elif act == "speak":
                        if type(data) is not dict or set(data) != {"turn", "index", "consent"}:
                            raise web._Problem(403, "segment_consent_required")
                        turn, words = mgr.take_speech(owner, data["turn"], data["index"], data["consent"])
                    else:
                        raise web._Problem(404, "not_found")
                except KeyError:
                    raise web._Problem(404, "not_current") from None
                except PermissionError:
                    raise web._Problem(403, "segment_consent_required") from None
                except RuntimeError:
                    raise web._Problem(429, "voice_busy") from None
                except ValueError as exc:
                    code = str(exc)
                    status = 409 if code in ("previous_turn", "segment_not_available") else 400
                    raise web._Problem(status, code) from None
            if act != "speak":
                return self._json(200, reply)
            try:
                if turn.cancel.is_set():
                    raise web._Problem(409, "not_current")
                wav = web_voice._checked_wav(self.server.current76.speech.synthesize(words, turn.cancel))
                if turn.cancel.is_set():
                    raise web._Problem(409, "not_current")
                with self.server.gate:
                    if self._owner() != owner:
                        raise web._Problem(401, "unauthorized")
                    mgr.show(owner, turn.key)
                self._reply(200, wav, "audio/wav")
            except (KeyError, ValueError, RuntimeError, OSError):
                raise web._Problem(409, "voice_unavailable") from None
            finally:
                mgr.release_speech()

        def _post_current76_new_successor(self):
            c = self.server.current76
            with self.server.gate:
                owner = self._owner()
            data = self._body(limit=16384)
            with self.server.gate:
                if self._owner() != owner:
                    raise web._Problem(401, "unauthorized")
                if (type(data) is not dict
                        or set(data) != {"op_id", "text", "confirm_current_text"}
                        or data["confirm_current_text"] is not True):
                    raise web._Problem(400, "invalid_payload")
                op, words = _uuid(data["op_id"], "invalid_op_id"), _text(data["text"], 2000, "text")
                model = self.server.live_policy.text_model
                try:
                    old = self.server.store.compute_committed(op, self.server.store.compute_key(model, words))
                except (ValueError, FileExistsError):
                    raise web._Problem(409, "previous_turn") from None
                if old or op in self.server.compute.turns:
                    raise web._Problem(409, "previous_turn")
                c.drop(owner)
                self.server.vision_frames.attach_prompt(owner, op, words)
                self.server.compute.command("compute/start", {"op_id": op, "text": words, "model": model}, owner)
                t = c.by_owner[owner] = current.Turn(owner, op, time.monotonic() + current.TTL)
                _record_prompt(self.server, op, words)
            return self._json(200, {"turn": t.key})

        def _post_current76_show_with_meta(self):
            c = self.server.current76
            with self.server.gate:
                owner = self._owner()
            data = self._body(limit=16384)
            with self.server.gate:
                if self._owner() != owner:
                    raise web._Problem(401, "unauthorized")
                if type(data) is not dict or set(data) != {"turn"}:
                    raise web._Problem(400, "invalid_payload")
                try:
                    t = c.get(owner, data.get("turn"))
                    reply = c.show(t)
                    if reply.get("status") == "done":
                        meta = _lookup_meta(self.server, t.op)
                        if meta is not None:
                            reply["meta"] = meta
                except (ValueError, sqlite3.Error):
                    raise web._Problem(409, "current_unavailable") from None
            return self._json(200, reply)

        def _post(self):
            if self.path == _PC_BRIDGE_PATH:
                return self._post_pc_bridge()
            if self.path == "/api/live/settings":
                return self._post_live_settings()
            if self.path == "/api/live/asr":
                return self._post_live_asr()
            if self.path == "/api/live/vision/frame":
                return self._post_live_vision_frame()
            if self.path == "/api/live/memory/query":
                return self._post_live_memory()
            if self.path.startswith("/api/live/private/"):
                return self._post_live_private()
            if self.path == "/api/current76/new":
                if self.server.live_policy.text_model != "qwen-flash":
                    return self._post_current76_new_successor()
                # Peek op/text via buffered body so prompt metadata and one-shot vision frame attach work for legacy-2026 too.
                orig_body = self._body
                captured = {}

                def _capture(limit=web._MAX_BODY):
                    parsed = orig_body(limit=limit)
                    if isinstance(parsed, dict):
                        captured.update(parsed)
                        if isinstance(parsed.get("op_id"), str) and isinstance(parsed.get("text"), str):
                            try:
                                with self.server.gate:
                                    owner = self._owner()
                                self.server.vision_frames.attach_prompt(owner, _uuid(parsed["op_id"], "invalid_op_id"), parsed["text"].strip())
                            except (ValueError, web._Problem):
                                pass
                    return parsed

                self._body = _capture
                try:
                    res = super()._post()
                    if isinstance(captured.get("op_id"), str) and isinstance(captured.get("text"), str):
                        try:
                            _record_prompt(self.server, _uuid(captured["op_id"], "invalid_op_id"), captured["text"].strip())
                        except ValueError:
                            pass
                    return res
                finally:
                    self._body = orig_body
            if self.path == "/api/current76/show":
                return self._post_current76_show_with_meta()
            if self.path == "/api/logout":
                owner = None
                try:
                    with self.server.gate:
                        _, s = self._session()
                        owner = s.id
                except web._Problem:
                    pass
                try:
                    return super()._post()
                finally:
                    if owner is not None:
                        self.server.live_private.drop_session(owner)
                        self.server.vision_frames.drop_owner(owner)
            if self.path == "/api/revoke":
                try:
                    return super()._post()
                finally:
                    with self.server.gate:
                        alive = {s.id for s in self.server.sessions.values()}
                    self.server.live_private.sweep(alive)
                    self.server.vision_frames.sweep(alive)
            return super()._post()

        def send_header(self, name, value):
            if getattr(self, "_frame_policy", None):
                if name.lower() == "content-security-policy":
                    value = self._frame_policy
                elif name.lower() == "x-frame-options":
                    value = "SAMEORIGIN"
            elif getattr(self, "path", None) == "/":
                if name.lower() == "content-security-policy" and "frame-src" not in value:
                    value += "; frame-src 'self'"
                elif name.lower() == "permissions-policy":
                    value = "camera=(self), microphone=(self), geolocation=()"
            elif getattr(self, "path", None) == "/api/live-avatar-pack" and getattr(self, "_avatar_etag", None):
                if name.lower() == "etag":
                    value = self._avatar_etag
            super().send_header(name, value)

        def end_headers(self):
            if getattr(self, "path", None) == "/api/live-avatar-pack" and getattr(self, "_avatar_etag", None):
                super().send_header("ETag", self._avatar_etag)
            super().end_headers()

        def _reply(self, status, body, kind, **kwargs):
            if status == 200 and self.path == "/current76.js" and "javascript" in kind:
                body = body.replace(_ROUTE_OLD, _ROUTE_NEW).replace(_CONSENT_OLD, _CONSENT_NEW)
            if status == 200 and self.path == "/current76" and kind.startswith("text/html"):
                mark = b"</h1>"
                if body.count(mark) == 1:
                    p = self.server.live_policy
                    note = (
                        f'<p id="live-note">北京百炼实时模式：{p.text_model} + {p.tts_model}（{p.tts_voice}）。'
                        f'上下文：{p.context_mode} · 人格：{p.persona}。已取消本地次数门禁，费用由百炼控制台预算控制。</p>'
                    ).encode("utf-8")
                    body = body.replace(mark, mark + note)
            return super()._reply(status, body, kind, **kwargs)

    return _LiveHandler


def _read_optional_bridge_token(creds):
    """Safely read optional pc-bridge.token under local 0600/0400 or systemd 0440+ACL."""
    path = creds / "pc-bridge.token"
    try:
        info = path.lstat()
    except FileNotFoundError:
        return ""
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or not (24 <= info.st_size <= 260):
        return ""
    is_systemd = gate._systemd_dir81(creds)
    if not is_systemd and (info.st_uid not in (0, os.geteuid()) or (info.st_mode & 0o077)):
        return ""
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as fp:
            finfo = os.fstat(fp.fileno())
            if not os.path.samestat(info, finfo):
                return ""
            if (finfo.st_mode & 0o077) and not (
                is_systemd
                and stat.S_IMODE(finfo.st_mode) == 0o440
                and (finfo.st_uid, finfo.st_gid, finfo.st_nlink) == (0, 0, 1)
                and gate._exact_acl81(fp.fileno(), 4)
            ):
                return ""
            raw = fp.read(261).removesuffix(b"\n")
    except OSError:
        return ""
    if not (24 <= len(raw) <= 256) or any(not (33 <= b <= 126) for b in raw):
        return ""
    return raw.decode("ascii")


@contextmanager
def open_live_service(statedir, credentialdir, *, port=PORT, text_transport=None, speech_transport=None,
                      verify_dns=True, local_avatar=False, stack_override=None, context_mode_override=None,
                      persona_override=None):
    state = gate.protected_dir(statedir, state=True)
    creds = gate.protected_dir(credentialdir)
    if state == creds or state in creds.parents or creds in state.parents:
        profile.denied()
    lock_fd = None
    if sys.platform.startswith("linux"):
        import fcntl
        lock_fd = os.open(state, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
    try:
        p = _read_workspace_policy(creds)
        if stack_override is not None or context_mode_override is not None or persona_override is not None:
            new_stack = p.stack if stack_override is None else stack_override
            new_mode = p.context_mode if context_mode_override is None else context_mode_override
            new_persona = p.persona if persona_override is None else persona_override
            if new_stack not in STACKS or new_mode not in CONTEXT_MODES or new_persona not in persona_mod.CARDS:
                profile.denied()
            p = LivePolicy(p.mode, p.workspace, p.ip, p.cap_fen, p.valid_until, new_stack, new_mode, new_persona)
        if verify_dns:
            profile.verify_resolver(p)
        password = gate.secret(creds, "password")
        key = gate.secret(creds, "dashscope.key")
        if key == password:
            profile.denied()
        for name in ("cert.pem", "key.pem"):
            gate.file_info(creds / name, credential=True)
        meta_store = live_ctx.TurnMetaStore()
        with ExitStack() as stack:
            pair = gate._Pair(state / gate.FILES[0], "cloud")
            stack.callback(pair.stop)

            def _ctx_for_prompt(prompt):
                return live_ctx.build_live_context(
                    pair, prompt,
                    persona_version=p.persona,
                    enabled=(p.context_mode == "memory"),
                )

            text = _LiveText(
                p, key,
                transport=text_transport,
                context_provider=_ctx_for_prompt,
                meta_store=meta_store,
            )
            if p.stack == "successor-2027":
                base_speech = _LiveSuccessorSpeech(p, key, transport=speech_transport)
            else:
                base_speech = _LiveSpeech(p, key, transport=speech_transport)
            settings_store = providers.LiveSettingsStore(state / "live_settings.json")
            bridge_hub = pc_bridge.PCBridgeHub()
            bridge_token = _read_optional_bridge_token(creds)
            vision_frames = _VisionFrameStore()
            text._settings_store = settings_store
            text._pc_bridge = bridge_hub
            text._local_pc_executor = None
            text._custom_transport = None
            text._vision_frames = vision_frames
            speech = _DynamicLiveSpeech(base_speech, settings_store, pc_bridge_hub=bridge_hub)
            budget = _UnlimitedBudget()
            server = stack.enter_context(
                unified.make_browser(
                    pair, password, creds / "cert.pem", creds / "key.pem", port,
                    text_api=text, budget=budget, local_memory=False,
                )
            )
            server.provider_enabled = True
            server.cookie_name = "__Host-amadeus_daily85_" + str(server.server_port)
            server.RequestHandlerClass = gate._Handler
            stack.enter_context(current.mount(server, budget, speech_backend=None))
            server.current76.speech = speech
            server.live_policy = p
            server.live_text = text
            server.live_meta = meta_store
            server.live_prompts = OrderedDict()
            server.live_private = live_ctx.PrivateTurnManager(server.current76.slot)
            server.live_settings = settings_store
            server.pc_bridge = bridge_hub
            server.pc_bridge_token = bridge_token
            server.local_pc_executor = None
            server.custom_transport = None
            server.vision_frames = vision_frames
            server.mic_slot = Lock()
            prev_actions = server.service_actions

            def _tick():
                prev_actions()
                with server.gate:
                    alive = {s.id for s in server.sessions.values()}
                server.live_private.sweep(alive)
                server.vision_frames.sweep(alive)

            server.service_actions = _tick
            if local_avatar:
                from . import web_daily_avatar
                stack.enter_context(web_daily_avatar.mount(server))
            server.RequestHandlerClass = _label_handler(
                server.RequestHandlerClass,
                avatar_pack=state / "private_avatar" / "role.av86",
            )
            yield server
    finally:
        if lock_fd is not None:
            os.close(lock_fd)


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if not (sys.platform.startswith("linux") and os.geteuid() != 0 and args == ["serve"]):
        raise ValueError("nonroot_linux_serve_only")
    os.umask(0o077)
    for name in tuple(os.environ):
        if name.upper().startswith("AMADEUS_") or name.upper() in {
            "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "SSL_CERT_FILE", "SSL_CERT_DIR", "SSLKEYLOGFILE"
        }:
            del os.environ[name]
    state = os.environ.get("STATE_DIRECTORY")
    creds = os.environ.get("CREDENTIALS_DIRECTORY")
    with open_live_service(state, creds, port=PORT, verify_dns=True) as server:
        print(server.origin + "/", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, sqlite3.Error) as exc:
        sys.exit(f"DailyLive refused: {type(exc).__name__}")

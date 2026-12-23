"""Multi-vendor settings store (write-only API keys) and remote LLM/TTS/ASR adapters.

All remote URLs must be HTTPS and pass SSRF checks (no loopback, private, link-local,
multicast, or reserved targets). API keys are stored only server-side (0600 on POSIX)
and are never returned raw to the browser or written to logs.
"""
from base64 import b64encode
from http.client import HTTPSConnection
import ipaddress
import json
import os
from pathlib import Path
import re
import socket
import ssl
from threading import Lock
import tempfile
from urllib.parse import urlsplit
import uuid

from . import web_cloud_text, web_live_context as live_ctx, web_voice

MAX_PCM_BYTES = 16000 * 30 * 2  # 30 seconds, 16 kHz mono signed 16-bit LE
_MAX_RESP_JSON = 512 * 1024
_MAX_RESP_AUDIO = 6 * 1024 * 1024
_FENCE_RE = re.compile(r"^\s*```(?:json)?\s*(.*?)\s*```\s*$", re.S | re.I)

PROVIDER_PRESETS = {
    "llm": {
        "server_default": {"label": "服务器默认（百炼）", "base_url": "", "model": "", "models": [], "needs_key": False},
        "dashscope": {
            "label": "阿里云百炼",
            "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
            "model": "qwen-flash",
            "models": ["qwen-flash", "qwen-plus", "qwen3-vl-flash", "qwen3-vl-plus", "qwen-vl-max"],
            "needs_key": True,
        },
        "deepseek": {
            "label": "DeepSeek",
            "base_url": "https://api.deepseek.com/v1",
            "model": "deepseek-chat",
            "models": ["deepseek-chat", "deepseek-reasoner"],
            "needs_key": True,
        },
        "openai": {
            "label": "OpenAI",
            "base_url": "https://api.openai.com/v1",
            "model": "gpt-4o-mini",
            "models": ["gpt-4o-mini", "gpt-4o", "gpt-4.1-mini", "gpt-4.1"],
            "needs_key": True,
        },
        "zhipu": {
            "label": "智谱 GLM",
            "base_url": "https://open.bigmodel.cn/api/paas/v4",
            "model": "glm-4-flash",
            "models": ["glm-4-flash", "glm-4v-flash", "glm-4v-plus"],
            "needs_key": True,
        },
        "moonshot": {
            "label": "月之暗面 Kimi",
            "base_url": "https://api.moonshot.cn/v1",
            "model": "moonshot-v1-8k",
            "models": ["moonshot-v1-8k", "moonshot-v1-8k-vision-preview", "kimi-latest"],
            "needs_key": True,
        },
        "siliconflow": {
            "label": "硅基流动",
            "base_url": "https://api.siliconflow.cn/v1",
            "model": "Qwen/Qwen2.5-7B-Instruct",
            "models": ["Qwen/Qwen2.5-7B-Instruct", "Qwen/Qwen2.5-VL-7B-Instruct", "Qwen/Qwen2.5-VL-32B-Instruct"],
            "needs_key": True,
        },
        "pc_local": {"label": "电脑本地模型（Ollama）", "base_url": "", "model": "", "models": [], "needs_key": False},
        "custom": {"label": "自定义 OpenAI 兼容", "base_url": "", "model": "", "models": [], "needs_key": True},
    },
    "tts": {
        "server_default": {"label": "服务器默认（百炼）", "base_url": "", "model": "", "models": [], "voice": "", "needs_key": False},
        "dashscope_tts": {
            "label": "阿里云百炼 TTS",
            "base_url": "https://dashscope.aliyuncs.com",
            "model": "qwen3-tts-flash",
            "models": ["qwen3-tts-flash", "qwen-audio-3.1-tts-flash"],
            "voice": "Maia",
            "needs_key": True,
            "voices": ["Maia", "Vivian", "Cherry", "Serena", "longanhuan_v3.1"],
        },
        "openai_tts": {
            "label": "OpenAI TTS",
            "base_url": "https://api.openai.com/v1",
            "model": "gpt-4o-mini-tts",
            "models": ["gpt-4o-mini-tts", "tts-1", "tts-1-hd"],
            "voice": "alloy",
            "needs_key": True,
            "voices": ["alloy", "nova", "shimmer", "coral"],
        },
        "siliconflow_tts": {
            "label": "硅基流动 CosyVoice",
            "base_url": "https://api.siliconflow.cn/v1",
            "model": "FunAudioLLM/CosyVoice2-0.5B",
            "models": ["FunAudioLLM/CosyVoice2-0.5B"],
            "voice": "FunAudioLLM/CosyVoice2-0.5B:anna",
            "needs_key": True,
            "voices": ["FunAudioLLM/CosyVoice2-0.5B:anna", "FunAudioLLM/CosyVoice2-0.5B:bella", "FunAudioLLM/CosyVoice2-0.5B:alex"],
        },
        "pc_local": {"label": "电脑本地语音（F1–F5 / Kurisu）", "base_url": "", "model": "local", "models": ["local"], "voice": "F1", "needs_key": False},
        "custom": {"label": "自定义 OpenAI 兼容 TTS", "base_url": "", "model": "", "models": [], "voice": "alloy", "needs_key": True},
    },
    "asr": {
        "pc_local": {"label": "电脑本地 SenseVoice", "base_url": "", "model": "sensevoice-int8", "models": ["sensevoice-int8"], "needs_key": False},
        "dashscope_asr": {"label": "阿里云百炼 ASR", "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen3-asr-flash", "models": ["qwen3-asr-flash"], "needs_key": True},
        "siliconflow_asr": {"label": "硅基流动 SenseVoice", "base_url": "https://api.siliconflow.cn/v1", "model": "FunAudioLLM/SenseVoiceSmall", "models": ["FunAudioLLM/SenseVoiceSmall"], "needs_key": True},
        "openai_asr": {"label": "OpenAI Whisper", "base_url": "https://api.openai.com/v1", "model": "whisper-1", "models": ["whisper-1", "gpt-4o-mini-transcribe"], "needs_key": True},
        "groq_asr": {"label": "Groq Whisper Turbo", "base_url": "https://api.groq.com/openai/v1", "model": "whisper-large-v3-turbo", "models": ["whisper-large-v3-turbo", "whisper-large-v3"], "needs_key": True},
        "custom": {"label": "自定义 Whisper 兼容", "base_url": "", "model": "", "models": [], "needs_key": True},
    },
}

_VALID_LANGS = ("auto", "zh", "ja", "en")
_VALID_VISION_MODES = ("auto", "on", "off")
_NON_VISION_RE = re.compile(r"(embed|embedding|bge-|rerank|whisper|asr|tts-1|mini-tts|cosyvoice)", re.I)
_VISION_RE = re.compile(
    r"(qwen[\d._-]*vl|qwen[\d._-]*omni|qwen3\.5|qwen3\.6|qvq|"
    r"gpt-4o(?:-|$)|gpt-4\.1|gpt-4-vision|gpt-4-turbo|gpt-5|"
    r"(?:^|/|-)o[134](?:-|$)|"
    r"glm-4(?:\.[156])?v|"
    r"kimi-latest|kimi-vl|kimi-k2\.5|vision|"
    r"claude-(?:3|4)|gemini-(?:1\.5|2|3)|"
    r"gemma[-]?[34]|llava|minicpm-v|internvl|pixtral|moondream)",
    re.I,
)


def model_supports_vision(model_name):
    """Return True if a model identifier is known to support multimodal image input."""
    if not isinstance(model_name, str):
        return False
    m = model_name.strip().lower()
    if not m or _NON_VISION_RE.search(m):
        return False
    return bool(_VISION_RE.search(m))


def resolve_llm_vision(settings_snap, default_model, pc_catalog=None):
    """Determine whether the currently configured LLM accepts camera snapshot images."""
    llm = (settings_snap or {}).get("llm") or {}
    override = llm.get("vision", "auto")
    if override == "on":
        return True
    if override == "off":
        return False
    prov = llm.get("provider", "server_default")
    if prov == "server_default":
        return model_supports_vision(default_model)
    model = llm.get("model") or PROVIDER_PRESETS["llm"].get(prov, {}).get("model", "")
    if prov == "pc_local":
        if not pc_catalog or not pc_catalog.get("online"):
            return False
        if pc_catalog.get("bridge_vision_ready") is False:
            return False
        vis_list = pc_catalog.get("llm_vision_models") or ()
        if model in vis_list:
            return True
        return model_supports_vision(model)
    return model_supports_vision(model)


def _check_ip_public(addr):
    if (addr.is_loopback or addr.is_private or addr.is_link_local
            or addr.is_multicast or addr.is_reserved or addr.is_unspecified):
        raise ValueError("blocked_private_host")


def validate_remote_base_url(value):
    """Validate an HTTPS base URL and reject loopback/private/local targets."""
    if type(value) is not str:
        raise ValueError("invalid_base_url")
    url = value.strip().rstrip("/")
    if not url or len(url) > 512 or not url.isascii() or any(ord(c) <= 32 or ord(c) >= 127 for c in url):
        raise ValueError("invalid_base_url")
    parts = urlsplit(url)
    if parts.scheme != "https" or parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("invalid_base_url")
    host = (parts.hostname or "").lower()
    if not host or host in ("localhost",) or host.endswith((".localhost", ".local", ".internal")):
        raise ValueError("blocked_private_host")
    if parts.port is not None and not (1 <= parts.port <= 65535):
        raise ValueError("invalid_base_url")
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        if "." not in host:
            raise ValueError("invalid_base_url")
    else:
        _check_ip_public(ip)
    return url


def _verify_resolved_public(host, port):
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError("host_resolve_failed") from exc
    if not infos:
        raise ValueError("host_resolve_failed")
    for info in infos:
        addr = ipaddress.ip_address(info[4][0])
        _check_ip_public(addr)


def _key_hint(key):
    if not key:
        return ""
    if len(key) <= 4:
        return "••••"
    return "••••" + key[-4:]


def _default_settings():
    return {
        "auto_speak": True,
        "llm": {"provider": "server_default", "base_url": "", "model": "", "vision": "auto", "api_key": ""},
        "tts": {"provider": "server_default", "base_url": "", "model": "", "voice": "", "api_key": ""},
        "asr": {"provider": "pc_local", "base_url": "", "model": "sensevoice-int8", "language": "auto", "api_key": ""},
    }


def _clean_short(value, limit, field, *, allow_empty=True):
    if type(value) is not str:
        raise ValueError(f"invalid_{field}")
    s = value.strip()
    if not allow_empty and not s:
        raise ValueError(f"invalid_{field}")
    if len(s) > limit or any(ord(c) < 32 or ord(c) == 127 for c in s):
        raise ValueError(f"invalid_{field}")
    return s


class LiveSettingsStore:
    """Thread-safe atomic JSON settings store keeping API keys strictly server-side."""

    def __init__(self, path):
        self.path = Path(path)
        self._lock = Lock()
        self._data = _default_settings()
        self._load()

    def _load(self):
        if not self.path.is_file():
            return
        try:
            raw = json.loads(self.path.read_text("utf-8"))
        except (OSError, ValueError):
            return
        if type(raw) is not dict:
            return
        out = _default_settings()
        if type(raw.get("auto_speak")) is bool:
            out["auto_speak"] = raw["auto_speak"]
        for section in ("llm", "tts", "asr"):
            src = raw.get(section)
            if type(src) is not dict:
                continue
            dst = out[section]
            prov = src.get("provider")
            if type(prov) is str and prov in PROVIDER_PRESETS[section]:
                dst["provider"] = prov
            for k in ("base_url", "model", "voice", "language", "vision", "api_key"):
                if k in dst and type(src.get(k)) is str:
                    if k == "vision" and src[k] not in _VALID_VISION_MODES:
                        continue
                    dst[k] = src[k]
        self._data = out

    def _save_locked(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(prefix=".live_settings_", suffix=".tmp", dir=str(self.path.parent))
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fp:
                json.dump(self._data, fp, ensure_ascii=False, indent=2)
                fp.flush()
                os.fsync(fp.fileno())
            if os.name == "posix":
                os.chmod(tmp, 0o600)
            os.replace(tmp, self.path)
            if os.name == "posix":
                os.chmod(self.path, 0o600)
        except Exception:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise

    def get(self):
        with self._lock:
            return {
                "auto_speak": self._data["auto_speak"],
                "llm": dict(self._data["llm"]),
                "tts": dict(self._data["tts"]),
                "asr": dict(self._data["asr"]),
            }

    def public_view(self, pc_catalog=None, *, default_model=""):
        snap = self.get()

        def mask(sec):
            key = sec.pop("api_key", "")
            sec["has_key"] = bool(key)
            sec["key_hint"] = _key_hint(key)
            return sec

        cat = pc_catalog or {"online": False, "node_name": "", "llm_models": [], "llm_vision_models": [], "tts_voices": [], "asr_models": []}
        return {
            "auto_speak": snap["auto_speak"],
            "llm_vision": resolve_llm_vision(snap, default_model, pc_catalog=cat),
            "llm": mask(snap["llm"]),
            "tts": mask(snap["tts"]),
            "asr": mask(snap["asr"]),
            "presets": PROVIDER_PRESETS,
            "pc": cat,
        }

    def update(self, payload):
        if type(payload) is not dict:
            raise ValueError("invalid_settings")
        with self._lock:
            nxt = {
                "auto_speak": self._data["auto_speak"],
                "llm": dict(self._data["llm"]),
                "tts": dict(self._data["tts"]),
                "asr": dict(self._data["asr"]),
            }
            if "auto_speak" in payload:
                if type(payload["auto_speak"]) is not bool:
                    raise ValueError("invalid_auto_speak")
                nxt["auto_speak"] = payload["auto_speak"]
            for section in ("llm", "tts", "asr"):
                if section not in payload:
                    continue
                src = payload[section]
                if type(src) is not dict:
                    raise ValueError(f"invalid_{section}")
                dst = nxt[section]
                preset_map = PROVIDER_PRESETS[section]
                prov = src.get("provider", dst["provider"])
                if type(prov) is not str or prov not in preset_map:
                    raise ValueError(f"invalid_{section}_provider")
                dst["provider"] = prov
                if "base_url" in src:
                    raw_url = _clean_short(src["base_url"], 512, "base_url")
                    if raw_url and prov not in ("server_default", "pc_local"):
                        dst["base_url"] = validate_remote_base_url(raw_url)
                    else:
                        dst["base_url"] = ""
                elif prov in preset_map and preset_map[prov]["base_url"] and not dst["base_url"]:
                    dst["base_url"] = preset_map[prov]["base_url"]
                if "model" in src:
                    dst["model"] = _clean_short(src["model"], 128, "model")
                if section == "tts" and "voice" in src:
                    dst["voice"] = _clean_short(src["voice"], 128, "voice")
                if section == "llm" and "vision" in src:
                    vis = _clean_short(src["vision"], 8, "vision")
                    if vis not in _VALID_VISION_MODES:
                        raise ValueError("invalid_vision")
                    dst["vision"] = vis
                if section == "asr" and "language" in src:
                    lang = _clean_short(src["language"], 16, "language")
                    if lang not in _VALID_LANGS:
                        raise ValueError("invalid_language")
                    dst["language"] = lang
                if src.get("clear_key") is True:
                    dst["api_key"] = ""
                elif "api_key" in src:
                    key_val = src["api_key"]
                    if type(key_val) is not str:
                        raise ValueError("invalid_api_key")
                    key_val = key_val.strip()
                    if key_val:
                        if len(key_val) > 512 or any(ord(c) <= 32 or ord(c) >= 127 for c in key_val):
                            raise ValueError("invalid_api_key")
                        dst["api_key"] = key_val
                # Ensure remote providers requiring a URL have a valid base_url
                if prov not in ("server_default", "pc_local") and not dst["base_url"]:
                    default_url = preset_map[prov]["base_url"]
                    if default_url:
                        dst["base_url"] = default_url
                    else:
                        raise ValueError(f"missing_{section}_base_url")
            self._data = nxt
            self._save_locked()


def _https_request(url, method, headers, body, guard, *, max_bytes=_MAX_RESP_JSON):
    parsed = urlsplit(validate_remote_base_url(url))
    host = parsed.hostname
    port = parsed.port or 443
    path = parsed.path or "/"
    _verify_resolved_public(host, port)
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.load_default_certs()
    conn = HTTPSConnection(host, port, timeout=guard.left(), context=ctx)
    conn.set_debuglevel(0)
    try:
        conn.connect()
        sock = conn.sock
        guard.bind(sock)
        sock.settimeout(guard.left())
        req_headers = dict(headers)
        req_headers.setdefault("Accept-Encoding", "identity")
        req_headers.setdefault("Connection", "close")
        conn.request(method, path, body=body, headers=req_headers)
        with web_cloud_text._open_response(conn, guard) as resp:
            guard.left()
            data = bytearray()
            while len(data) <= max_bytes:
                guard.left()
                chunk = resp.read1(min(16384, max_bytes + 1 - len(data)))
                if not chunk:
                    break
                data.extend(chunk)
            if len(data) > max_bytes:
                raise ValueError("response_too_large")
            return resp.status, resp.getheader("Content-Type") or "", bytes(data)
    finally:
        conn.close()


def _strip_json_fences(text):
    m = _FENCE_RE.match(text or "")
    return m.group(1) if m else text


def pcm16_to_wav(pcm_bytes, rate=16000):
    if type(pcm_bytes) is not bytes or len(pcm_bytes) < 2 or len(pcm_bytes) % 2 or len(pcm_bytes) > MAX_PCM_BYTES:
        raise ValueError("invalid_pcm")
    return web_voice._wav(rate, pcm_bytes)


def call_openai_chat(base_url, model, api_key, messages, cancel_event, *,
                     max_tokens=320, timeout=25.0, image_b64=None, transport=None, include_motion=False):
    """Call an OpenAI-compatible Chat Completions endpoint and return (ja｜zh, face)."""
    from . import web_daily_live as live
    base = validate_remote_base_url(base_url)
    if not model or not api_key:
        raise ValueError("missing_provider_credentials")
    url = base + "/chat/completions"
    msg_list = [dict(m) for m in messages]
    if image_b64 and msg_list and msg_list[-1].get("role") == "user" and isinstance(msg_list[-1].get("content"), str):
        msg_list[-1]["content"] = [
            {"type": "text", "text": msg_list[-1]["content"]},
            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{image_b64}"}},
        ]
    payload = {
        "model": model,
        "stream": False,
        "n": 1,
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
        "messages": msg_list,
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Authorization": "Bearer " + api_key,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    guard = web_cloud_text._Guard(cancel_event, timeout)
    if transport is not None:
        status, ctype, raw = transport(url, "POST", headers, body, guard)
    else:
        status, ctype, raw = _https_request(url, "POST", headers, body, guard, max_bytes=_MAX_RESP_JSON)
    if status != 200:
        raise ValueError(f"upstream_http_{status}")
    doc = json.loads(raw.decode("utf-8"))
    choices = doc.get("choices")
    if type(choices) is not list or not choices:
        raise ValueError("invalid_chat_response")
    content = choices[0].get("message", {}).get("content", "")
    if not isinstance(content, str) or not content.strip():
        raise ValueError("invalid_chat_content")
    cleaned = _strip_json_fences(content)
    pair_obj = json.loads(cleaned)
    ja_raw, zh_raw, face_raw, motion_raw = live._extract_bilingual_fields(pair_obj, include_motion=True)
    face = live_ctx.parse_face(face_raw)
    answer = live._normalize_bilingual(ja_raw, zh_raw)
    return (answer, face, live_ctx.parse_motion(motion_raw)) if include_motion else (answer, face)


def call_openai_tts(base_url, model, voice, api_key, ja, cancel_event, *,
                    timeout=25.0, transport=None):
    """Call an OpenAI-compatible /audio/speech endpoint returning verified WAV bytes."""
    base = validate_remote_base_url(base_url)
    if not model or not voice or not api_key:
        raise ValueError("missing_tts_credentials")
    url = base + "/audio/speech"
    payload = {"model": model, "input": ja, "voice": voice, "response_format": "wav"}
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Authorization": "Bearer " + api_key,
        "Content-Type": "application/json",
        "Accept": "audio/wav, application/octet-stream",
    }
    guard = web_cloud_text._Guard(cancel_event, timeout)
    if transport is not None:
        status, ctype, raw = transport(url, "POST", headers, body, guard)
    else:
        status, ctype, raw = _https_request(url, "POST", headers, body, guard, max_bytes=_MAX_RESP_AUDIO)
    if status != 200:
        raise ValueError(f"upstream_tts_http_{status}")
    return web_voice._checked_wav(raw)


def call_dashscope_custom_tts(model, voice, api_key, ja, cancel_event, *,
                              timeout=25.0, transport=None):
    """Call DashScope Beijing TTS using a user-supplied custom API key."""
    if not api_key:
        raise ValueError("missing_tts_credentials")
    chosen_model = model or "qwen3-tts-flash"
    chosen_voice = voice or ("longanhuan_v3.1" if chosen_model == "qwen-audio-3.1-tts-flash" else "Maia")
    if chosen_model == "qwen-audio-3.1-tts-flash":
        from . import web_qwen_audio31 as audio31
        url = "https://dashscope.aliyuncs.com" + audio31.PATH
        body = json.dumps({
            "model": chosen_model,
            "input": {"text": ja, "voice": chosen_voice, "format": "pcm", "sample_rate": audio31.RATE, "language_hints": ["ja"]},
        }, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        headers = {
            "Authorization": "Bearer " + api_key,
            "Content-Type": "application/json",
            "X-DashScope-SSE": "enable",
            "Accept": "text/event-stream",
        }
        guard = web_cloud_text._Guard(cancel_event, timeout)
        if transport is not None:
            status, ctype, raw = transport(url, "POST", headers, body, guard)
        else:
            status, ctype, raw = _https_request(url, "POST", headers, body, guard, max_bytes=_MAX_RESP_AUDIO)
        return audio31.decode_response(status, ctype, raw, cancelled=cancel_event).wav
    from . import web_dashscope_tts as tts_mod
    url = "https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"
    body = json.dumps({
        "model": chosen_model,
        "input": {"text": ja, "voice": chosen_voice, "language_type": "Japanese"},
    }, ensure_ascii=False).encode("utf-8")
    headers = {
        "Authorization": "Bearer " + api_key,
        "Content-Type": "application/json",
        "X-DashScope-SSE": "enable",
        "Accept": "text/event-stream",
    }
    guard = web_cloud_text._Guard(cancel_event, timeout)
    if transport is not None:
        status, ctype, raw = transport(url, "POST", headers, body, guard)
    else:
        status, ctype, raw = _https_request(url, "POST", headers, body, guard, max_bytes=_MAX_RESP_AUDIO)
    if status != 200:
        raise ValueError(f"upstream_tts_http_{status}")
    return tts_mod._sse_wav(raw)


def _multipart_wav(wav_bytes, model, language="auto"):
    boundary = "----AmadeusASR" + uuid.uuid4().hex
    parts = []

    def add_field(name, val):
        parts.append(
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"{name}\"\r\n\r\n{val}\r\n".encode("utf-8")
        )

    add_field("model", model)
    if language and language != "auto":
        add_field("language", language)
    parts.append(
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"speech.wav\"\r\n"
        f"Content-Type: audio/wav\r\n\r\n".encode("utf-8")
    )
    parts.append(wav_bytes)
    parts.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    return f"multipart/form-data; boundary={boundary}", b"".join(parts)


def call_openai_asr(base_url, model, api_key, pcm_bytes, cancel_event, *,
                    language="auto", timeout=30.0, transport=None):
    """Call an OpenAI/Groq/SiliconFlow Whisper-compatible /audio/transcriptions endpoint."""
    base = validate_remote_base_url(base_url)
    if not model or not api_key:
        raise ValueError("missing_asr_credentials")
    wav_bytes = pcm16_to_wav(pcm_bytes, 16000)
    ctype_hdr, body = _multipart_wav(wav_bytes, model, language)
    url = base + "/audio/transcriptions"
    headers = {
        "Authorization": "Bearer " + api_key,
        "Content-Type": ctype_hdr,
        "Accept": "application/json",
    }
    guard = web_cloud_text._Guard(cancel_event, timeout)
    if transport is not None:
        status, ctype, raw = transport(url, "POST", headers, body, guard)
    else:
        status, ctype, raw = _https_request(url, "POST", headers, body, guard, max_bytes=_MAX_RESP_JSON)
    if status != 200:
        raise ValueError(f"upstream_asr_http_{status}")
    doc = json.loads(raw.decode("utf-8"))
    text = doc.get("text", "")
    if not isinstance(text, str) or not text.strip() or len(text) > 2000:
        raise ValueError("no_usable_transcript")
    return text.strip()


def call_dashscope_asr(base_url, model, api_key, pcm_bytes, cancel_event, *,
                       language="auto", timeout=30.0, transport=None):
    """Call DashScope qwen3-asr-flash via OpenAI-compatible chat/completions input_audio."""
    base = validate_remote_base_url(base_url)
    if not model or not api_key:
        raise ValueError("missing_asr_credentials")
    wav_bytes = pcm16_to_wav(pcm_bytes, 16000)
    data_uri = "data:audio/wav;base64," + b64encode(wav_bytes).decode("ascii")
    payload = {
        "model": model,
        "stream": False,
        "messages": [{
            "role": "user",
            "content": [{"type": "input_audio", "input_audio": {"data": data_uri}}],
        }],
    }
    if language and language != "auto":
        payload["asr_options"] = {"language": language}
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    url = base + "/chat/completions"
    headers = {
        "Authorization": "Bearer " + api_key,
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    guard = web_cloud_text._Guard(cancel_event, timeout)
    if transport is not None:
        status, ctype, raw = transport(url, "POST", headers, body, guard)
    else:
        status, ctype, raw = _https_request(url, "POST", headers, body, guard, max_bytes=_MAX_RESP_JSON)
    if status != 200:
        raise ValueError(f"upstream_asr_http_{status}")
    doc = json.loads(raw.decode("utf-8"))
    choices = doc.get("choices")
    if type(choices) is not list or not choices:
        raise ValueError("invalid_asr_response")
    text = choices[0].get("message", {}).get("content", "")
    if not isinstance(text, str) or not text.strip() or len(text) > 2000:
        raise ValueError("no_usable_transcript")
    return text.strip()

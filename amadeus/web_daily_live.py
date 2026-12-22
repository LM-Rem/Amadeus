"""Single-user live Beijing Bailian entry without local call-count caps or soft-ledger holds.

Keeps loopback-only binding, login auth, __Host- cookie, CSRF, pinned workspace IP egress,
and explicit per-turn / per-segment user confirmation. Spending is managed by the owner
in the Bailian console budget settings.
"""
from base64 import b64encode
from contextlib import ExitStack, contextmanager
from hashlib import sha256
from http.client import HTTPSConnection
import json
import os
from pathlib import Path
import re
import sqlite3
import ssl
import sys
import time
import zlib

from . import (
    web,
    web_cloud_text,
    web_current_speech as current,
    web_provider_profile85 as profile,
    web_provider_service as gate,
    web_unified as unified,
    web_voice,
)
from .web_cloud_budget import RequestBudget
from .web_dashscope_text import DashScopeTextBackend
from .web_dashscope_tts import DashScopeTTSBackend

PORT = 18779
_MAX_TEXT_BATCH = 1000
_MAX_TTS_BATCH = 100
_ROUTE_OLD = "本机模拟音，不向任何供应商发送。".encode("utf-8")
_ROUTE_NEW = "北京百炼 · qwen3-tts-flash · Maia 日语（自控预算，无本地次数门禁）。".encode("utf-8")
_CONSENT_OLD = "仅同意这段显示的日语原文，本次占用一次语音请求".encode("utf-8")
_CONSENT_NEW = "同意仅将此段日语发送给北京百炼（Maia），无本地次数上限。".encode("utf-8")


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


def _flatten_sentence(s, comma, max_len):
    s = s.strip()
    # Replace internal sentence-ending punctuation so web_voice._groups sees 1 coherent segment.
    inner = re.sub(r"[。！？!?]+", comma, s).rstrip(comma + " 、，")
    if len(inner) >= max_len:
        inner = inner[:max_len - 1].rstrip(comma + " 、，")
    return (inner + "。") if inner else ""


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
    # Try aligning sentence groups by merging trailing segments on the longer side.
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
    # Fallback: collapse into a single aligned bilingual segment within MAX_PART_CHARS.
    ja_one = _flatten_sentence(ja, "、", web_voice.MAX_PART_CHARS)
    zh_one = _flatten_sentence(zh, "，", web_voice.MAX_PART_CHARS)
    candidate = f"{ja_one}｜{zh_one}"
    web_voice.prepare(candidate)
    return candidate


class _LiveText(DashScopeTextBackend):
    """Beijing qwen-flash backend with per-process cap refreshed and sanitized error logging."""

    def __init__(self, p, api_key, *, transport=None):
        self.profile = p
        super().__init__(
            endpoint="https://" + p.host + "/compatible-mode/v1/chat/completions",
            model="qwen-flash",
            api_key=api_key,
            enabled=True,
            max_requests=_MAX_TEXT_BATCH,
            max_tokens=256,
            timeout=20.0,
            transport=transport if transport is not None else self._logged_post,
        )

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

    def _answer(self, raw):
        try:
            if type(raw) is not bytes or not 0 < len(raw) <= web_cloud_text._LIMIT:
                raise ValueError("bad_size")
            doc = json.loads(raw.decode("utf-8"))
            if (type(doc) is not dict or "error" in doc or doc.get("model") != self._model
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
            if not isinstance(content, str) or self._token in content:
                raise ValueError("bad_content")
            pair_obj = json.loads(content)
            if type(pair_obj) is not dict or not isinstance(pair_obj.get("ja"), str) or not isinstance(pair_obj.get("zh"), str):
                raise ValueError("bad_bilingual_json")
            return _normalize_bilingual(pair_obj["ja"], pair_obj["zh"])
        except Exception as exc:
            summary = "invalid"
            try:
                doc = json.loads(raw.decode("utf-8"))
                ch = doc.get("choices", [{}])[0] if isinstance(doc.get("choices"), list) and doc.get("choices") else {}
                summary = (
                    f"has_err={'error' in doc} model_match={doc.get('model') == self._model} "
                    f"finish={ch.get('finish_reason')} pair_err={type(exc).__name__}"
                )
            except Exception:
                pass
            print(f"live_text_parse_error type={type(exc).__name__} {summary}", file=sys.stderr, flush=True)
            raise

    def generate(self, model, prompt, cancel_event):
        with self._slot:
            self._left = _MAX_TEXT_BATCH
        return super().generate(model, prompt, cancel_event)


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


def _read_workspace_policy(creds):
    """Validate workspace and approvedIPv4 from provider-policy.json without enforcing soft caps."""
    cfg = json.loads(gate.credential(creds, "provider-policy.json", 2048), object_pairs_hook=gate.unique)
    if type(cfg) is not dict:
        profile.denied()
    workspace = cfg.get("workspace")
    addr = cfg.get("approvedIPv4")
    if (type(workspace) is not str or not 1 <= len(workspace) <= 63
            or not profile.WORKSPACE.fullmatch(workspace)):
        profile.denied()
    ip_text = profile._ip(addr)
    from datetime import date
    return profile.Profile("soft-text-tts", workspace, ip_text, 500, date(2099, 12, 31))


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


_MAX_AVATAR_BYTES = 12 * 1024 * 1024


def _label_handler(base_cls, *, avatar_pack=None):
    ui_root = _live_ui_root()
    static_map = {
        "/": ("index.html", "text/html; charset=utf-8"),
        "/live.css": ("live.css", "text/css; charset=utf-8"),
        "/live.js": ("live.js", "text/javascript; charset=utf-8"),
    }

    class _LiveHandler(base_cls):
        def _headers_ok(self):
            if self.path in ("/live.css", "/live.js", "/live-stage-frame", "/api/live-avatar-pack"):
                web._Handler._headers_ok(self)
                if (self.command != "GET" or self.client_address[0] != "127.0.0.1"
                        or self.server.server_address[0] != "127.0.0.1"
                        or any(h.lower() == "forwarded" or h.lower().startswith("x-forwarded-") for h in self.headers)):
                    raise web._Problem(404, "not_found")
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
                if avatar_pack is not None and avatar_pack.is_file() and not avatar_pack.is_symlink():
                    st = avatar_pack.stat()
                    if 0 < st.st_size <= _MAX_AVATAR_BYTES:
                        return self._reply(200, avatar_pack.read_bytes(), "application/octet-stream")
                return self._json(404, {"error": "avatar_pack_not_found"})
            return super()._get()

        def send_header(self, name, value):
            if getattr(self, "_frame_policy", None):
                if name.lower() == "content-security-policy":
                    value = self._frame_policy
                elif name.lower() == "x-frame-options":
                    value = "SAMEORIGIN"
            elif getattr(self, "path", None) == "/" and name.lower() == "content-security-policy" and "frame-src" not in value:
                value += "; frame-src 'self'"
            super().send_header(name, value)

        def _reply(self, status, body, kind, **kwargs):
            if status == 200 and self.path == "/current76.js" and "javascript" in kind:
                body = body.replace(_ROUTE_OLD, _ROUTE_NEW).replace(_CONSENT_OLD, _CONSENT_NEW)
            if status == 200 and self.path == "/current76" and kind.startswith("text/html"):
                mark = b"</h1>"
                if body.count(mark) == 1:
                    note = (
                        '<p id="live-note">北京百炼实时模式：qwen-flash + qwen3-tts-flash（Maia）。'
                        '已按用户设置取消本地次数门禁，费用由百炼控制台预算控制。</p>'
                    ).encode("utf-8")
                    body = body.replace(mark, mark + note)
            return super()._reply(status, body, kind, **kwargs)

    return _LiveHandler


@contextmanager
def open_live_service(statedir, credentialdir, *, port=PORT, text_transport=None, speech_transport=None,
                      verify_dns=True, local_avatar=False):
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
        if verify_dns:
            profile.verify_resolver(p)
        password = gate.secret(creds, "password")
        key = gate.secret(creds, "dashscope.key")
        if key == password:
            profile.denied()
        for name in ("cert.pem", "key.pem"):
            gate.file_info(creds / name, credential=True)
        text = _LiveText(p, key, transport=text_transport)
        speech = _LiveSpeech(p, key, transport=speech_transport)
        with ExitStack() as stack:
            pair = gate._Pair(state / gate.FILES[0], "cloud")
            stack.callback(pair.stop)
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

"""Single-owner QQ Bot v2 C2C transport. Construction does not read credentials or connect.

Request injection: (method, relative_path, headers, json_body) -> (status, headers, dict).
Inbound data is untrusted; no URL from a message is followed. Receipts never include
headers, tokens, the user's text, or a provider error body. No implicit POST retry.
"""
from __future__ import annotations

import base64
from collections import OrderedDict
from dataclasses import dataclass, field
from datetime import datetime
import http.client
import json
import math
import re
from threading import RLock
from time import monotonic
from urllib.parse import urlsplit


def _opaque(value, limit):
    return isinstance(value, str) and 0 < len(value) <= limit and value.isascii() and all(32 < ord(c) < 127 for c in value)


def _text(value, limit):
    if not isinstance(value, str) or len(value) > limit or not value.strip():
        return False
    try:
        value.encode("utf-8")
    except UnicodeError:
        return False
    return not any(ord(c) < 32 and c not in "\t\r\n" for c in value)


@dataclass(frozen=True, repr=False)
class QQInbound:
    message_id: str
    sender_id: str
    text: str
    timestamp: str
    attachments: tuple = ()


@dataclass(frozen=True)
class QQReceipt:
    ok: bool
    status: str
    message_id: str = field(default="", repr=False)
    retry_after: int = 0
    file_info: str = field(default="", repr=False)


class _Halt(Exception):
    def __init__(self, status, retry_after=0):
        super().__init__(status)
        self.receipt = QQReceipt(False, status, retry_after=retry_after)


def _request(method, path, headers, body):
    # Fixed origin, verified system CA, no redirects / proxies, no provided URLs.
    conn = http.client.HTTPSConnection("api.bot.qq.com", timeout=12)
    try:
        raw = None if body is None else json.dumps(body, ensure_ascii=False).encode("utf8")
        conn.request(method, path, raw, headers)
        r = conn.getresponse()
        payload = r.read(262145)
        try:
            obj = json.loads(payload) if len(payload) <= 262144 else None
        except (ValueError, UnicodeError, RecursionError):
            obj = None
        return r.status, dict(r.getheaders()), obj
    finally:
        conn.close()


class QQTransport:
    def __init__(self, *, owner_openid, app_id, secret_source, request=None,
                 clock=monotonic, live=False, allow_proactive=False):
        for val in (owner_openid, app_id):
            if not isinstance(val, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", val):
                raise ValueError("invalid_bot_or_owner")
        if not callable(secret_source):
            raise ValueError("invalid_secret_source")
        self.owner_openid = owner_openid
        self.app_id = app_id
        self.secret_source = secret_source
        self.clock = clock
        self.live = live is True
        self.allow_proactive = allow_proactive is True
        self._request = request if request is not None else (_request if self.live else None)
        self._lock = RLock()
        self._seen = OrderedDict()
        self._token = ""
        self._expires = self._cooldown = 0.0

    def accept(self, event):
        if (not isinstance(event, dict) or type(event.get("op")) is not int or
                event["op"] != 0 or event.get("t") != "C2C_MESSAGE_CREATE"):
            return None
        d = event.get("d")
        if not isinstance(d, dict) or any(k in d for k in ("group_openid", "group_id", "guild_id", "channel_id")):
            return None
        author = d.get("author")
        if not isinstance(author, dict) or author.get("bot") or author.get("user_openid") != self.owner_openid:
            return None
        mid, text, ts = d.get("id"), d.get("content", ""), d.get("timestamp")
        if not _opaque(mid, 512) or not isinstance(ts, str) or len(ts) > 64:
            return None
        try:
            if not datetime.fromisoformat(ts.replace("Z", "+00:00")).tzinfo:
                return None
        except ValueError:
            return None
        # Pass only media type metadata, never a remotely supplied URL/filename.
        raw = d.get("attachments") or []
        if not isinstance(raw, list) or len(raw) > 8:
            return None
        types = tuple(a["content_type"] for a in raw if isinstance(a, dict)
                      and isinstance(a.get("content_type"), str)
                      and re.fullmatch(r"[a-zA-Z0-9.+-]{1,32}/[a-zA-Z0-9.+-]{1,32}", a["content_type"]))
        if not (_text(text, 8192) or (types and text == "")):
            return None
        with self._lock:
            if mid in self._seen:
                return None
            self._seen[mid] = True
            if len(self._seen) > 2048:
                self._seen.popitem(last=False)
        return QQInbound(mid, self.owner_openid, text, ts, types)

    def _unaccept(self, mid):
        with self._lock:
            self._seen.pop(mid, None)

    def _call(self, method, path, body=None, token=None, *, uncertain=False):
        if self._request is None:
            raise _Halt("disabled")
        delay = self._cooldown - self.clock()
        if delay > 0:
            raise _Halt("rate_limited", math.ceil(delay))
        headers = {"Content-Type": "application/json", "User-Agent": "Amadeus-QQ/1"}
        if token:
            headers.update({"Authorization": "QQBot " + token, "X-Union-Appid": self.app_id})
        try:
            status, hdrs, obj = self._request(method, path, headers, body)
        except Exception:
            raise _Halt("unknown" if uncertain else "unavailable") from None
        if status == 429:
            try:
                value = next((v for k, v in hdrs.items() if k.lower() == "retry-after"), 60)
                delay = max(1, math.ceil(float(value)))
            except (ValueError, TypeError, OverflowError, AttributeError):
                delay = 60
            self._cooldown = self.clock() + delay
            raise _Halt("rate_limited", delay)
        if status in (401, 403):
            self._token = ""
            raise _Halt("auth_denied")
        if not isinstance(status, int) or status >= 500 or status in (408, 202):
            raise _Halt("unknown" if uncertain else "unavailable")
        if not 200 <= status < 300:
            raise _Halt("rejected")
        if not isinstance(obj, dict):
            raise _Halt("unknown" if uncertain else "invalid_response")
        if obj.get("code") not in (None, 0, "0"):
            raise _Halt("rejected")
        return obj

    def _access(self):
        if self._request is None:
            raise _Halt("disabled")
        with self._lock:
            if self._token and self.clock() < self._expires:
                return self._token
            try:
                secret = self.secret_source()
            except Exception:
                raise _Halt("credential_unavailable") from None
            if not _opaque(secret, 4096):
                raise _Halt("credential_unavailable")
            data = self._call("POST", "/app/getAppAccessToken",
                              {"appId": self.app_id, "clientSecret": secret})
            token = data.get("access_token")
            try:
                ttl = int(data.get("expires_in", 0))
            except (TypeError, ValueError, OverflowError):
                ttl = 0
            if not _opaque(token, 8192) or not 1 <= ttl <= 31 * 86400:
                raise _Halt("invalid_token_response")
            self._token = token
            self._expires = self.clock() + ttl - min(ttl / 4, 300)
            return token

    def send(self, target_id, *, reply_to=None, kind="text", content, msg_seq=1):
        if target_id != self.owner_openid:
            return QQReceipt(False, "target_denied")
        if reply_to is None and not self.allow_proactive:
            return QQReceipt(False, "proactive_disabled")
        if reply_to is not None and not _opaque(reply_to, 512):
            return QQReceipt(False, "invalid_reply")
        if type(msg_seq) is not int or not 1 <= msg_seq <= 65535:
            return QQReceipt(False, "invalid_sequence")
        if kind == "text" and _text(content, 4096):
            body = {"msg_type": 0, "content": content}
        elif kind in ("image", "voice") and _opaque(content, 8192):
            # Official C2C media compatibility: nonempty placeholder content.
            body = {"msg_type": 7, "content": " ", "media": {"file_info": content}}
        else:
            return QQReceipt(False, "invalid_content")
        body["msg_seq"] = msg_seq
        if reply_to is not None:
            body["msg_id"] = reply_to
        try:
            obj = self._call("POST", f"/v2/users/{self.owner_openid}/messages", body,
                             self._access(), uncertain=True)
            return QQReceipt(True, "sent", obj["id"]) if _opaque(obj.get("id"), 512) else QQReceipt(False, "unknown")
        except _Halt as e:
            return e.receipt

    def upload(self, target_id, *, kind, data):
        if target_id != self.owner_openid:
            return QQReceipt(False, "target_denied")
        if kind not in ("image", "voice") or not isinstance(data, bytes) or not 0 < len(data) <= 4 * 1024 * 1024:
            return QQReceipt(False, "invalid_media")
        try:
            token = self._access()
            body = {"file_type": 1 if kind == "image" else 3, "srv_send_msg": False,
                    "file_data": base64.b64encode(data).decode("ascii")}
            obj = self._call("POST", f"/v2/users/{self.owner_openid}/files", body, token)
            info = obj.get("file_info")
            return QQReceipt(True, "uploaded", file_info=info) if _opaque(info, 8192) else QQReceipt(False, "invalid_response")
        except _Halt as e:
            return e.receipt

    def _gateway(self):
        token = self._access()
        data = self._call("GET", "/gateway", token=token)
        url = data.get("url")
        if not _opaque(url, 2048):
            raise _Halt("invalid_gateway")
        try:
            p = urlsplit(url)
            if (p.scheme != "wss" or p.hostname not in {"api.bot.qq.com", "api.sgroup.qq.com"} or
                    p.username is not None or p.password is not None or p.port not in (None, 443) or p.fragment):
                raise _Halt("invalid_gateway")
        except ValueError:
            raise _Halt("invalid_gateway") from None
        return url, token


class _Closed(Exception):
    def __init__(self, code):
        self.code = code


class _WebSocket:
    """Optional websocket-client >=1.8. Never install software or accept a redirect."""
    def __init__(self, url):
        try:
            import websocket
        except ImportError:
            raise _Halt("websocket_dependency_missing") from None
        if websocket.isEnabledForTrace():
            raise _Halt("websocket_trace_enabled")  # Debug wire dumps would reveal identify tokens.
        self.mod = websocket
        self.sock = websocket.create_connection(url, timeout=10, redirect_limit=0,
                                                suppress_origin=True, http_no_proxy=["*"])
        if self.sock.getstatus() != 101:
            self.close()
            raise _Halt("handshake_rejected")

    def read(self, timeout):
        self.sock.settimeout(timeout)
        try:
            op, data = self.sock.recv_data(control_frame=True)
        except self.mod.WebSocketTimeoutException:
            return None
        if op == self.mod.ABNF.OPCODE_CLOSE:
            raise _Closed(int.from_bytes(data[:2], "big") if len(data) >= 2 else 1000)
        if op in (self.mod.ABNF.OPCODE_PONG, self.mod.ABNF.OPCODE_PING):
            return None
        if op != self.mod.ABNF.OPCODE_TEXT or len(data) > 262144:
            raise _Closed(1002)
        obj = json.loads(data)
        if not isinstance(obj, dict):
            raise _Closed(1002)
        return obj

    def write(self, frame):
        self.sock.send(json.dumps(frame, ensure_ascii=True))

    def close(self):
        self.sock.close(timeout=1)


class QQGateway:
    """Callback must durably accept the envelope promptly; do not block on inference.

    Inject connect(url) -> socket exposing read(timeout)->dict|None, write(dict),
    close(). None = timeout; resume state is process-local, never stored in logs.
    """
    def __init__(self, transport, *, connect=None, status_observer=None):
        self.transport = transport
        self.connect = connect if connect is not None else (_WebSocket if transport.live else None)
        self._session = ""
        self._seq = None
        self._ready_since = None
        self._heartbeat_seen=False
        self.status_observer = status_observer

    def _notify(self, stage):
        # Only bounded lifecycle labels, never credentials, frame bodies or IDs.
        if self.status_observer is not None:
            try:self.status_observer(stage)
            except Exception:pass

    def _pump(self, sock, token, callback, stop):
        clock = self.transport.clock
        deadline = clock() + 15
        next_beat = math.inf
        interval = 0
        waiting = ready = False
        while not stop.is_set():
            now = clock()
            if not ready and now >= deadline:
                raise _Closed(1006)
            if now >= next_beat:
                if waiting:
                    raise _Closed(1006)
                sock.write({"op": 1, "d": self._seq})
                waiting = True
                next_beat = now + interval
            end = min(next_beat, math.inf if ready else deadline)
            frame = sock.read(max(0.01, min(1.0, end - clock())))
            if frame is None:
                continue
            if not isinstance(frame, dict) or type(frame.get("op")) is not int:
                raise _Closed(1002)
            op, d = frame["op"], frame.get("d")
            if op == 10:
                millis = d.get("heartbeat_interval") if isinstance(d, dict) else None
                if interval or type(millis) is not int or not 1000 <= millis <= 300000:
                    raise _Closed(1002)
                interval = millis / 1000
                next_beat = clock() + interval
                if self._session and self._seq is not None:
                    sock.write({"op": 6, "d": {"token": "QQBot " + token, "session_id": self._session,
                                              "seq": self._seq}})
                else:
                    sock.write({"op": 2, "d": {"token": "QQBot " + token, "intents": 1 << 25, "shard": [0, 1]}})
            elif op == 7:
                raise _Closed(1006)
            elif op == 9:
                if d is not True:
                    self._session, self._seq = "", None
                raise _Closed(1006)
            elif not interval:
                raise _Closed(1002)
            elif op == 11:
                if ready and waiting:self._heartbeat_seen=True
                waiting = False
            elif op == 1:
                sock.write({"op": 1, "d": self._seq})
                waiting = True
            elif op == 0:
                seq, name = frame.get("s"), frame.get("t")
                if type(seq) is not int or seq < 0:
                    raise _Closed(1002)
                if name == "READY":
                    sid = d.get("session_id") if isinstance(d, dict) else None
                    if ready or not _opaque(sid, 512):
                        raise _Closed(1002)
                    self._session, ready = sid, True
                    self._ready_since=clock();self._notify("ready")
                elif name == "RESUMED" and self._session:
                    ready = True
                    self._ready_since=clock();self._notify("ready")
                elif not (ready or self._session):
                    raise _Closed(1002)
                elif self._seq is not None and seq <= self._seq:
                    continue
                else:
                    item = self.transport.accept(frame)
                    if item:
                        try:
                            callback(item)
                        except Exception:
                            self.transport._unaccept(item.message_id)
                            raise _Closed(1006) from None
                if self._seq is None or self._seq < seq or name == "READY":
                    self._seq = seq

    def run(self, on_message, stop_event, *, max_reconnects=5):
        if not self.connect or self.transport._request is None:
            return "disabled"
        if not callable(on_message) or type(max_reconnects) is not int or not 0 <= max_reconnects <= 100:
            return "invalid_runner"
        # Bound consecutive failures. A connection that was truly READY for at
        # least a minute resets the failure streak; rapid flapping does not.
        attempt=0
        while attempt<=max_reconnects:
            if stop_event.is_set():
                return "stopped"
            sock = None
            minimum_delay=0
            self._ready_since=None
            self._heartbeat_seen=False
            self._notify("connecting")
            try:
                url, token = self.transport._gateway()
                sock = self.connect(url)
                self._pump(sock, token, on_message, stop_event)
                return "stopped"
            except _Closed as e:
                if e.code in (4914, 4915):
                    return "gateway_forbidden"
                if e.code in (4004, 4006, 4007, 4009) or 4900 <= e.code <= 4913:
                    self._session, self._seq = "", None
                    self.transport._token = ""
                if e.code == 4008:
                    minimum_delay = 60
            except _Halt as e:
                if e.receipt.status not in ("rate_limited", "unavailable"):
                    return e.receipt.status
                minimum_delay = max(minimum_delay, e.receipt.retry_after)
            except (OSError, ValueError, RuntimeError, EOFError):
                pass
            except Exception:
                # Socket libraries have their own transport exceptions. Never
                # leak URLs/headers/error bodies and never retry application POSTs.
                pass
            finally:
                if sock is not None:
                    try:
                        sock.close()
                    except Exception:
                        pass
            if self._heartbeat_seen and self._ready_since is not None and self.transport.clock()-self._ready_since>=60:
                attempt=0
            if attempt>=max_reconnects:break
            self._notify("reconnecting")
            delay=max(min(2 ** min(attempt,5),30),minimum_delay)
            # A very long Retry-After remains cached; wait without hitting QQ.
            if stop_event.wait(min(delay,86400)):return "stopped"
            attempt+=1
        return "reconnect_exhausted"

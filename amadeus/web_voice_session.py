"""Session-bound Web playback. State and audio stay in this process."""
from dataclasses import dataclass
from pathlib import Path
import secrets
import sqlite3
import time
from urllib.parse import quote
from .web_voice_handoff import VoiceHandoff


class VoiceProblem(ValueError):
    def __init__(self, status, code):
        self.status, self.code = status, code


def assets(web_root):
    """Build a fixed lookup from verified local material, not browser paths."""
    from . import avatar

    result = {}
    root = Path(web_root).parent.parent
    html = ("text/html; charset=utf-8", "avatar.html")
    pages = {"": html, "avatar.js": ("text/javascript; charset=utf-8", "avatar.js"),
             "avatar.css": ("text/css; charset=utf-8", "avatar.css"),
             "runtime-config.js": ("text/javascript; charset=utf-8", "../live2d/runtime-config.js")}
    try:
        for name, (kind, relative) in pages.items():
            path = (web_root / relative).resolve(strict=True)
            if path not in (web_root / relative, web_root.parent / "live2d" / "runtime-config.js"):
                return {}
            with path.open("rb") as src:
                raw = src.read(256 * 1024 + 1)
            if not raw or len(raw) > 256 * 1024:
                return {}
            result[name] = kind, raw
        files = root / "assets" / "live2d"
        read = avatar._verified_source_asset
        for name, digest in avatar.RUNTIME.items():
            result["vendor/" + name] = ("text/javascript; charset=utf-8", read(files / "runtime" / name, digest))
        for name, digest in avatar.AI_POET.items():
            raw = read(files / avatar.AI_POET_DIRECTORY / name, digest)
            suffix = Path(name).suffix
            kind = avatar.MIME[suffix]
            key = "model.model3.json" if name == avatar.AI_POET_ENTRY else quote(name)
            result["model/" + key] = kind, raw
    except (OSError, RuntimeError, ValueError):
        return {}
    return result


@dataclass
class _Playback:
    ticket: str
    owner: str
    message: str
    accepted_text: str
    player: object
    next_index: int
    delivered: bool
    expires: float


class VoiceSessions:
    """HTTP mutations are serialized by the parent browser-session gate."""
    LEASE = 30
    def __init__(self, server, mode, avatar_enabled, root, *, handoff_enabled=False, backend_override=None):
        from . import web_voice
        self.server = server
        self.voice = web_voice
        self.mode = mode
        self.backend = (web_voice.MockVoiceBackend() if mode == "mock" else
                        web_voice.F1VoiceBackend() if mode == "f1" else
                        backend_override if mode == "api" else None)
        self.media = assets(root) if avatar_enabled else {}
        self.current = None
        self.completed = None
        self.handoff = VoiceHandoff() if handoff_enabled else None
        self.claimed = None  # only the requester, existing ticket and initial cursor (not text/audio)

    def available(self):
        try:
            return self.backend is not None and self.backend.available()
        except (OSError, RuntimeError, ValueError):
            return False

    def public(self):
        # Do not hide the last pre-paid segment while the current ticket is draining.
        available = self.available() or (self.mode == "api" and self.current is not None)
        return {"backend": self.mode if available else "off",
                "node": self.server.node, "avatar": bool(self.media),
                **({"handoff": True} if available and self.handoff is not None else {})}

    def _text(self, message):
        snapshot = self.server.replica.state() if self.server.replica is not None else self.server.store.state()
        for row in snapshot["messages"]:
            if row["id"] == message and row["role"] == "assistant":
                return row["text"]
        raise VoiceProblem(404, "voice_message_not_found")

    def stop(self):
        if self.handoff is not None:
            self.handoff.clear()
        self.claimed = None
        if self.current is not None:
            self.current.player.stop()
            self.current = None

    def sweep(self, *, check_text=False):
        now = time.monotonic()
        alive = {s.id for s in self.server.sessions.values()}
        current = self.current
        if self.handoff is not None and self.handoff.sweep(current, alive):
            self.stop()
            current = None
        if current is not None:
            if current.owner not in alive or now >= current.expires:
                self.stop()
            elif check_text:
                try:
                    if self._text(current.message) != current.accepted_text:
                        self.stop()
                except (OSError, ValueError, sqlite3.Error):
                    self.stop()
        if self.completed and (self.completed[1] not in alive or now >= self.completed[3]):
            self.completed = None

    def _recheck(self, current, *, hidden=False):
        try:
            eligible = self._text(current.message) == current.accepted_text
        except (OSError, ValueError, sqlite3.Error):
            self.stop()
            if hidden:
                raise VoiceProblem(404, "voice_handoff_not_found") from None
            raise
        if not eligible:
            self.stop()
            raise VoiceProblem(404, "voice_handoff_not_found" if hidden else "voice_message_not_found")

    def _handoff(self, action, data, owner):
        from .web_store import _uuid
        current = self.current
        swap = self.handoff
        try:
            if action == "voice/handoff":
                if set(data) != {"message_id"}:
                    raise ValueError("invalid_payload")
                message = _uuid(data["message_id"], "invalid_message_id")
                handle = swap.request(current, owner, message)
                self._recheck(current, hidden=True)
                return {"request": handle}
            if set(data) != {"request"}:
                raise ValueError("invalid_payload")
            handle = data["request"]
            if action == "voice/handoff/cancel":
                if self.claimed and (handle, owner) == self.claimed[:2]:
                    self.stop()  # claimant cancelled after server granted but before receipt arrived
                elif swap.cancel(owner, handle):
                    self.stop()
                return {"ok": True}
            if self.claimed and (handle, owner) == self.claimed[:2]:
                self._recheck(current, hidden=True)
                return {"status": "ready", "ticket": current.ticket,
                        "part_count": current.player.part_count, "index": current.next_index}
            index = swap.claim(current, owner, handle)
            if index is None:
                return {"status": "waiting"}
            self._recheck(current, hidden=True)
            # Claim, cursor and replacement authority are atomic under the HTTP gate.
            current.owner, current.ticket = owner, secrets.token_urlsafe(32)
            current.delivered = False
            current.expires = time.monotonic() + self.LEASE
            self.claimed = (handle, owner)
            return {"status": "ready", "ticket": current.ticket,
                    "part_count": current.player.part_count, "index": index}
        except VoiceProblem:
            raise
        except ValueError as error:
            code = error.args[0] if error.args else ""
            if code in ("voice_handoff_busy", "voice_handoff_unavailable"):
                raise VoiceProblem(409, code) from None
            if code == "voice_handoff_not_found":
                raise VoiceProblem(404, code) from None
            raise

    def handle(self, action, data, owner):
        from .web_store import _uuid
        self.sweep()
        swap = self.handoff
        if action in {"voice/handoff", "voice/claim", "voice/handoff/cancel"}:
            return self._handoff(action, data, owner)
        if action == "voice/start":
            if set(data) != {"message_id"}:
                raise ValueError("invalid_payload")
            message = _uuid(data["message_id"], "invalid_message_id")
            if not self.available():
                raise VoiceProblem(409, "voice_unavailable")
            if self.current is not None and (self.current.owner != owner or
                                            (swap is not None and swap.frozen(self.current))):
                raise VoiceProblem(409, "voice_busy")
            accepted = self._text(message)
            # Prepare validates bilingual eligibility; an invalid request does not
            # interrupt the same owner's playback or synthesize arbitrary text.
            parts = self.voice.prepare(accepted)
            self.stop()
            player = self.voice.VoiceTicket(self.backend, parts)
            player.start()
            handle = secrets.token_urlsafe(32)
            self.current = _Playback(handle, owner, message, accepted, player, 0, False,
                                     time.monotonic() + self.LEASE)
            return {"ticket": handle, "part_count": player.part_count}
        expected = {"ticket"} if action in ("voice/stop", "voice/lease") else {"ticket", "index"}
        confirming = action == "voice/stop" and set(data) == {"ticket", "handoff"} and data["handoff"] is True
        if set(data) != expected and not (confirming and swap is not None):
            raise ValueError("invalid_payload")
        ticket = data.get("ticket")
        if type(ticket) is not str or len(ticket) != 43 or not ticket.isascii():
            raise VoiceProblem(404, "voice_ticket_not_found")
        index = data.get("index")
        if action not in ("voice/stop", "voice/lease") and (type(index) is not int or not 0 <= index <= 100):
            raise ValueError("invalid_voice_index")
        current = self.current
        if (current is None or current.owner != owner or ticket != current.ticket or
                (swap is not None and swap.frozen(current) and action != "voice/stop")):
            if self.completed and (ticket, owner) == self.completed[:2]:
                final = self.completed[2]
                if action == "voice/next" and index == final:
                    return {"status": "done"}
                if action == "voice/ack" and index == final - 1:
                    return {"ok": True}
                if action == "voice/stop" and not confirming:
                    self.completed = None
                    return {"ok": True}
            raise VoiceProblem(404, "voice_ticket_not_found")
        if action == "voice/stop":
            if confirming:
                self._recheck(current)
                if swap.stopped(current, owner, ticket):
                    self.claimed = None
                    return {"ok": True}
                self.stop()
                raise VoiceProblem(409, "voice_handoff_unavailable")
            self.stop()
            return {"ok": True}
        self._recheck(current)
        if action == "voice/lease":
            stop = swap.stop_requested(current, owner, ticket)
            if not stop:
                current.expires = time.monotonic() + self.LEASE
            return {"stop": stop}
        if action == "voice/next" and swap is not None and swap.observed(current):
            raise VoiceProblem(409, "voice_handoff_stop")
        if action == "voice/ack" and index == current.next_index - 1:
            return {"ok": True}
        if index != current.next_index or (action == "voice/ack" and not current.delivered):
            raise VoiceProblem(409, "invalid_voice_index")
        try:
            if action == "voice/next":
                result = current.player.next(index)
                if result["status"] == "ready":
                    current.delivered = True
                    self.claimed = None
            else:
                current.player.ack(index)
                current.next_index += 1
                current.delivered = False
                result = {"ok": True}
        except ValueError as error:
            self.stop()
            code = error.args[0] if error.args else ""
            raise VoiceProblem(409, code if code in ("voice_unavailable", "voice_failed",
                                   "voice_cancelled", "voice_busy", "invalid_voice_index") else "voice_failed") from None
        current.expires = time.monotonic() + self.LEASE
        if current.next_index == current.player.part_count:
            self.completed = (ticket, owner, current.next_index, current.expires)
            self.stop()
        return result

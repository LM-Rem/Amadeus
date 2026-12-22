"""Same-node browser voice handoff, under the caller's existing session lock.

This transient ledger never owns the player. Only a stop receipt for this
lease can freeze the drain boundary. On claim the caller must replace the
ticket and owner atomically while retaining the same player and position.
"""
from dataclasses import dataclass
from math import isfinite
import re
import secrets
from time import monotonic


_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}\Z")


@dataclass
class _Request:
    key: str
    source: object
    owner: str
    ticket: str
    requester: str
    message: str
    text: str
    player: object
    floor: int
    expires: float
    observed: bool = False
    boundary: int | None = None


class VoiceHandoff:
    """One short-lived request, bound to one source playback and one requester.

    VoiceSessions calls under its lock and checks current/history/auth itself.
    In particular it calls sweep before any transition; a True sweep/cancel
    means stop the original player, not put it back into playback.
    """
    def __init__(self, *, ttl=10., clock=monotonic):
        if type(ttl) not in (int, float) or not isfinite(ttl) or not 0 < ttl <= 60:
            raise ValueError("invalid_voice_handoff_config")
        self.ttl, self.clock = ttl, clock
        self._request = None

    @staticmethod
    def _position(current):
        return (current is not None and type(current.next_index) is int
                and type(current.player.part_count) is int
                and 0 <= current.next_index < current.player.part_count)

    def _live(self, r, current):
        now = self.clock()
        return (r is not None and r.source is current and self._position(current)
                and now < r.expires and now < current.expires
                and r.owner == current.owner and r.ticket == current.ticket
                and r.message == current.message and r.text == current.accepted_text
                and r.player is current.player and r.floor <= current.next_index
                and (r.boundary is None or current.next_index == r.boundary))

    def request(self, current, requester, message):
        """Allocate; repeating the same authenticated request does not renew it."""
        if (not self._position(current) or not current.expires > self.clock()
                or type(requester) is not str or not requester or requester == current.owner
                or type(message) is not str or message != current.message):
            raise ValueError("voice_handoff_unavailable")
        r = self._request
        if r is not None:
            if self._live(r, current) and r.requester == requester:
                return r.key
            raise ValueError("voice_handoff_busy")
        key = secrets.token_urlsafe(32)
        self._request = _Request(key, current, current.owner, current.ticket, requester, message,
                                 current.accepted_text, current.player, current.next_index,
                                 self.clock() + self.ttl)
        return key

    def stop_requested(self, current, owner, ticket):
        """Only a valid old lease polling the stop signal marks it observed."""
        r = self._request
        if not self._live(r, current) or r.owner != owner or r.ticket != ticket:
            return False
        r.observed = True
        return True

    def observed(self, current):
        """Do not issue any more audio once a stop was signalled."""
        r = self._request
        return bool(r is not None and r.source is current and r.observed)

    def frozen(self, current):
        """Do not accept audio fetches or drain confirmations after stop receipt."""
        r = self._request
        return bool(r is not None and r.source is current and r.boundary is not None)

    def stopped(self, current, owner, ticket):
        """Call only for an explicit acknowledgement after browser hard stop."""
        r = self._request
        if (not self._live(r, current) or r.owner != owner or r.ticket != ticket
                or not r.observed):
            return False
        r.boundary = current.next_index
        return True

    def _auth(self, requester, request_id):
        r = self._request
        if (r is None or type(request_id) is not str or not _TOKEN.fullmatch(request_id)
                or r.key != request_id or r.requester != requester):
            raise ValueError("voice_handoff_not_found")
        return r

    def claim(self, current, requester, request_id):
        """None strictly means waiting. Integer zero is a valid one-time claim."""
        r = self._auth(requester, request_id)
        if not self._live(r, current):
            raise ValueError("voice_handoff_not_found")
        if r.boundary is None:
            return None
        self._request = None
        return r.boundary

    def cancel(self, requester, request_id):
        """Release an application. True means the original playback must stop."""
        r = self._auth(requester, request_id)
        self._request = None
        return r.observed

    def sweep(self, current, alive):
        """Forget revoked/expired offers; don't let an already halted player restart."""
        r = self._request
        if r is None:
            return False
        if self._live(r, current) and r.owner in alive and r.requester in alive:
            return False
        self._request = None
        return r.source is current and r.observed

    def clear(self):
        """Drop the request as part of explicit stop/completion or node shutdown."""
        self._request = None

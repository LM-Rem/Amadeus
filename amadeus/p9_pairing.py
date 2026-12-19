"""Explicit, in-memory device grants for the IPv4 loopback synthetic P9 lab only."""
from contextlib import contextmanager
from dataclasses import dataclass, field
import re
import secrets
from threading import RLock
from time import monotonic
from uuid import uuid4

from .p9_ledger import DEVICES


SCOPES = ("read", "read-write")
INVITE_SECONDS = 120
APPROVAL_SECONDS = 120
SESSION_SECONDS = 900
_TOKEN = re.compile(r"[A-Za-z0-9_-]{43}")


class PairingError(Exception):
    def __init__(self, status, code):
        super().__init__(code)
        self.status, self.code = status, code


@dataclass
class Invite:
    scope: str
    expires: float
    secret: str = field(repr=False)


@dataclass
class Pending:
    scope: str
    expires: float
    request_id: str
    secret: str = field(repr=False)
    approved: bool = False


@dataclass
class Grant:
    scope: str
    expires: float
    secret: str = field(repr=False)
    checkpointed: bool = False


class PairingController:
    """One operator, two known logical fixtures, no account or production credentials."""

    def __init__(self, *, clock=monotonic):
        self._clock = clock
        self._lock = RLock()
        self._invites = {}
        self._pending = {}
        self._grants = {}
        self._attached = self._closed = False

    @contextmanager
    def session(self):
        """Bind this controller to exactly one lab. Never reuse grants across labs."""
        with self._lock:
            if self._attached or self._closed:
                raise PairingError(409, "controller_used")
            self._attached = True
        try:
            yield self
        finally:
            with self._lock:
                self._closed = True
                self._invites.clear()
                self._pending.clear()
                self._grants.clear()

    def _purge(self):
        if self._closed:
            raise PairingError(410, "controller_closed")
        now = self._clock()
        for collection in self._invites, self._pending, self._grants:
            for device in tuple(collection):
                if collection[device].expires <= now:
                    del collection[device]
        return now

    def create_invite(self, device, scope):
        if device not in DEVICES or scope not in SCOPES:
            raise PairingError(400, "invalid_device_scope")
        with self._lock:
            now = self._purge()
            if device in self._grants:
                raise PairingError(409, "revoke_device_first")
            # An explicit new invitation invalidates earlier, unfinished requests.
            self._pending.pop(device, None)
            secret = secrets.token_urlsafe(32)
            self._invites[device] = Invite(scope, now + INVITE_SECONDS, secret)
            return secret

    @staticmethod
    def _match(collection, candidate):
        if type(candidate) is not str or not _TOKEN.fullmatch(candidate):
            return None
        return next((device for device, record in collection.items()
                     if secrets.compare_digest(record.secret, candidate)), None)

    def claim(self, invitation):
        with self._lock:
            now = self._purge()
            device = self._match(self._invites, invitation)
            if device is None:
                raise PairingError(401, "pairing_unavailable")
            invite = self._invites.pop(device)
            request = Pending(invite.scope, now + APPROVAL_SECONDS,
                              uuid4().hex, secrets.token_urlsafe(32))
            self._pending[device] = request
            return {"request_id": request.request_id, "claim": request.secret}

    def pending(self):
        with self._lock:
            self._purge()
            return tuple({"request_id": p.request_id, "device": d, "scope": p.scope}
                         for d, p in self._pending.items() if not p.approved)

    def approve(self, request_id):
        with self._lock:
            self._purge()
            for request in self._pending.values():
                if not request.approved and request.request_id == request_id:
                    request.approved = True
                    return
            raise PairingError(409, "approval_unavailable")

    def finish(self, claim):
        with self._lock:
            now = self._purge()
            device = self._match(self._pending, claim)
            if device is None:
                raise PairingError(401, "pairing_unavailable")
            request = self._pending[device]
            if not request.approved:
                raise PairingError(409, "approval_pending")
            del self._pending[device]
            grant = Grant(request.scope, now + SESSION_SECONDS, secrets.token_urlsafe(32))
            self._grants[device] = grant
            return {"token": grant.secret, "device": device, "scope": grant.scope}

    def grants(self):
        with self._lock:
            now = self._purge()
            return tuple({"device": d, "scope": g.scope, "expires_in": max(0, int(g.expires - now))}
                         for d, g in self._grants.items())

    def revoke(self, device):
        if device not in DEVICES:
            raise PairingError(400, "invalid_device_scope")
        with self._lock:
            self._purge()
            for collection in self._invites, self._pending, self._grants:
                collection.pop(device, None)

    @contextmanager
    def authorized(self, candidate, route):
        # Serialize local revocation against in-flight ledger operation, not HTTP output.
        # A successful checkpoint is required after each newly issued credential.
        with self._lock:
            self._purge()
            device = self._match(self._grants, candidate)
            if device is None:
                raise PairingError(401, "credential_required")
            grant = self._grants[device]
            if route == "/events" and grant.scope != "read-write":
                raise PairingError(403, "capability_required")
            if route != "/checkpoint" and not grant.checkpointed:
                raise PairingError(409, "checkpoint_required")
            yield device
            if route == "/checkpoint":
                grant.checkpointed = True

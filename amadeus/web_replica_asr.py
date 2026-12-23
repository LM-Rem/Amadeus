"""PC-only, opt-in, manually reviewed PCM → SenseVoice draft. No file, chat, provider or sync access."""
from dataclasses import dataclass, field
import hmac
import re
import secrets
from threading import Event, Lock
import time
from uuid import UUID

from . import web

PREFIX = "/api/pc-dialogue/asr/"
ASR_PATHS = frozenset(PREFIX + p for p in ("reserve", "transcribe", "cancel"))
MAX_BYTES = 20 * 16000 * 2
MIN_BYTES = 3200
CONSENT = "transcribe-reviewed-pcm-only"


def checked(ok, status, error):
    if not ok:
        raise web._Problem(status, error)


def capture_id(v):
    if type(v) is str:
        try:
            x = UUID(v)
            return x.version == 4 and str(x) == v
        except ValueError:
            pass
    return False


@dataclass(repr=False)
class Permit:
    capture: str
    mode: str
    ticket: str
    until: float
    started: bool = False
    cancel: Event = field(default_factory=Event)


class PCASR:
    """Call post only through the independent PC HTTPS handler; metadata only, never retains PCM/text."""
    def __init__(self, server, executor, *, clock=time.monotonic):
        self.server, self.executor, self.clock = server, executor, clock
        self.permits = {}
        self.mu, self.engine = Lock(), Lock()

    def _drop(self, owner):
        p = self.permits.pop(owner, None)
        if p is not None:
            p.cancel.set()

    def drop(self, owner):
        with self.mu:
            self._drop(owner)

    def sweep(self, alive_owner_ids):
        with self.mu:
            now = self.clock()
            for owner, p in list(self.permits.items()):
                if owner not in alive_owner_ids or now >= p.until:
                    self._drop(owner)

    def _auth(self, h, expected=None):
        """Caller holds server.gate. Never acquire that gate while holding self.mu."""
        self.server.prune(time.monotonic())
        _, session = h._session()
        checked(expected is None or expected == session.id, 401, "unauthorized")
        checked(h.headers.get_all("Origin", []) == [self.server.origin], 403, "invalid_origin")
        csrf = h.headers.get_all("X-CSRF-Token", [])
        checked(len(csrf) == 1 and web._TOKEN.fullmatch(csrf[0]) and hmac.compare_digest(csrf[0],session.csrf),
                403,"invalid_csrf")
        return session.id, self.server.dialogue.mode(session.id)

    def _matches(self, owner, capture, ticket, mode):
        p = self.permits.get(owner)
        return p if p and p.capture == capture and p.mode == mode and hmac.compare_digest(p.ticket,ticket) and (
            not p.cancel.is_set() and self.clock() < p.until) else None

    def post(self, h):
        admission=getattr(self.server,"admission",None)
        admitted=(h.client_address[0]=="127.0.0.1" if admission is None else
                  getattr(self.server,"pc_asr",None) is self and admission.admits(h.client_address[0]))
        checked(h.path in ASR_PATHS and h.command=="POST" and admitted,404,"not_found")
        with self.server.gate:
            owner,_ = self._auth(h)
        if h.path == PREFIX+"transcribe":
            return self._transcribe(h, owner)
        data = h._body(limit=1024)
        checked(type(data) is dict and capture_id(data.get("capture")),400,"invalid_capture")
        with self.server.gate:
            _,mode = self._auth(h,owner)
            with self.mu:
                if h.path == PREFIX+"reserve":
                    checked(set(data)=={"capture","mode","consent"} and data["mode"]==mode and data["consent"]==CONSENT,
                            409,"current_review_required")
                    prev=self.permits.get(owner)
                    checked(prev is None or not prev.started,409,"asr_busy")
                    self._drop(owner)
                    p=Permit(data["capture"],mode,secrets.token_urlsafe(32),self.clock()+25.)
                    self.permits[owner]=p
                    out={"capture":p.capture,"ticket":p.ticket,"mode":mode}
                else:
                    checked(set(data)=={"capture","ticket","mode"} and type(data["ticket"]) is str and
                            web._TOKEN.fullmatch(data["ticket"]) and data["mode"] in ("ordinary","private"),
                            400,"invalid_capture")
                    p=self._matches(owner,data["capture"],data["ticket"],data["mode"])
                    if p: self._drop(owner)
                    out={"cancelled":True}
        return h._json(200,out)

    def _transcribe(self,h,owner):
        def hdr(k):
            values=h.headers.get_all(k,[])
            return values[0] if len(values)==1 else None
        checked(hdr("Content-Type")=="application/octet-stream",415,"pcm16_mono_16000_required")
        n=hdr("Content-Length")
        checked(n is not None and re.fullmatch(r"[0-9]{1,8}",n),400,"invalid_length")
        n=int(n)
        checked(MIN_BYTES<=n<=MAX_BYTES and n%2==0,413 if n>MAX_BYTES else 400,"invalid_pcm_length")
        capture,ticket,mode=(hdr("X-Amadeus-Capture"),hdr("X-Amadeus-ASR-Ticket"),hdr("X-Amadeus-Mode"))
        checked(capture_id(capture) and ticket and web._TOKEN.fullmatch(ticket) and mode in ("ordinary","private"),
                400,"invalid_asr_scope")
        with self.server.gate:
            _,current=self._auth(h,owner)
            with self.mu:
                p=self._matches(owner,capture,ticket,mode)
                checked(current==mode and p is not None and not p.started,409,"review_expired")
                checked(self.engine.acquire(blocking=False),409,"asr_busy")
                p.started=True;p.until=self.clock()+90.
        try:
            pcm=h.rfile.read(n)
            checked(len(pcm)==n,400,"incomplete_request");h._body_read=True
            with self.server.gate:
                _,current=self._auth(h,owner)
                with self.mu:
                    checked(current==mode and self._matches(owner,capture,ticket,mode) is p,409,"review_expired")
            try:
                text=self.executor.run_asr(pcm,"auto",p.cancel)
            except (FileNotFoundError,ImportError):
                raise web._Problem(503,"local_asr_unavailable") from None
            except Exception:
                raise web._Problem(409 if p.cancel.is_set() else 503,"asr_stopped" if p.cancel.is_set() else "local_asr_failed") from None
            finally:
                del pcm
            with self.server.gate:
                _,current=self._auth(h,owner)
                with self.mu:
                    checked(current==mode and self._matches(owner,capture,ticket,mode) is p,409,"review_expired")
                    checked(type(text) is str and 0<len(text.strip())<=2000 and
                            not any(ord(c)<32 and c not in "\n\t" for c in text),422,"no_usable_transcript")
                    self._drop(owner)
                # Only this authenticated HTTP response carries the draft. Never persist/echo in other endpoints.
                return h._json(200,{"capture":capture,"mode":mode,"draft":text.strip()})
        finally:
            with self.mu:
                if self.permits.get(owner) is p:self._drop(owner)
            self.engine.release()


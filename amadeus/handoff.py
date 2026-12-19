"""Single-authority playback control for one in-memory session."""
from dataclasses import dataclass
from threading import RLock
from time import monotonic


@dataclass(frozen=True)
class Lease:
    device_id: str
    epoch: int
    expires: float


@dataclass(frozen=True)
class Receipt:
    turn_id: str
    played_ms: int
    completed: tuple[str, ...]
    reason: str


def identifier(value):
    return isinstance(value, str) and bool(value.strip())


class Coordinator:
    """Trusted Core issues leases. Transport must authenticate the sender separately."""

    def __init__(self, session_id, devices, owner, *, ttl=10, clock=monotonic):
        self._devices = frozenset(devices)
        if (not identifier(session_id) or not all(map(identifier, self._devices))
                or owner not in self._devices or type(ttl) is not int or ttl <= 0):
            raise ValueError("会话或租约无效")
        self._session = session_id
        self._clock, self._ttl = clock, ttl
        self._lock = RLock()
        self._lease = Lease(owner, 1, clock() + ttl)
        self._target = None
        self._turn = None
        self._closed = {}
        self._seen = set()

    def _close(self, reason):
        if self._turn is not None:
            completed = tuple(key for key, end in self._ends.items() if end <= self._played)
            self._closed[self._turn] = Receipt(self._turn, self._played, completed, reason)
            self._turn = None

    def _grant(self, device):
        self._lease = Lease(device, self._lease.epoch + 1, self._clock() + self._ttl)
        self._target = None

    def _expire(self):
        if self._clock() >= self._lease.expires:
            self._close("expired")
            if self._target:
                self._grant(self._target)

    def current(self):
        with self._lock:
            self._expire()
            if self._clock() < self._lease.expires:
                return self._lease

    def receipt(self, turn):
        with self._lock:
            self._expire()
            return self._closed.get(turn)

    def request(self, target, expected_epoch):
        """Freeze dispatch immediately. Wait for stopped() or the old deadline."""
        with self._lock:
            self._expire()
            if (target not in self._devices or type(expected_epoch) is not int
                    or expected_epoch != self._lease.epoch or self._target):
                return False
            if self._clock() >= self._lease.expires:
                self._close("expired")
                self._grant(target)
            elif target == self._lease.device_id:
                return False
            else:
                self._target = target
            return True

    def stopped(self, sender, epoch):
        """Only after the old output and animation have actually stopped."""
        with self._lock:
            self._expire()
            if (not self._target or type(epoch) is not int or epoch != self._lease.epoch
                    or sender != self._lease.device_id):
                return False
            self._close("handoff")
            self._grant(self._target)
            return True

    def renew(self, lease):
        with self._lock:
            if self._target or lease is not self.current() or lease is None:
                return None
            self._lease = Lease(lease.device_id, lease.epoch, self._clock() + self._ttl)
            return self._lease

    def begin(self, lease, turn):
        with self._lock:
            if (lease is not self.current() or lease is None or self._target or self._turn
                    or not identifier(turn) or turn in self._closed):
                return False
            self._turn = turn
            self._ends = {}
            self._final = False
            self._played = self._sent = 0
            return True

    def dispatch(self, lease, turn, sentence, start_ms, end_ms, *, final=False):
        with self._lock:
            if (lease is not self.current() or lease is None or self._target
                    or not self._turn or turn != self._turn or not identifier(sentence)
                    or self._final or type(final) is not bool
                    or sentence in self._ends or type(start_ms) is not int
                    or type(end_ms) is not int or start_ms != self._sent or end_ms <= start_ms):
                return False
            self._ends[sentence] = self._sent = end_ms
            self._final = final
            return True

    def accept(self, sender, event):
        with self._lock:
            lease = self.current()
            if not lease or not self._turn or not isinstance(event, dict):
                return False
            key, payload = event.get("event_id"), event.get("payload")
            if (sender != lease.device_id or event.get("device_id") != sender
                    or event.get("session_id") != self._session
                    or type(event.get("epoch")) is not int or event["epoch"] != lease.epoch
                    or event.get("turn_id") != self._turn or not identifier(key)
                    or key in self._seen or not isinstance(payload, dict)):
                return False
            ms, kind = payload.get("played_ms"), event.get("type")
            if type(ms) is not int or not self._played <= ms <= self._sent:
                return False
            if kind == "speech.cancel":
                if set(payload) != {"played_ms", "reason"} or not identifier(payload["reason"]):
                    return False
            elif (set(payload) != {"played_ms"} or kind not in ("speech.progress", "speech.finished")
                  or kind == "speech.finished" and (not self._final or ms != self._sent)):
                return False
            self._seen.add(key)
            self._played = ms
            if kind != "speech.progress":
                self._close("cancelled" if kind == "speech.cancel" else "finished")
            return True

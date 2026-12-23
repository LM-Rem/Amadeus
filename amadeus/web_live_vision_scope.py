"""One-shot vision attachments keyed by authenticated owner / operation / server job.

No text, chat history, model input, persistent store or provider is consulted.
The ordinary worker only knows its internal compute job; private workers additionally
prove the owning session and its RAM-only, server-created turn key.
"""
from collections import OrderedDict
import re
from threading import Lock
import time

_HANDLE = re.compile(r"[A-Za-z0-9_-]{1,128}\Z")
_LANES = {"ordinary", "private"}
_MAX_BYTES = 512 * 1024


def _handle(key):
    return type(key) is str and bool(_HANDLE.fullmatch(key))


class VisionScopeStore:
    def __init__(self, *, max_frames=4, ttl=30.0, clock=time.monotonic):
        if type(max_frames) is not int or not 1 <= max_frames <= 32 or not 0 < ttl <= 120:
            raise ValueError("invalid_vision_store_limits")
        self._max, self._ttl, self._clock = max_frames, ttl, clock
        self._lock = Lock()
        self._staged = OrderedDict()   # (owner, lane, op) -> (absolute expiry, JPEG)
        self._bound = {}               # (lane, worker key) -> (absolute expiry, original scope, JPEG)
        self._spent = OrderedDict()    # short-lived scope tombstones; metadata only, never pixels

    def _prune_locked(self, now):
        for bucket in (self._staged, self._bound, self._spent):
            for k, v in list(bucket.items()):
                if now >= (v if bucket is self._spent else v[0]):
                    del bucket[k]

    def _remember_locked(self, scope, now):
        self._spent[scope] = now + self._ttl
        self._spent.move_to_end(scope)
        while len(self._spent) > self._max * 32:
            self._spent.popitem(last=False)

    def stage(self, owner, op_id, jpeg_bytes, *, lane="ordinary"):
        if not _handle(owner) or not _handle(op_id) or type(lane) is not str or lane not in _LANES:
            raise ValueError("invalid_vision_scope")
        if (type(jpeg_bytes) is not bytes or not 128 <= len(jpeg_bytes) <= _MAX_BYTES
                or not jpeg_bytes.startswith(b"\xff\xd8\xff")):
            raise ValueError("invalid_jpeg_frame")
        scope=(owner,lane,op_id)
        with self._lock:
            now=self._clock()
            self._prune_locked(now)
            if scope in self._staged or scope in self._spent or any(v[1]==scope for v in self._bound.values()):
                raise ValueError("frame_already_used")
            if len(self._staged) + len(self._bound) >= self._max:
                # Never silently steal another authorised turn's attachment.
                raise ValueError("vision_stage_full")
            self._staged[scope] = (now+self._ttl,jpeg_bytes)

    def _bind(self, owner, op_id, worker, lane):
        if not all(_handle(x) for x in (owner,op_id,worker)):
            return False
        scope=(owner,lane,op_id)
        job=(lane,worker)
        with self._lock:
            now=self._clock()
            self._prune_locked(now)
            if job in self._bound or scope in self._spent:
                return False
            item=self._staged.pop(scope,None)
            # Reject a later upload for this already accepted op. Real job/turn IDs
            # are unique; only the matching internal dispatch can receive pixels.
            self._remember_locked(scope,now)
            if item is None:
                return False
            expiry,raw=item
            self._bound[job]=(expiry,scope,raw)
            return True

    def bind_job(self, owner, op_id, job):
        return self._bind(owner,op_id,job,"ordinary")

    def bind_private(self, owner, op_id, turn):
        return self._bind(owner,op_id,turn,"private")

    def _take(self, worker, lane, owner=None):
        if not _handle(worker) or (lane=="private" and not _handle(owner)):
            return None
        k=(lane,worker)
        with self._lock:
            self._prune_locked(self._clock())
            item=self._bound.get(k)
            if item is None or (lane=="private" and item[1][0]!=owner):
                return None
            del self._bound[k]
            return item[2]

    def take_job(self, job):
        return self._take(job,"ordinary")

    def take_private(self, owner, turn):
        return self._take(turn,"private",owner)

    def pending_count(self):
        """Local tests/diagnostics see only a count, never IDs, text or image data."""
        with self._lock:
            self._prune_locked(self._clock())
            return len(self._staged)+len(self._bound)

    def cancel_job(self, job):
        if _handle(job):
            with self._lock:
                self._bound.pop(("ordinary",job),None)

    def cancel_op(self, owner, op_id, *, lane="ordinary"):
        if not _handle(owner) or not _handle(op_id) or type(lane) is not str or lane not in _LANES:
            return
        scope=(owner,lane,op_id)
        with self._lock:
            now=self._clock()
            self._prune_locked(now)
            self._staged.pop(scope,None)
            for k,(_,s,_) in list(self._bound.items()):
                if s==scope:
                    del self._bound[k]
            self._remember_locked(scope,now)

    def _drop_matching(self, predicate):
        with self._lock:
            self._prune_locked(self._clock())
            for bucket in (self._staged,self._spent):
                for scope in list(bucket):
                    if predicate(scope):
                        del bucket[scope]
            for k,(_,scope,_) in list(self._bound.items()):
                if predicate(scope):
                    del self._bound[k]

    def drop_lane(self, owner, lane):
        self._drop_matching(lambda s:s[0]==owner and s[1]==lane)

    def drop_owner(self, owner):
        self._drop_matching(lambda s:s[0]==owner)

    def sweep(self, alive_owners):
        alive=set(alive_owners)
        self._drop_matching(lambda s:s[0] not in alive)


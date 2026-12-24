"""Trusted host single-inference lane and one-shot preemptible idle extraction.

No persistent queue, no source text, no public configuration/API, no retry or
provider.  The same gate covers all selected resident models in this daily
host, including ordinary Web/PC/QQ and vision via the foreground lease.
"""
from contextlib import contextmanager
from dataclasses import dataclass
from threading import Condition,Event,RLock,Thread
from time import monotonic
from collections import deque

from .web_memory_component_store import ComponentStore,Ref

_IDLE_GRACE=1.0
_FOREGROUND_WAIT=6.0


class _JobCancel:
    def __init__(self,source):
        self.source=source
        self.own=Event()
    def is_set(self):
        return self.own.is_set() or self.source.is_set()
    def set(self):
        self.own.set()


@dataclass(frozen=True,repr=False)
class _Job:
    answer:Ref
    run:object
    cancel:_JobCancel


class IdleSummaryHost:
    """One low-priority worker, only created lazily on a genuine departure.

    No model adapter invocation while the foreground lease is held. New
    foreground work atomically reserves priority, cancels any queued/active
    idle task, then waits for its actual callback to relinquish the slot.
    Hosts must close() and join OUTSIDE their authorization/state lock before
    closing a native store. Cancel/clear is safe under that lock, never joins.
    """
    def __init__(self,store,*,idle_grace=_IDLE_GRACE,foreground_wait=_FOREGROUND_WAIT):
        if (not isinstance(store,ComponentStore) or type(idle_grace) not in (int,float) or
                not 0.02<=idle_grace<=5 or type(foreground_wait) not in (int,float) or not .1<=foreground_wait<=12):
            raise ValueError("invalid_idle_summary_host")
        self.store=store;self._grace=float(idle_grace);self._wait=float(foreground_wait)
        self._gate=Condition(RLock());self._pending=None;self._active=None
        self._fore=False;self._closed=False;self._worker=None;self._due=0.
        self._seen=deque(maxlen=64);self._maintenance_seen=deque(maxlen=64);self._status="idle"

    def _cancel_locked(self):
        if self._pending is not None:
            self._pending.cancel.set();self._pending=None
            self._status="cancelled"
        if self._active is not None:
            self._active.cancel.set()
            self._status="cancelling"
        self._gate.notify_all()

    def cancel(self):
        with self._gate:self._cancel_locked()

    def cancel_answer(self,answer):
        """Permission change for one channel/anchor must not cancel another
        channel's foreground or its newer idle job."""
        if type(answer) is not Ref:return False
        hit=False
        with self._gate:
            if self._pending is not None and self._pending.answer==answer:
                self._pending.cancel.set();self._pending=None;self._status="cancelled";hit=True
            if self._active is not None and self._active.answer==answer:
                self._active.cancel.set();self._status="cancelling";hit=True
            if hit:self._gate.notify_all()
        return hit

    @contextmanager
    def foreground(self,cancel):
        """Foreground always wins; never launch another inference if cancel is slow."""
        with self._gate:
            if self._closed or cancel.is_set():raise ValueError("component_access_unavailable")
            if self._fore:raise ValueError("component_local_busy")
            self._fore=True;self._cancel_locked()
            end=monotonic()+self._wait
            try:
                while self._active is not None:
                    if self._closed or cancel.is_set():raise ValueError("component_access_unavailable")
                    left=end-monotonic()
                    if left<=0:raise ValueError("component_local_busy")
                    self._gate.wait(min(.05,left))
                if self._closed or cancel.is_set():raise ValueError("component_access_unavailable")
            except BaseException:
                self._fore=False;self._gate.notify_all();raise
        try:
            yield
        finally:
            with self._gate:
                self._fore=False
                if self._pending is not None:self._due=monotonic()+self._grace
                self._gate.notify_all()

    def offer(self,answer,run,source_cancel):
        """Trusted foreground postcommit only. Keep source identity and closure, no text."""
        if (type(answer) is not Ref or answer.kind!="assistant" or answer.origin!=self.store.node or
                not callable(run) or source_cancel.is_set()):
            return "unavailable"
        with self._gate:
            if self._closed or not self._fore or source_cancel.is_set():return "unavailable"
            if answer in self._seen:return "already_queued"
            # No backlog. Only the most recent successful foreground turn
            # may yield one attempt; new foreground always drops the old job.
            if self._pending is not None:return "busy"
            job=_Job(answer,run,_JobCancel(source_cancel))
            self._seen.append(answer);self._pending=job;self._status="queued"
            if self._worker is None:
                self._worker=Thread(target=self._loop,name="amadeus-component-idle-summary",daemon=True)
                try:self._worker.start()
                except Exception:
                    self._worker=None;self._pending=None;job.cancel.set();self._status="not_saved"
                    return "not_saved"
            self._gate.notify_all()
            return "queued"

    def offer_maintenance(self,answer,run,source_cancel):
        """At most one explicitly authorized maintenance attachment to the
        same completed foreground answer. If summary already queued, preserve
        it as the primary job; both share one cancel token and actual slot."""
        if (type(answer) is not Ref or answer.kind!="assistant" or answer.origin!=self.store.node or
            not callable(run) or source_cancel.is_set()):return "unavailable"
        with self._gate:
            if self._closed or not self._fore or source_cancel.is_set():return "unavailable"
            if answer in self._maintenance_seen:return "already_queued"
            primary=self._pending
            if primary is None:
                state=self.offer(answer,run,source_cancel)
                if state=="queued":self._maintenance_seen.append(answer)
                return state
            if primary.answer!=answer or primary.cancel.is_set():return "busy"
            def combined(cancel):
                try:state=primary.run(cancel)
                except Exception:state="not_saved"
                if not cancel.is_set():
                    try:run(cancel)
                    except Exception:pass
                return state
            self._pending=_Job(answer,combined,primary.cancel)
            self._maintenance_seen.append(answer);self._gate.notify_all()
            return "queued"

    def _loop(self):
        while True:
            with self._gate:
                while True:
                    if self._closed:return
                    if self._pending is None or self._fore:
                        self._gate.wait();continue
                    job=self._pending
                    if job.cancel.is_set():
                        self._pending=None;self._status="cancelled";continue
                    left=self._due-monotonic()
                    if left>0:self._gate.wait(min(.1,left));continue
                    self._pending=None;self._active=job;self._status="running";break
            status="not_saved"
            try:
                if not job.cancel.is_set():
                    value=job.run(job.cancel)
                    if type(value) is str and value in ("saved","empty","no_departure","weights_changed",
                            "stale","not_saved","cancelled","invalid_output","cooldown","unavailable","already_attempted","busy"):
                        status=value
            except Exception:pass
            finally:
                with self._gate:
                    if job.cancel.is_set():status="cancelled"
                    self._active=None;self._status=status;self._gate.notify_all()
                # Do not retain a completed closure containing a bound session.
                job=None

    def status(self):
        with self._gate:return {"state":"closed" if self._closed else self._status,
            "foreground":self._fore,"queued":self._pending is not None,"running":self._active is not None}

    def close(self):
        """Join actual owned worker before the host closes DB; no timed abandon.

        The callback uses bounded cancellable fixed-loopback protocol IO. Never
        call while holding a lock required by the callback for authorization.
        """
        with self._gate:
            self._closed=True;self._cancel_locked();worker=self._worker
        if worker is not None:worker.join()

"""Opt-in one-shot local AMF2 planning; no data access, no persistence, no fallback.

The host calls plan only for a bound ordinary PC-local turn. It still owns verification
of source retrieval, role, successful commit, cognition acceptance and revocation.
"""
from collections import OrderedDict
from threading import Lock
import time

from . import web_memory_plan as protocol
from .web_pc_bridge import LocalPCExecutor, PCBridgeHub
from .web_store import _uuid

_TTL=180.0
_CAP=128


class AMF2LocalPlanner:
    def __init__(self,executor,model,*,enabled=False,clock=time.monotonic):
        if (not isinstance(executor,(LocalPCExecutor,PCBridgeHub)) or not protocol.local_model(model)
                or type(enabled) is not bool):
            raise ValueError("invalid_amf2_planner")
        self._executor,self.model=executor,model
        self._enabled=enabled
        self._clock=clock
        self._gate,self._slot=Lock(),Lock()
        self._epoch=0
        self._seen=OrderedDict()
        self._leases={}

    def clear(self):
        """Discard in-flight results but retain consumed op markers to prevent retries."""
        with self._gate:
            self._epoch+=1
            self._leases.clear()

    def configure(self,enabled):
        if type(enabled) is not bool:raise ValueError("invalid_amf2_planner_setting")
        with self._gate:
            if self._enabled!=enabled:
                self._enabled=enabled
                self._epoch+=1
                self._leases.clear()

    @staticmethod
    def _permitted(allowed,cancel):
        try:return callable(allowed) and allowed() is True and cancel.is_set() is False
        except Exception:return False

    def _route(self,allowed,cancel):
        if not self._permitted(allowed,cancel):return None
        try:
            cat=self._executor.catalog()
            if (cat.get("online") is not True or cat.get("memory_plan_ready") is not True
                    or self.model not in cat.get("llm_models",())
                    or self.model not in cat.get("memory_plan_models",())):
                return None
            name=cat.get("node_name")
            if type(name) is not str or not name:return None
            return name,self.model
        except Exception:return None

    def plan(self,prompt,cancel,*,allowed,op_id):
        """At most one attempt per operation in the active 180s lease; never wait for a busy slot.

        Only the current original user text reaches the existing planner protocol. No
        conversation, stored quote, record ID, database path or credentials are passed.
        The op is not sent to the model. Results are suggestions, not permissions.
        """
        try:op=_uuid(op_id,"invalid_memory_op")
        except (ValueError,TypeError):return protocol.empty()
        if not protocol.valid_prompt(prompt) or not self._permitted(allowed,cancel):
            return protocol.empty()
        with self._gate:
            if not self._enabled:return protocol.empty()
            now=self._clock()
            for key,until in tuple(self._seen.items()):
                if until<=now:
                    self._seen.pop(key,None)
                    self._leases.pop(key,None)
            if op in self._seen or len(self._seen)>=_CAP:return protocol.empty()
            self._seen[op]=now+_TTL
            epoch=self._epoch
        if not self._slot.acquire(False):return protocol.empty()
        try:
            route=self._route(allowed,cancel)
            if route is None:return protocol.empty()
            with self._gate:
                if not self._enabled or epoch!=self._epoch:return protocol.empty()
            if not self._permitted(allowed,cancel):return protocol.empty()
            raw=self._executor.run_memory_plan(self.model,prompt,cancel)
            if self._route(allowed,cancel)!=route:return protocol.empty()
            plan=protocol.parse_plan(raw,prompt)
            with self._gate:
                if not self._enabled or epoch!=self._epoch or self._clock()>=now+_TTL:return protocol.empty()
                if plan["queries"] or plan["remember"] is not None:
                    self._leases[op]=(epoch,route,now+_TTL)
            return plan
        except Exception:
            return protocol.empty()
        finally:
            self._slot.release()

    def valid_plan(self,op_id,*,allowed,cancel):
        """Only a successfully issued, nonempty lease for the same host operation.

        This is a route/epoch recheck without a generation call. The host must also
        freeze actual source versions, hold its admission gate, and recheck before
        the main model dispatch and transaction commit.
        """
        try: op=_uuid(op_id,"invalid_memory_op")
        except (ValueError,TypeError):return False
        with self._gate:
            saved=self._leases.get(op)
            if (not self._enabled or saved is None or saved[0]!=self._epoch
                    or self._clock()>=saved[2]):return False
        if self._route(allowed,cancel)!=saved[1]:return False
        with self._gate:
            return (self._enabled and self._leases.get(op)==saved and
                    self._epoch==saved[0] and self._clock()<saved[2])
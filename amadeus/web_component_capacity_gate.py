"""Trusted host capacity gate for s5 writes; no model, transport, or storage migration.

Preflight is an advisory check before dispatch; commit guard then rechecks under
the native store lock. Neither a provider nor an HTTP caller chooses write costs.
Do not wrap model/network work inside the commit guard.
"""
from contextlib import contextmanager, ExitStack

from . import web_memory_component_store as native
from .web_component_capacity import ComponentCapacityReport
from .web_component_capacity import _permit, _reserve, limits, _level
from .web_memory_source_graph import MAX_DIRECT

MODE="normal"
BLOCKED="component_ordinary_capacity_reserved"


class ComponentCapacityBlocked(ValueError):
    def __init__(self):
        super().__init__(BLOCKED)


class ComponentCapacityGate:
    def __init__(self,store):
        if not isinstance(store,native.ComponentStore):
            raise ValueError("component_capacity_store_required")
        self.store=store
        self.reporter=ComponentCapacityReport(store)

    @contextmanager
    def commit(self,*,allowed,events,refs,edges,mode=MODE):
        # Distinguish **preflight** denial from an unrelated ValueError inside
        # the writer, so optional effects are not incorrectly reported as skipped.
        with ExitStack() as stack:
            try:
                ticket=stack.enter_context(self.reporter.ordinary_commit_guard(
                    mode=mode,allowed=allowed,events=events,refs=refs,edges=edges))
            except ValueError as exc:
                if exc.args==(BLOCKED,):raise ComponentCapacityBlocked() from None
                raise
            yield ticket

    def preflight(self,*,allowed,events=2,refs=2,edges=MAX_DIRECT,mode=MODE):
        """Fast witness/counter check before model dispatch or paid/remote text."""
        with self.commit(allowed=allowed,events=events,refs=refs,edges=edges,mode=mode) as ticket:
            return ticket

    @contextmanager
    def optional(self,kind,*,allowed,mode=MODE):
        # Conservative whole-operation upper bounds; no caller/provider IDs.
        # #219: one user proposal, one role proposal, at most one auto grant.
        # #222: at most 16 departed admitted recent user turns plus one window
        # marker, with at most 3 refs/edges on each departed work marker.
        costs={"cognition":(3,3,4),"working":(17,17,49),"legacy_working":(16,16,16),
               "summary":(1,1,MAX_DIRECT),"review":(1,1,MAX_DIRECT),
               "delivery":(1,1,MAX_DIRECT),"policy":(1,1,MAX_DIRECT)}
        if kind not in costs:raise ValueError("invalid_capacity_effect")
        e,r,g=costs[kind]
        with self.commit(mode=mode,allowed=allowed,events=e,refs=r,edges=g) as ticket:
            yield ticket

    def status(self,*,allowed,mode=MODE):
        """Tiny owner-visible counters; does not scan ledger/index or prose."""
        _permit(mode,allowed)
        caps=limits()
        with self.store._tx() as (_,m):
            reserve=_reserve(caps["events"])
            ordinary_limit=caps["events"]-reserve
            counts={k:m[k] for k in ("events","refs","edges")}
            ordinary_left=max(0,ordinary_limit-counts["events"])
            metrics={}
            for k in ("events","refs","edges"):
                cap=caps[k];used=counts[k]
                metrics[k]={"used":used,"limit":cap,"remaining":max(0,cap-used),
                            "level":_level(used/cap,ordinary_stop=ordinary_limit/cap if k=="events" else None)}
            allowed_turn=(ordinary_left>=2 and metrics["refs"]["remaining"]>=2
                          and metrics["edges"]["remaining"]>=MAX_DIRECT)
            if not allowed_turn:warning="ordinary_stop"
            elif any(v["level"] in ("critical","full") for v in metrics.values()):warning="critical"
            elif any(v["level"]=="maintenance" for v in metrics.values()):warning="maintenance"
            elif any(v["level"]=="warning" for v in metrics.values()):warning="warning"
            else:warning="healthy"
            _permit(mode,allowed)
            return {"revision":m["revision"],"ordinaryAllowed":allowed_turn,
                    "ordinaryEventRemaining":ordinary_left,"withdrawalEventReserve":reserve,
                    "warning":warning,"metrics":metrics,
                    "localOnlyPreflight":True,"peerAllocationNotProven":True}


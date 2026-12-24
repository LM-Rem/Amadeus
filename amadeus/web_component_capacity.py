"""Read-only aggregate s5 capacity report and explicit host-side write preflight.

No text, source IDs, digests, paths, credentials, model or remote access in reports.
No maintenance action, source deletion, index refresh or automatic schema change.
"""
from contextlib import contextmanager
from dataclasses import dataclass, field
from math import ceil, floor, isfinite
import shutil
import sqlite3
import time

from . import web_memory_component_store as native
from . import web_memory_component_index as projected
from .web_memory_source_graph import MAX_NODES, MAX_EDGES
from .web_memory_retrieval_index import _MAX_POSTINGS, _PAGE_LIMIT

_MIB = 1024*1024
_MODES = ("normal",)
_DEFAULT_DAILY = (25, 50, 100, 200)


def _permit(mode, allowed):
    if mode not in _MODES or (allowed() if callable(allowed) else allowed) is not True:
        raise ValueError("ordinary_capacity_owner_only")


def limits():
    return {"events":native.MAX_EVENTS,"refs":native.MAX_NODES,
            "edges":native.MAX_EDGES,"indexPostings":_MAX_POSTINGS,
            "indexBytes":_PAGE_LIMIT*4096}


def _whole(value, *, minimum=0, maximum=10**15):
    if type(value) is not int or not minimum<=value<=maximum:
        raise ValueError("invalid_capacity_value")
    return value


def _days(headroom, growth):
    if headroom<=0:return 0
    if growth<=0:return None
    return max(0, floor(headroom/growth))


def _level(ratio, *, ordinary_stop=None):
    if ratio>=1:return "full"
    if ordinary_stop is not None and ratio>=ordinary_stop:return "ordinary_stop"
    if ratio>=.95:return "critical"
    if ratio>=.85:return "maintenance"
    if ratio>=.70:return "warning"
    return "healthy"


def _reserve(cap):
    # At least a bounded 2% event reserve for withdrawals/maintenance; reduced
    # caps in isolated tests still leave a meaningful ordinary allowance.
    return native.ordinary_event_reserve(cap)


@dataclass(frozen=True, repr=False)
class CapacityObservation:
    # Opaque in-process identity; never serialize it into a settings page or
    # accept a browser-supplied observation as a trusted source.
    _owner: object = field(repr=False,compare=False)
    sampled_ms: int
    revision: int
    counters: tuple
    states: tuple
    kinds: tuple
    ledger_bytes: int
    witness_bytes: int
    ledger_free_bytes: int
    index_stats: tuple | None
    disk_free_bytes: int | None

    def public(self):
        return {"sampledAtMonotonicMs":self.sampled_ms,"revision":self.revision,
                "counts":dict(self.counters),"referenceStates":dict(self.states),
                "componentKinds":dict(self.kinds),"ledgerAllocatedBytes":self.ledger_bytes,
                "witnessAllocatedBytes":self.witness_bytes,"ledgerFreePageBytes":self.ledger_free_bytes,
                "index":dict(self.index_stats) if self.index_stats is not None else None,
                "diskFreeBytes":self.disk_free_bytes}


@dataclass(frozen=True)
class GrowthProfile:
    """Measured growth over a caller-described workload (e.g. synthetic turns).

    These are projections, not capacity guarantees. A unit may include turn,
    cognition, summary, sync, correction or withdrawal operations as measured.
    """
    per_unit: tuple
    sample_units: int
    index_current: bool
    span_ms: int


class ComponentCapacityReport:
    """Aggregate diagnostics on one explicitly supplied, verified native store.

    Settings can call capture()/report() with normal-mode owner authorization.
    The optional index is reported as-is; a stale index is never treated as a
    live proof and is not refreshed here. No background monitor is installed.
    """
    def __init__(self,store,index=None,*,clock_ms=None):
        if not isinstance(store,native.ComponentStore):
            raise ValueError("component_capacity_store_required")
        if index is not None and (not isinstance(index,projected.ComponentMemoryIndex) or index.store is not store):
            raise ValueError("component_capacity_index_binding")
        self.store,self.index=store,index
        self._owner=object()
        self.clock=clock_ms or (lambda:time.monotonic_ns()//1_000_000)
        if not callable(self.clock):raise ValueError("invalid_capacity_clock")

    def capture(self,*,mode,allowed):
        _permit(mode,allowed)
        st=self.store
        # Index refresh uses native-store -> index lock order. Follow the same
        # order and capture under one verified source snapshot; do not inspect
        # index contents or run a refresh while holding the store gate.
        with st._lock,st._tx() as (db,m):
            counts={k:_whole(m[k]) for k in ("events","refs","edges","head","received")}
            if counts["head"]+counts["received"]!=counts["events"]:
                raise ValueError("capacity_event_count_mismatch")
            states=dict(db.execute("SELECT state,count(*) FROM refs GROUP BY state"))
            kinds=dict(db.execute("SELECT kind,count(*) FROM components GROUP BY kind"))
            if sum(states.values())!=counts["refs"]:
                raise ValueError("capacity_reference_count_mismatch")
            counts["components"]=sum(kinds.values())
            counts["heldComponents"]=db.execute("SELECT count(*) FROM components WHERE held=1").fetchone()[0]
            counts["withdrawalMarkers"]=db.execute("SELECT count(*) FROM dead").fetchone()[0]
            # Existing native connections use rollback journals; PRAGMA records
            # allocated DB pages including freelist. No body column selected.
            def size(schema):
                ps=db.execute("PRAGMA "+schema+".page_size").fetchone()[0]
                return (db.execute("PRAGMA "+schema+".page_count").fetchone()[0]*ps,
                        db.execute("PRAGMA "+schema+".freelist_count").fetchone()[0]*ps)
            ledger,free=size("main");witness,_=size("witness")
            ix=None
            if self.index is not None:
                try:
                    raw=self.index.stats()
                    ix={k:raw[k] for k in ("ready","revision","documents","postings",
                                          "clippedDocuments","rebuilds","deltaRows","sqliteBytes")}
                    ix["current"]=ix["ready"] and ix["revision"]==m["revision"]
                    ix["available"]=True
                except (ValueError,OSError,sqlite3.Error):
                    ix={"ready":False,"current":False,"available":False}
            # Host storage is aggregate only. Do not expose or scan paths.
            try:
                disk=shutil.disk_usage(st.path.parent).free
            except OSError:disk=None
            now=_whole(self.clock())
            _permit(mode,allowed)
            return CapacityObservation(self._owner,now,_whole(m["revision"]),tuple(sorted(counts.items())),
                    tuple(sorted(states.items())),tuple(sorted(kinds.items())),ledger,witness,free,
                    tuple(sorted(ix.items())) if ix is not None else None,disk)

    def _same(self,sample):
        if type(sample) is not CapacityObservation or sample._owner is not self._owner:
            raise ValueError("capacity_observation_not_bound")
        return sample

    def growth(self,before,after,*,units):
        """Calculate actual delta/unit between two snapshots of this reporter."""
        a,b=self._same(before),self._same(after)
        units=_whole(units,minimum=1,maximum=1_000_000)
        if b.revision<a.revision or b.sampled_ms<a.sampled_ms:
            raise ValueError("capacity_observation_reversed")
        ac,bc=dict(a.counters),dict(b.counters)
        deltas={}
        for k in ("events","refs","edges"):
            added=bc[k]-ac[k]
            if added<0:raise ValueError("capacity_counters_rewound")
            deltas[k]=added/units
        deltas["ledgerBytes"]=max(0,b.ledger_bytes-a.ledger_bytes)/units
        deltas["witnessBytes"]=max(0,b.witness_bytes-a.witness_bytes)/units
        ia,ib=dict(a.index_stats or ()),dict(b.index_stats or ())
        comparable=bool(ia.get("current") and ib.get("current"))
        if comparable:
            for k,f in (("indexPostings","postings"),("indexBytes","sqliteBytes")):
                # Withdrawals, freelists, and index rebuilds can decrease counts.
                # A nonpositive delta is not a promise of infinite index capacity.
                deltas[k]=max(0,ib[f]-ia[f])/units
        return GrowthProfile(tuple(sorted(deltas.items())),units,comparable,b.sampled_ms-a.sampled_ms)

    @staticmethod
    def _usage(sample):
        counts=dict(sample.counters);ix=dict(sample.index_stats or ())
        untrusted=not ix.get("current",False)
        return {"events":counts["events"],"refs":counts["refs"],"edges":counts["edges"],
                "indexPostings":ix.get("postings"),"indexBytes":ix.get("sqliteBytes")},untrusted

    def report(self,*,mode,allowed,observation=None,profile=None,daily_units=_DEFAULT_DAILY):
        _permit(mode,allowed)
        s=self.capture(mode=mode,allowed=allowed) if observation is None else self._same(observation)
        caps=limits();used,ix_stale=self._usage(s)
        if type(daily_units) not in (tuple,list) or not 1<=len(daily_units)<=8:
            raise ValueError("invalid_capacity_workloads")
        daily=tuple(_whole(n,minimum=1,maximum=100_000) for n in daily_units)
        if profile is not None and type(profile) is not GrowthProfile:
            raise ValueError("invalid_growth_profile")
        # No observation => state thresholds only, plus distinctly labeled
        # optimistic native-two-event scenario; never silently assert true growth.
        rates=dict(profile.per_unit) if profile else {"events":2.0,"refs":2.0,"edges":1.0}
        if any(k not in {*caps,"ledgerBytes","witnessBytes"} or type(v) not in (float,int)
               or not isfinite(v) or v<0 or v>10**15 for k,v in rates.items()):
            raise ValueError("invalid_growth_profile")
        idx_current=bool(dict(s.index_stats or ()).get("current"))
        reserve=_reserve(caps["events"])
        metrics={}
        for k,cap in caps.items():
            value=used.get(k);ratio=value/cap if value is not None else None
            stop=cap-reserve if k=="events" else cap
            # Non-authoritative derived index numbers are still useful for disk
            # occupancy, but aren't evidence capacity or guarantee of search.
            level=_level(ratio,ordinary_stop=stop/cap if k=="events" else None) if ratio is not None else "unknown"
            metrics[k]={"used":value,"limit":cap,"ratio":round(ratio,6) if ratio is not None else None,
                        "remaining":max(0,cap-value) if value is not None else None,
                        "ordinaryLimit":stop,"ordinaryRemaining":max(0,stop-value) if value is not None else None,
                        "level":level,"stale":k.startswith("index") and ix_stale}
        forecasts=[]
        for n in daily:
            rows={}
            for k,item in metrics.items():
                v=item["used"];per_day=rates.get(k,0)*n
                if v is None or k.startswith("index") and (ix_stale or profile is None or not profile.index_current):
                    row={"perDay":None,"daysToWarning":None,"daysToMaintenance":None,
                         "daysToOrdinaryStop":None,"daysToHardLimit":None}
                else:
                    row={"perDay":round(per_day,4),"daysToWarning":_days(ceil(item["limit"]*.70)-v,per_day),
                         "daysToMaintenance":_days(ceil(item["limit"]*.85)-v,per_day),
                         "daysToOrdinaryStop":_days(item["ordinaryLimit"]-v,per_day),
                         "daysToHardLimit":_days(item["limit"]-v,per_day)}
                rows[k]=row
            # Physical disk reserve is separate from logical event/edge bounds.
            disk_growth=sum(rates.get(k,0) for k in ("ledgerBytes","witnessBytes","indexBytes"))*n
            # Never forecast space with unknown index growth as if it were zero.
            if profile and profile.index_current and idx_current and s.disk_free_bytes is not None:
                disk_days=_days(s.disk_free_bytes-256*_MIB,disk_growth)
            else:disk_days=None
            logical=[(rows[k]["daysToOrdinaryStop"],k) for k in ("events","refs","edges")
                     if rows[k]["daysToOrdinaryStop"] is not None]
            earliest=min(logical) if logical else (None,None)
            derived=[(rows[k]["daysToHardLimit"],k) for k in ("indexPostings","indexBytes")
                     if rows[k]["daysToHardLimit"] is not None]
            derived_limit=min(derived) if derived else (None,None)
            warnings=[row["daysToWarning"] for row in rows.values() if row["daysToWarning"] is not None]
            if disk_days is not None:warnings.append(disk_days)
            warning=min(warnings) if warnings else None
            planning=min((x for x in (earliest[0],derived_limit[0],disk_days) if x is not None),default=None)
            horizons=[]
            for year in (1,3,5,10):
                units=365*year*n
                counts={}
                for k in caps:
                    if rows[k]["perDay"] is None or used[k] is None:
                        counts[k]=None
                    else:counts[k]=ceil(used[k]+rates.get(k,0)*units)
                native_ok=all(counts[k] is not None and counts[k]<=metrics[k]["ordinaryLimit"]
                              for k in ("events","refs","edges"))
                derived_ok=None if any(counts[k] is None for k in ("indexPostings","indexBytes")) else all(
                    counts[k]<=caps[k] for k in ("indexPostings","indexBytes"))
                horizons.append({"years":year,"projectedCounts":counts,
                    "nativeOrdinaryFits":native_ok,"derivedIndexFits":derived_ok,
                    "estimatedAdditionalLedgerBytes":ceil(sum(rates.get(k,0) for k in ("ledgerBytes","witnessBytes"))*units)
                        if profile else None,
                    "estimatedAdditionalIndexBytes":ceil(rates.get("indexBytes",0)*units)
                        if profile and profile.index_current and idx_current else None})
            forecasts.append({"unitsPerDay":n,"metrics":rows,"nativeOrdinaryStopDays":earliest[0],
                              "nativeOrdinaryLimiter":earliest[1],"derivedIndexLimitDays":derived_limit[0],
                              "derivedIndexLimiter":derived_limit[1],"diskDaysToReserve":disk_days,
                              "nextReviewWithinDays":min(90,max(0,warning//2)) if warning is not None else None,
                              "startSchemaPlanningWithinDays":max(0,planning-180) if planning is not None else None,
                              "horizons":horizons})
        ledger_need=2*(s.ledger_bytes+s.witness_bytes)+2*caps["indexBytes"]+256*_MIB
        ix=dict(s.index_stats or ())
        lag=s.revision-ix["revision"] if type(ix.get("revision")) is int else None
        maintenance={
            "backupAndRebuildScratchBytes":ledger_need,
            "enoughObservedFreeDisk":s.disk_free_bytes>=ledger_need if s.disk_free_bytes is not None else None,
            "indexRevisionLag":lag,
            "indexAction":"not_configured" if self.index is None else
                          ("try_native_incremental_on_maintenance" if lag is not None and 0<lag<=projected.MAX_DELTA else
                           "native_rebuild_preflight") if ix_stale else
                          "review_capacity" if any(metrics[k]["level"] in ("maintenance","critical","full") for k in ("indexPostings","indexBytes")) else "none",
            "diskScratchIsNotRamEstimate":True,"realTwoGiBRssNotMeasured":True,
            "nativeAction":"plan_schema_expansion_before_stop" if any(metrics[k]["level"] in ("maintenance","critical","ordinary_stop","full") for k in ("events","refs","edges")) else
                           "schedule_capacity_review" if any(metrics[k]["level"]=="warning" for k in ("events","refs","edges")) else "none",
            "destructiveActionAllowed":False,
            "note":"No archive deletion, index refresh, rebuild or schema change was run. A small revision lag is not an append-only proof: the native index chooses refresh/rebuild; independently measure process RSS on the actual 2GiB host before expanding caps."
        }
        _permit(mode,allowed)
        return {"schema":"component-capacity-1","sample":s.public(),"metrics":metrics,
                "withdrawalEventReserve":reserve,"forecast":forecasts,
                "projectionBasis":"measured_delta_per_unit" if profile else "optimistic_two_event_minimum",
                "sampleUnits":profile.sample_units if profile else 0,
                "growthPerUnit":rates,"maintenance":maintenance,
                "constraints":{"combinedPeerEvents":True,"reserveHostIntegrationRequired":True,
                               "nativeLocalReserveEnforced":True,
                               "zeroGrowthNotInfiniteCapacity":True,"sourceDeletionNeverCapacityStrategy":True,
                               "offlinePeersNeedDisjointQuotasOrReconnect":True}}

    @contextmanager
    def ordinary_commit_guard(self,*,mode,allowed,events,refs,edges):
        """Hold only during the bounded native commit, NOT a model/network call.

        Caller must give a trustworthy upper bound including optional sidecar
        writes or gate them separately. This helper isn't a replacement for
        native hard caps. Every native local append now preserves this margin;
        hosts still need the guard before model/network work.
        """
        ev=_whole(events,minimum=1);rf=_whole(refs);ed=_whole(edges)
        _permit(mode,allowed)
        caps=limits();reserve=_reserve(caps["events"])
        s=self.store
        with s._lock:
            with s._tx() as (db,m):
                native._ordinary_capacity(m,events=ev,refs=rf,edges=ed)
                admitted=m["revision"]
            _permit(mode,allowed)
            yield {"revision":admitted,"eventReserve":reserve}

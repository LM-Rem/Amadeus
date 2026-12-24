"""Metadata-only direct-dependency projection for a proposed component-source protocol.

NOT an AMF2/s3/s4 store or authorization provider. Only a trusted event replay may
supply authenticated source/withdrawal metadata. Text lives in the source ledger.
Any conflict or capacity failure refuses the entire graph. No network or disk I/O.
"""
from collections import defaultdict, deque
from dataclasses import dataclass
from threading import RLock
from uuid import UUID

KINDS = ("user", "assistant", "agenda", "summary", "claim")
MAX_DIRECT = 32
MAX_NODES = 125_000
MAX_EDGES = 1_000_000


@dataclass(frozen=True, order=True)
class Source:
    kind: str
    operation: str

    def __post_init__(self):
        try:
            valid = (self.kind in KINDS and type(self.operation) is str and
                     str(UUID(self.operation)) == self.operation)
        except (ValueError, TypeError, AttributeError):
            valid = False
        if not valid:
            raise ValueError("invalid_component_source")


class ComponentGraph:
    """Bounded direct edges. Unknown/cyclic/revoked parent => no authorization.

    The graph contains no prose, source digests or model output. Direct dependencies
    are authoritative only when a separately validated native event says so.
    """
    def __init__(self, *, node_cap=MAX_NODES, edge_cap=MAX_EDGES):
        if type(node_cap) is not int or not 1<=node_cap<=MAX_NODES or type(edge_cap) is not int or not 1<=edge_cap<=MAX_EDGES:
            raise ValueError("invalid_component_capacity")
        self._node_cap,self._edge_cap=node_cap,edge_cap
        self._edges=0
        self._direct={}
        self._known=set()
        self._children=defaultdict(set)
        self._ready=set()
        self._revoked=set()
        self._blocked=set()
        self._revision=0
        self._bad=False
        self._gate=RLock()

    def _check(self):
        if self._bad:raise ValueError("component_graph_rebuild_required")

    def _fail(self,code):
        self._bad=True
        self._ready.clear()
        self._revision+=1
        raise ValueError(code)

    def _source(self,src):
        if type(src) is not Source: self._fail("invalid_component_source")
        return src

    def _propagate_ready(self,roots):
        q=deque(roots)
        while q:
            src=q.popleft()
            parents=self._direct.get(src)
            if (parents is None or src in self._ready or src in self._revoked or
                    src in self._blocked or not parents.issubset(self._ready)):
                continue
            self._ready.add(src)
            q.extend(self._children.get(src,()))

    def _propagate_blocked(self,roots):
        q=deque(roots)
        while q:
            src=q.popleft()
            if src in self._blocked:continue
            self._blocked.add(src)
            self._ready.discard(src)
            q.extend(self._children.get(src,()))

    def add(self,src,dependencies=()):
        """An admitted body-free direct-metadata record, potentially out of arrival order."""
        with self._gate:
            self._check();src=self._source(src)
            if type(dependencies) not in (tuple,list) or len(dependencies)>MAX_DIRECT:
                self._fail("invalid_component_edges")
            parents=frozenset(self._source(p) for p in dependencies)
            if len(parents)!=len(dependencies) or src in parents:
                self._fail("invalid_component_edges")
            if src.kind in ("user","agenda") and parents:
                self._fail("authoritative_leaf_has_dependencies")
            if src.kind=="assistant" and Source("user",src.operation) not in parents:
                self._fail("assistant_input_source_required")
            if src.kind in ("summary","claim") and not parents:
                self._fail("derived_component_requires_source")
            previous=self._direct.get(src)
            if previous is not None:
                if previous!=parents:self._fail("component_history_conflict")
                return self._revision
            # Count unresolved referenced IDs and pre-arrival withdrawals too.
            novel=({src}|set(parents))-self._known
            if len(self._known)+len(novel)>self._node_cap or self._edges+len(parents)>self._edge_cap:
                self._fail("component_capacity")
            self._known.update(novel)
            self._direct[src]=parents
            self._edges+=len(parents)
            for p in parents:self._children[p].add(src)
            if src in self._revoked or any(p in self._blocked for p in parents):
                self._propagate_blocked((src,))
            else:
                self._propagate_ready((src,))
            self._revision+=1
            return self._revision

    def withdraw(self,src):
        """An authoritative tombstone (possibly arriving before the component)."""
        with self._gate:
            self._check();src=self._source(src)
            if src in self._revoked:return self._revision
            if src not in self._known and len(self._known)>=self._node_cap:
                self._fail("component_capacity")
            self._known.add(src)
            self._revoked.add(src)
            self._propagate_blocked((src,))
            self._revision+=1
            return self._revision

    def withdraw_turn(self,operation):
        """Delete BOTH authored sides; a dependent output's user source stays independent."""
        with self._gate:
            for kind in ("user","assistant"):self.withdraw(Source(kind,operation))
            return self._revision

    def permits(self,sources,*,revision):
        """Recheck exact graph revision and every admitted component before use.

        True is provenance eligibility only, NOT a user/grant or visibility decision.
        Ledger identity, actual source text/version/current state, privacy and rollback
        floor still must be checked by the host.
        """
        with self._gate:
            self._check()
            if type(revision) is not int or revision!=self._revision:return False
            if type(sources) not in (tuple,list) or len(sources)>MAX_DIRECT:return False
            return all(type(s) is Source and s in self._ready for s in sources)

    def status(self,src):
        with self._gate:
            self._check()
            if type(src) is not Source:raise ValueError("invalid_component_source")
            if src in self._revoked:return "revoked"
            if src in self._blocked:return "dependent_invalid"
            if src in self._ready:return "eligible"
            if src in self._direct:return "pending"
            return "unknown"

    def stats(self):
        with self._gate:
            self._check()
            return {"revision":self._revision,"nodes":len(self._direct),
                    "edges":self._edges,"eligible":len(self._ready),
                    "revoked":len(self._revoked),"invalid":len(self._blocked-self._revoked),
                    "pending":len(set(self._direct)-self._ready-self._blocked)}

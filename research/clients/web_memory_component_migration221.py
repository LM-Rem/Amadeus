"""Plan-only synthetic AMF1 to component provenance migration assessment.

Never accepts a path, existing production DB, actual provider, or writes target.
The process must own both in-memory #145 fixture handles and both writers stopped.
"""
from contextlib import ExitStack
from dataclasses import dataclass
from collections import Counter
from hashlib import sha256
import json
from uuid import uuid4

from .web_amf2_migration145 import _owned
from amadeus.web_chat_migration import _snapshots


@dataclass(frozen=True,repr=False)
class Decision:
    node: str
    seq: int
    operation: str
    category: str
    reason: str


@dataclass(frozen=True,repr=False)
class SyntheticPlan:
    decisions: tuple[Decision,...]
    lineage: str

    def public(self):
        kinds=Counter(d.category for d in self.decisions)
        return {"synthetic_only":True,"production_cutover_allowed":False,
                "active_legacy_chat_count":0,"event_count":len(self.decisions),
                "counts":dict(sorted(kinds.items()))}


def _classify(events):
    retired={e["id"] for e in events if e["action"]=="delete" or e["action"]=="agenda" and e["body"] is None}
    current={}
    for e in events:
        if e["action"]!="agenda" or e["body"] is None or e["id"] in retired:
            continue
        key=(e["modified_ms"],e["counter"],e["node"],e["op_id"])
        if e["id"] not in current or key>current[e["id"]][0]:
            current[e["id"]]=(key,e)
    out=[]
    for e in events:
        action,body=e["action"],e["body"]
        if action=="delete":
            kind,reason="withdrawal_control","authoritative_tombstone"
        elif action=="agenda":
            if e["id"] in retired or body is None:
                kind,reason="retired_agenda_version","do_not_reconstruct"
            elif current[e["id"]][1]["op_id"]==e["op_id"] and current[e["id"]][1]["node"]==e["node"]:
                kind,reason="current_agenda_candidate","exact_authoritative_revision"
            else:
                kind,reason="historical_agenda_version","history_only"
        elif action=="chat":
            # Old ordinary AMF1 has user text and a reply but not the actual history
            # closure. Protect native component input from undocumented derivatives.
            if body["withdrawn"] or body["answer"] is None:
                kind,reason="legacy_blocked","withdrawn_or_unavailable"
            elif any(a not in current or (current[a][1]["node"],current[a][1]["op_id"])!=(node,version)
                     for a,node,version in body["sources"]):
                kind,reason="legacy_blocked","agenda_revision_mismatch"
            else:
                kind,reason="legacy_inspection_only","history_provenance_unknown"
        else:
            raise ValueError("unknown_source_action")
        out.append(Decision(e["node"],e["seq"],e["op_id"],kind,reason))
    return tuple(out)


def plan_fixture(f):
    if not _owned(f) or not f.stopped or not all(p.done.is_set() for p in (f.cloud,f.pc)):
        raise ValueError("owned_stopped_synthetic_fixture_required")
    with ExitStack() as stack:
        snaps=_snapshots(stack,f.root,f.expected)
        events=snaps["cloud"][2]
        # The source inspector established exact event identity/equality and stop locks.
        # Internal digest is only to bind this private process's plan, never printed.
        lineage=sha256(json.dumps(events,ensure_ascii=True,sort_keys=True,separators=(",",":")).encode()).hexdigest()
        return SyntheticPlan(_classify(events),lineage)


def assert_current(f,plan):
    if type(plan) is not SyntheticPlan or plan_fixture(f)!=plan:
        raise ValueError("stale_or_changed_synthetic_plan")
    return True

@dataclass(repr=False)
class Candidate:
    pair: str
    cloud: object
    pc: object
    agendas: dict
    user_refs: dict
    report: dict

    def close(self):
        self.cloud.close();self.pc.close()


def build_fixture_candidate(f,plan,*,allow_legacy_user_ops=()):
    """Synthetic-only target construction. Explicitly selected independent user originals
    may be re-admitted; never infer legacy assistant provenance or clone unknown answers.
    No production path, no activation, no data overwrite or external provider.
    """
    from amadeus import web_memory_component_store as new
    if type(plan) is not SyntheticPlan or type(allow_legacy_user_ops) not in (tuple,list):
        raise ValueError("explicit_synthetic_plan_required")
    if not _owned(f) or not f.stopped or not all(p.done.is_set() for p in (f.cloud,f.pc)):
        raise ValueError("owned_stopped_synthetic_fixture_required")
    requested=set(allow_legacy_user_ops)
    if len(requested)!=len(allow_legacy_user_ops):
        raise ValueError("duplicate_legacy_admission")
    root=f.root/"component221"
    witness=f.root/"component221-witness"
    if root.exists() or witness.exists():
        raise ValueError("new_component_candidate_required")
    with ExitStack() as stack:
        snaps=_snapshots(stack,f.root,f.expected)
        events=snaps["cloud"][2]
        lineage=sha256(json.dumps(events,ensure_ascii=True,sort_keys=True,separators=(",",":")).encode()).hexdigest()
        if SyntheticPlan(_classify(events),lineage)!=plan:
            raise ValueError("stale_or_changed_synthetic_plan")
        classes={(d.node,d.seq):d.category for d in plan.decisions}
        legacy={}
        for e in events:
            if e["action"]!="chat" or classes[e["node"],e["seq"]]!="legacy_inspection_only":
                continue
            prior=legacy.get(e["op_id"])
            if prior is None or _order(e)>_order(prior):legacy[e["op_id"]]=e
        for op in requested:
            item=legacy.get(op)
            # Source-version dependent old messages cannot be re-admitted as independent leaves.
            if not item or item["body"]["sources"] or item["body"]["withdrawn"]:
                raise ValueError("legacy_user_re_admission_refused")
        versions={}
        for e in events:
            if classes[e["node"],e["seq"]] in ("current_agenda_candidate","historical_agenda_version"):
                versions.setdefault(e["id"],[]).append(e)
        epochs={(e["node"],e["seq"]):i for group in versions.values()
               for i,e in enumerate(sorted(group,key=_order),1)}
        pair=str(uuid4())
        root.mkdir(mode=0o700);witness.mkdir(mode=0o700)
        # Candidate is for inspection/isolated tests, not an activation marker.
        (root/"INSPECTION_ONLY").write_text("owned synthetic conversion only\n",encoding="ascii")
        stores={}
        agenda_refs={};user_refs={}
        try:
            for node in ("cloud","pc"):
                stores[node]=new.ComponentStore.initialize(root/(node+".sqlite3"),witness/(node+".sqlite3"),
                                                           pair=pair,node=node)
            # Each new emitter gets its own uninterrupted sequence. Author node and
            # original operation/time are preserved; archive offsets are not new sequence IDs.
            for node,store in stores.items():
                selected=[e for e in events if e["node"]==node and (
                    (e["node"],e["seq"]) in epochs or e["action"]=="delete" or
                    e["op_id"] in requested and legacy.get(e["op_id"]) is e)]
                with store._tx(True) as (db,m):
                    for e in selected:
                        seq=m["head"]+1
                        if e["action"]=="agenda":
                            text=json.dumps({"title":e["body"]["title"],"date":e["body"]["date"]},ensure_ascii=False,separators=(",",":"))
                            ref,packet=new._new_add(pair,node,seq,"agenda",e["op_id"],text,
                                agenda=[e["id"],epochs[e["node"],e["seq"]]],recorded_ms=e["modified_ms"])
                            agenda_refs[(node,e["op_id"])]=ref
                        elif e["action"]=="delete":
                            packet=new._event(pair,node,seq,str(uuid4()),"withdraw",
                                              target=["agenda_subject",e["id"]],recorded_ms=e["modified_ms"])
                        else:
                            ref,packet=new._new_add(pair,node,seq,"user",e["op_id"],e["body"]["text"],
                                                     recorded_ms=e["modified_ms"])
                            user_refs[e["op_id"]]=ref
                        store._admit(db,m,packet)
                    if selected:store._bump(db,m)
            # Actual new authenticated-peer ingest contract (in-process synthetic trust only).
            for dst,src in (("pc","cloud"),("cloud","pc")):
                cursor=0
                while batch:=stores[src].export(cursor,mode="normal"):
                    stores[dst].ingest(batch,authenticated_peer=src,mode="normal")
                    cursor=batch[-1]["seq"]
            for node,store in stores.items():
                for ref in user_refs.values():
                    if store.status(ref,mode="normal")!="eligible":
                        raise ValueError("legacy_user_import_not_proven")
                if any(store.status(ref,mode="normal")!="eligible"
                       for node_,op in agenda_refs
                       for ref in (agenda_refs[node_,op],)
                       if any(d.node==node_ and d.operation==op and d.category=="current_agenda_candidate"
                              for d in plan.decisions)):
                    raise ValueError("component_agenda_winner_mismatch")
            return Candidate(pair,stores["cloud"],stores["pc"],agenda_refs,user_refs,
                             {**plan.public(),"re_admitted_user_count":len(user_refs),
                              "legacy_assistant_imported":0,"new_component_candidate":True})
        except BaseException:
            for v in stores.values():v.close()
            # Keep incomplete candidate directories for inspection, do not reuse or delete.
            raise


def _order(e):
    return e["modified_ms"],e["counter"],e["node"],e["op_id"]
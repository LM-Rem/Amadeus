"""Explicit stopped-service recovery for existing independent component withdrawal intent.

No network, provider, automatic launch, database initialization or legacy conversion.
No raw business source is returned. An unresolved remote batch is NOT reconstructed.
"""
from contextlib import closing
import json
import os
from pathlib import Path
from .web_component_persistent_host import validate_existing,_ServiceLease,_regular,_fsync_dir,_unique
from .web_component_external_witness import ComponentExternalWitness
from .web_memory_component_store import ComponentStore,Ref,MAX_BATCH,_wire

MODE="normal"
FIELDS=("id","node","seq","action","component","target","seal")


def _pending_path(w,store):return w.path.with_name(w.path.name+"."+store.node+".ingress-pending")


def _local_pending(w,store):
    with closing(w._connect(False)) as con:
        return con.execute("SELECT event,kind,op FROM intent WHERE node=?",(store.node,)).fetchall()


def _existing(spec,fixture):
    return validate_existing(spec,synthetic_fixture=fixture)


def recover_local(spec,expected_event,*,allow_recovery=False,synthetic_fixture=False):
    """Only the previously durable exact local intent may be completed, once.

    ``expected_event`` is an operator-confirmed opaque operation ID, not a new
    target. Opening an older store, another intent, or an ingress pending refuses.
    No caller can use this method to initiate a new withdrawal.
    """
    if allow_recovery is not True:raise ValueError("explicit_recovery_required")
    cfg=_existing(spec,synthetic_fixture)
    with _ServiceLease(cfg.state) as lease:
        w=ComponentExternalWitness(cfg.witness,cfg.pair)
        with closing(ComponentStore(cfg.data,cfg.floor,pair=cfg.pair,node=cfg.node)) as s,s._lock,w._lock:
            if os.path.lexists(_pending_path(w,s)):raise ValueError("external_ingress_pending")
            pending=_local_pending(w,s)
            if len(pending)!=1 or pending[0][0]!=expected_event:raise ValueError("exact_existing_intent_required")
            event,kind,op=pending[0]
            # assess checks floor/stamp, prior tombstones and denied refs BEFORE
            # reporting the unresolved current intent. All other failures abort.
            try:w.assess(s)
            except ValueError as exc:
                if exc.args!=("external_withdrawal_pending",):raise
            lease.check()
            # No new identity minted, and native withdraw checks conflict/replay.
            w.withdraw(s,event,kind,op)
            if _local_pending(w,s):raise ValueError("recovery_not_completed")
            lease.check()
            return {"ok":True,"type":"local_existing_withdrawal","revision":s.stats(mode=MODE)["revision"],"replayed":True}


def recover_completed_ingress(spec,*,allow_recovery=False,synthetic_fixture=False):
    """Clear only an already-applied remote erasure intent. Never resend a batch.

    Validate exact stored authenticated packet envelope and absent body for every
    recorded target, independent rollback witness, then clear the same marker.
    Missing targets require a separate authenticated-peer repair, no guess.
    """
    if allow_recovery is not True:raise ValueError("explicit_recovery_required")
    cfg=_existing(spec,synthetic_fixture)
    with _ServiceLease(cfg.state) as lease:
        w=ComponentExternalWitness(cfg.witness,cfg.pair)
        with closing(ComponentStore(cfg.data,cfg.floor,pair=cfg.pair,node=cfg.node)) as s,s._lock,w._lock:
            if _local_pending(w,s):raise ValueError("external_withdrawal_pending")
            w.assess(s)
            path=_regular(_pending_path(w,s),protected=True);initial=path.stat()
            if initial.st_size>MAX_BATCH*4096:raise ValueError("invalid_ingress_intent")
            try:obj=json.loads(path.read_text(encoding="ascii"),object_pairs_hook=_unique)
            except (ValueError,UnicodeError):raise ValueError("invalid_ingress_intent") from None
            if (type(obj) is not dict or set(obj)!={"pair","node","targets"} or obj["pair"]!=s.pair or obj["node"]!=s.node
                    or type(obj["targets"]) is not list or not 1<=len(obj["targets"])<=MAX_BATCH):
                raise ValueError("invalid_ingress_intent")
            with s._tx() as (db,meta):
                seen=set()
                for item in obj["targets"]:
                    if (type(item) is not dict or set(item)!=set(FIELDS) or item["node"]!=s.peer or type(item["seq"]) is not int
                            or not 1<=item["seq"]<=meta["received"] or item["seq"] in seen):raise ValueError("incomplete_ingress_intent")
                    seen.add(item["seq"])
                    # Never select body text, only its NULL state.
                    row=db.execute("SELECT wire,body IS NULL FROM events WHERE node=? AND seq=?",(s.peer,item["seq"])).fetchone()
                    if not row or row[1]!=1:raise ValueError("incomplete_ingress_intent")
                    envelope=_wire({**json.loads(row[0]),"body":None},s.pair,s.peer)
                    if {k:envelope[k] for k in FIELDS}!=item:raise ValueError("incomplete_ingress_intent")
                    if item["action"]=="add":
                        ref=Ref.from_wire(item["component"])
                        state=db.execute("SELECT state FROM refs WHERE key=?",(ref.key,)).fetchone()
                        if not state or tuple(state)!=("invalid",):raise ValueError("incomplete_ingress_intent")
                    elif item["action"]=="withdraw":
                        if any(not db.execute("SELECT 1 FROM dead WHERE kind=? AND op=?",v).fetchone()
                               for v in w._required(*item["target"])):raise ValueError("incomplete_ingress_intent")
                    else:raise ValueError("invalid_ingress_intent")
            lease.check();w.assess(s,advance=True)
            current=_regular(path,protected=True).stat()
            if (initial.st_dev,initial.st_ino,initial.st_size,initial.st_mtime_ns)!=(current.st_dev,current.st_ino,current.st_size,current.st_mtime_ns):
                raise ValueError("external_ingress_pending")
            path.unlink();_fsync_dir(path.parent)
            return {"ok":True,"type":"completed_ingress_erasure","targets":len(seen),"revision":s.stats(mode=MODE)["revision"],"replayed":False}

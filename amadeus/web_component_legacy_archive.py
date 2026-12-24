"""Owner-only AMF1 archive review candidate, deliberately synthetic-only.

No old body enters a native component, retrieval index, prompt, media, or QQ.
Reads only #252 detached approved cold shadows and only with current owner
authorization, both converged native nodes, and exact independent witness.
Production cross-machine approval/lease is not implemented; no HTTP mount.
"""
from collections import OrderedDict
from contextlib import contextmanager,closing
from dataclasses import dataclass
from pathlib import Path
from tempfile import gettempdir
from threading import RLock
from time import monotonic
from uuid import uuid4
import json,os,re

from .web_component_offline_migration import (
    Selection,_verified,_write_new,_small_json,_path,_sha,_hash,_uuid,_hex,_order,
)
from .web_memory_component_store import ComponentStore,Ref,_wire
from .web_component_external_witness import ComponentExternalWitness

FORMAT="amadeus-legacy-owner-review-fixture-v1"
SYNTHETIC_MARKER="SYNTHETIC_264"
M="normal"
NODES=("cloud","pc")
CURSOR_TTL=120
MAX_CURSORS=64
MAX_PAGE=12

def need(ok,code):
    if not ok:raise ValueError(code)

@dataclass(frozen=True,repr=False)
class ArchiveAccess:
    """Created by trusted owner host after step-up, never from client JSON.
    guard holds that host's current session/normal-mode permission boundary;
    allowed rechecks in it. assistant_allowed is additional explicit permission.
    """
    owner_binding:str
    session:str
    mode:str
    guard:object
    allowed:object
    assistant_allowed:object=None
    def __post_init__(self):
        _uuid(self.owner_binding);_uuid(self.session)
        need(self.mode in ("normal","private") and callable(self.guard) and callable(self.allowed)
             and (self.assistant_allowed is None or callable(self.assistant_allowed)),"invalid_archive_access")

def _allowed(access,*,owner=None):
    need(type(access) is ArchiveAccess and access.mode==M and (owner is None or access.owner_binding==owner)
         and access.allowed() is True,"archive_owner_review_required")

@contextmanager
def _authority(access,*,owner=None,assistant=False):
    need(type(access) is ArchiveAccess and access.mode==M,"archive_owner_review_required")
    need(type(assistant) is bool,"invalid_archive_review")
    with access.guard():
        _allowed(access,owner=owner)
        if assistant:
            need(access.assistant_allowed is not None and access.assistant_allowed() is True,"explicit_old_assistant_review_required")
        yield
        _allowed(access,owner=owner)
        if assistant:
            need(access.assistant_allowed() is True,"explicit_old_assistant_review_required")

def _fixture(root,paths):
    # Explicit synthetic marker in an owned temp tree, NOT an authorization
    # marker for any real service. Real production paths are always refused.
    root=_path(root,directory=True)
    temp=Path(gettempdir()).resolve()
    need(temp in root.parents,"synthetic_archive_only")
    try:marker=_path(root/SYNTHETIC_MARKER)
    except (ValueError,OSError):raise ValueError("synthetic_archive_only") from None
    need(marker.read_bytes()==b"isolated synthetic archive review only\n","synthetic_archive_only")
    for p in paths:
        p=Path(p)
        need(p.is_absolute() and p.resolve()==p and root in p.parents,"synthetic_archive_only")
    return root

def _stores(stores,witness):
    need(type(stores) is dict and set(stores)==set(NODES) and type(witness) is ComponentExternalWitness
         and all(isinstance(stores[n],ComponentStore) and stores[n].node==n for n in NODES)
         and stores["cloud"].pair==stores["pc"].pair==witness.pair,"archive_pair_witness_required")
    return witness.pair

def _independent(shadows,stores,witness,receipt):
    # Physical independence is not proven by directory shape. This is only
    # synthetic fixture gating; actual cross-machine failure-domain lease TBD.
    places=tuple(Path(shadows[n]) for n in NODES)+tuple(stores[n].path.parent for n in NODES)+tuple(stores[n].floor.parent for n in NODES)+(witness.path.parent,)
    need(all(a!=b and a not in b.parents and b not in a.parents for i,a in enumerate(places) for b in places[i+1:])
         and Path(receipt).parent==witness.path.parent and Path(receipt)!=witness.path,"archive_independent_witness_path_required")

def _marks(db,meta):
    return {k:meta[k] for k in ("head","received","revision","stamp")}

def _view(store):
    with store._tx() as (db,m):
        need(m["pair"]==store.pair and m["node"]==store.node,"archive_native_binding")
        if db.execute("SELECT 1 FROM components WHERE held<>0 LIMIT 1").fetchone():
            raise ValueError("archive_native_unsettled")
        return (_marks(db,m),{tuple(x) for x in db.execute("SELECT kind,op FROM dead")},
                {x[0]:x[1] for x in db.execute("SELECT key,state FROM refs WHERE state IN ('invalid','retired')")})

@contextmanager
def _pair(stores,witness):
    pair=_stores(stores,witness)
    a,b=stores["cloud"],stores["pc"]
    # Same lock order throughout archive; no network or model while held.
    with a._lock,b._lock,witness._lock:
        for n,s in stores.items():
            need(not os.path.lexists(witness.path.with_name(witness.path.name+"."+n+".ingress-pending")),"archive_ingress_pending")
            witness.assess(s) # does not advance or write
        current={n:_view(s) for n,s in stores.items()}
        ma,da,ia=current["cloud"];mb,db_,ib=current["pc"]
        need(ma["head"]==mb["received"] and ma["received"]==mb["head"] and da==db_ and ia==ib,"archive_native_unsettled")
        def exact():
            with closing(witness._connect(False)) as w:
                need(not w.execute("SELECT 1 FROM intent LIMIT 1").fetchone(),"archive_withdrawal_pending")
                for n,(m,dead,invalid) in current.items():
                    actual=w.execute("SELECT head,received,revision,stamp FROM state WHERE pair=? AND node=?",(pair,n)).fetchone()
                    need(actual==tuple(m[k] for k in ("head","received","revision","stamp")),"archive_exact_witness_required")
                    need({tuple(x) for x in w.execute("SELECT kind,op FROM dead WHERE node=?",(n,))}==dead
                         and dict(w.execute("SELECT source,state FROM denied WHERE node=?",(n,)))==invalid,"archive_exact_witness_required")
        exact()
        yield {"marks":{n:current[n][0] for n in NODES},"dead":da,"invalid":ia}
        for n,s in stores.items():
            need(not os.path.lexists(witness.path.with_name(witness.path.name+"."+n+".ingress-pending")),"archive_ingress_pending")
            witness.assess(s)
            need(_view(s)==current[n],"archive_view_changed")
        exact()

def _input(shadows,selection_file,manifest_file,stores,witness,receipt,root):
    need(type(shadows) is dict and set(shadows)==set(NODES),"explicit_archive_shadows_required")
    pair=_stores(stores,witness)
    root=_fixture(root,[*shadows.values(),selection_file,manifest_file,receipt,witness.path,
        *(p for n in NODES for p in (stores[n].path,stores[n].floor))])
    _independent(shadows,stores,witness,receipt)
    selection_file=_path(selection_file);manifest_file=_path(manifest_file)
    need(selection_file!=manifest_file and all(Path(shadows[n]) not in selection_file.parents and Path(shadows[n]) not in manifest_file.parents for n in NODES)
         and selection_file!=witness.path and manifest_file!=witness.path,"archive_approval_file_path")
    sh=_sha(selection_file);mh=_sha(manifest_file)
    selection=Selection.read(selection_file);manifest=_small_json(manifest_file)
    need(sh==_sha(selection_file) and mh==_sha(manifest_file),"archive_approval_file_changed")
    need(type(manifest) is dict and set(manifest)=={"format","approval","pair","source_lineage","selected_digest","target_manifest","inspection_only","production_cutover_allowed"}
         and manifest["format"]=="amadeus-s5-offline-inspection-v1" and manifest["approval"]==selection.approval
         and manifest["pair"]==pair and manifest["selected_digest"]==_hash(sorted(selection.readmitted_user_ops))
         and manifest["inspection_only"] is True and manifest["production_cutover_allowed"] is False,"archive_conversion_manifest_required")
    for k in ("source_lineage","selected_digest","target_manifest"):_hex(manifest[k])
    return selection,manifest,sh,mh

def _conversion_rows(store):
    with store._tx() as (db,_):
        rows=[tuple(r) for r in db.execute("SELECT node,seq,wire,body FROM events ORDER BY node,seq")]
        for n,seq,wire,body in rows:_wire({**json.loads(wire),"body":body},store.pair,n)
        need(not db.execute("SELECT 1 FROM components WHERE kind NOT IN ('agenda','user') LIMIT 1").fetchone(),"archive_unknown_conversion_component")
        refs={r.operation:r for (k,) in db.execute("SELECT key FROM components WHERE kind='user'") for r in (Ref.from_wire(k.split("|")),)}
        return _hash(rows),refs

def _receipt_for(shadows,events,selection,manifest,sh,mh,view,selected,*,review_approval,owner_binding):
    return {"format":FORMAT,"synthetic_only":True,"approval":selection.approval,"review_approval":review_approval,
        "owner_binding":owner_binding,"pair":manifest["pair"],"source_lineage":_hash(events),
        "selected_digest":manifest["selected_digest"],"target_manifest":manifest["target_manifest"],
        "shadow_markers":{n:shadows[n].marker_hash for n in NODES},"selection_sha":sh,"manifest_sha":mh,
        "selected_refs":[selected[k].wire() for k in sorted(selected)],"initial_marks":view["marks"]}

def accept_fixture_archive(shadows,*,selection_file,manifest_file,stores,witness,receipt,review_approval,access,synthetic_root=None):
    """Explicit first-state owner approval fixture, binds #252 exact target
    and cold sources to separate witness-domain receipt. No promotion/service.
    After writes, never re-mint from a restored original target.
    """
    need(synthetic_root is not None,"synthetic_archive_only")
    _uuid(review_approval)
    receipt=_path(receipt,exists=False)
    with _authority(access):
        selection,manifest,sh,mh=_input(shadows,selection_file,manifest_file,stores,witness,receipt,synthetic_root)
        with _pair(stores,witness) as view:
            need(review_approval!=selection.approval and review_approval!=manifest["pair"],"separate_archive_review_required")
            with _verified(shadows["cloud"],shadows["pc"],selection) as (objects,events,dead,live,legacy,report):
                need(_hash(events)==manifest["source_lineage"],"archive_source_lineage_mismatch")
                ra,ca=_conversion_rows(stores["cloud"]);rb,cb=_conversion_rows(stores["pc"])
                need(ra==rb==manifest["target_manifest"] and ca==cb and set(ca)==set(selection.readmitted_user_ops),
                     "archive_exact_conversion_acceptance_required")
                for op,ref in ca.items():
                    e=legacy[op];need(ref.origin==e["node"] and ref.kind=="user","archive_selected_source_mismatch")
                    for s in stores.values():
                        c=s.describe(ref,mode=M)
                        need(not c.parents and c.text==e["body"]["text"] and c.recorded_ms==e["modified_ms"],"archive_selected_source_mismatch")
                obj=_receipt_for(objects,events,selection,manifest,sh,mh,view,ca,review_approval=review_approval,owner_binding=access.owner_binding)
            _allowed(access)
            need(sh==_sha(selection_file) and mh==_sha(manifest_file),"archive_approval_file_changed")
            _write_new(receipt,obj) # no body, strictly separate private witness domain
            return {"acceptance_sha":_sha(receipt),"pair":manifest["pair"],"selected_count":len(ca),
                    "inspection_only":True,"production_allowed":False}

def _read_receipt(receipt,expected):
    _hex(expected);need(_sha(receipt)==expected,"archive_acceptance_changed")
    o=_small_json(receipt,512*1024);need(_sha(receipt)==expected,"archive_acceptance_changed")
    keys={"format","synthetic_only","approval","review_approval","owner_binding","pair","source_lineage","selected_digest","target_manifest",
        "shadow_markers","selection_sha","manifest_sha","selected_refs","initial_marks"}
    need(type(o) is dict and set(o)==keys and o["format"]==FORMAT and o["synthetic_only"] is True,"archive_acceptance_required")
    for k in ("approval","review_approval","owner_binding","pair"):_uuid(o[k])
    need(len({o["approval"],o["review_approval"],o["pair"]})==3,"archive_acceptance_required")
    for k in ("source_lineage","selected_digest","target_manifest","selection_sha","manifest_sha"):_hex(o[k])
    need(type(o["shadow_markers"]) is dict and set(o["shadow_markers"])==set(NODES),"archive_acceptance_required")
    for h in o["shadow_markers"].values():_hex(h)
    need(type(o["selected_refs"]) is list and len(o["selected_refs"])<=2048,"archive_acceptance_required")
    selected={r.operation:r for v in o["selected_refs"] for r in (Ref.from_wire(v),)}
    need(len(selected)==len(o["selected_refs"]) and all(x.kind=="user" for x in selected.values())
         and _hash(sorted(selected))==o["selected_digest"],"archive_acceptance_required")
    need(type(o["initial_marks"]) is dict and set(o["initial_marks"])==set(NODES),"archive_acceptance_required")
    for m in o["initial_marks"].values():
        need(type(m) is dict and set(m)=={"head","received","revision","stamp"}
             and all(type(m[k]) is int and m[k]>=0 for k in ("head","received","revision")),"archive_acceptance_required")
        _hex(m["stamp"])
    return o,selected

def _native_source(store,origin,op,subject):
    with store._tx() as (db,_):
        r=db.execute("SELECT key FROM components WHERE kind='agenda' AND origin=? AND op=? AND subject=? AND held=0",(origin,op,subject)).fetchone()
    if not r:return None
    ref=Ref.from_wire(r[0].split("|"))
    try:return store.describe(ref,mode=M)
    except ValueError:return None

class ArchiveReview:
    """Synthetic only, no transport/mount/search/model methods. Owner UI
    adapter must retain trusted access guard through actual response serialization.
    """
    def __init__(self,shadows,*,selection_file,manifest_file,stores,witness,receipt,acceptance_sha,review_approval,synthetic_root=None,clock=monotonic):
        need(synthetic_root is not None and callable(clock),"synthetic_archive_only")
        need(type(shadows) is dict and set(shadows)==set(NODES),"explicit_archive_shadows_required")
        _stores(stores,witness)
        self.shadows=dict(shadows);self.stores=dict(stores);self.witness=witness
        self.root=_fixture(synthetic_root,[*shadows.values(),selection_file,manifest_file,receipt,witness.path,*(p for n in NODES for p in (stores[n].path,stores[n].floor))])
        self.selection_file=Path(selection_file);self.manifest_file=Path(manifest_file);self.receipt=_path(receipt);self.acceptance_sha=_hex(acceptance_sha)
        self.review_approval=_uuid(review_approval);self.clock=clock;self._gate=RLock();self._cursors=OrderedDict()
        # Reading receipt only, no cold plaintext before current owner guard.
        self._o,self._selected=_read_receipt(self.receipt,self.acceptance_sha)
        need(self._o["review_approval"]==review_approval and self._o["pair"]==_stores(self.stores,witness),"archive_acceptance_binding")
        _independent(self.shadows,self.stores,witness,self.receipt)
    def clear(self):
        with self._gate:self._cursors.clear()
    def _match_marks(self,current):
        for n in NODES:
            old,new=self._o["initial_marks"][n],current[n]
            need(all(new[k]>=old[k] for k in ("head","received","revision")) and
                (new["revision"]!=old["revision"] or new["stamp"]==old["stamp"]),"archive_after_acceptance_rollback")
    @contextmanager
    def _open(self,access,assistant):
        o=self._o
        _fixture(self.root,[*self.shadows.values(),self.selection_file,self.manifest_file,self.receipt,self.witness.path,*(p for n in NODES for p in (self.stores[n].path,self.stores[n].floor))])
        with _authority(access,owner=o["owner_binding"],assistant=assistant),self._gate,_pair(self.stores,self.witness) as view:
            try:
                self._match_marks(view["marks"])
                reread,selected=_read_receipt(self.receipt,self.acceptance_sha)
                need(reread==o and selected==self._selected,"archive_acceptance_changed")
                selection,manifest,sh,mh=_input(self.shadows,self.selection_file,self.manifest_file,self.stores,self.witness,self.receipt,self.root)
                need((selection.approval,manifest["source_lineage"],manifest["selected_digest"],manifest["target_manifest"],sh,mh)==
                    (o["approval"],o["source_lineage"],o["selected_digest"],o["target_manifest"],o["selection_sha"],o["manifest_sha"]),
                    "archive_acceptance_binding")
                with _verified(self.shadows["cloud"],self.shadows["pc"],selection) as (objects,events,old_dead,live,legacy,report):
                    need(_hash(events)==o["source_lineage"] and {n:objects[n].marker_hash for n in NODES}==o["shadow_markers"],"archive_source_lineage_mismatch")
                    for op,r in selected.items():
                        if ("user",op) in view["dead"] or r.key in view["invalid"]:continue
                        old=legacy[op]
                        for s in self.stores.values():
                            c=s.describe(r,mode=M)
                            need(c.text==old["body"]["text"] and c.recorded_ms==old["modified_ms"] and not c.parents,"archive_selected_source_mismatch")
                    # Even unrelated tombstones or retired/unknown sources make
                    # unverifiable old assistant dependencies unsafe. Fail closed
                    # for all old answers, not just a row with a known dependency.
                    hide_answers=bool(old_dead or view["dead"] or view["invalid"] or report["legacy_chat_blocked"])
                    visible=[];items=[]
                    agenda_sources={e["op_id"]:e for e in events if e["action"]=="agenda"}
                    for e in sorted((x for x in events if x["action"]=="chat"),key=_order,reverse=True):
                        b=e["body"];op=e["op_id"]
                        if b["answer"] is None or b["withdrawn"] or ("user",op) in view["dead"]:continue
                        if op in selected and selected[op].key in view["invalid"]:continue
                        valid=True
                        for subject,origin,vers in b["sources"]:
                            if ("agenda_subject",subject) in view["dead"] or ("agenda",vers) in view["dead"]:valid=False;break
                            original=agenda_sources.get(vers)
                            candidates=[_native_source(s,origin,vers,subject) for s in self.stores.values()]
                            if original is None or original["id"]!=subject or original["node"]!=origin or original["body"] is None or any(c is None for c in candidates):
                                valid=False;break
                            a,z=candidates
                            if a.ref!=z.ref or a.recorded_ms!=z.recorded_ms or a.recorded_ms!=original["modified_ms"] or any(
                                json.loads(c.text)!=original["body"] for c in candidates):
                                valid=False;break
                        if not valid:
                            # Any archived dependency which cannot be proved
                            # against *both* real native versions makes all
                            # unknown assistant history unsafe, even if a
                            # superficially unrelated answer sorted earlier.
                            hide_answers=True;continue
                        visible.append(e)
                    for e in visible:
                        b=e["body"];op=e["op_id"]
                        can_answer=assistant and not hide_answers and ("assistant",op) not in view["dead"]
                        items.append({"operation":op,"origin":e["node"],"recorded_ms":e["modified_ms"],
                            "user_text":b["text"],"archive_only":True,"selected_native_user":op in selected,
                            "assistant_text":b["answer"] if can_answer else None,
                            "assistant_state":"unknown_provenance_review_only" if can_answer else "withheld",
                            "assistant_model_eligible":False,"archive_model_eligible":False})
                    stamp=_hash({"marks":view["marks"],"acceptance":self.acceptance_sha,"assistant":assistant})
                    yield stamp,items,hide_answers
                _allowed(access,owner=o["owner_binding"])
                need(_sha(self.receipt)==self.acceptance_sha and sh==_sha(self.selection_file) and mh==_sha(self.manifest_file),"archive_acceptance_changed")
            except BaseException:
                self._cursors.clear()
                raise
    def page(self,access,*,limit=MAX_PAGE,cursor=None,assistant=False):
        need(type(limit) is int and 1<=limit<=MAX_PAGE and (cursor is None or type(cursor) is str and len(cursor)==36),"invalid_archive_page")
        with self._open(access,assistant) as (stamp,items,hide):
            now=self.clock();offset=0
            for k,(_,_,_,_,at) in list(self._cursors.items()):
                if now-at>CURSOR_TTL:self._cursors.pop(k,None)
            if cursor is not None:
                request=self._cursors.pop(cursor,None)
                need(request is not None and request[:3]==(stamp,access.session,limit),"stale_archive_cursor")
                offset=request[3]
            selected=items[offset:offset+limit];nxt=None
            if offset+len(selected)<len(items):
                while len(self._cursors)>=MAX_CURSORS:self._cursors.popitem(last=False)
                nxt=str(uuid4());self._cursors[nxt]=(stamp,access.session,limit,offset+len(selected),now)
            return {"items":selected,"next_cursor":nxt,"archive_only":True,
                    "old_assistant_withdrawal_blocked":hide,"model_eligible":False,"production_allowed":False}
    def source(self,access,*,origin,operation,assistant=False):
        need(origin in NODES,"invalid_archive_source");_uuid(operation)
        with self._open(access,assistant) as (_,items,__):
            for item in items:
                if item["operation"]==operation and item["origin"]==origin:return item
            raise ValueError("archive_source_unavailable")

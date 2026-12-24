"""Cold, forward-only renewal of an already enrolled native pair.

Same old physical domains, pair, epoch, root/owner and node public identities.
No data migration, empty provisioning, service start, network or extra channel
authorization. Caller is an explicitly approved trusted offline operator and
must establish the same persistent retired-writer fence as #282. This module
owns the existing local service lease and never replaces ledger files.
"""
from contextlib import closing,contextmanager,ExitStack
from copy import deepcopy
from pathlib import Path
import os,sqlite3

from . import web_component_formal_dual as f,web_component_formal_activation as a,web_component_dual_witness as dual
from . import web_transport as wire
from .web_component_external_witness import ComponentExternalWitness
from .web_component_online_witness import _path
from .web_component_persistent_host import WitnessBoundStore,_ServiceLease,_separate,_directory,_regular,_no_inspection

FMT="amadeus-s5-forward-renewal-320-v1"
SCOPE="same-identities-native-ledger-forward-only"
MAX_AGE=24*60*60*1000
NODES=dual.NODES
def need(ok,code):
    if not ok:raise ValueError(code)

def _profile_copy(profile):
    need(type(profile) is f.FormalDualProfile,"renewal_formal_profile_required")
    return f.FormalDualProfile(profile.anchor,deepcopy(profile.enrollment),deepcopy(profile.boot_grant),profile.crypto)

def historical(profile):
    # Signature validity at the actual old signed window, NOT permission to
    # start service or use expired TLS. This function is used only for a cold
    # old ledger observation/explicit forward migration. New profile must
    # validate at the current time separately.
    need(type(profile) is f.FormalDualProfile,"renewal_formal_profile_required")
    profile=_profile_copy(profile)
    return profile.validate(now_ms=a._n(a._envelope(profile.boot_grant)["from_ms"]))

def _ledger_shape(d,*,e,b,node):
    peer="cloud" if node=="pc" else "pc"
    a._obj(d,("binding","pair","epoch","node","peer","sequence","retained"))
    need((d["binding"],d["pair"],d["epoch"],d["node"],d["peer"])==(b,e["pair"],e["epoch"],node,peer),"renewal_ledger_binding")
    a._n(d["sequence"]);dual._later(e["initial"][peer],d["retained"])
    return d

def _signature_input(role,payload):
    # Reuse the enrolled encrypted signer only within its existing permitted
    # signature domain. Exact, different document shape cannot parse as a
    # normal hello or boot grant. Sign a digest rather than potentially large
    # withdrawal metadata (the existing signer has a fixed input cap).
    kind="boot-grant" if role=="owner" else "hello"
    return f.message(kind,{"domain":FMT,"scope":SCOPE,"role":role,"digest":a.digest(payload)})

def _receipt(old,receipts,node,request,now):
    e,g,b=historical(old)
    env=deepcopy(receipts[node]);p=a._obj(a._envelope(env),("format","scope","node","pair","epoch","old_binding","request","observed_ms","location_sha256","native","ledger"))
    need((p["format"],p["scope"],p["node"],p["pair"],p["epoch"],p["old_binding"],p["request"])==
         (FMT,SCOPE,node,e["pair"],e["epoch"],b,request),"renewal_receipt_binding")
    a._hex(p["location_sha256"]);a._uuid(p["request"])
    need(0<=now-a._n(p["observed_ms"])<=MAX_AGE,"renewal_receipt_expired")
    dual._later(e["initial"][node],p["native"]);_ledger_shape(p["ledger"],e=e,b=b,node=node)
    old.crypto.verify(e["roles"][node]["key"],_signature_input(node,p),env["signature"])
    return p

def review(old,new,receipts,request,*,now_ms=None):
    """Metadata-only review; there is NO authority implied by this output."""
    now=f._now() if now_ms is None else a._n(now_ms)
    old,new=_profile_copy(old),_profile_copy(new);receipts=deepcopy(receipts)
    a._uuid(request);a._obj(receipts,NODES)
    oe,og,ob=historical(old);ne,ng,nb=new.validate(now_ms=now)
    need(old.anchor==new.anchor and oe["roles"]==ne["roles"] and
         (oe["root"],oe["pair"],oe["epoch"],oe["purpose"])==(ne["root"],ne["pair"],ne["epoch"],ne["purpose"]),
         "renewal_identity_change_not_supported")
    need(og["from_ms"]<=now and ng["from_ms"]>=og["from_ms"] and nb!=ob and ng["approval"]!=og["approval"] and
         (oe["lanes"]!=ne["lanes"] or ng["until_ms"]>og["until_ms"]),"renewal_distinct_forward_grant_required")
    p={n:_receipt(old,receipts,n,request,now) for n in NODES}
    need(p["pc"]["location_sha256"]!=p["cloud"]["location_sha256"],"renewal_distinct_node_locations")
    states={n:r["native"] for n,r in p.items()}
    dual._cross(states["pc"],states["cloud"])
    need(dual._settled(states["pc"],states["cloud"]) and a._same(states,ne["initial"]),"renewal_exact_settled_initial_required")
    for n,r in p.items():
        other=r["ledger"]["peer"]
        dual._later(r["ledger"]["retained"],states[other])
        # Both newly observed withdrawal sets must already be present on each
        # node. The new initial state does not lose any older retained proof.
        need(a._n(r["ledger"]["sequence"])<2**63-1,"renewal_sequence_capacity")
    until=min(ng["until_ms"],min(r["observed_ms"]+MAX_AGE for r in p.values()))
    need(now<until,"renewal_review_expired")
    proposal={"format":FMT,"scope":SCOPE,"pair":oe["pair"],"epoch":oe["epoch"],"request":request,
              "old_binding":ob,"new_binding":nb,"new_approval":ng["approval"],"until_ms":until,
              "receipts":{n:a.digest(receipts[n]) for n in NODES},"native_only":True}
    return proposal

def sign_owner(old,new,receipts,request,signer,*,confirmed_digest):
    """Existing owner signing identity + same recovery secret; no new key."""
    old,new=_profile_copy(old),_profile_copy(new);receipts=deepcopy(receipts)
    p=review(old,new,receipts,request)
    need(callable(signer) and confirmed_digest==a.digest(p),"renewal_owner_confirmation_required")
    e,_,_=new.validate()
    sig=signer(_signature_input("owner",p))
    new.crypto.verify(e["roles"]["owner"]["key"],_signature_input("owner",p),sig)
    return {"payload":p,"signature":sig}

def authorized(old,new,receipts,request,approval):
    old,new=_profile_copy(old),_profile_copy(new);receipts=deepcopy(receipts)
    p=review(old,new,receipts,request)
    env=deepcopy(approval)
    need(a._same(a._envelope(env),p),"renewal_owner_approval_mismatch")
    e,_,_=new.validate()
    new.crypto.verify(e["roles"]["owner"]["key"],_signature_input("owner",p),env["signature"])
    return p

def _identity(p):
    s=_path(p).stat()
    return [s.st_dev,s.st_ino]

class ColdRenewalNode:
    """Explicit local scope held exclusively while observing or applying.

    Construct only from existing immutable trusted local installation and
    #282 retire/fence checks; this class does not prove external service
    retirement by itself. No production mutation is exposed as a standalone
    arbitrary-path CLI. The trusted host must recompute new config/evidence
    commitments by its existing verified installation procedure.
    """
    def __init__(self,profile,*,node,data,floor,witness,ledger,ledger_floor,
                 config_sha256,evidence_sha256,signer,fence_check):
        profile=_profile_copy(profile);e,g,b=historical(profile)
        need(node in NODES and callable(signer) and callable(fence_check) and
             (a._hex(config_sha256),a._hex(evidence_sha256))==(g["config_sha256"][node],g["evidence_sha256"][node]),
             "renewal_old_installed_binding")
        self.profile,self.e,self.g,self.binding=profile,e,g,b;self.node=node
        self.paths=tuple(_path(Path(p)) for p in (data,floor,witness,ledger,ledger_floor))
        for p in self.paths:_directory(p.parent,protected=True);_no_inspection(p.parent)
        _separate(*(p.parent for p in self.paths))
        self.files=tuple(tuple(_identity(p)) for p in self.paths);need(len(set(self.files))==len(self.paths),"renewal_file_alias")
        self.signer,self.fence_check=signer,fence_check
        self._stack=None;self.lease=None;self.store=None;self.witness=None
    def __enter__(self):
        need(self._stack is None,"renewal_scope_reentry")
        stack=self._stack=ExitStack()
        try:
            # An existing daily slot must remain the same; never create or
            # delete a lock to steal a running writer. _ServiceLease is the
            # same OS lock as the original installed service.
            _regular(self.paths[0].parent/"component-host.lock",protected=True)
            self.lease=stack.enter_context(_ServiceLease(self.paths[0].parent))
            self._check()
            data,floor,path,*_=self.paths
            self.witness=ComponentExternalWitness(path,self.e["pair"])
            self.store=WitnessBoundStore(data,floor,pair=self.e["pair"],node=self.node,witness=self.witness);stack.callback(self.store.close)
            self._check();return self
        except BaseException:
            self.__exit__(None,None,None);raise
    def __exit__(self,*args):
        if self._stack is not None:
            stack,self._stack=self._stack,None
            try:stack.close()
            finally:self.lease=None;self.store=None;self.witness=None
    def _check(self):
        need(self._stack is not None and type(self.lease) is _ServiceLease,"renewal_cold_scope_required")
        self.lease.check();need(self.fence_check() is None,"renewal_old_writer_fence_required")
        need(tuple(tuple(_identity(p)) for p in self.paths)==self.files,"renewal_local_file_replaced")
        for p in self.paths:_no_inspection(p.parent)
    def _location(self):
        return a.digest({"paths":[str(p) for p in self.paths],"identities":[list(x) for x in self.files]})
    def _snapshot(self):
        self._check()
        s=dual.native_snapshot(self.store,self.witness,self.e["epoch"])
        dual._later(self.e["initial"][self.node],s);return s
    @contextmanager
    def _ledger(self):
        # Always open the existing two independent files and compare their
        # exact documents inside the same attached transaction. Never recover
        # a dirty/split migration by copying one member over the other.
        self._check();path,floor=self.paths[-2:]
        need(not any(os.path.lexists(str(p)+suffix) for p in (path,floor) for suffix in ("-wal","-shm","-journal")),
             "renewal_ledger_hot_journal")
        with closing(sqlite3.connect(path.as_uri()+"?mode=rw",uri=True,isolation_level=None,timeout=5)) as db:
            db.execute("ATTACH DATABASE ? AS floor",(floor.as_uri()+"?mode=rw",))
            db.execute("PRAGMA trusted_schema=OFF")
            for n in ("main","floor"):
                need(db.execute("PRAGMA "+n+".application_id").fetchone()==(dual._APP,) and
                     db.execute("PRAGMA "+n+".journal_mode").fetchone()==("delete",),"renewal_ledger_schema")
                need(db.execute("SELECT type,name FROM "+n+".sqlite_master WHERE name NOT LIKE 'sqlite_%'").fetchall()==[("table","state")],
                     "renewal_ledger_schema")
                need([r[1] for r in db.execute("PRAGMA "+n+".table_info(state)")]==["one","doc"],"renewal_ledger_schema")
                db.execute("PRAGMA "+n+".synchronous=FULL")
            db.execute("BEGIN IMMEDIATE")
            try:
                x=db.execute("SELECT one,doc FROM main.state").fetchall();y=db.execute("SELECT one,doc FROM floor.state").fetchall()
                need(x==y and len(x)==1 and x[0][0]==1 and type(x[0][1]) is str,"renewal_floor_mismatch")
                doc=wire._loads(x[0][1].encode("utf8"))
                yield db,doc
                self._check();db.execute("COMMIT")
            except BaseException:db.execute("ROLLBACK");raise
    def capture(self,request):
        """Detached signed metadata from the actual cold local state."""
        need(self.store is not None,"renewal_cold_scope_required");a._uuid(request)
        with self.store._lock,self._ledger() as (_,doc):
            old=_ledger_shape(doc,e=self.e,b=self.binding,node=self.node)
            native=self._snapshot()
            p={"format":FMT,"scope":SCOPE,"node":self.node,"pair":self.e["pair"],"epoch":self.e["epoch"],
               "request":request,"old_binding":self.binding,"observed_ms":f._now(),"location_sha256":self._location(),
               "native":deepcopy(native),"ledger":deepcopy(old)}
            sig=self.signer(_signature_input(self.node,p))
            self.profile.crypto.verify(self.e["roles"][self.node]["key"],_signature_input(self.node,p),sig)
            need(a._same(self._snapshot(),native),"renewal_native_drift")
            return {"payload":p,"signature":sig}
    def apply(self,new,receipts,request,approval,*,new_config_sha256,new_evidence_sha256):
        """Retain exact actual state; one mutation of original ledger copies.
        A half-completed pair remains closed; an exact repeat is a no-op.
        """
        need(self.store is not None,"renewal_cold_scope_required")
        new=_profile_copy(new);receipts,approval=deepcopy(receipts),deepcopy(approval)
        authorized(self.profile,new,receipts,request,approval)
        e,g,b=new.validate();r=a._envelope(receipts[self.node])
        need((a._hex(new_config_sha256),a._hex(new_evidence_sha256))==(g["config_sha256"][self.node],g["evidence_sha256"][self.node]),
             "renewal_new_installed_binding")
        old=r["ledger"]
        peer=old["peer"];next_doc={**deepcopy(old),"binding":b,"sequence":old["sequence"]+1,"retained":deepcopy(e["initial"][peer])}
        _ledger_shape(next_doc,e=e,b=b,node=self.node);dual._later(old["retained"],next_doc["retained"])
        with self.store._lock,self._ledger() as (db,doc):
            need(self._location()==r["location_sha256"] and a._same(self._snapshot(),r["native"]),"renewal_cold_capture_drift")
            if a._same(doc,next_doc):changed=False
            else:
                need(a._same(doc,old),"renewal_old_floor_changed")
                for n in ("main","floor"):
                    cursor=db.execute("UPDATE "+n+".state SET doc=? WHERE one=1",(a._json(next_doc),))
                    need(cursor.rowcount==1,"renewal_ledger_write")
                    need(db.execute("SELECT doc FROM "+n+".state WHERE one=1").fetchone()==(a._json(next_doc),),"renewal_ledger_write")
                changed=True
            # Exact current native and existing fences must still hold before
            # commit; optional channel ledgers are never opened here.
            need(a._same(self._snapshot(),r["native"]),"renewal_native_drift")
            authorized(self.profile,new,receipts,request,approval)
        # Same standard actual runtime ledger accepts it, not a new schema.
        ledger=f.FormalPeerLedger.open(self.paths[-2],self.paths[-1],profile=new,node=self.node)
        need(a._same(ledger.report(),next_doc),"renewal_postcommit_verification")
        return {"node":self.node,"changed":changed,"sequence":next_doc["sequence"],"binding":b,
                "native_preserved":True,"startup_allowed":False,"external_channels_authorized":False}
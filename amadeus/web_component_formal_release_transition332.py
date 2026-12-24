"""Explicit same-identity source-release transition, cold native core only.

Not an installed command, package selector, or trust-bootstrap replacement.
The trusted local host must attest both immutable slots and their evidence
before constructing ColdReleaseNode, and hold the existing legacy fence.
No new provisioning, rebuild, service start, renewal, or external grants.
"""
from copy import deepcopy

from . import web_component_formal_activation as a
from . import web_component_formal_dual as f
from . import web_component_dual_witness as dual
from . import web_component_formal_renewal320 as cold

FMT="amadeus-s5-release-transition-332-v1"
SCOPE="same-identities-native-release-forward-only"
NODES=dual.NODES
MAX_AGE=cold.MAX_AGE


def need(ok,code):
    if not ok:raise ValueError(code)


def _signature_input(role,payload):
    # The existing encrypted native signer only accepts its role's #280
    # domains. A separate strictly shaped subdomain + scope cannot parse as
    # a normal boot-grant, hello, or #320 renewal signature input.
    kind="boot-grant" if role=="owner" else "hello"
    return f.message(kind,{"domain":FMT,"scope":SCOPE,"role":role,"digest":a.digest(payload)})


def _releases(old_release,new_release):
    a._hex(old_release);a._hex(new_release)
    need(old_release!=new_release,"release_transition_distinct_release_required")
    return {"old":old_release,"new":new_release}


def _receipt(old,receipts,node,request,now):
    e,g,b=old.validate(now_ms=now)
    env=deepcopy(receipts[node])
    p=a._obj(a._envelope(env),("format","scope","node","pair","epoch","request","old_binding",
        "observed_ms","location_sha256","native","ledger","releases","new_config_sha256","new_evidence_sha256"))
    need((p["format"],p["scope"],p["node"],p["pair"],p["epoch"],p["request"],p["old_binding"])==
         (FMT,SCOPE,node,e["pair"],e["epoch"],request,b),"release_transition_receipt_binding")
    a._hex(p["location_sha256"]);a._uuid(p["request"])
    a._obj(p["releases"],("old","new"));_releases(p["releases"]["old"],p["releases"]["new"])
    a._hex(p["new_config_sha256"]);a._hex(p["new_evidence_sha256"])
    # A cold receipt may be reviewed again after a small host clock discrepancy
    # has passed. Do not extend either of the original authorization windows.
    need(0<=now-a._n(p["observed_ms"])<=MAX_AGE,"release_transition_receipt_expired")
    dual._later(e["initial"][node],p["native"])
    cold._ledger_shape(p["ledger"],e=e,b=b,node=node)
    old.crypto.verify(e["roles"][node]["key"],_signature_input(node,p),env["signature"])
    return p


def review(old,new,receipts,request,*,now_ms=None):
    """Validate the exact signed cold pair and return an unsigned preview.

    Old and new release digests in receipts must come from verified immutable
    installations; this library cannot attest an installation by itself.
    The new enrollment is either the SAME signed root document or a freshly
    signed document changing *only* the now-settled initial snapshots.
    """
    now=f._now() if now_ms is None else a._n(now_ms)
    old,new=cold._profile_copy(old),cold._profile_copy(new)
    receipts=deepcopy(receipts);a._uuid(request);a._obj(receipts,NODES)
    oe,og,ob=old.validate(now_ms=now);ne,ng,nb=new.validate(now_ms=now)
    need(old.anchor==new.anchor and a._same({k:v for k,v in oe.items() if k!="initial"},
                                              {k:v for k,v in ne.items() if k!="initial"}),
         "release_transition_enrollment_scope")
    if a._same(oe["initial"],ne["initial"]):
        need(a._same(old.enrollment,new.enrollment),"release_transition_reuse_enrollment_required")
    allowed={"enrollment","approval","config_sha256","evidence_sha256"}
    need(a._same({k:v for k,v in og.items() if k not in allowed},
                 {k:v for k,v in ng.items() if k not in allowed}),
         "release_transition_grant_scope")
    need(nb!=ob and ng["approval"]!=og["approval"] and all(
        ng[k][n]!=og[k][n] for n in NODES for k in ("config_sha256","evidence_sha256")),
        "release_transition_distinct_grant_required")
    p={n:_receipt(old,receipts,n,request,now) for n in NODES}
    need(p["pc"]["location_sha256"]!=p["cloud"]["location_sha256"],"release_transition_distinct_node_locations")
    need(a._same(p["pc"]["releases"],p["cloud"]["releases"]),"release_transition_release_disagrees")
    for n,r in p.items():
        need((r["new_config_sha256"],r["new_evidence_sha256"])==(ng["config_sha256"][n],ng["evidence_sha256"][n]),
             "release_transition_new_installed_binding")
    states={n:r["native"] for n,r in p.items()}
    dual._cross(states["pc"],states["cloud"])
    need(dual._settled(states["pc"],states["cloud"]) and a._same(states,ne["initial"]),
         "release_transition_exact_settled_initial_required")
    for n,r in p.items():
        dual._later(r["ledger"]["retained"],states[r["ledger"]["peer"]])
        need(a._n(r["ledger"]["sequence"])<2**63-1,"release_transition_sequence_capacity")
    until=min(og["until_ms"],min(r["observed_ms"]+MAX_AGE for r in p.values()))
    need(now<until,"release_transition_review_expired")
    return {"format":FMT,"scope":SCOPE,"pair":oe["pair"],"epoch":oe["epoch"],"request":request,
            "releases":deepcopy(p["pc"]["releases"]),"old_binding":ob,"new_binding":nb,
            "new_approval":ng["approval"],"until_ms":until,
            "receipts":{n:a.digest(receipts[n]) for n in NODES},"native_only":True}


def sign_owner(old,new,receipts,request,signer,*,confirmed_digest):
    old,new=cold._profile_copy(old),cold._profile_copy(new);receipts=deepcopy(receipts)
    p=review(old,new,receipts,request)
    need(callable(signer) and confirmed_digest==a.digest(p),"release_transition_owner_confirmation_required")
    e,_,_=new.validate()
    sig=signer(_signature_input("owner",p))
    new.crypto.verify(e["roles"]["owner"]["key"],_signature_input("owner",p),sig)
    return {"payload":p,"signature":sig}


def authorized(old,new,receipts,request,approval):
    old,new=cold._profile_copy(old),cold._profile_copy(new);receipts=deepcopy(receipts)
    p=review(old,new,receipts,request);env=deepcopy(approval)
    need(a._same(a._envelope(env),p),"release_transition_owner_approval_mismatch")
    e,_,_=new.validate()
    new.crypto.verify(e["roles"]["owner"]["key"],_signature_input("owner",p),env["signature"])
    return p


class ColdReleaseNode(cold.ColdRenewalNode):
    """Reuse only the existing cold scope, native snapshot and exact attached
    ledger transaction machinery, NOT the renewal review or approval paths.

    Both release SHA and new config/evidence SHA must come from trustworthy
    local checked immutable slots. No arbitrary-path user-facing entry exists.
    An expired or inconsistent half-transition remains closed: a dedicated
    host recovery protocol is still required to renew expired receipts.
    """
    def __init__(self,profile,*,old_release_sha256,new_release_sha256,
                 new_config_sha256,new_evidence_sha256,**kw):
        profile=cold._profile_copy(profile);profile.validate()
        super().__init__(profile,**kw)
        self.releases=_releases(old_release_sha256,new_release_sha256)
        self.new_config=a._hex(new_config_sha256);self.new_evidence=a._hex(new_evidence_sha256)

    def capture(self,request):
        need(self.store is not None,"release_transition_cold_scope_required")
        self.profile.validate();a._uuid(request)
        with self.store._lock,self._ledger() as (_,doc):
            old=cold._ledger_shape(doc,e=self.e,b=self.binding,node=self.node)
            native=self._snapshot()
            p={"format":FMT,"scope":SCOPE,"node":self.node,"pair":self.e["pair"],"epoch":self.e["epoch"],
               "request":request,"old_binding":self.binding,"observed_ms":f._now(),
               "location_sha256":self._location(),"native":deepcopy(native),"ledger":deepcopy(old),
               "releases":deepcopy(self.releases),"new_config_sha256":self.new_config,
               "new_evidence_sha256":self.new_evidence}
            signed=_signature_input(self.node,p);sig=self.signer(signed)
            self.profile.crypto.verify(self.e["roles"][self.node]["key"],signed,sig)
            need(a._same(self._snapshot(),native),"release_transition_native_drift")
            self.profile.validate()
            return {"payload":p,"signature":sig}

    def apply(self,new,receipts,request,approval):
        """CAS forward, one original local pair of SQLite files. An exact
        same-approval retry within the valid window is a no-op. No startup
        authorization even after both applications succeed.
        """
        need(self.store is not None,"release_transition_cold_scope_required")
        new=cold._profile_copy(new);receipts,approval=deepcopy(receipts),deepcopy(approval)
        plan=authorized(self.profile,new,receipts,request,approval)
        e,g,b=new.validate();r=a._envelope(receipts[self.node])
        need(a._same(self.releases,plan["releases"]) and (self.new_config,self.new_evidence)==
             (g["config_sha256"][self.node],g["evidence_sha256"][self.node]),
             "release_transition_new_installed_binding")
        old=r["ledger"];peer=old["peer"]
        nxt={**deepcopy(old),"binding":b,"sequence":old["sequence"]+1,"retained":deepcopy(e["initial"][peer])}
        cold._ledger_shape(nxt,e=e,b=b,node=self.node);dual._later(old["retained"],nxt["retained"])
        with self.store._lock,self._ledger() as (db,doc):
            need(self._location()==r["location_sha256"] and a._same(self._snapshot(),r["native"]),
                 "release_transition_cold_capture_drift")
            if a._same(doc,nxt):changed=False
            else:
                need(a._same(doc,old),"release_transition_old_floor_changed")
                for n in ("main","floor"):
                    cur=db.execute("UPDATE "+n+".state SET doc=? WHERE one=1",(a._json(nxt),))
                    need(cur.rowcount==1 and db.execute("SELECT doc FROM "+n+".state WHERE one=1").fetchone()==(a._json(nxt),),
                         "release_transition_ledger_write")
                changed=True
            need(a._same(self._snapshot(),r["native"]),"release_transition_native_drift")
            authorized(self.profile,new,receipts,request,approval)
        ledger=f.FormalPeerLedger.open(self.paths[-2],self.paths[-1],profile=new,node=self.node)
        need(a._same(ledger.report(),nxt),"release_transition_postcommit_verification")
        return {"node":self.node,"changed":changed,"sequence":nxt["sequence"],"binding":b,
                "native_preserved":True,"startup_allowed":False,"external_channels_authorized":False}

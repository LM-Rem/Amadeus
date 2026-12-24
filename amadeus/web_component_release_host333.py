"""Trusted fixed-launcher host binding for the #332 cold release transition.

No standalone CLI, no provisioning, no arbitrary state path parameters, no
service start. The invoking external fixed #333 bootstrap must already have
verified its protected selector, both complete slots, manifests, and ACLs.
This runtime independently checks the actual signed installations, credential
scope, existing retirement and state paths. No model/network/QQ operation.
"""
from contextlib import ExitStack, contextmanager
from copy import deepcopy
from hashlib import sha256
import json, os, sys
from pathlib import Path

from . import web_component_operator_host as op
from . import web_component_operator_entry as entry
from . import web_component_formal_dual as dual
from . import web_component_formal_activation as a
from . import web_component_formal_renewal320 as cold
from . import web_component_formal_release_transition332 as transition
from . import web_component_candidate_provision as preparation
from .web_component_release_install333 import review_install_pair
from .web_component_operator_binding import HeldLegacy, need, _read, running_origins
from .web_component_legacy_fence283 import LegacyPathFence
from .web_component_operator_services import credentials
from .web_component_persistent_host import validate_existing, _regular
from tools.component_owner_identity280 import installed_anchor, EncryptedIdentitySigner

LAUNCHER_NAME="component_release_boot333.py"
LAUNCHER_ROOT=Path(r"C:\Program Files\Amadeus-Release333" if os.name=="nt" else "/etc/amadeus-release333")


def _trusted_origin(new_pin):
    # External OS-owned bootstrap is the authority for both sets of files.
    # Import verification is not an OS sandbox; a checkout or regular Python
    # interpreter must not even reach secret or state lookup.
    launcher=LAUNCHER_ROOT/LAUNCHER_NAME
    main=getattr(sys.modules.get("__main__"),"__file__",None)
    need(type(main) is str and Path(main)==launcher and launcher.resolve()==launcher,
         "release333_use_fixed_launcher")
    raw,_=_read(launcher,128*1024)
    need(sha256(raw).hexdigest()==a._hex(new_pin["bootstrap_sha256"]),"release333_launcher_identity")
    running_origins(new_pin["slot"],required=("amadeus.web_component_operator_entry",
        "amadeus.web_component_release_host333","amadeus.web_component_formal_release_transition332",
        "amadeus.web_component_release_install333"))


def _pinned_obj(raw,expected,cap):
    need(type(raw) is bytes and 0<len(raw)<=cap and sha256(raw).hexdigest()==a._hex(expected),
         "release333_installed_bytes")
    return json.loads(raw,object_pairs_hook=op._unique,
                      parse_constant=lambda _x:(_ for _ in ()).throw(ValueError("release333_json_constant")))


def _proof(state,c,review,old_digest,retirement):
    """Check the old immutable preparation record; NOT its first-run native
    projection. #331 already ran, so that projection is no longer authority.
    The old signed install binds the historical cold review and retirement.
    """
    path=_regular(Path(state)/preparation.PROOF,protected=True)
    p=entry.obj(path)
    need(p==preparation._proof(review,old_digest,retirement,review["target_manifest"],
                               a._hex(p["inspected_sha256"]),c["epoch"]),
         "release333_original_preparation_binding")
    return a.digest(p)


@contextmanager
def _opened(old_pin,new_pin,old_config,new_config,old_setup,new_setup,
            old_attestation,new_attestation,*,authority=None):
    # Inputs are exact verified raw bytes from the fixed bootstrap.
    old_pin,new_pin=deepcopy(old_pin),deepcopy(new_pin)
    old_attestation,new_attestation=deepcopy(old_attestation),deepcopy(new_attestation)
    _trusted_origin(new_pin)
    need(not preparation._admin_session(),"release333_runtime_identity_required")
    oc=op.parse_config(_pinned_obj(old_config,old_pin["config_sha256"],op.MAX_CONFIG))
    nc=op.parse_config(_pinned_obj(new_config,new_pin["config_sha256"],op.MAX_CONFIG))
    c,n=oc.obj,nc.obj
    s=entry.install_shape(_pinned_obj(old_setup,old_pin["installation_sha256"],32768))
    ns=entry.install_shape(_pinned_obj(new_setup,new_pin["installation_sha256"],32768))
    need(c["purpose"]==n["purpose"]=="formal-plan" and c["node"]==n["node"]==
         ("pc" if os.name=="nt" else "cloud"),"release333_runtime_role")
    need(c["target"]==n["target"] and c["sync"]==n["sync"] and c["pair"]==n["pair"] and c["epoch"]==n["epoch"]
         and old_pin["root_pin"]==new_pin["root_pin"],"release333_runtime_path_mismatch")
    entry._caps(c);entry._caps(n)
    review=entry.obj(c["activation"]["cold_backup_manifest"])
    compared=review_install_pair(old_pin,new_pin,old_config,new_config,old_setup,new_setup,
                                 old_attestation,new_attestation,review)
    old_ev=entry.evidence(oc,s,old_pin,old_attestation,review)
    new_ev=entry.evidence(nc,ns,new_pin,new_attestation,review)
    # Cross-check the actual local evidence rather than accepting an arbitrary
    # caller-supplied digest as a fact. The comparison helper also verifies all
    # other immutable setup selectors (TLS, identity, retirement, routes).
    need((compared["old_release_sha256"],compared["new_release_sha256"],
          compared["old_config_sha256"],compared["new_config_sha256"],
          compared["old_evidence_sha256"],compared["new_evidence_sha256"])==
         (old_pin["release_sha256"],new_pin["release_sha256"],oc.digest,nc.digest,old_ev,new_ev),
         "release333_review_binding")
    anchor=installed_anchor(Path(s["root_public"]),old_pin["root_pin"])
    crypto=a.OpenSSLVerifier(s["openssl"],s["openssl_sha256"])
    old=dual.FormalDualProfile(anchor,entry.obj(s["enrollment"]),entry.obj(c["activation"]["record"]),crypto)
    e,g,b=old.validate();node=c["node"]
    need(e["pair"]==c["pair"] and e["epoch"]==c["epoch"] and
         (g["config_sha256"][node],g["evidence_sha256"][node])==(oc.digest,old_ev),
         "release333_old_signed_install_mismatch")
    new=None;selector=None
    if authority is not None:
        new=dual.FormalDualProfile(anchor,entry.obj(ns["enrollment"]),entry.obj(n["activation"]["record"]),crypto)
        ne,ng,_=new.validate()
        need(ne["pair"]==n["pair"] and ne["epoch"]==n["epoch"] and
             (ng["config_sha256"][node],ng["evidence_sha256"][node])==(nc.digest,new_ev),
             "release333_new_signed_install_mismatch")
        from tools.component_release_sign333 import verify_selector_approval,NODE_KEYS
        request,receipts,approval,reviewed_evidence,reviewed_evidence_sha256,selector_approval=authority
        selector=verify_selector_approval(old,new,receipts,request,approval,reviewed_evidence,reviewed_evidence_sha256,selector_approval)
        need(selector["generation"]==1 and all(compared[k]==reviewed_evidence["nodes"][node][k] for k in NODE_KEYS)
             and selector["nodes"][node]=={k:compared[k] for k in ("old_pin_sha256","new_pin_sha256")},
             "release333_selector_pin_mismatch")
    retired=LegacyPathFence.from_manifest(Path(c["activation"]["old_writer_proof"]),
        expected_sha256=s["retirement_sha256"],node=node,pair=c["pair"],epoch=c["epoch"])
    if node=="cloud":retired.require_service_identity()
    retired.check_cold();paths=retired.retired_files()
    spec,sync=op._spec(c);spec=validate_existing(spec,synthetic_fixture=False)
    need(sync.node=="cloud" or sync.poll_seconds is not None,"release333_continuous_sync_required")
    need(sync.port not in (s["listen_port"],s["peer_port"]),"release333_separate_sync_lane")
    proof=_proof(spec.state,c,review,oc.digest,s["retirement_sha256"])
    with ExitStack() as st:
        held=st.enter_context(HeldLegacy(c,review["file_hashes"],paths))
        def fence():
            retired.check();held.check()
            need(_proof(spec.state,c,review,oc.digest,s["retirement_sha256"])==proof,
                 "release333_preparation_changed")
        # Use the existing managed credential reader, never bind or provision,
        # under the original PC user / exact cloud service account and mount.
        # The browser password returned by that reader is unused.
        scope={"node":node,"pair":c["pair"],"epoch":c["epoch"],"root_pin":old_pin["root_pin"]}
        secret,password=credentials(scope,device_identity=Path(s["device_identity"]),
            expected_public_key=e["roles"][node]["key"],crypto=crypto)
        del password
        signer=EncryptedIdentitySigner(Path(s["device_identity"]),node,e["roles"][node]["key"],crypto,lambda:secret)
        prepared=st.enter_context(transition.ColdReleaseNode(old,node=node,data=spec.data,floor=spec.floor,
            witness=spec.witness,ledger=Path(s["ledger"]),ledger_floor=Path(s["ledger_floor"]),
            config_sha256=oc.digest,evidence_sha256=old_ev,signer=signer,fence_check=fence,
            old_release_sha256=old_pin["release_sha256"],new_release_sha256=new_pin["release_sha256"],
            new_config_sha256=nc.digest,new_evidence_sha256=new_ev))
        yield prepared,new,selector


def capture(old_pin,new_pin,old_config,new_config,old_setup,new_setup,old_attestation,new_attestation,*,request):
    """Signed local cold receipt after exact checked existing installation.
    A newly signed enrollment/grant may not yet exist at either new path.
    """
    with _opened(old_pin,new_pin,old_config,new_config,old_setup,new_setup,old_attestation,new_attestation) as (node,_,__):
        return node.capture(request)


def _authority(request,receipts,approval,reviewed_evidence,reviewed_evidence_sha256,selector_approval):
    return deepcopy((request,receipts,approval,reviewed_evidence,reviewed_evidence_sha256,selector_approval))


def apply(old_pin,new_pin,old_config,new_config,old_setup,new_setup,old_attestation,new_attestation,
          *,request,receipts,approval,reviewed_evidence,reviewed_evidence_sha256,selector_approval):
    """Only both exact native and complete-pin owner approvals can advance
    the same ledger pair. Both verified before reading runtime credentials.
    """
    authority=_authority(request,receipts,approval,reviewed_evidence,reviewed_evidence_sha256,selector_approval)
    request,receipts,approval,*_=authority
    with _opened(old_pin,new_pin,old_config,new_config,old_setup,new_setup,old_attestation,new_attestation,
                 authority=authority) as (node,new,selector):
        # Ensure the actual local node identity can still sign the reviewed
        # cold receipt bytes. Verify this proof only in memory.
        p=a._envelope(receipts[node.node]);data=transition._signature_input(node.node,p)
        node.profile.crypto.verify(node.e["roles"][node.node]["key"],data,node.signer(data))
        return node.apply(new,receipts,request,approval)


APPLIED_FORMAT="amadeus-s5-release-applied333-v1"
APPLIED_SCOPE="same-identities-release-applied"


def applied_signature_input(payload):
    """Distinct strictly shaped node signature subdomain; never a boot grant."""
    return dual.message("hello",{"domain":APPLIED_FORMAT,"scope":APPLIED_SCOPE,"role":payload["node"],"digest":a.digest(payload)})


def _postapply(node,new,selector,authority,*,signed):
    request,receipts,approval,reviewed_evidence,reviewed_evidence_sha256,selector_approval=authority
    plan=transition.authorized(node.profile,new,receipts,request,approval)
    e,g,b=new.validate();r=a._envelope(receipts[node.node]);old=r["ledger"]
    need(a._same(node.releases,plan["releases"]) and (node.new_config,node.new_evidence)==
         (g["config_sha256"][node.node],g["evidence_sha256"][node.node]),"release333_new_install_binding")
    nxt={**deepcopy(old),"binding":b,"sequence":old["sequence"]+1,"retained":deepcopy(e["initial"][old["peer"]])}
    cold._ledger_shape(nxt,e=e,b=b,node=node.node);dual.dual._later(old["retained"],nxt["retained"])
    with node.store._lock,node._ledger() as (_,doc):
        need(node._location()==r["location_sha256"] and a._same(node._snapshot(),r["native"]) and a._same(doc,nxt),
             "release333_not_exactly_applied")
        if not signed:
            transition.authorized(node.profile,new,receipts,request,approval)
            return {"node":node.node,"sequence":nxt["sequence"],"binding":b,"applied":True,
                    "native_preserved":True,"startup_allowed":False,"external_channels_authorized":False}
        pins=selector["nodes"][node.node]
        applied_ms=dual._now();need(applied_ms<selector["until_ms"],"release333_applied_expired")
        p={"format":APPLIED_FORMAT,"scope":APPLIED_SCOPE,"node":node.node,"pair":e["pair"],"epoch":e["epoch"],
           "request":request,"generation":selector["generation"],"old_binding":plan["old_binding"],"new_binding":b,
           "transition_sha256":a.digest(approval),"selector_approval_sha256":a.digest(selector_approval),
           "old_pin_sha256":pins["old_pin_sha256"],"new_pin_sha256":pins["new_pin_sha256"],
           "location_sha256":r["location_sha256"],"sequence":nxt["sequence"],"applied_ms":applied_ms}
        data=applied_signature_input(p);sig=node.signer(data)
        new.crypto.verify(e["roles"][node.node]["key"],data,sig)
        # Keep both signatures valid through the last local fence. A receipt
        # records exact completion while cold, not perpetual permission to
        # start; a protected selector must prove BOTH nodes completed.
        transition.authorized(node.profile,new,receipts,request,approval)
        need(a._same(node._snapshot(),r["native"]),"release333_native_drift")
        return {"payload":p,"signature":sig}


def inspect_applied(old_pin,new_pin,old_config,new_config,old_setup,new_setup,old_attestation,new_attestation,
                    *,request,receipts,approval,reviewed_evidence,reviewed_evidence_sha256,selector_approval):
    """Cold post-apply check, BEFORE first new write and during review validity.
    Never a permanent run gate and never a repair or mutation.
    """
    authority=_authority(request,receipts,approval,reviewed_evidence,reviewed_evidence_sha256,selector_approval)
    with _opened(old_pin,new_pin,old_config,new_config,old_setup,new_setup,old_attestation,new_attestation,
                 authority=authority) as (node,new,selector):
        return _postapply(node,new,selector,authority,signed=False)


def signed_applied_receipt(old_pin,new_pin,old_config,new_config,old_setup,new_setup,old_attestation,new_attestation,
                           *,request,receipts,approval,reviewed_evidence,reviewed_evidence_sha256,selector_approval):
    """Signed proof of exact, already applied local cold transition; no writes
    to native/peer state. Only the fixed protected selector can subsequently
    anchor it. An isolated receipt never authorizes startup.
    """
    authority=_authority(request,receipts,approval,reviewed_evidence,reviewed_evidence_sha256,selector_approval)
    with _opened(old_pin,new_pin,old_config,new_config,old_setup,new_setup,old_attestation,new_attestation,
                 authority=authority) as (node,new,selector):
        return _postapply(node,new,selector,authority,signed=True)


def verify_applied_pair(old,new,*,request,receipts,approval,reviewed_evidence,reviewed_evidence_sha256,
                        selector_approval,applied_receipts):
    """Authenticate both durable completion records under the SAME current
    new profile. Older cold/selector authorization is verified strictly at
    the signed applied time, NEVER as authorization to perform another apply.
    No database or installation access. This result cannot authorize startup
    without protected pin/selector and actual runtime-local checks.
    """
    from tools.component_release_sign333 import verify_selector_approval_at
    old,new=cold._profile_copy(old),cold._profile_copy(new)
    (request,receipts,approval,reviewed_evidence,reviewed_evidence_sha256,selector_approval,applied_receipts)=deepcopy(
        (request,receipts,approval,reviewed_evidence,reviewed_evidence_sha256,selector_approval,applied_receipts))
    now=dual._now();e,_,b=new.validate(now_ms=now)
    a._obj(applied_receipts,transition.NODES);a._obj(receipts,transition.NODES)
    result={}
    for n in transition.NODES:
        env=applied_receipts[n];p=a._obj(a._envelope(env),
            ("format","scope","node","pair","epoch","request","generation","old_binding","new_binding",
             "transition_sha256","selector_approval_sha256","old_pin_sha256","new_pin_sha256","location_sha256",
             "sequence","applied_ms"))
        need((p["format"],p["scope"],p["node"])==(APPLIED_FORMAT,APPLIED_SCOPE,n),"release333_applied_scope")
        applied_ms=a._n(p["applied_ms"]);need(applied_ms<=now,"release333_applied_future")
        new.crypto.verify(e["roles"][n]["key"],applied_signature_input(p),env["signature"])
        historical=verify_selector_approval_at(old,new,receipts,request,approval,reviewed_evidence,
            reviewed_evidence_sha256,selector_approval,applied_ms=applied_ms)
        need(historical["historical_only"] is True and historical["current_authorization"] is False,
             "release333_applied_history_scope")
        s=historical["selector"];rcpt=a._envelope(receipts[n]);pins=s["nodes"][n]
        expected={"format":APPLIED_FORMAT,"scope":APPLIED_SCOPE,"node":n,"pair":e["pair"],"epoch":e["epoch"],
            "request":request,"generation":1,"old_binding":s["old_binding"],"new_binding":b,
            "transition_sha256":a.digest(approval),"selector_approval_sha256":a.digest(selector_approval),
            "old_pin_sha256":pins["old_pin_sha256"],"new_pin_sha256":pins["new_pin_sha256"],
            "location_sha256":rcpt["location_sha256"],"sequence":a._n(rcpt["ledger"]["sequence"])+1,
            "applied_ms":applied_ms}
        need(s["generation"]==1 and applied_ms<s["until_ms"] and s["new_binding"]==b and a._same(p,expected),
             "release333_applied_binding")
        result[n]=deepcopy(p)
    # Revalidate actual new grant, not the recorded applied time, after
    # historical proof work. End of a valid authorization still shuts.
    new.validate()
    return {"binding":b,"pair":e["pair"],"epoch":e["epoch"],"nodes":result,
            "historical_completion_verified":True,"startup_allowed":False,"external_channels_authorized":False}


def verify_runtime_local(old,new,*,node,store,witness,ledger,lease,request,receipts,approval,
                         reviewed_evidence,reviewed_evidence_sha256,selector_approval,applied_receipts,
                         actual_old_pin_sha256,actual_new_pin_sha256):
    """Verify durable completion INSIDE the actual installed_run OS service
    lease. A successful result still grants no browser or additional lane:
    the original formal gate requires fresh real peer reconciliation.
    Caller is the fixed launcher/entry; actual pin SHA values must have come
    from its verified protected files, not a receipt or browser request.
    """
    from .web_component_persistent_host import WitnessBoundStore,_ServiceLease
    from .web_component_external_witness import ComponentExternalWitness
    need(type(lease) is _ServiceLease and type(store) is WitnessBoundStore and
         type(witness) is ComponentExternalWitness and type(ledger) is dual.FormalPeerLedger and
         lease.path==store.path.parent/"component-host.lock" and store.external_witness is witness,
         "release333_runtime_lease_required")
    lease.check()
    old,new=cold._profile_copy(old),cold._profile_copy(new)
    receipts,approval,reviewed_evidence,selector_approval,applied_receipts=deepcopy(
        (receipts,approval,reviewed_evidence,selector_approval,applied_receipts))
    done=verify_applied_pair(old,new,request=request,receipts=receipts,approval=approval,
        reviewed_evidence=reviewed_evidence,reviewed_evidence_sha256=reviewed_evidence_sha256,
        selector_approval=selector_approval,applied_receipts=applied_receipts)
    e,_,b=new.validate()
    need(node in transition.NODES and store.node==ledger.node==node and store.pair==witness.pair==e["pair"]
         and ledger.binding==b,"release333_runtime_binding")
    done_node=done["nodes"][node]
    need((done_node["old_pin_sha256"],done_node["new_pin_sha256"])==
         (a._hex(actual_old_pin_sha256),a._hex(actual_new_pin_sha256)),"release333_runtime_pin_mismatch")
    paths=(store.path,store.floor,witness.path,ledger.path,ledger.floor)
    def location():
        return a.digest({"paths":[str(p) for p in paths],"identities":[cold._identity(p) for p in paths]})
    with store._lock,ledger.lock:
        lease.check()
        need(location()==done_node["location_sha256"],"release333_runtime_location_changed")
        native=dual.dual.native_snapshot(store,witness,e["epoch"])
        initial=a._envelope(receipts[node])["native"]
        # Ordinary native events are allowed to advance since application.
        # Only reject a withdrawal, head/received or revision rollback.
        dual.dual._later(initial,native)
        report=ledger.report()
        need(report["binding"]==b and report["sequence"]>=done_node["sequence"],"release333_runtime_ledger_rollback")
        dual.dual._later(e["initial"][report["peer"]],report["retained"])
        need(location()==done_node["location_sha256"],"release333_runtime_location_changed")
        lease.check();new.validate()
    return {"node":node,"binding":b,"sequence":report["sequence"],"activation_ready":True,
            "startup_allowed":False,"external_channels_authorized":False}

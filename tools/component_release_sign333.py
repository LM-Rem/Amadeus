"""Offline, owner-reviewed release signing. No database, install or startup.

The caller supplies existing signed profile, authenticated cold receipts and
independently reviewed exact immutable-slot metadata, never arbitrary signable
bytes. Each new signature has a separately confirmed digest. A single hidden
recovery phrase opens only the required existing control identities.
"""
import argparse
from copy import deepcopy
from pathlib import Path
import subprocess

from amadeus import web_component_formal_activation as a
from amadeus import web_component_formal_dual as f
from amadeus import web_component_dual_witness as dual
from amadeus import web_component_formal_release_transition332 as r
from . import component_identity_workflow295 as wf
from . import component_owner_identity280 as ids
from . import component_personal_recovery315 as recovery
from . import component_tls_workflow304 as tls

REVIEW_FORMAT = "amadeus-s5-release-evidence-review-333-v1"
BUNDLE_FORMAT = "amadeus-s5-offline-release-signing-bundle-333-v1"
SELECTOR_FORMAT = "amadeus-s5-release-selector-approval333-v1"
SELECTOR_SCOPE = "same-identities-release-pin-selection"
NODE_KEYS = ("old_config_sha256", "new_config_sha256",
             "old_evidence_sha256", "new_evidence_sha256",
             "old_pin_sha256", "new_pin_sha256")


def need(ok, code):
    if not ok:
        raise ValueError(code)


def _same(left, right):
    return a._same(left, right)


def _read(path):
    return ids._read(wf._read_public_file(path))


def _review_inputs(old, receipts, request, evidence, evidence_sha256, *, now_ms=None):
    """Read-only validation before any private-key prompt or signing.

    Installation facts come from the exact independently reviewed manifest AND
    the enrolled nodes' signed cold receipts. The reviewed pin hashes are
    bound by the separate selector signature, not implicitly by #332.
    """
    now = f._now() if now_ms is None else a._n(now_ms)
    oe, og, ob = old.validate(now_ms=now)
    a._uuid(request)
    a._obj(receipts, r.NODES)
    a._obj(evidence, ("format", "request", "releases", "nodes"))
    need((evidence["format"], evidence["request"]) == (REVIEW_FORMAT, request)
         and tls.sha(tls.json_raw(evidence)) == a._hex(evidence_sha256),
         "release_sign333_reviewed_evidence")
    releases = a._obj(evidence["releases"], ("old", "new"))
    r._releases(releases["old"], releases["new"])
    nodes = a._obj(evidence["nodes"], r.NODES)
    meta = {n: r._receipt(old, receipts, n, request, now) for n in r.NODES}
    need(meta["pc"]["location_sha256"] != meta["cloud"]["location_sha256"],
         "release_sign333_distinct_node_locations")
    states = {n: meta[n]["native"] for n in r.NODES}
    dual._cross(states["pc"], states["cloud"])
    need(dual._settled(states["pc"], states["cloud"]),
         "release_sign333_exact_settled_initial_required")
    for n, row in nodes.items():
        a._obj(row, NODE_KEYS)
        for value in row.values():
            a._hex(value)
        receipt = meta[n]
        need(_same(releases, receipt["releases"])
             and row["old_config_sha256"] == og["config_sha256"][n]
             and row["old_evidence_sha256"] == og["evidence_sha256"][n]
             and row["new_config_sha256"] == receipt["new_config_sha256"]
             and row["new_evidence_sha256"] == receipt["new_evidence_sha256"]
             and row["new_config_sha256"] != row["old_config_sha256"]
             and row["new_evidence_sha256"] != row["old_evidence_sha256"]
             and row["new_pin_sha256"] != row["old_pin_sha256"],
             "release_sign333_review_binding")
        dual._later(receipt["ledger"]["retained"], states[receipt["ledger"]["peer"]])
        need(a._n(receipt["ledger"]["sequence"]) < 2**63-1,
             "release_sign333_sequence_capacity")
    need(len({nodes[n][k] for n in r.NODES for k in ("old_pin_sha256", "new_pin_sha256")}) == 4,
         "release_sign333_distinct_pins_required")
    need(now < min(og["until_ms"], *(x["observed_ms"] + r.MAX_AGE for x in meta.values())),
         "release_sign333_review_expired")
    return oe, og, ob, states


def _selector_input(payload):
    # This subdomain cannot parse as an ordinary boot-grant or #332 plan.
    return f.message("boot-grant", {"domain": SELECTOR_FORMAT,
                     "scope": SELECTOR_SCOPE, "role": "owner",
                     "digest": a.digest(payload)})


def _selector_payload_at(old, new, receipts, request, transition,
                         reviewed_evidence, reviewed_evidence_sha256, *, now_ms):
    oe, _, ob, _ = _review_inputs(old, receipts, request, reviewed_evidence,
                                   reviewed_evidence_sha256, now_ms=now_ms)
    transition = deepcopy(transition)
    if now_ms is None:
        # Retain the original current-time core authorizer and grant validation.
        plan = r.authorized(old, new, receipts, request, transition)
        _, _, nb = new.validate()
    else:
        plan = r.review(old, new, receipts, request, now_ms=now_ms)
        need(_same(a._envelope(transition), plan), "release_transition_owner_approval_mismatch")
        e, _, nb = new.validate(now_ms=now_ms)
        new.crypto.verify(e["roles"]["owner"]["key"], r._signature_input("owner", plan),
                          transition["signature"])
    evidence = reviewed_evidence
    return {
        "format": SELECTOR_FORMAT, "scope": SELECTOR_SCOPE,
        "pair": oe["pair"], "epoch": oe["epoch"], "request": request,
        "generation": 1,
        "retired_release_sha256": plan["releases"]["old"],
        "release_sha256": plan["releases"]["new"],
        "old_binding": ob, "new_binding": nb,
        "transition_sha256": a.digest(transition),
        "receipts_sha256": {n: a.digest(receipts[n]) for n in r.NODES},
        "reviewed_evidence_sha256": reviewed_evidence_sha256,
        "nodes": {n: {key: evidence["nodes"][n][key]
                      for key in ("old_pin_sha256", "new_pin_sha256")}
                  for n in r.NODES},
        "until_ms": plan["until_ms"], "external_channels_authorized": False,
    }


def selector_payload(old, new, receipts, request, transition,
                     reviewed_evidence, reviewed_evidence_sha256):
    """Exact current-time selector authorization; no installation performed."""
    return _selector_payload_at(old, new, receipts, request, transition,
                               reviewed_evidence, reviewed_evidence_sha256, now_ms=None)


def _verify_selector_at(old, new, receipts, request, transition, reviewed_evidence,
                        reviewed_evidence_sha256, approval, *, now_ms):
    expected = _selector_payload_at(old, new, receipts, request, transition,
                                    reviewed_evidence, reviewed_evidence_sha256,
                                    now_ms=now_ms)
    envelope = deepcopy(approval)
    need(_same(a._envelope(envelope), expected), "release_sign333_selector_binding")
    e, _, _ = old.validate(now_ms=now_ms)
    old.crypto.verify(e["roles"]["owner"]["key"], _selector_input(expected),
                      envelope["signature"])
    return expected


def verify_selector_approval(old, new, receipts, request, transition,
                             reviewed_evidence, reviewed_evidence_sha256, approval):
    """Current metadata permission for the exact two approved pins.

    The selector/host must still check actual protected pins, generation,
    installation evidence, cold fence and local compare-and-swap invariants.
    This live interface has no caller-controlled timestamp.
    """
    return _verify_selector_at(old, new, receipts, request, transition,
                               reviewed_evidence, reviewed_evidence_sha256, approval,
                               now_ms=None)


def verify_selector_approval_at(old, new, receipts, request, transition,
                                reviewed_evidence, reviewed_evidence_sha256, approval,
                                *, applied_ms):
    """Historical completion evidence ONLY, never live/apply/start permission.

    The caller must first authenticate the two independent signed applied
    receipts and supply their actual signed applied_ms separately; this helper
    checks the owner signatures and exact metadata as of that historical time.
    It cannot authenticate host application or authorize use of expired grants.
    A real runtime must separately validate the current new profile and its
    installed state. No global clock override is used.
    """
    at = a._n(applied_ms)
    need(at <= f._now(), "release_sign333_historical_future")
    expected = _verify_selector_at(old, new, receipts, request, transition,
                                   reviewed_evidence, reviewed_evidence_sha256, approval,
                                   now_ms=at)
    return {"historical_only": True, "current_authorization": False,
            "applied_ms": at, "selector": expected}



def validate_bundle(old, receipts, request, reviewed_evidence_sha256, bundle):
    """Validate canonical objects in a complete public bundle; no I/O."""
    b = deepcopy(bundle)
    a._obj(b, ("format", "request", "old_binding", "reviewed_evidence",
               "reviewed_evidence_sha256", "receipts_sha256", "enrollment",
               "boot_grant", "release_transition", "selector_approval"))
    _, _, ob = old.validate()
    need((b["format"], b["request"], b["old_binding"], b["reviewed_evidence_sha256"]) ==
         (BUNDLE_FORMAT, request, ob, a._hex(reviewed_evidence_sha256))
         and _same(b["receipts_sha256"], {n: a.digest(receipts[n]) for n in r.NODES}),
         "release_sign333_bundle_binding")
    new = f.FormalDualProfile(old.anchor, b["enrollment"], b["boot_grant"], old.crypto)
    verify_selector_approval(old, new, receipts, request, b["release_transition"],
                             b["reviewed_evidence"], reviewed_evidence_sha256,
                             b["selector_approval"])
    return new


def _inputs(root_public, root_pin, old_enrollment, old_boot_grant, pc_receipt,
            cloud_receipt, evidence_path, evidence_sha256, crypto):
    anchor = ids.installed_anchor(wf._read_public_file(root_public), root_pin)
    old = f.FormalDualProfile(anchor, _read(old_enrollment), _read(old_boot_grant), crypto)
    receipts = {"pc": _read(pc_receipt), "cloud": _read(cloud_receipt)}
    raw = tls.public_bytes(evidence_path, evidence_sha256)
    evidence = tls.decode_json(raw)
    need(raw == tls.json_raw(evidence), "release_sign333_canonical_review_required")
    return old, receipts, evidence


def _read_control(control, root_public, root_pin, old):
    folder, docs = recovery._inspect_control(control, root_pin)
    need(_same(ids.identity(wf._read_public_file(root_public), "root"), docs["root"]),
         "release_sign333_control_root_mismatch")
    e, _, _ = old.validate()
    owner = docs["owner"]
    need(_same(e["roles"]["owner"], {"authority": owner["authority"],
         "domain": owner["domain"], "key": owner["public_key"]}),
         "release_sign333_control_owner_mismatch")
    return folder, docs


def _grant(old_grant, enrollment, approval, evidence):
    a._uuid(approval)
    need(approval != old_grant["approval"], "release_sign333_new_approval_required")
    return {**deepcopy(old_grant), "approval": approval,
            "enrollment": a.digest(enrollment),
            "config_sha256": {n: evidence["nodes"][n]["new_config_sha256"] for n in r.NODES},
            "evidence_sha256": {n: evidence["nodes"][n]["new_evidence_sha256"] for n in r.NODES}}


def _review_signature(kind, payload, digest, confirm, announce):
    # A detached display copy cannot mutate the value approved for signing.
    announce({"review_scope": kind, "proposal": deepcopy(payload),
              "confirm_sha256": digest, "starts_service": False,
              "external_channels_authorized": False})
    need(confirm(digest) == digest, "release_sign333_exact_review")


def _summary(old, receipts, evidence, request, approval, evidence_sha256):
    oe, og, ob, states = _review_inputs(old, receipts, request, evidence, evidence_sha256)
    a._uuid(approval)
    need(approval != og["approval"], "release_sign333_new_approval_required")
    changed = not _same(oe["initial"], states)
    new_e = {**deepcopy(oe), "initial": deepcopy(states)}
    return {
        "action": "offline release signing review only",
        "root_pin": old.anchor.pinned_sha256, "old_binding": ob,
        "request": request, "approval": approval,
        "reviewed_evidence": deepcopy(evidence), "reviewed_evidence_sha256": evidence_sha256,
        "receipts_sha256": {n: a.digest(receipts[n]) for n in r.NODES},
        "root_signature_required": changed,
        "root_review": ids.preview("enrollment", new_e) if changed else None,
        "boot_grant_review": None if changed else ids.preview(
            "boot-grant", _grant(og, old.enrollment, approval, evidence)),
        "unchanged_grant_from_ms": og["from_ms"], "unchanged_grant_until_ms": og["until_ms"],
        "independent_release_transition_and_selector_reviews": True,
        "starts_service": False, "external_channels_authorized": False,
    }


def inspect(*, root_public, root_pin, old_enrollment, old_boot_grant, pc_receipt,
            cloud_receipt, request, approval, reviewed_evidence, reviewed_evidence_sha256,
            crypto):
    old, receipts, evidence = _inputs(root_public, root_pin, old_enrollment,
        old_boot_grant, pc_receipt, cloud_receipt, reviewed_evidence,
        reviewed_evidence_sha256, crypto)
    return _summary(old, receipts, evidence, request, approval, reviewed_evidence_sha256)


def sign_release(*, root_public, root_pin, old_enrollment, old_boot_grant, pc_receipt,
                 cloud_receipt, request, approval, reviewed_evidence, reviewed_evidence_sha256,
                 crypto, recovery_control, out_new, confirm, ask, announce):
    args = (root_public, root_pin, old_enrollment, old_boot_grant, pc_receipt,
            cloud_receipt, reviewed_evidence, reviewed_evidence_sha256, crypto)
    old, receipts, evidence = _inputs(*args)
    scope = _summary(old, receipts, evidence, request, approval, reviewed_evidence_sha256)
    folder, docs = _read_control(recovery_control, root_public, root_pin, old)
    out = recovery._explicit_new(out_new)
    recovery._evidence(folder, out.parent)
    # Output only in separate protected evidence directory, never into source
    # or installed control tree. A pre-existing name is not retried/overwritten.
    fingerprint = a.digest({"enrollment": old.enrollment, "grant": old.boot_grant,
                            "receipts": receipts, "review": evidence})
    def recheck():
        fresh, rs, ev = _inputs(*args)
        need(fresh.anchor == old.anchor and a.digest({"enrollment": fresh.enrollment,
                   "grant": fresh.boot_grant, "receipts": rs, "review": ev}) == fingerprint,
             "release_sign333_input_changed")
        newer_folder, newer_docs = _read_control(recovery_control, root_public, root_pin, old)
        need(newer_folder == folder and _same(newer_docs, docs), "release_sign333_control_changed")
        _review_inputs(old, receipts, request, evidence, reviewed_evidence_sha256)
        recovery._explicit_new(out)
        recovery._evidence(folder, out.parent)

    # The independent pin/install metadata is also explicitly reviewed; it
    # will subsequently be included in the selector approval signature.
    announce(deepcopy(scope))
    need(confirm(reviewed_evidence_sha256) == reviewed_evidence_sha256,
         "release_sign333_exact_review")
    recheck()
    oe, og, ob, states = _review_inputs(old, receipts, request, evidence, reviewed_evidence_sha256)
    changed = not _same(oe["initial"], states)
    secret = None
    try:
        if changed:
            new_e = {**deepcopy(oe), "initial": deepcopy(states)}
            digest = ids.preview("enrollment", new_e)["confirm_sha256"]
            _review_signature("root-enrollment-initial-only", new_e, digest, confirm, announce)
            recheck()
            secret = ask()
            recovery.open_control(folder, root_pin, crypto, secret, roles=("root",))
            recheck()
            en = ids.sign_proposal("enrollment", new_e, folder/"root", crypto, lambda: secret,
                digest, trusted_root=folder/"root"/"public.json", root_pin=root_pin)
        else:
            # No access to the root private key for the unchanged native state.
            en = deepcopy(old.enrollment)
        grant = _grant(og, en, approval, evidence)
        digest = ids.preview("boot-grant", grant)["confirm_sha256"]
        _review_signature("owner-boot-grant", grant, digest, confirm, announce)
        recheck()
        if secret is None:
            secret = ask()
        recovery.open_control(folder, root_pin, crypto, secret, roles=("owner",))
        recheck()
        boot = ids.sign_proposal("boot-grant", grant, folder/"owner", crypto, lambda: secret,
            digest, trusted_root=folder/"root"/"public.json", root_pin=root_pin, enrollment=en)
        new = f.FormalDualProfile(old.anchor, en, boot, crypto)
        proposal = r.review(old, new, receipts, request)
        digest = a.digest(proposal)
        _review_signature("owner-release-transition", proposal, digest, confirm, announce)
        recheck()
        owner = ids.EncryptedIdentitySigner(folder/"owner", "owner",
                    docs["owner"]["public_key"], crypto, lambda: secret)
        transition = r.sign_owner(old, new, receipts, request, owner, confirmed_digest=digest)
        selector = selector_payload(old, new, receipts, request, transition,
                                    evidence, reviewed_evidence_sha256)
        digest = a.digest(selector)
        _review_signature("owner-release-selector", selector, digest, confirm, announce)
        recheck()
        need(_same(selector, selector_payload(old, new, receipts, request, transition,
                                              evidence, reviewed_evidence_sha256)),
             "release_sign333_selector_changed")
        selected = {"payload": selector, "signature": owner(_selector_input(selector))}
        bundle = {
            "format": BUNDLE_FORMAT, "request": request, "old_binding": ob,
            "reviewed_evidence": deepcopy(evidence),
            "reviewed_evidence_sha256": reviewed_evidence_sha256,
            "receipts_sha256": {n: a.digest(receipts[n]) for n in r.NODES},
            "enrollment": en, "boot_grant": boot, "release_transition": transition,
            "selector_approval": selected,
        }
        recheck()
        validate_bundle(old, receipts, request, reviewed_evidence_sha256, bundle)
        raw = tls.json_raw(bundle)
        # One complete canonical public bundle only after ALL confirmations.
        # Exclusive new file: an incomplete crash artifact is denied by JSON/
        # signature verification, never repaired by this command.
        ids._write_new(out, raw)
        return {"signed": True, "file": str(out), "sha256": tls.sha(raw),
                "root_signature_created": changed, "starts_service": False,
                "migration": False, "external_channels_authorized": False}
    finally:
        secret = None


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    common = ("root-public", "root-pin", "old-enrollment", "old-boot-grant",
              "pc-receipt", "cloud-receipt", "request", "approval",
              "reviewed-evidence", "reviewed-evidence-sha256", "openssl", "openssl-sha256")
    for name in ("inspect", "sign"):
        p = sub.add_parser(name)
        for field in common:
            p.add_argument("--"+field, required=True)
        if name == "sign":
            for field in ("recovery-control", "out-new"):
                p.add_argument("--"+field, required=True)
    x = vars(parser.parse_args(argv))
    action = x.pop("action")
    try:
        crypto = a.OpenSSLVerifier(wf.canonical(x.pop("openssl")), x.pop("openssl_sha256"))
        if action == "inspect":
            result = inspect(**x, crypto=crypto)
        else:
            wf.terminal()
            result = sign_release(**x, crypto=crypto, confirm=wf.confirmation,
                                  ask=lambda: wf.ask("one existing offline recovery passphrase"),
                                  announce=wf.emit)
        wf.emit(result)
        return 0
    except (ValueError, OSError, TypeError, KeyError, IndexError, AttributeError,
            EOFError, KeyboardInterrupt, subprocess.SubprocessError) as exc:
        code = str(exc)
        safe = code.startswith(("release_sign333_", "release_transition_", "renewal_",
                                "identity", "activation", "tls304_", "recovery315_",
                                "enrolled_dual_", "dual_")) and code.isascii() and (
                                    code.replace("_", "").isalnum()) and len(code) < 100
        wf.emit({"ok": False, "code": code if safe else "release_sign333_stopped",
                 "preserve_all_existing_files": True, "starts_service": False})
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

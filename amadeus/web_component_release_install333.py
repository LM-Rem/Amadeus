"""Narrow, read-only review of two already attested protected release installations.

A successful comparison is NOT an activation, owner signature, slot switch,
service authorization, or evidence of actual protected file permissions. The
host must verify both immutable slots, exact original pin files, the reviewed
archive digests, and all OS protections separately. The owner-approved
selector must bind the returned OLD and NEW complete pin digests, especially
if the independently installed bootstrap launcher changes.
"""
from copy import deepcopy
from pathlib import Path

from tools import component_control_boot282 as boot
from . import web_component_operator_entry as entry
from . import web_component_operator_host as op

MAX_CONFIG=op.MAX_CONFIG
MAX_SETUP=32768
MAX_PIN=16384


def _need(ok,code):
    if not ok:
        raise ValueError(code)


def _pin(value):
    if type(value) is bytes:
        _need(0<len(value)<=MAX_PIN,"release_install_pin_size")
        obj=boot.json_bytes(value)
        # The installed v1 pin is written exactly this way by #282.
        _need(value==boot.canonical(obj),"release_install_pin_canonical")
    else:
        _need(type(value) is dict,"release_install_pin_document")
        obj=deepcopy(value)
        _need(len(boot.canonical(obj))<=MAX_PIN,"release_install_pin_size")
    _need(type(obj) is dict and all(type(obj.get(k)) is str for k in ("slot","archive","operator_config","installation")), "release_install_pin_document")
    return boot._paths(obj)


def _document(value,expected,cap):
    """Validate the same raw byte hash as the fixed boot launcher.
    
    Dict inputs are accepted only when a known canonical encoding matches the
    pinned byte digest exactly. Never infer a digest for other whitespace.
    """
    op._hex(expected)
    if type(value) is bytes:
        _need(0<len(value)<=cap and boot.h(value)==expected,"release_install_document_digest")
        obj=boot.json_bytes(value)
    else:
        _need(type(value) is dict,"release_install_document_shape")
        obj=deepcopy(value)
        encodings=(boot.canonical(obj),op._json(obj))
        _need(any(0<len(raw)<=cap and boot.h(raw)==expected for raw in encodings),
              "release_install_document_digest")
    return obj


def _attested(value,pin):
    v=deepcopy(value)
    op._shape(v,("release_sha256","manifest_sha256","files"))
    _need(op._hex(v["release_sha256"])==pin["release_sha256"] and
          type(v["files"]) is int and 1<=v["files"]<=2047,
          "release_install_attestation")
    op._hex(v["manifest_sha256"])
    return v


def _strip_config(c):
    c=deepcopy(c)
    c.pop("release")
    c["activation"].pop("record")
    return c


def _strip_setup(s):
    s=deepcopy(s);s.pop("enrollment")
    return s


def _safe_distinct_slots(old,new):
    a,b=Path(old["slot"]),Path(new["slot"])
    _need(a!=b and a not in b.parents and b not in a.parents,
          "release_install_separate_slots")
    _need(old["archive"]!=new["archive"] and
          old["operator_config"]!=new["operator_config"],
          "release_install_immutable_documents")
    if old["installation_sha256"]!=new["installation_sha256"]:
        _need(old["installation"]!=new["installation"],
              "release_install_immutable_documents")
    # No activation pin may identify a bundle or control file INSIDE either
    # code directory. #282 also independently attests and ACL-checks both.
    for p in (old,new):
        for key in ("archive","operator_config","installation"):
            path=Path(p[key])
            _need(path not in (a,b) and a not in path.parents and b not in path.parents,
                  "release_install_slot_overlap")


def _review_install_pair(old_pin,new_pin,old_config,new_config,old_setup,new_setup,
                        old_attestation,new_attestation,review):
    """Compare exact permitted release-path changes using verified local inputs.

    Config and installation digest commitments are to ORIGINAL document bytes;
    the returned config digest is separately the canonical OperatorConfig
    digest used by the signed boot grant. The existing cold review, immutable
    evidence and true business path identities remain fixed. This function
    does not read private keys or open native state, and never writes files.
    """
    old,new=_pin(old_pin),_pin(new_pin)
    _need(old["root_pin"]==new["root_pin"],"release_install_root_changed")
    _need(old["release_sha256"]!=new["release_sha256"],"release_install_distinct_release_required")
    _safe_distinct_slots(old,new)
    oa,na=_attested(old_attestation,old),_attested(new_attestation,new)
    _need(oa["manifest_sha256"]!=na["manifest_sha256"],"release_install_distinct_manifest_required")
    oc=op.parse_config(_document(old_config,old["config_sha256"],MAX_CONFIG))
    nc=op.parse_config(_document(new_config,new["config_sha256"],MAX_CONFIG))
    os=entry.install_shape(_document(old_setup,old["installation_sha256"],MAX_SETUP))
    ns=entry.install_shape(_document(new_setup,new["installation_sha256"],MAX_SETUP))
    a,b=oc.obj,nc.obj
    _need(a["purpose"]==b["purpose"]=="formal-plan" and
          a["node"]==os["node"]==ns["node"],"release_install_formal_required")
    _need(boot.canonical(_strip_config(a))==boot.canonical(_strip_config(b)),"release_install_config_scope_changed")
    _need(boot.canonical(_strip_setup(os))==boot.canonical(_strip_setup(ns)),"release_install_setup_scope_changed")
    _need(a["activation"]["record"]!=b["activation"]["record"],
          "release_install_new_signed_grant_path_required")
    # Existing lineage proof cannot be substituted by a caller-created dict.
    # Reading the file is metadata-only; do not open databases or credentials.
    r=deepcopy(review)
    _need(type(r) is dict and boot.canonical(entry.obj(a["activation"]["cold_backup_manifest"]))==boot.canonical(r),
          "release_install_cold_review_mismatch")
    # The trusted #282 evidence function itself checks release path+hash,
    # platform, review/selection identities, and selection and conversion bytes.
    eold=entry.evidence(oc,os,old,oa,r)
    enew=entry.evidence(nc,ns,new,na,r)
    _need(oc.digest!=nc.digest and eold!=enew,"release_install_distinct_evidence_required")
    return {"old_release_sha256":old["release_sha256"],
            "new_release_sha256":new["release_sha256"],
            "old_config_sha256":oc.digest,"old_evidence_sha256":eold,
            "new_config_sha256":nc.digest,"new_evidence_sha256":enew,
            "old_pin_sha256":boot.h(boot.canonical(old)),
            "new_pin_sha256":boot.h(boot.canonical(new)),
            "bootstrap_changed":old["bootstrap_sha256"]!=new["bootstrap_sha256"]}



def review_install_pair(old_pin,new_pin,old_config,new_config,old_setup,new_setup,
                        old_attestation,new_attestation,review):
    """Strict signed-input metadata review; success never grants startup."""
    try:
        return _review_install_pair(old_pin,new_pin,old_config,new_config,old_setup,new_setup,
                                    old_attestation,new_attestation,review)
    except (TypeError,KeyError,UnicodeError,RecursionError) as exc:
        raise ValueError("release_install_invalid_document") from exc
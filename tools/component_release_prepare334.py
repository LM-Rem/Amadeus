"""Detached metadata-only preparation plan for #333, NEVER an installer.

Run on a deliberately separate review copy of public control metadata and
code archives. No paths embedded in old config/setup/pin are opened or
resolved. No fixed production directory, private key, state DB, credential,
service manager, network or provider is touched. Actual host comparison and
owner authorization remain mandatory before any real creation or activation.
"""
import argparse
from copy import deepcopy
import io
import json
import os
from pathlib import Path, PurePosixPath, PureWindowsPath
import zipfile

from amadeus import web_component_operator_host as op
from amadeus import web_component_operator_entry as entry
from tools import component_release_boot333 as boot

FORMAT = "amadeus-s5-release-prepare334-v1"
INPUT_FORMAT = "amadeus-s5-release-detached-input334-v1"
ROOTS = {"windows": r"C:\Program Files\Amadeus-Release333",
         "linux": "/etc/amadeus-release333"}
OLD_ROOTS = {"windows": r"C:\Program Files\Amadeus-Control282",
             "linux": "/etc/amadeus-control282"}
MARKER = "DETACHED-REVIEW334.json"
FILES = {
    MARKER, "old-pin.json", "old-config.json", "old-setup.json", "old-bootstrap.py",
    "old-archive.zip", "old-slot", "cold-review.json", "selection.json",
    "conversion.json", "new-archive.zip", "new-slot",
}
NEW_ARCHIVE = "Amadeus-Product333-Code.zip"
DOC_NAMES = {"config": "operator-config333.json", "setup": "installation333.json",
             "pin": boot.NEW_PIN, "selector": boot.SELECTOR}
ENROLLMENT = "enrollment333.json"
GRANT = "boot-grant333.json"


def need(ok, code):
    if not ok:
        raise ValueError(code)


def _pure(platform, p):
    return (PureWindowsPath if platform == "windows" else PurePosixPath)(p)


def _path(platform, p):
    # Strict lexical paths only; never resolve a field from the old documents.
    op._path_text(p, platform)
    path = _pure(platform, p)
    if platform == "windows":
        need(len(path.drive) == 2 and path.drive[1] == ":" and len(path.parts) > 1
             and not any(":" in x for x in path.parts[1:]),
             "prepare334_normal_local_path_required")
    else:
        need(len(path.parts) > 1, "prepare334_normal_local_path_required")
    return path


def _disjoint(left, right):
    return left != right and left not in right.parents and right not in left.parents


def _safe_review_path(p, *, directory):
    path = Path(p)
    need(path.is_absolute(), "prepare334_review_path_required")
    platform = "windows" if os.name == "nt" else "linux"
    _path(platform, str(path))
    if os.name == "nt":
        import ctypes
        need(ctypes.windll.kernel32.GetDriveTypeW(str(path.anchor)) == 3,
             "prepare334_local_review_drive_required")
    # Deny fixed roots and their ancestors lexically BEFORE any filesystem
    # calls, even if a caller mistakenly names one of the actual directories.
    roots = (_pure(platform, ROOTS[platform]), _pure(platform, OLD_ROOTS[platform]))
    def detached(candidate):
        return all(_disjoint(_pure(platform, str(candidate)), r) for r in roots)
    need(detached(path), "prepare334_detached_only")
    resolved = path.resolve()
    need(resolved == path and detached(resolved), "prepare334_review_path_required")
    for x in (path, *path.parents):
        if os.path.lexists(x):
            boot.strict(x, folder=x.is_dir())
        elif x != path:
            raise ValueError("prepare334_review_parent_missing")
    if directory:
        boot.strict(path, folder=True)
    return path


def _read_inputs(folder, *, old_pin_sha256, cold_review_sha256, new_release_sha256):
    """Read fixed detached filenames only; never follow configured paths."""
    p = _safe_review_path(folder, directory=True)
    need({x.name for x in p.iterdir()} == FILES, "prepare334_detached_exact_files_required")
    marker = boot.read(p / MARKER, 4096)
    need(marker == boot.canonical({"format": INPUT_FORMAT, "detached_only": True}),
         "prepare334_detached_marker_required")
    tags = {"pin": "old-pin.json", "config": "old-config.json",
            "setup": "old-setup.json", "bootstrap": "old-bootstrap.py",
            "review": "cold-review.json", "selection": "selection.json",
            "conversion": "conversion.json"}
    caps = {"pin": 16384, "config": op.MAX_CONFIG, "setup": 32768,
            "bootstrap": 128 * 1024, "review": 256 * 1024,
            "selection": 256 * 1024, "conversion": 256 * 1024}
    raw = {tag: boot.read(p / name, caps[tag]) for tag, name in tags.items()}
    need(boot.h(raw["pin"]) == op._hex(old_pin_sha256)
         and boot.h(raw["review"]) == op._hex(cold_review_sha256),
         "prepare334_public_evidence_digest")
    pin = boot.json_bytes(raw["pin"])
    need(raw["pin"] == boot.canonical(pin), "prepare334_old_pin_canonical")
    op._shape(pin, ("format", "slot", "archive", "release_sha256", "operator_config",
                    "config_sha256", "installation", "installation_sha256",
                    "root_pin", "bootstrap_sha256"))
    need(pin["format"] == "amadeus-operator-install-282-v1",
         "prepare334_old_pin_format")
    for key in ("release_sha256", "config_sha256", "installation_sha256",
                "root_pin", "bootstrap_sha256"):
        op._hex(pin[key])
    for k, v in (("config", "config_sha256"), ("setup", "installation_sha256"),
                 ("bootstrap", "bootstrap_sha256")):
        need(boot.h(raw[k]) == pin[v], "prepare334_old_pinned_bytes")
    old_att = boot.verify(p/"old-slot", p/"old-archive.zip", pin["release_sha256"])
    new_att = boot.verify(p/"new-slot", p/"new-archive.zip", op._hex(new_release_sha256))
    need(old_att["release_sha256"] != new_att["release_sha256"]
         and old_att["manifest_sha256"] != new_att["manifest_sha256"],
         "prepare334_distinct_source_required")
    # Verify version-matched manifests and the new launcher bytes from the
    # reviewed immutable slot (archive verifier checks all members).
    old_zip = boot.read(p/"old-archive.zip", boot.MAX)
    new_zip = boot.read(p/"new-archive.zip", boot.MAX)
    need(boot.h(old_zip) == pin["release_sha256"]
         and boot.h(new_zip) == new_release_sha256, "prepare334_archive_drift")
    with zipfile.ZipFile(io.BytesIO(old_zip)) as z:
        need("MANIFEST321.json" in z.namelist(), "prepare334_prior_generation_required")
        # The OLD launcher is an independently installed trust anchor. Its
        # exact bytes were already checked against the old pinned SHA;
        # it need not be the archived copy and is never executed here.
    with zipfile.ZipFile(io.BytesIO(new_zip)) as z:
        need("MANIFEST333.json" in z.namelist(), "prepare334_new_generation_required")
        launch = z.read("tools/"+boot.LAUNCHER)
        need(0 < len(launch) <= 128 * 1024 and boot.h(launch) != pin["bootstrap_sha256"],
             "prepare334_distinct_bootstrap_required")
        members = [{"path": row.filename, "bytes": row.file_size,
                    "sha256": boot.h(z.read(row))}
                   for row in z.infolist()]
    # Reverify read-only extracted members after the detached archive reads.
    need(boot.verify(p/"old-slot", p/"old-archive.zip", pin["release_sha256"]) == old_att
         and boot.verify(p/"new-slot", p/"new-archive.zip", new_release_sha256) == new_att,
         "prepare334_detached_slot_drift")
    return raw, pin, old_att, new_att, boot.h(launch), len(launch), members, len(new_zip)


def _check_setup(setup, platform):
    # entry.install_shape performs actual local path resolution. The offline
    # counterpart uses exactly its field/role/port shapes but only lexically.
    op._shape(setup, ("format", "node", "root_public", "enrollment", "openssl",
                      "openssl_sha256", "device_identity", "ledger", "ledger_floor",
                      "retirement_sha256", "server_lane", "client_lane",
                      "listen_port", "peer_port"))
    need(setup["format"] == entry.INSTALL and setup["node"] in ("pc", "cloud"),
         "prepare334_setup_shape")
    for k in ("root_public", "enrollment", "openssl", "device_identity", "ledger",
              "ledger_floor"):
        _path(platform, setup[k])
    for k in ("openssl_sha256", "retirement_sha256"):
        op._hex(setup[k])
    for lane in ("server_lane", "client_lane"):
        value = op._shape(setup[lane], ("ca", "cert", "key", "peer_sha256"))
        op._hex(value["peer_sha256"])
        for k in ("ca", "cert", "key"):
            _path(platform, value[k])
    for k in ("listen_port", "peer_port"):
        need(type(setup[k]) is int and 1024 <= setup[k] <= 65535, "prepare334_peer_port")
    need(setup["listen_port"] != setup["peer_port"], "prepare334_peer_port")
    return setup


def _old_paths(value, platform):
    """Enumerate lexical absolute path values only, without touching them."""
    if isinstance(value, dict):
        for v in value.values():
            yield from _old_paths(v, platform)
    elif isinstance(value, list):
        for v in value:
            yield from _old_paths(v, platform)
    elif type(value) is str and _pure(platform, value).is_absolute():
        yield _path(platform, value)


def _predicted_evidence(config, setup, pin, att, review, raw):
    # Mirror entry.evidence's exact digest contract but validate detached
    # selection/conversion bytes instead of opening their configured paths.
    c = config.obj
    need(c["purpose"] == "formal-plan" and c["node"] == setup["node"]
         and c["selection"]["manifest"] is not None
         and c["release"]["artifact"] == pin["archive"]
         and c["release"]["sha256"] == att["release_sha256"] == pin["release_sha256"]
         and c["target"]["browser_port"] not in (setup["listen_port"], setup["peer_port"]),
         "prepare334_release_binding")
    need(review["format"] == entry.REVIEW and review["inspection_only"] is True
         and review["startup_allowed"] is False and review["pair"] == c["pair"]
         and review["classification_sha256"] == c["selection"]["classification_sha256"]
         and review["selection_sha256"] == c["selection"]["selection_sha256"]
         and review["selection_file_sha256"] == boot.h(raw["selection"])
         and review["conversion_file_sha256"] == boot.h(raw["conversion"]),
         "prepare334_prepared_review_binding")
    return entry.digest({"format": "amadeus-operator-evidence-282-v1",
                         "node": c["node"], "pair": c["pair"], "epoch": c["epoch"],
                         "config": config.digest, "installation": pin["installation_sha256"],
                         "root_pin": pin["root_pin"], "release": att,
                         "cold_review": entry.digest(review),
                         "retirement_sha256": setup["retirement_sha256"],
                         "scope": "internal-only", "old_qq": "held", "new_external_channels": []})


def _doc(target, value):
    raw = boot.canonical(value)
    return {"target": str(target), "sha256": boot.h(raw), "bytes": len(raw), "document": value}


def plan(folder, *, old_pin_sha256, cold_review_sha256, new_release_sha256, request):
    """Deterministic plan; uses independently pinned detached bytes only."""
    request = op._uuid(request)
    raw, old, old_att, new_att, launch_sha, launch_size, members, archive_size = _read_inputs(
        folder, old_pin_sha256=old_pin_sha256, cold_review_sha256=cold_review_sha256,
        new_release_sha256=new_release_sha256)
    original = op.parse_config(boot.json_bytes(raw["config"]))
    c = original.obj
    node, platform = c["node"], c["platform"]
    need(c["purpose"] == "formal-plan" and c["fixture_root"] is None,
         "prepare334_formal_plan_required")
    ospec = _check_setup(boot.json_bytes(raw["setup"]), platform)
    review = boot.json_bytes(raw["review"])
    root = _path(platform, ROOTS[platform])
    old_root = _path(platform, OLD_ROOTS[platform])
    need(_disjoint(root, old_root), "prepare334_fixed_roots")
    old_paths = {k: _path(platform, old[k]) for k in
                 ("slot", "archive", "operator_config", "installation")}
    need(platform != "windows" or old_root in old_paths["slot"].parents,
         "prepare334_old_slot_root")
    need(all(_disjoint(old_paths["slot"], old_paths[k]) for k in
             ("archive", "operator_config", "installation")),
         "prepare334_old_slot_overlap")
    # Nothing already configured may live in, name, or enclose the new
    # fixed root. No computed destination reuses any original document.
    need(all(_disjoint(root, p) for p in
             [*old_paths.values(), *_old_paths(c, platform), *_old_paths(ospec, platform)]),
         "prepare334_new_root_overlaps_existing")
    oe = _predicted_evidence(original, ospec, old, old_att, review, raw)
    slot = root / "slot"
    archive = root / NEW_ARCHIVE
    config = deepcopy(c)
    config["release"] = {"artifact": str(archive), "sha256": new_release_sha256}
    config["activation"]["record"] = str(root / GRANT)
    setup = deepcopy(ospec)
    setup["enrollment"] = str(root / ENROLLMENT)
    nc = op.parse_config(config)
    _check_setup(setup, platform)
    new_pin = {**deepcopy(old), "slot": str(slot), "archive": str(archive),
               "release_sha256": new_release_sha256,
               "operator_config": str(root / DOC_NAMES["config"]),
               "installation": str(root / DOC_NAMES["setup"]),
               "config_sha256": boot.h(boot.canonical(config)),
               "installation_sha256": boot.h(boot.canonical(setup)),
               "bootstrap_sha256": launch_sha}
    ne = _predicted_evidence(nc, setup, new_pin, new_att, review, raw)
    need(nc.digest != original.digest and ne != oe, "prepare334_distinct_evidence_required")
    comparison = {"old_release_sha256": old["release_sha256"],
                  "new_release_sha256": new_release_sha256,
                  "old_config_sha256": original.digest, "new_config_sha256": nc.digest,
                  "old_evidence_sha256": oe, "new_evidence_sha256": ne,
                  "old_pin_sha256": old_pin_sha256,
                  "new_pin_sha256": boot.h(boot.canonical(new_pin)),
                  "bootstrap_changed": True}
    selector = {"format": boot.SELECTOR_FORMAT, "generation": 1, "retired_generation": 0,
                "node": node, "pair": c["pair"], "epoch": c["epoch"], "request": request,
                "retired_release_sha256": old["release_sha256"],
                "release_sha256": new_release_sha256,
                "old_pin_sha256": comparison["old_pin_sha256"],
                "new_pin_sha256": comparison["new_pin_sha256"],
                "root_pin": old["root_pin"], "bootstrap_sha256": launch_sha}
    boot._selector(selector)
    documents = {key: _doc(root / DOC_NAMES[key], obj) for key, obj in
                 (("config", config), ("setup", setup), ("pin", new_pin), ("selector", selector))}
    # Stage paths are fixed, explicit allowlists for a *future* separately
    # reviewed installer. No command in this tool writes a target path.
    new_files = [{"target": str(archive), "source": "detached:new-archive.zip",
                  "sha256": new_release_sha256, "bytes": archive_size},
                 {"target": str(root/boot.LAUNCHER),
                  "source": "detached:new-slot/tools/"+boot.LAUNCHER,
                  "sha256": launch_sha, "bytes": launch_size}]
    dirs = {root, slot}
    for row in members:
        target = slot.joinpath(*PurePosixPath(row["path"]).parts)
        need(slot in target.parents, "prepare334_slot_target_escape")
        for parent in target.parents:
            if parent == root:
                break
            dirs.add(parent)
        new_files.append({"target": str(target), "source": "detached:new-slot/"+row["path"],
                          "sha256": row["sha256"], "bytes": row["bytes"]})
    for key, d in documents.items():
        new_files.append({"target": d["target"], "source": "plan:documents."+key,
                          "sha256": d["sha256"], "bytes": d["bytes"]})
    signed_files = [
        {"target": str(root/ENROLLMENT), "source": "verified-bundle:enrollment"},
        {"target": str(root/GRANT), "source": "verified-bundle:boot_grant"},
        {"target": str(root/"transition333.json"), "source": "verified-bundle:release_transition"},
        {"target": str(root/"selector-approval333.json"), "source": "verified-bundle:selector_approval"},
        {"target": str(root/"reviewed-evidence333.json"), "source": "verified-bundle:reviewed_evidence"},
        *({"target": str(root/(n+"-receipt333.json")), "source": "verified-cold-receipt:"+n}
          for n in ("pc", "cloud")),
    ]
    applied_files = [{"target": str(root/(n+"-applied333.json")), "source": "verified-applied-receipt:"+n}
                     for n in ("pc", "cloud")]
    all_targets = [_pure(platform, row["target"]) for row in new_files+signed_files+applied_files]
    need(len(set(all_targets)) == len(all_targets) and all(root in p.parents for p in all_targets),
         "prepare334_target_collision")
    stages = {
        "prepare": {"new_directories": [str(x) for x in sorted(dirs, key=lambda x:(len(x.parts), str(x)))],
                    "new_files": sorted(new_files, key=lambda x:x["target"]),
                    "overwrite_allowed": False, "requires_admin_protected_acl": True,
                    "actual_inspect_required": True},
        "capture": {"new_files": [], "requires_separate_approval": True,
                    "requires_actual_inspect_match": True, "same_runtime_identity": True},
        "after_owner_signing": {"new_files": signed_files, "overwrite_allowed": False,
                                "requires_verified_bundle": True},
        "after_dual_apply": {"new_files": applied_files, "overwrite_allowed": False,
                             "requires_both_verified_applied_receipts": True},
        "run_internal": {"new_files": [], "requires_fresh_peer": True,
                         "requires_both_verified_applied_receipts": True,
                         "requires_separate_approval": True},
    }
    return {"format": FORMAT, "generation": 1, "node": node, "platform": platform,
            "pair": c["pair"], "epoch": c["epoch"], "request": request, "root": str(root),
            "documents": documents, "comparison": comparison,
            "input_sha256": {**{k: boot.h(v) for k,v in raw.items()},
                             "old_archive": old["release_sha256"], "new_archive": new_release_sha256},
            "stages": stages, "comparison_predicted_only": True,
            "actual_protected_installation_verified": False, "startup_allowed": False,
            "external_channels_authorized": False, "deployment_ready": False}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("detached-directory", "old-pin-sha256", "cold-review-sha256",
                  "new-release-sha256", "request", "out-new"):
        parser.add_argument("--"+field, required=True)
    args = parser.parse_args(argv)
    try:
        out = _safe_review_path(args.out_new, directory=False)
        folder = _safe_review_path(args.detached_directory, directory=True)
        need(not os.path.lexists(out) and out.parent.is_dir() and _disjoint(out, folder),
             "prepare334_new_separate_output")
        doc = plan(folder, old_pin_sha256=args.old_pin_sha256,
                   cold_review_sha256=args.cold_review_sha256,
                   new_release_sha256=args.new_release_sha256, request=args.request)
        raw = boot.canonical(doc)
        # Only the separately requested offline plan is written. No directories
        # created and no target config/pin/selector staged or signed.
        from tools import component_owner_identity280 as ids
        ids._write_new(out, raw)
        print(json.dumps({"ok": True, "sha256": boot.h(raw), "node": doc["node"],
                          "file": str(out), "deployment_ready": False,
                          "startup_allowed": False}, ensure_ascii=True))
        return 0
    except (ValueError, OSError, TypeError, KeyError, IndexError, UnicodeError,
            zipfile.BadZipFile, RuntimeError, RecursionError) as exc:
        text = str(exc)
        code = text if text.isascii() and text.replace("_", "").isalnum() and len(text)<100 else "prepare334_refused"
        print(json.dumps({"ok": False, "code": code, "deployment_ready": False,
                          "startup_allowed": False}, ensure_ascii=True))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

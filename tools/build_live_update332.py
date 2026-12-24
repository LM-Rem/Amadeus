"""Produce a narrowly reviewed offline patch from immutable #321, never an install.

inspect prints a candidate review for human/source review. freeze requires its
externally confirmed digest. build/verify require that same frozen review and
digest. Unselected checkout files are NEVER read; identical unselected base bytes
are mandatory in the resulting archive. Neither the review nor the resulting
archive is owner authorization to switch a slot or start a service.
"""
import argparse
import ast
import io
import json
from pathlib import Path
import zipfile

from tools import build_live_update321 as prior
from tools.build_live_update123 import ROOT, _normalized, base

BASE_SHA256 = "c9ee941bb72bbaaec564feda93a9dc48246097c5db7600f60846a8722d06ff8b"
DEFAULT_BASE = ROOT/"build"/"product321"/BASE_SHA256[:16]/prior.BUNDLE
BUNDLE = "Amadeus-Product332-Code.zip"
MANIFEST = "MANIFEST332.json"
MODE = prior.MODE
REVIEW_FORMAT = "amadeus-external-review-332-v1"
REPLACEMENTS = frozenset((
    "amadeus/web_component_formal_dual.py",
    "amadeus/web_component_operator_entry.py",
    "amadeus/web_component_operator_services.py",
    "amadeus/web_private_tls.py",
))
ADDITIONS = frozenset((
    "amadeus/web_component_formal_release_transition332.py",
    "amadeus/web_component_formal_renewal320.py",
))
ALLOWED = REPLACEMENTS | ADDITIONS
REVIEW_LIMIT = prior.base.MAX_MEMBER


def need(ok, code):
    if not ok:
        raise ValueError(code)


def _base_payload(path):
    """Use the original structural reader and pin the exact bytes used later."""
    path = Path(path).absolute()
    prior.verify(path, BASE_SHA256)
    raw = base._read(path, base.MAX_ZIP)
    need(base._sha(raw) == BASE_SHA256, "base321_changed")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        blobs = {n:z.read(n) for n in prior.MEMBERS}
    need(REPLACEMENTS <= set(blobs) and not (ADDITIONS & set(blobs)),
         "base321_patch_allowlist_drift")
    return blobs


def _selected(paths):
    paths = list(paths)
    need(bool(paths) and all(type(n) is str and n in ALLOWED for n in paths),
         "unreviewable_patch_member")
    need(len(set(paths)) == len(paths), "duplicate_patch_member")
    return sorted(paths)


def _scan_imports(payload, paths):
    # As in #321, check declared amadeus imports; also ensure directly named
    # imports from tools in changed modules are already inside this exact slot.
    modules = {
        pkg: {n.split("/")[1][:-3] for n in payload
              if n.startswith(pkg+"/") and n.count("/")==1 and n.endswith(".py")}
        for pkg in ("amadeus", "tools")
    }
    for name in paths:
        pkg = name.split("/")[0]
        try:
            tree = ast.parse(payload[name], filename=name)
        except SyntaxError as exc:
            raise ValueError("module_syntax_refused: "+name) from exc
        for stmt in ast.walk(tree):
            refs = []
            if isinstance(stmt, ast.ImportFrom):
                if stmt.level>1:
                    raise ValueError("module_outside_slot: "+name)
                if stmt.level and stmt.module:
                    refs = [(pkg, stmt.module.split(".")[0])]
                elif stmt.level:
                    refs = [(pkg, item.name.split(".")[0]) for item in stmt.names]
                elif stmt.module:
                    parts = stmt.module.split(".")
                    if parts[0] in modules:
                        refs = ([(parts[0],parts[1])] if len(parts)>1 else
                                [(parts[0], item.name.split(".")[0]) for item in stmt.names])
            elif isinstance(stmt, ast.Import):
                for item in stmt.names:
                    parts = item.name.split(".")
                    if len(parts)>1 and parts[0] in modules:
                        refs.append((parts[0],parts[1]))
            for module, dep in refs:
                need(dep in modules[module], "unlisted_first_party_import: "+name+" -> "+module+"."+dep)


def _manifest(payload):
    records = [{"path":n,"bytes":len(payload[n]),"sha256":base._sha(payload[n])}
               for n in sorted(payload)]
    return {"format":"amadeus-product-332-v1","mode":MODE,"files":records,
            "content_sha256":base._sha(base._canonical(records))}


def _assemble_payload(original, payload, selected):
    # Every replacement is an explicitly selected actual byte change. There is
    # no generic archive overlay or checkout source pass.
    need(set(payload)==set(original) | (set(selected) & ADDITIONS),
         "unexpected_payload_members")
    changes = sorted(n for n in payload if payload[n]!=original.get(n))
    need(changes == selected, "unreviewed_source_difference")
    for n in selected:
        blob = payload[n]
        need(n in ALLOWED and _normalized(n, blob)==blob and 0<len(blob)<=base.MAX_MEMBER,
             "noncanonical_patch_source")
    _scan_imports(payload, selected)
    changes = [{"path":n,
                "before_sha256":base._sha(original[n]) if n in original else None,
                "after_sha256":base._sha(payload[n])}
               for n in selected]
    manifest = _manifest(payload)
    archive = base._archive({**payload, MANIFEST:base._canonical(manifest)})
    return archive, {"format":REVIEW_FORMAT,"base_archive_sha256":BASE_SHA256,
                     "changes":changes,"archive_sha256":base._sha(archive),
                     "archive_bytes":len(archive),"manifest":manifest}


def assemble(root=ROOT, base_zip=DEFAULT_BASE, selected=()):
    """Return an in-memory candidate review. Nothing is frozen or published."""
    selected = _selected(selected)
    original = _base_payload(base_zip)
    root = Path(root).absolute()
    payload = dict(original)
    for n in selected:
        payload[n] = _normalized(n, base._read(root/n, base.MAX_MEMBER))
    return _assemble_payload(original,payload,selected)


def _review_digest(review, expected):
    body = base._canonical(review)
    need(type(expected) is str and base._sha(body)==expected,
         "external_review_digest_mismatch")
    return body


def _read_review(path, expected):
    raw = base._read(Path(path).absolute(), REVIEW_LIMIT)
    need(type(expected) is str and base._sha(raw)==expected,
         "external_review_digest_mismatch")
    review = json.loads(raw)
    need(type(review) is dict and raw == base._canonical(review) and
         set(review)=={"format","base_archive_sha256","changes","archive_sha256","archive_bytes","manifest"}
         and review["format"]==REVIEW_FORMAT and review["base_archive_sha256"]==BASE_SHA256 and
         type(review["changes"]) is list, "review_shape")
    rows=review["changes"]
    need(all(type(r) is dict and set(r)=={"path","before_sha256","after_sha256"} for r in rows),
         "review_shape")
    need(_selected(r["path"] for r in rows)==[r["path"] for r in rows], "review_order")
    return review


def freeze_review(root, base_zip, selected, path, expected):
    selected = _selected(selected)
    _, review = assemble(root,base_zip,selected)
    body = _review_digest(review,expected)
    need(assemble(root,base_zip,selected)[1]==review, "changing_source_tree")
    path=Path(path).absolute()
    base._mkdir(path.parent)
    if path.exists():
        need(base._read(path,REVIEW_LIMIT)==body, "existing_review_differs")
    else:
        with path.open("xb") as f:
            f.write(body)
    return review


def build(root,base_zip,review_path,review_sha256,output=None):
    review = _read_review(review_path,review_sha256)
    archive, candidate = assemble(root,base_zip,[r["path"] for r in review["changes"]])
    need(candidate==review, "reviewed_sources_differ")
    digest=review["archive_sha256"]
    dst=(Path(output) if output is not None else Path(root)/"build"/"product332"/digest[:16]/BUNDLE).absolute()
    need(dst.name==BUNDLE, "unexpected_output_name")
    base._mkdir(dst.parent)
    side=dst.with_name(dst.name+".sha256")
    if dst.exists() or side.exists():
        need(base._read(dst,base.MAX_ZIP)==archive and
             base._read(side,256)==(digest+"  "+BUNDLE+"\n").encode("ascii"),
             "unexpected_existing_artifact")
    else:
        base._write_bundle(dst,archive,digest)
    return dst,digest


def verify(path, expected, *, base_zip, review_path, review_sha256, extract=None):
    review = _read_review(review_path,review_sha256)
    original = _base_payload(base_zip)
    selected = [r["path"] for r in review["changes"]]
    raw = base._read(Path(path).absolute(),base.MAX_ZIP)
    need(type(expected) is str and base._sha(raw)==expected==review["archive_sha256"],
         "external_digest_mismatch")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            rows=z.infolist()
            need([r.filename for r in rows]==sorted((*original,*(set(selected)&ADDITIONS),MANIFEST)),
                 "unexpected_archive_members")
            payload={}
            for row in rows:
                need(row.orig_filename==row.filename and row.compress_type==zipfile.ZIP_STORED and
                     row.file_size==row.compress_size and 0<row.file_size<=base.MAX_MEMBER,
                     "noncanonical_archive_member")
                payload[row.filename]=z.read(row)
    except (zipfile.BadZipFile,RuntimeError,UnicodeError) as exc:
        raise ValueError("invalid_archive") from exc
    manifest=payload.pop(MANIFEST)
    repacked,candidate=_assemble_payload(original,payload,selected)
    need(candidate==review and manifest==base._canonical(candidate["manifest"]) and repacked==raw,
         "archive_review_or_manifest_difference")
    if extract is not None:
        target=Path(extract).absolute();base._parents(target);target.mkdir(mode=0o700)
        for n,data in sorted({**payload,MANIFEST:manifest}.items()):
            dest=target/n;base._mkdir(dest.parent)
            with dest.open("xb") as f:
                f.write(data)
    return {"archive_sha256":expected,"archive_bytes":len(raw),"payload_files":len(payload),
            "content_sha256":review["manifest"]["content_sha256"],"base_archive_sha256":BASE_SHA256,
            "review_sha256":review_sha256,"selected_changes":len(selected),"mode":MODE,
            "startup_granted":False}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",default=ROOT);p.add_argument("--base",default=DEFAULT_BASE)
    sub=p.add_subparsers(dest="action",required=True)
    for action in ("inspect","freeze","build","verify"):
        sp=sub.add_parser(action)
        if action in ("inspect","freeze"):
            sp.add_argument("--select",nargs="+",required=True)
        if action!="inspect":
            sp.add_argument("--review",required=True)
            sp.add_argument("--review-sha256",required=True)
        if action=="build":
            sp.add_argument("--output")
        if action=="verify":
            sp.add_argument("zip");sp.add_argument("--sha256",required=True)
            sp.add_argument("--extract-new")
    a=p.parse_args(argv)
    if a.action=="inspect":
        _,r=assemble(a.root,a.base,a.select)
        out={"inspection_only":True,"review_sha256":base._sha(base._canonical(r)),"review":r}
    elif a.action=="freeze":
        r=freeze_review(a.root,a.base,a.select,a.review,a.review_sha256)
        out={"archive_sha256":r["archive_sha256"],"review_sha256":a.review_sha256}
    elif a.action=="build":
        path,d=build(a.root,a.base,a.review,a.review_sha256,a.output)
        out={"zip":str(path),**verify(path,d,base_zip=a.base,review_path=a.review,review_sha256=a.review_sha256)}
    else:
        out=verify(a.zip,a.sha256,base_zip=a.base,review_path=a.review,review_sha256=a.review_sha256,
                   extract=a.extract_new)
    print(json.dumps(out,ensure_ascii=True))


if __name__=="__main__":
    main()


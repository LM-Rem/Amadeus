"""Reproducible #333 control-only source candidate; no deployment readiness.

Only four explicitly reviewed new paths and one exact runtime entry replacement may overlay the immutable,
externally reviewed #332 archive. Never copy unrelated working tree files,
modify unreviewed archive contents or install/run services.
"""
import argparse
import io
import json
from pathlib import Path
import zipfile

from tools import build_live_update332 as prior
from tools.build_live_update123 import ROOT,_normalized,base

BASE_SHA256="c271e803b5204a29a7c33299dd4a7822c3634db45aea5d1b5063bea0cd22b175"
BASE_REVIEW_SHA256="c3090678ce1401e4bae450fddeac95a93e2b2ac984aa02979e476e223e050829"
DEFAULT_BASE=ROOT/"build"/"product332"/BASE_SHA256[:16]/prior.BUNDLE
DEFAULT_BASE_REVIEW=ROOT/"deploy"/"product332"/"review332.json"
BUNDLE="Amadeus-Product333-Code.zip"
MANIFEST="MANIFEST333.json"
MODE=prior.MODE
REVIEW_FORMAT="amadeus-external-review-333-v1"
SCOPE="offline-control-source-only-not-deployment-ready"
ADDITIONS=frozenset((
    "amadeus/web_component_release_install333.py",
    "amadeus/web_component_release_host333.py",
    "tools/component_release_sign333.py",
    "tools/component_release_boot333.py",
))
# Only this exact frozen #332 entry may be replaced, for lease-time activation.
REPLACEMENTS={"amadeus/web_component_operator_entry.py":
              "9941fc0706a843a918c3756555dc471853db0c4a429b4d937884dccdd0cff335"}
ALLOWED=ADDITIONS|set(REPLACEMENTS)
REVIEW_LIMIT=prior.REVIEW_LIMIT


def need(ok,code):
    if not ok:raise ValueError(code)


def _base_payload(path,base_review=DEFAULT_BASE_REVIEW,base321=prior.DEFAULT_BASE):
    path=Path(path).absolute()
    prior.verify(path,BASE_SHA256,base_zip=base321,review_path=base_review,
                 review_sha256=BASE_REVIEW_SHA256)
    raw=base._read(path,base.MAX_ZIP)
    need(base._sha(raw)==BASE_SHA256,"base332_changed")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        blobs={n:z.read(n) for n in z.namelist() if n!=prior.MANIFEST}
    need(not (ADDITIONS&set(blobs)) and all(n in blobs and base._sha(blobs[n])==d for n,d in REPLACEMENTS.items()), "base332_patch_allowlist_drift")
    return blobs


def _selected(paths):
    selected=list(paths)
    need(bool(selected) and all(type(n) is str and n in ALLOWED for n in selected),
         "unreviewable_patch_member")
    need(len(set(selected))==len(selected),"duplicate_patch_member")
    return sorted(selected)


def _manifest(payload):
    rows=[{"path":n,"bytes":len(payload[n]),"sha256":base._sha(payload[n])} for n in sorted(payload)]
    return {"format":"amadeus-product-333-v1","mode":MODE,"files":rows,
            "content_sha256":base._sha(base._canonical(rows))}


def _assemble_payload(original,payload,selected):
    need(set(payload)==set(original)|(set(selected)&ADDITIONS),"unexpected_payload_members")
    need(all(payload[n]==original[n] for n in original if n not in selected),"base332_member_replaced")
    for n in selected:
        blob=payload[n]
        need(n in ALLOWED and 0<len(blob)<=base.MAX_MEMBER and
             _normalized(n,blob)==blob,"noncanonical_patch_source")
        if n in REPLACEMENTS:
            need(base._sha(original[n])==REPLACEMENTS[n] and original[n]!=blob,
                 "reviewed_replacement_original_or_delta_mismatch")
        else:
            need(n not in original,"base332_addition_allowlist_drift")
    prior._scan_imports(payload,selected)
    rows=[{"path":n,"before_sha256":REPLACEMENTS.get(n),"after_sha256":base._sha(payload[n])} for n in selected]
    manifest=_manifest(payload)
    archive=base._archive({**payload,MANIFEST:base._canonical(manifest)})
    return archive,{"format":REVIEW_FORMAT,"base_archive_sha256":BASE_SHA256,
                    "base_review_sha256":BASE_REVIEW_SHA256,"scope":SCOPE,
                    "deployment_ready":False,"changes":rows,"archive_sha256":base._sha(archive),
                    "archive_bytes":len(archive),"manifest":manifest}


def assemble(root=ROOT,base_zip=DEFAULT_BASE,selected=(),*,base_review=DEFAULT_BASE_REVIEW,
             base321=prior.DEFAULT_BASE):
    selected=_selected(selected)
    original=_base_payload(base_zip,base_review,base321)
    root=Path(root).absolute()
    payload=dict(original)
    for n in selected:payload[n]=_normalized(n,base._read(root/n,base.MAX_MEMBER))
    return _assemble_payload(original,payload,selected)


def _read_review(path,expected):
    raw=base._read(Path(path).absolute(),REVIEW_LIMIT)
    need(type(expected) is str and base._sha(raw)==expected,"external_review_digest_mismatch")
    review=json.loads(raw)
    need(type(review) is dict and raw==base._canonical(review) and set(review)=={
        "format","base_archive_sha256","base_review_sha256","scope","deployment_ready",
        "changes","archive_sha256","archive_bytes","manifest"} and
         review["format"]==REVIEW_FORMAT and review["base_archive_sha256"]==BASE_SHA256 and
         review["base_review_sha256"]==BASE_REVIEW_SHA256 and review["scope"]==SCOPE and
         review["deployment_ready"] is False and type(review["changes"]) is list,"review_shape")
    rows=review["changes"]
    need(all(type(r) is dict and set(r)=={"path","before_sha256","after_sha256"} and
             type(r["path"]) is str and r["path"] in ALLOWED and r["before_sha256"]==REPLACEMENTS.get(r["path"]) for r in rows),"review_shape")
    need(_selected(r["path"] for r in rows)==[r["path"] for r in rows],"review_order")
    return review


def freeze_review(root,base_zip,selected,path,expected,**base_inputs):
    selected=_selected(selected)
    _,review=assemble(root,base_zip,selected,**base_inputs)
    body=prior._review_digest(review,expected)
    need(assemble(root,base_zip,selected,**base_inputs)[1]==review,"changing_source_tree")
    path=Path(path).absolute();base._mkdir(path.parent)
    if path.exists():
        need(base._read(path,REVIEW_LIMIT)==body,"existing_review_differs")
    else:
        with path.open("xb") as f:f.write(body)
    return review


def build(root,base_zip,review_path,review_sha256,output=None,**base_inputs):
    review=_read_review(review_path,review_sha256)
    raw,candidate=assemble(root,base_zip,[r["path"] for r in review["changes"]],**base_inputs)
    need(candidate==review,"reviewed_sources_differ")
    digest=review["archive_sha256"]
    dst=(Path(output) if output is not None else Path(root)/"build"/"product333"/digest[:16]/BUNDLE).absolute()
    need(dst.name==BUNDLE,"unexpected_output_name")
    base._mkdir(dst.parent);side=dst.with_name(dst.name+".sha256")
    if dst.exists() or side.exists():
        need(base._read(dst,base.MAX_ZIP)==raw and
             base._read(side,256)==(digest+"  "+BUNDLE+"\n").encode("ascii"),"unexpected_existing_artifact")
    else:base._write_bundle(dst,raw,digest)
    return dst,digest


def verify(path,expected,*,base_zip,review_path,review_sha256,extract=None,**base_inputs):
    review=_read_review(review_path,review_sha256)
    original=_base_payload(base_zip,**base_inputs)
    selected=[r["path"] for r in review["changes"]]
    raw=base._read(Path(path).absolute(),base.MAX_ZIP)
    need(type(expected) is str and base._sha(raw)==expected==review["archive_sha256"],"external_digest_mismatch")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            rows=z.infolist()
            need([r.filename for r in rows]==sorted((*original,*(set(selected)&ADDITIONS),MANIFEST)),"unexpected_archive_members")
            payload={}
            for row in rows:
                need(row.orig_filename==row.filename and row.compress_type==zipfile.ZIP_STORED and
                     row.file_size==row.compress_size and 0<row.file_size<=base.MAX_MEMBER,"noncanonical_archive_member")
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
            with dest.open("xb") as f:f.write(data)
    return {"archive_sha256":expected,"archive_bytes":len(raw),"payload_files":len(payload),
            "content_sha256":review["manifest"]["content_sha256"],"base_archive_sha256":BASE_SHA256,
            "base_review_sha256":BASE_REVIEW_SHA256,"review_sha256":review_sha256,
            "selected_additions":len(set(selected)&ADDITIONS),"selected_replacements":len(set(selected)&set(REPLACEMENTS)),"mode":MODE,"scope":SCOPE,
            "deployment_ready":False,"startup_granted":False}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",default=ROOT);p.add_argument("--base",default=DEFAULT_BASE)
    p.add_argument("--base-review",default=DEFAULT_BASE_REVIEW)
    p.add_argument("--base321",default=prior.DEFAULT_BASE)
    subs=p.add_subparsers(dest="action",required=True)
    for action in ("inspect","freeze","build","verify"):
        sp=subs.add_parser(action)
        if action in ("inspect","freeze"):sp.add_argument("--select",nargs="+",required=True)
        if action!="inspect":
            sp.add_argument("--review",required=True);sp.add_argument("--review-sha256",required=True)
        if action=="build":sp.add_argument("--output")
        if action=="verify":
            sp.add_argument("zip");sp.add_argument("--sha256",required=True);sp.add_argument("--extract-new")
    a=p.parse_args(argv);inputs=dict(base_review=a.base_review,base321=a.base321)
    if a.action=="inspect":
        _,r=assemble(a.root,a.base,a.select,**inputs)
        out={"inspection_only":True,"review_sha256":base._sha(base._canonical(r)),"review":r}
    elif a.action=="freeze":
        r=freeze_review(a.root,a.base,a.select,a.review,a.review_sha256,**inputs)
        out={"archive_sha256":r["archive_sha256"],"review_sha256":a.review_sha256,"deployment_ready":False}
    elif a.action=="build":
        path,d=build(a.root,a.base,a.review,a.review_sha256,a.output,**inputs)
        out={"zip":str(path),**verify(path,d,base_zip=a.base,review_path=a.review,review_sha256=a.review_sha256,**inputs)}
    else:
        out=verify(a.zip,a.sha256,base_zip=a.base,review_path=a.review,review_sha256=a.review_sha256,
                   extract=a.extract_new,**inputs)
    print(json.dumps(out,ensure_ascii=True))


if __name__=="__main__":main()


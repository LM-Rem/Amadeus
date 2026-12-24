"""Build/verify QQ-capable offline source slot; prior frozen outputs remain immutable."""
import argparse
import ast
import io
import json
from pathlib import Path
import zipfile

from tools import build_live_update231 as prior
from tools import build_live_update123 as legacy
from tools.build_live_update123 import ROOT, _normalized, base

BUNDLE = "Amadeus-Product244-Code.zip"
MANIFEST = "MANIFEST244.json"
DEFAULT_REVIEW = ROOT/"deploy"/"product244"/"review244.json"
MODE = "offline-source-slot-not-deployed"
# Previous #231 frozen member list stays immutable; add only reviewed source paths.
if base._sha(base._canonical(list(prior.MEMBERS))) != "c69db54eb4a7631203188c72dcc27d35fde518d8de22810d330e24223dce3795":
    raise RuntimeError("previous_231_allowlist_changed")
ADDITIONS = (
    "amadeus/web_qwen38_text.py",
    'amadeus/web_memory_semantic.py',
    'amadeus/web_component_admin.py',
    'amadeus/web_component_bridge_model.py',
    'amadeus/web_component_capacity_gate.py',
    'amadeus/web_component_capacity.py',
    'amadeus/web_component_current_cloud.py',
    'amadeus/web_component_daily.py',
    'amadeus/web_component_external_witness.py',
    'amadeus/web_component_qq_dialogue.py',
    'amadeus/web_component_qq_proactive.py',
    'amadeus/web_component_segment_manifest.py',
    'amadeus/web_component_speech.py',
    'Amadeus-Memory-Daily-Preview.cmd',
    'research/clients/web_daily_component232.py',
    'research/clients/web_component_local_acceptance236.py',
    'doc/组件记忆容量与归档维护设计.md',
)
SOURCES = dict(prior.SOURCES)
SOURCES.update({name:name for name in ADDITIONS})
MEMBERS = tuple(sorted(SOURCES))


def _check_first_party_imports(payload):
    # The slot has no implicit checkout fallback. Parse only allowlisted first-party source bytes.
    mods = {n.split("/")[1][:-3] for n in MEMBERS if n.startswith("amadeus/") and n.endswith(".py")}
    for name in sorted(mods):
        try: tree=ast.parse(payload["amadeus/"+name+".py"],filename=name+".py")
        except SyntaxError as exc: raise ValueError("module_syntax_refused: "+name) from exc
        for stmt in ast.walk(tree):
            refs=()
            if isinstance(stmt,ast.ImportFrom):
                if stmt.level>1: raise ValueError("module_outside_slot: "+name)
                if stmt.level and stmt.module: refs=(stmt.module.split(".")[0],)
                elif stmt.level or stmt.module=="amadeus": refs=(a.name.split(".")[0] for a in stmt.names)
                elif stmt.module and stmt.module.startswith("amadeus."): refs=(stmt.module.split(".")[1],)
            elif isinstance(stmt,ast.Import): refs=(a.name.split(".")[1] for a in stmt.names if a.name.startswith("amadeus."))
            for dep in refs:
                if dep not in mods: raise ValueError("unlisted_first_party_import: "+name+" -> "+dep)


def _manifest(payload):
    if set(payload)!=set(MEMBERS): raise ValueError("unexpected_payload_members")
    _check_first_party_imports(payload)
    records=[{"path":n,"bytes":len(payload[n]),"sha256":base._sha(payload[n])} for n in MEMBERS]
    return {"format":"amadeus-product-244-v1","mode":MODE,"files":records,
            "content_sha256":base._sha(base._canonical(records))}


def assemble(root=ROOT):
    root=Path(root).absolute()
    blobs={n:_normalized(n,base._read(root/SOURCES[n],base.MAX_MEMBER)) for n in MEMBERS}
    manifest=_manifest(blobs)
    blob=base._archive({**blobs,MANIFEST:base._canonical(manifest)})
    return blob, {"format":"amadeus-external-review-244-v1","archive_bytes":len(blob),
                  "archive_sha256":base._sha(blob),"manifest":manifest}


def freeze_review(root, path):
    """Double-read and write once; never update an existing reviewed digest."""
    _, review=assemble(root)
    if assemble(root)[1]!=review: raise ValueError("changing_source_tree")
    path=Path(path).absolute();base._mkdir(path.parent)
    canonical=base._canonical(review)
    if path.exists():
        if base._read(path,128*1024)!=canonical: raise ValueError("existing_review_differs")
    else:
        with path.open("xb") as f:f.write(canonical)
    return review


def build(root=ROOT, review=DEFAULT_REVIEW, output=None):
    blob,candidate=assemble(root)
    if base._read(Path(review).absolute(),128*1024)!=base._canonical(candidate):
        raise ValueError("reviewed_sources_differ")
    digest=candidate["archive_sha256"]
    dst=(Path(output) if output is not None else Path(root)/"build"/"product244"/digest[:16]/BUNDLE).absolute()
    if dst.name!=BUNDLE:raise ValueError("unexpected_output_name")
    base._mkdir(dst.parent)
    side=dst.with_name(dst.name+".sha256")
    if dst.exists() or side.exists():
        if base._read(dst,base.MAX_ZIP)!=blob or base._read(side,256)!=(digest+"  "+BUNDLE+"\n").encode("ascii"):
            raise ValueError("unexpected_existing_artifact")
    else:base._write_bundle(dst,blob,digest)
    return dst,digest


def verify(path,expected,*,extract=None):
    raw=base._read(Path(path).absolute(),base.MAX_ZIP)
    if type(expected) is not str or not legacy._SHA.fullmatch(expected) or base._sha(raw)!=expected:
        raise ValueError("external_digest_mismatch")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            members=archive.infolist()
            if [v.filename for v in members]!=sorted((*MEMBERS,MANIFEST)):
                raise ValueError("unexpected_archive_members")
            payload={}
            for v in members:
                if (v.orig_filename!=v.filename or v.compress_type!=zipfile.ZIP_STORED or
                        v.compress_size!=v.file_size or not 0<v.file_size<=base.MAX_MEMBER):
                    raise ValueError("noncanonical_archive_member")
                data=archive.read(v)
                if v.filename!=MANIFEST and _normalized(v.filename,data)!=data:
                    raise ValueError("noncanonical_source")
                payload[v.filename]=data
    except (RuntimeError,zipfile.BadZipFile,UnicodeError) as exc:
        raise ValueError("invalid_archive") from exc
    m=_manifest({n:payload[n] for n in MEMBERS})
    if payload[MANIFEST]!=base._canonical(m):raise ValueError("member_digest_or_manifest_mismatch")
    # The deterministic reserialization verifies all headers, flags, attrs, central records, offsets, trailing bytes.
    if raw!=base._archive(payload):raise ValueError("noncanonical_archive")
    if extract is not None:
        target=Path(extract).absolute();base._parents(target);target.mkdir(mode=0o700)
        for n in sorted(payload):
            dest=target/n;base._mkdir(dest.parent)
            with dest.open("xb") as f:f.write(payload[n])
    return {"archive_sha256":expected,"archive_bytes":len(raw),"payload_files":len(MEMBERS),
            "content_sha256":m["content_sha256"],"mode":MODE}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(required=True,dest="action")
    for name in ("freeze","build"):
        sub.add_parser(name).add_argument("--review",default=DEFAULT_REVIEW)
    check=sub.add_parser("verify");check.add_argument("zip");check.add_argument("--sha256",required=True)
    check.add_argument("--extract-new")
    args=p.parse_args(argv)
    if args.action=="freeze":
        obj=freeze_review(ROOT,args.review);out={"archive_sha256":obj["archive_sha256"],"review":"new / unchanged"}
    elif args.action=="build":
        path,d=build(ROOT,args.review);out={"zip":str(path),**verify(path,d)}
    else:out=verify(args.zip,args.sha256,extract=args.extract_new)
    print(json.dumps(out,ensure_ascii=False))

if __name__=="__main__":main()


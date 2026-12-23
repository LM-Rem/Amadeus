"""Reproducible code-only daily Web candidate. Never runs the package, installs or deploys."""
import argparse
import io
import json
from pathlib import Path
import re
import stat
import zipfile

from tools import build_web_host_candidate as base

ROOT = Path(__file__).resolve().parents[1]
BUNDLE = "Amadeus-Live123-Code.zip"
MANIFEST = "MANIFEST123.json"
DEFAULT_REVIEW = ROOT/"deploy"/"live-update123"/"review123-r2.json"
# First-party Python only, including lazy local/model-worker imports and installed legacy runtime dependencies.
PY = """
__init__ archive avatar calendar_reply cognition core episodes extraction kurisu_tts kurisu_voice_worker local motion
p9_demo p9_failover p9_lab p9_ledger p9_pairing p9_pairing_store p9_pilot p9_pilot_state
p9_replica p9_transfer p9_transport p9_workspace persona pocket_import protection providers
recall retrieval self_view speech threads timeline voice_fast web web_api_preview web_cloud_budget
web_cloud_text web_cloud_tts web_compute web_cost_reservation web_current_speech web_daily_avatar
web_daily_live web_dashscope_text web_dashscope_tts web_host_candidate web_lan web_live_context
web_live_preview web_live_proactive web_live_providers web_live_recovery web_live_replication
web_memory_browser web_memory_context web_metered_speech web_pc_bridge web_preview_guard web_private_pair
web_private_tls web_provider_profile85 web_provider_service web_qwen_audio31 web_replica web_soft_budget
web_store web_successor_pricing web_transport web_unified web_voice web_voice_handoff web_voice_session
""".split()
FRONT = {
    "live_ui": "index.html live.css live.js stage.html stage.js",
    "replica116": "index.html replica.js",
    "web":"index.html style.css app.js avatar.html avatar.css avatar.js memory.html memory.css memory.js",
    "avatar86":"bridge.js frame.html frame.js pins.json",
    "current76":"current.html current.js",
    "provider73":"send.html send.js",
}
SOURCES = {p:p for p in (
    *("amadeus/"+name+".py" for name in PY),
    *("amadeus/cards/kurisu-v"+str(i)+".json" for i in range(1,6)),
    *("clients/"+area+"/"+name for area,line in FRONT.items() for name in line.split()),
    *("deploy/https-edge/"+p for p in ("edge.py","ip_edge.py","nginx-ip.conf.in","nginx.conf.in")),
    "Amadeus-Live-Preview.cmd", "Amadeus-PC-Bridge.cmd",
)}
SOURCES["README-UPDATE.md"] = "doc/日用Web源码更新包.md"
MEMBERS = tuple(sorted(SOURCES))
MODE = "offline-source-slot-not-deployed"
_SECRET = re.compile(rb"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|(?<![A-Za-z0-9_-])sk-(?:proj-)?[A-Za-z0-9_-]{17,}|(?<![A-Za-z0-9])LTAI[A-Za-z0-9]{16,}")
_SYNTH = b'sk-local-offline-preview-key-000000'
_SHA = re.compile(r"[0-9a-f]{64}\Z")


def _normalized(name, raw):
    # The only long key-shaped placeholder is this precise offline preview constant.
    blob = base._source_text(raw.removeprefix(b"\xef\xbb\xbf"))
    if not blob or any(name!="amadeus/web_live_preview.py" or hit.group()!=_SYNTH
                       for hit in _SECRET.finditer(blob)):
        raise ValueError("source_content_refused: "+name)
    return blob


def _manifest(payload):
    if set(payload)!=set(MEMBERS):
        raise ValueError("unexpected_payload_members")
    records=[{"path":n,"bytes":len(payload[n]),"sha256":base._sha(payload[n])} for n in MEMBERS]
    return {"format":"amadeus-code-slot-123-v1","mode":MODE,"files":records,
            "content_sha256":base._sha(base._canonical(records))}


def assemble(root=ROOT):
    root=Path(root).absolute()
    # No glob, recursive traversal, environment secrets, git archive or checkout copy.
    payload={n:_normalized(n,base._read(root/SOURCES[n],base.MAX_MEMBER)) for n in MEMBERS}
    m=_manifest(payload)
    archive=base._archive({**payload,MANIFEST:base._canonical(m)})
    return archive, {"format":"amadeus-external-review-123-v1","archive_sha256":base._sha(archive),
                     "archive_bytes":len(archive),"manifest":m}


def freeze_review(root, path):
    """Write a standalone review file once, only after two matching snapshots; no archive published."""
    _,review=assemble(root)
    if assemble(root)[1]!=review:
        raise ValueError("changing_source_tree")
    path=Path(path).absolute()
    base._mkdir(path.parent)
    encoded=base._canonical(review)
    if path.exists():
        if base._read(path,128*1024)!=encoded: raise ValueError("existing_review_differs")
    else:
        with path.open("xb") as f: f.write(encoded)
    return review


def build(root=ROOT, review=DEFAULT_REVIEW, output=None):
    blob,m=assemble(root)
    if base._read(Path(review).absolute(),128*1024)!=base._canonical(m):
        raise ValueError("reviewed_sources_differ")
    digest=m["archive_sha256"]
    out=(Path(output) if output is not None else Path(root)/"build"/"live-update123"/digest[:16]/BUNDLE).absolute()
    if out.name!=BUNDLE: raise ValueError("unexpected_output_name")
    base._mkdir(out.parent)
    side=out.with_name(out.name+".sha256")
    if out.exists() or side.exists():
        if (base._read(out,base.MAX_ZIP)!=blob or
                base._read(side,256)!=(digest+"  "+BUNDLE+"\n").encode("ascii")):
            raise ValueError("unexpected_existing_artifact")
    else: base._write_bundle(out,blob,digest)
    return out,digest


def _validate(raw, expected):
    if type(expected) is not str or not _SHA.fullmatch(expected) or base._sha(raw)!=expected:
        raise ValueError("external_digest_mismatch")
    wanted=sorted((*MEMBERS,MANIFEST))
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            entries=z.infolist()
            if [v.filename for v in entries]!=wanted:
                raise ValueError("unexpected_archive_members")
            payload={}
            for v in entries:
                if (v.orig_filename!=v.filename or v.compress_type!=zipfile.ZIP_STORED or
                        v.file_size!=v.compress_size or not 0<v.file_size<=base.MAX_MEMBER or
                        v.flag_bits or v.extra or v.comment or v.create_system!=3 or
                        v.external_attr!=((stat.S_IFREG|0o644)<<16)):
                    raise ValueError("noncanonical_archive_member")
                blob=z.read(v)
                if v.filename!=MANIFEST and _normalized(v.filename,blob)!=blob:
                    raise ValueError("noncanonical_source")
                payload[v.filename]=blob
        manifest=payload.pop(MANIFEST)
        m=_manifest(payload)
        if manifest!=base._canonical(m):
            raise ValueError("member_digest_or_manifest_mismatch")
        if raw!=base._archive({**payload,MANIFEST:manifest}):
            raise ValueError("noncanonical_archive")
        return payload,m
    except (zipfile.BadZipFile,RuntimeError,UnicodeError) as exc:
        raise ValueError("invalid_archive") from exc


def verify(path, expected, *, extract=None):
    raw=base._read(Path(path).absolute(),base.MAX_ZIP)
    payload,m=_validate(raw,expected)
    if extract is not None:
        dest=Path(extract).absolute()
        base._parents(dest)
        dest.mkdir(mode=0o700)  # Never extract over an existing slot or state.
        for n,data in sorted({**payload,MANIFEST:base._canonical(m)}.items()):
            target=dest/n
            base._mkdir(target.parent)
            with target.open("xb") as f:f.write(data)
    return {"archive_sha256":expected,"archive_bytes":len(raw),"payload_files":len(payload),
            "content_sha256":m["content_sha256"],"mode":MODE}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    subs=p.add_subparsers(required=True,dest="action")
    lock=subs.add_parser("freeze",help="Record immutable review after all source tracks finish")
    lock.add_argument("--review",default=DEFAULT_REVIEW)
    run=subs.add_parser("build",help="Build only if every byte matches the external release review")
    run.add_argument("--review",default=DEFAULT_REVIEW)
    ck=subs.add_parser("verify",help="Read-only verification unless a new extraction directory is requested")
    ck.add_argument("zip"); ck.add_argument("--sha256",required=True); ck.add_argument("--extract-new")
    args=p.parse_args(argv)
    if args.action=="freeze":
        review=freeze_review(ROOT,args.review)
        result={"archive_sha256":review["archive_sha256"],"payload_files":len(review["manifest"]["files"]),"written":"review only"}
    elif args.action=="build":
        f,d=build(ROOT,args.review); result={"zip":str(f),**verify(f,d)}
    else:
        result=verify(args.zip,args.sha256,extract=args.extract_new)
    print(json.dumps(result,ensure_ascii=False))


if __name__=="__main__": main()


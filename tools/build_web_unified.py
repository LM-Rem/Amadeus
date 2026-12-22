"""Reproducible code-only package for the explicitly loopback unified Web preview.

Run from the checkout as python -m tools.build_web_unified. Build/check do not
import the application, initialize databases, provision trust or run services.
"""
import argparse
import ast
import io
import json
from pathlib import Path
import re
import zipfile

from tools import build_web_host_candidate as base

ENTRY = "amadeus.web_unified"
BUNDLE = "Amadeus-Unified-Loopback.zip"
# Literal allowlist, not the output of discovery. Static imports are checked
# against it, never automatically added. The P9 source provides the node TLS
# certificate/file checks; its launchers, tools, fixtures and config are absent.
MODULES = (
    "__init__", "archive", "avatar", "calendar_reply", "cognition", "core", "episodes",
    "extraction", "local", "motion", "p9_demo", "p9_failover", "p9_lab", "p9_ledger",
    "p9_pairing", "p9_pairing_store", "p9_pilot", "p9_pilot_state", "p9_replica", "p9_transfer",
    "p9_transport", "p9_workspace", "persona", "pocket_import", "protection", "providers",
    "recall", "retrieval", "self_view", "speech", "threads", "timeline", "voice_fast",
    "web", "web_api_preview", "web_cloud_budget", "web_cloud_text", "web_cloud_tts",
    "web_compute", "web_dashscope_text", "web_dashscope_tts", "web_host_candidate", "web_lan", "web_memory_browser", "web_memory_context",
    "web_private_pair", "web_private_tls", "web_replica", "web_store", "web_transport",
    "web_unified", "web_voice", "web_voice_handoff", "web_voice_session",
)
MEMBERS = tuple(sorted([f"amadeus/{name}.py" for name in MODULES] +
                       ["clients/web/index.html", "clients/web/app.js", "clients/web/style.css",
                        "clients/web/memory.html", "clients/web/memory.css", "clients/web/memory.js"]))
MANIFEST = "MANIFEST.json"
_NOTICEABLE_SECRET = re.compile(rb"-----BEGIN (?:[A-Z0-9 ]+ )?PRIVATE KEY-----|"
                                rb"(?<![A-Za-z0-9_-])sk-(?:proj-)?[A-Za-z0-9_-]{24,}")


def _verify_source(payload):
    for path, data in payload.items():
        if _NOTICEABLE_SECRET.search(data):
            raise ValueError("possible_embedded_secret:" + path)
        if base._source_text(data) != data:
            raise ValueError("noncanonical_source_text")
        if not path.endswith(".py"):
            continue
        module = ast.parse(data.decode("utf-8"), filename=path)
        for node in ast.walk(module):
            names = []
            if isinstance(node, ast.ImportFrom):
                if node.level == 1:
                    names = ([node.module] if node.module else [a.name for a in node.names])
                elif node.level or node.module == "amadeus":
                    names = [a.name for a in node.names]
                elif (node.module or "").startswith("amadeus."):
                    names = [node.module[8:]]
            elif isinstance(node, ast.Import):
                names = [a.name[8:] for a in node.names if a.name.startswith("amadeus.")]
            if any(s.split(".")[0] not in MODULES for s in names):
                raise ValueError("missing_explicit_source_dependency:" + path)


def _entries(payload):
    if set(payload) != set(MEMBERS):
        raise ValueError("unexpected_unified_files")
    _verify_source(payload)
    records = [{"path": n, "bytes": len(payload[n]), "sha256": base._sha(payload[n])} for n in MEMBERS]
    manifest = {"format": "amadeus-unified-loopback-source-v1",
                "entry": ENTRY, "scope": "loopback rehearsal only",
                "defaults": {"public": False, "api": False, "nodeTransport": False},
                "files": records}
    return {**payload, MANIFEST: base._canonical(manifest)}


def build(out=None, *, repo=base.REPO):
    repo = Path(repo).absolute()
    data = {n: base._source_text(base._read(repo / n, base.MAX_MEMBER)) for n in MEMBERS}
    raw = base._archive(_entries(data))
    sha = base._sha(raw)
    if out is None:
        out = repo / "build" / "web-unified-candidate" / sha[:16] / BUNDLE
        base._mkdir(out.parent)
    out = Path(out).absolute()
    base._write_bundle(out, raw, sha)
    return {"zip": str(out), "sha256": sha, "bytes": len(raw), "files": len(data)+1}


def check(path, *, expected, extract=None):
    """Require independently supplied SHA; reject altered/repacked inputs before extraction."""
    raw = base._read(Path(path).absolute(), base.MAX_ZIP)
    if (not isinstance(expected, str) or not base._DIGEST.fullmatch(expected)
            or base._sha(raw) != expected.lower()):
        raise ValueError("unified_digest_mismatch")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            if z.namelist() != sorted((*MEMBERS, MANIFEST)):
                raise ValueError("unexpected_unified_files")
            for i in z.infolist():
                if (i.compress_type != zipfile.ZIP_STORED or not 0 < i.file_size <= base.MAX_MEMBER
                        or i.compress_size != i.file_size or i.external_attr != base._MODE << 16):
                    raise ValueError("invalid_unified_member")
            data = _entries({n: z.read(n) for n in MEMBERS})
            if data[MANIFEST] != z.read(MANIFEST) or base._archive(data) != raw:
                raise ValueError("noncanonical_unified_zip")
    except (zipfile.BadZipFile, EOFError, RuntimeError, NotImplementedError) as exc:
        raise ValueError("invalid_unified_zip") from exc
    if extract is not None:
        target = Path(extract).absolute()
        base._parents(target)
        target.mkdir()
        for name in sorted(data, key=lambda n: (n == MANIFEST, n)):
            dest = target / name
            base._mkdir(dest.parent)
            with dest.open("xb") as f:
                f.write(data[name])
    return {"sha256": expected.lower(), "files": len(data), "bytes": len(raw)}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="mode", required=True)
    b = sub.add_parser("build")
    b.add_argument("--out", type=Path)
    v = sub.add_parser("check")
    v.add_argument("--bundle", type=Path, required=True)
    v.add_argument("--sha256", required=True)
    v.add_argument("--extract", type=Path)
    a = p.parse_args(argv)
    try:
        result = build(a.out) if a.mode == "build" else check(a.bundle, expected=a.sha256, extract=a.extract)
    except (OSError, ValueError, SyntaxError) as exc:
        p.exit(2, "unified_package_error: " + str(exc) + "\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()

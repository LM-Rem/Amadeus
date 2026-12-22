"""Create a portable, opt-in rehearsal ZIP from a verified frozen runtime ZIP.

The outer archive is a Python zipapp and can run from an empty folder without
the source checkout. It never installs services, enrolls a device, calls cloud
providers, or opens any interface other than loopback.
"""
import argparse
import json
from pathlib import Path

from tools import build_web_host_candidate as base
from tools import build_web_unified as app

KIT = "Amadeus-Unified-Acceptance.zip"
FILES = (
    "tools/build_web_unified.py", "tools/build_web_host_candidate.py",
    "research/clients/web_unified_package_smoke.py", "research/clients/web_host_smoke.py",
    "research/clients/web_tls_fixture.py",
)
# The zipfile is explicitly invoked by the operator; extracting it does nothing.
LAUNCH = '''"""Offline synthetic validation; invoke only after checking the external kit digest."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import zipfile
from research.clients.web_tls_fixture import _openssl_bin
from research.clients.web_unified_package_smoke import run

def main():
    p = argparse.ArgumentParser(description="Run the packaged, local-only mock system rehearsal.")
    p.add_argument("--rehearse", action="store_true", help="temporarily start synthetic loopback processes")
    p.add_argument("--openssl", type=Path, help="installed OpenSSL; no software installation")
    a = p.parse_args()
    if not a.rehearse:
        p.print_help()
        return 0
    with zipfile.ZipFile(Path(sys.argv[0])) as z:
        blob = z.read("Amadeus-Unified-Loopback.zip")
    if sha256(blob).hexdigest() != "__PIN__":
        p.exit(2, "runtime digest mismatch")
    with TemporaryDirectory(prefix="amadeus-checked-kit-") as tmp:
        inner = Path(tmp)/"Amadeus-Unified-Loopback.zip"
        with inner.open("xb") as fp:
            fp.write(blob)
        print(json.dumps(run(inner, "__PIN__", _openssl_bin(a.openssl))))
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
'''


def build(bundle, expected, out=None, *, repo=base.REPO):
    app.check(bundle, expected=expected)
    raw = base._read(Path(bundle).absolute(), base.MAX_ZIP)
    digest = base._sha(raw)
    if digest != expected.lower():
        raise ValueError("runtime_changed_between_checks")
    repo = Path(repo).absolute()
    content = {path: base._source_text(base._read(repo / path, base.MAX_MEMBER)) for path in FILES}
    for name in ("tools/__init__.py", "research/__init__.py", "research/clients/__init__.py"):
        content[name] = b'"""Isolated acceptance utilities."""\n'
    content["__main__.py"] = LAUNCH.replace("__PIN__", digest).encode("ascii")
    content[app.BUNDLE] = raw
    blob = base._archive(content)
    sha = base._sha(blob)
    if out is None:
        out = repo / "build" / "web-unified-acceptance" / sha[:16] / KIT
        base._mkdir(out.parent)
    out = Path(out).absolute()
    base._write_bundle(out, blob, sha)
    return {"zip": str(out), "sha256": sha, "runtimeSha256": digest, "bytes": len(blob), "files": len(content)}


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bundle", type=Path, required=True)
    p.add_argument("--sha256", required=True)
    p.add_argument("--out", type=Path)
    a = p.parse_args(argv)
    try:
        result = build(a.bundle, a.sha256, a.out)
    except (ValueError, OSError) as exc:
        p.exit(2, "unified_acceptance_package_error: " + str(exc) + "\n")
    print(json.dumps(result))


if __name__ == "__main__":
    main()

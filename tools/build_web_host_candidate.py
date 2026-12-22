"""Build and check the code-only, HTTPS-loopback Amadeus host preview.

A matching externally recorded SHA-256 adds identity to the structural check.
This tool never runs the package or generates/provisions a certificate or DB.
"""
import argparse
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import zipfile


REPO = Path(__file__).absolute().parents[1]
ENTRY = "amadeus.web_host_candidate"
MANIFEST = "MANIFEST.json"
AMBITS = "synthetic HTTPS loopback only; not production or public deployment"
# Deliberately literal. Never glob a package, workspace, models or assets.
PYTHON = (
    "__init__", "archive", "avatar", "calendar_reply", "cognition", "core", "episodes",
    "extraction", "local", "motion", "persona", "pocket_import", "protection", "providers",
    "recall", "retrieval", "self_view", "speech", "threads", "timeline", "voice_fast",
    "web", "web_compute", "web_host_candidate", "web_lan", "web_replica", "web_store",
    "web_transport", "web_voice", "web_voice_handoff", "web_voice_session",
)
MEMBERS = tuple(sorted(
    [f"amadeus/{name}.py" for name in PYTHON]
    + ["clients/web/index.html", "clients/web/app.js", "clients/web/style.css"]
))
BUNDLE_NAME = "Amadeus-Web-Host-Candidate.zip"
MAX_MEMBER = 512 * 1024
MAX_ZIP = 4 * 1024 * 1024
_MODE = stat.S_IFREG | 0o644
_FIXED_TIME = (1980, 1, 1, 0, 0, 0)
_DIGEST = re.compile(r"[0-9a-fA-F]{64}\Z")
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,100}\.zip\Z")


def _canonical(value):
    return (json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _redirects(meta):
    return stat.S_ISLNK(meta.st_mode) or bool(
        getattr(meta, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400))


def _parents(path):
    if ".." in path.parts:
        raise ValueError("invalid_candidate_path")
    for directory in reversed(path.parents):
        info = directory.lstat()
        if _redirects(info) or not stat.S_ISDIR(info.st_mode):
            raise ValueError("linked_or_invalid_directory")


def _read(path, limit):
    _parents(path)
    info = path.lstat()
    if (_redirects(info) or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
            or not 0 < info.st_size <= limit):
        raise ValueError("linked_or_invalid_candidate_file")
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as src:
        opened = os.fstat(src.fileno())
        if ((opened.st_dev, opened.st_ino) != (info.st_dev, info.st_ino)
                or not stat.S_ISREG(opened.st_mode) or opened.st_nlink != 1
                or opened.st_size != info.st_size):
            raise ValueError("candidate_file_changed")
        data = src.read(limit + 1)
        last = os.fstat(src.fileno())
        if len(data) != info.st_size or last.st_size != info.st_size or last.st_mtime_ns != info.st_mtime_ns:
            raise ValueError("candidate_file_changed")
    return data


def _source_text(data):
    try:
        text = data.decode("utf-8")
    except UnicodeError:
        raise ValueError("candidate_source_not_utf8") from None
    if "\0" in text:
        raise ValueError("candidate_source_not_text")
    return text.replace("\r\n", "\n").replace("\r", "\n").encode("utf-8")


def _entries(payload):
    if set(payload) != set(MEMBERS):
        raise ValueError("unexpected_candidate_members")
    records = [{"path": name, "bytes": len(payload[name]), "sha256": _sha(payload[name])} for name in MEMBERS]
    manifest = {
        "format": 1,
        "scope": AMBITS,
        "entrypoint": ENTRY,
        "source_sha256": _sha(_canonical(records)),
        "files": records,
        "excluded": ["user_data", "tls_keys_and_certs", "credentials", "model_weights", "f1_assets", "live2d_assets"],
    }
    return manifest, {**payload, MANIFEST: _canonical(manifest)}


def _archive(data):
    with io.BytesIO() as target:
        with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_STORED, allowZip64=False) as archive:
            for path in sorted(data):
                info = zipfile.ZipInfo(path, date_time=_FIXED_TIME)
                info.compress_type = zipfile.ZIP_STORED
                info.create_system = 3
                info.external_attr = _MODE << 16
                archive.writestr(info, data[path])
        result = target.getvalue()
    if len(result) > MAX_ZIP:
        raise ValueError("candidate_too_large")
    return result


def _mkdir(path):
    """Create a default build directory one component at a time, no links."""
    for directory in (*reversed(path.parents), path):
        try:
            info = directory.lstat()
        except FileNotFoundError:
            directory.mkdir()
            info = directory.lstat()
        if _redirects(info) or not stat.S_ISDIR(info.st_mode):
            raise ValueError("linked_or_invalid_directory")


def _write_bundle(path, archive, digest):
    if not _NAME.fullmatch(path.name):
        raise ValueError("invalid_candidate_output_name")
    _parents(path)
    checksum = path.with_name(path.name + ".sha256")
    # Check both paths first, then use exclusive creation (including symlinks).
    for item in (path, checksum):
        try:
            item.lstat()
        except FileNotFoundError:
            pass
        else:
            raise FileExistsError("candidate_output_exists")
    made = []
    try:
        for item, body in ((path, archive), (checksum, f"{digest}  {path.name}\n".encode("ascii"))):
            with item.open("xb") as out:
                made.append(item)
                out.write(body)
                out.flush()
                os.fsync(out.fileno())
    except BaseException:
        for item in reversed(made):
            item.unlink(missing_ok=True)
        raise


def build(out=None, *, repo=REPO):
    repo = Path(repo).absolute()
    payload = {name: _source_text(_read(repo / name, MAX_MEMBER)) for name in MEMBERS}
    manifest, data = _entries(payload)
    raw = _archive(data)
    digest = _sha(raw)
    if out is None:
        out = repo / "build" / "web-host-candidate" / manifest["source_sha256"][:16] / BUNDLE_NAME
        _mkdir(out.parent)
    out = Path(out).absolute()
    _write_bundle(out, raw, digest)
    return {"zip": str(out), "sha256": digest, "manifest": manifest}


def _preflight(raw):
    # The canonical ZIP is small and stored. Reject unexpected members,
    # platform-specific links, compressed/unbounded entries, trailing bytes or
    # non-canonical metadata before writing any filesystem output.
    expected = sorted((*MEMBERS, MANIFEST))
    try:
        with zipfile.ZipFile(io.BytesIO(raw), "r") as archive:
            entries = archive.infolist()
            if [entry.filename for entry in entries] != expected:
                raise ValueError("unexpected_candidate_members")
            data = {}
            for entry in entries:
                if (entry.orig_filename != entry.filename or entry.compress_type != zipfile.ZIP_STORED
                        or entry.create_system != 3 or entry.external_attr != _MODE << 16
                        or entry.file_size != entry.compress_size or not 0 < entry.file_size <= MAX_MEMBER):
                    raise ValueError("unsafe_candidate_member")
                data[entry.filename] = archive.read(entry)
    except (zipfile.BadZipFile, NotImplementedError, RuntimeError, EOFError):
        raise ValueError("invalid_candidate_zip") from None
    manifest_raw = data.pop(MANIFEST)
    if any(_source_text(blob) != blob for blob in data.values()):
        raise ValueError("noncanonical_candidate_source")
    manifest, canonical = _entries(data)
    if manifest_raw != canonical[MANIFEST]:
        raise ValueError("candidate_manifest_mismatch")
    if _archive(canonical) != raw:
        raise ValueError("noncanonical_candidate_zip")
    return manifest, canonical


def check(bundle, *, sha256=None, extract=None):
    bundle = Path(bundle).absolute()
    raw = _read(bundle, MAX_ZIP)
    digest = _sha(raw)
    if sha256 is not None and (type(sha256) is not str or not _DIGEST.fullmatch(sha256) or sha256.lower() != digest):
        raise ValueError("candidate_digest_mismatch")
    manifest, data = _preflight(raw)
    result = {"zip": str(bundle), "sha256": digest, "manifest": manifest}
    if extract is not None:
        target = Path(extract).absolute()
        _parents(target)
        target.mkdir()
        for name in sorted(data, key=lambda name: (name == MANIFEST, name)):
            path = target / name
            _mkdir(path.parent)
            with path.open("xb") as out:
                out.write(data[name])
        result["extracted"] = str(target)
    return result


def main(argv=None):
    parser = argparse.ArgumentParser(description="Build or preflight the isolated code-only Web host candidate.")
    commands = parser.add_subparsers(dest="action", required=True)
    package = commands.add_parser("build")
    package.add_argument("--out", type=Path, help="a new .zip in an existing directory (default: ignored build tree)")
    inspect = commands.add_parser("check")
    inspect.add_argument("zip", type=Path)
    inspect.add_argument("--sha256", help="an independently recorded expected SHA-256")
    inspect.add_argument("--extract", type=Path, help="optional new extraction directory, never overwritten")
    args = parser.parse_args(argv)
    try:
        result = (build(args.out) if args.action == "build"
                  else check(args.zip, sha256=args.sha256, extract=args.extract))
    except FileExistsError:
        parser.exit(2, "candidate_output_exists: choose a new destination without replacing existing files\n")
    except OSError:
        parser.exit(2, "candidate_file_unavailable: check local paths, permissions and free space\n")
    except ValueError as e:
        parser.exit(2, f"{e}\n")
    print(json.dumps(result, ensure_ascii=True, sort_keys=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Build an offline, fixed-input P9 Linux operations bundle."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import stat
from tempfile import TemporaryDirectory
from zipfile import ZIP_STORED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
FILENAME = "Amadeus-P9-Pilot-Linux-Ops.zip"
PILOT_DIGEST = "ab4652671f3d4d738961b7753cfcc80b1c855ae07d9d293b110658ae8e91008a"
SOURCES = {
    "pilotctl.py": "deploy/p9-pilot/pilotctl.py",
    "Amadeus-P9-Pilot.pyz": "build/p9-pilot/Amadeus-P9-Pilot.pyz",
    "README.md": "doc/P9-Linux试点运维.md",
}
MAX_FILE = 2 * 1024 * 1024


def _plain(path, directory):
    info = path.lstat()
    match = stat.S_ISDIR if directory else stat.S_ISREG
    if not match(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError(f"Refusing linked or non-plain path: {path}")
    return info


def _directory(path):
    path = Path(path).absolute()
    if ".." in path.parts:
        raise ValueError("Parent traversal not allowed")
    for part in (*reversed(path.parents), path):
        _plain(part, True)
    return path


def _read(path):
    _directory(path.parent)
    before = _plain(path, False)
    if before.st_size > MAX_FILE:
        raise ValueError(f"Input too large: {path.name}")
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        data = stream.read(MAX_FILE + 1)
        after = os.fstat(stream.fileno())
    current = _plain(path, False)
    def identity(info):
        return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns

    # On Windows lstat and fstat may expose different creation/change-time
    # semantics for the same file. Compare ctime within each API, and also
    # across APIs on POSIX. Identity/size/mtime must match across all four.
    changed_time = (before.st_ctime_ns != current.st_ctime_ns
                    or opened.st_ctime_ns != after.st_ctime_ns
                    or (os.name != "nt" and before.st_ctime_ns != opened.st_ctime_ns))
    if (changed_time or not identity(before) == identity(opened) == identity(after) == identity(current)
            or len(data) != before.st_size):
        raise ValueError(f"Input changed: {path.name}")
    if not 0 < len(data) <= MAX_FILE:
        raise ValueError(f"Invalid input size: {path.name}")
    return data


def build(source_root, output_root, *, expected_digest=PILOT_DIGEST):
    """Build into an existing output directory. Digest override is for synthetic tests only."""
    if not isinstance(expected_digest, str) or not re.fullmatch(r"[0-9a-f]{64}", expected_digest):
        raise ValueError("Invalid expected SHA-256")
    source_root, output_root = _directory(source_root), _directory(output_root)
    target = output_root/FILENAME
    if os.path.lexists(target):
        raise FileExistsError(target)
    payload = {name: _read(source_root/relative) for name, relative in SOURCES.items()}
    digests = {name: sha256(data).hexdigest() for name, data in payload.items()}
    if digests["Amadeus-P9-Pilot.pyz"] != expected_digest:
        raise ValueError("Pilot SHA-256 does not match the approved #54 artifact")
    payload["manifest.json"] = (json.dumps(
        {"schema": 1, "kind": "p9-pilot-ops-linux", "files": digests},
        sort_keys=True, separators=(",", ":")) + "\n").encode("ascii")
    content = BytesIO()
    with ZipFile(content, "w", compression=ZIP_STORED) as archive:
        for name, data in sorted(payload.items()):
            entry = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = (stat.S_IFREG | 0o644) << 16
            archive.writestr(entry, data)
    # Publish a completed ZIP without following or replacing any existing path.
    with TemporaryDirectory(prefix=".ops-", dir=output_root) as tmp:
        staged = Path(tmp)/FILENAME
        staged.write_bytes(content.getvalue())
        os.link(staged, target)
    return target


def main(argv=None):
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    parent = ROOT/"build"
    output = parent/"p9-pilot-ops"
    _directory(ROOT)
    for folder in (parent, output):
        folder.mkdir(exist_ok=True)
        _directory(folder)
    print(build(ROOT, output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

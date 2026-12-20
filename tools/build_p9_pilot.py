"""Build the removable, standard-library-only P9 TLS pilot zipapp."""
import argparse
from io import BytesIO
import os
from pathlib import Path
import stat
from zipfile import ZIP_STORED, ZipFile, ZipInfo

ROOT = Path(__file__).resolve().parents[1]
FILENAME = "Amadeus-P9-Pilot.pyz"
ALLOWLIST = (
    "amadeus/__init__.py",
    "amadeus/p9_lab.py",
    "amadeus/p9_ledger.py",
    "amadeus/p9_pairing.py",
    "amadeus/p9_pairing_store.py",
    "amadeus/p9_pilot.py",
    "amadeus/p9_pilot_state.py",
    "amadeus/p9_workspace.py",
)
ENTRY = b"from amadeus.p9_pilot import main\n\nif __name__ == '__main__':\n    raise SystemExit(main())\n"
MAX_SOURCE_BYTES = 256 * 1024


def _plain(path, *, directory):
    info = path.lstat()
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
        raise ValueError(f"Non-plain bundle path: {path}")
    return info


def _data(source_root):
    _plain(source_root, directory=True)
    _plain(source_root/"amadeus", directory=True)
    payload = {"__main__.py": ENTRY}
    for name in ALLOWLIST:
        filename = source_root/name
        if _plain(filename, directory=False).st_size > MAX_SOURCE_BYTES:
            raise ValueError(f"Bundled source too large: {name}")
        with filename.open("rb") as file:
            content = file.read(MAX_SOURCE_BYTES+1)
        if len(content) > MAX_SOURCE_BYTES:
            raise ValueError(f"Bundled source too large: {name}")
        compile(content, name, "exec")
        payload[name] = content
    archive = BytesIO()
    archive.write(b"#!/usr/bin/env python3\n")
    with ZipFile(archive, "w") as zipapp:
        for name, content in sorted(payload.items()):
            entry = ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            entry.create_system = 3
            entry.external_attr = (stat.S_IFREG | 0o644) << 16
            zipapp.writestr(entry, content, compress_type=ZIP_STORED)
    return archive.getvalue()


def build(source_root, output_root):
    """Build into a caller-owned local directory; CLI fixes it to ignored build/."""
    source_root, output_root = Path(source_root), Path(output_root)
    payload = _data(source_root)
    _plain(output_root, directory=True)
    target = output_root/FILENAME
    # Atomic exclusive claim: never replace an earlier artifact or follow links.
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(target, flags, 0o755), "wb") as result:
        result.write(payload)
    return target


def main(argv=None):
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    parent = ROOT/"build"
    output = parent/"p9-pilot"
    # Validate each fixed ancestor before descending, including Windows junctions.
    for folder in (parent, output):
        folder.mkdir(exist_ok=True)
        _plain(folder, directory=True)
    print(build(ROOT, output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

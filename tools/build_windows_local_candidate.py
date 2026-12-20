"""Build a pinned, offline, Windows-only local candidate ZIP."""
import argparse
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
from zipfile import ZIP_STORED, ZipFile, ZipInfo

if __package__:
    from .build_p9_pilot_ops import _directory, _read
else:
    from build_p9_pilot_ops import _directory, _read

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.1.0-preview.99"
FILENAME = f"Amadeus-Windows-Local-{VERSION}.zip"
WINDOWS = f"Amadeus-{VERSION}.zip"
MANAGER = f"Amadeus-Manager-{VERSION}.pyz"
SOURCES = {
    WINDOWS: f"build/windows-preview/{WINDOWS}",
    MANAGER: f"build/windows-preview/{MANAGER}",
    "README.md": "doc/Windows-本地候选.md",
}
PINS = {
    WINDOWS: "88ef2cf80d8c59b13a0d78de3fe64b9020f26ac5d4e05d00f336bee7451b0386",
    MANAGER: "f0e71d6a495638f0bcf7cb704d9dda30b66917f83e023de85018578e5f91bd7c",
}


def build(source_root, output_root, *, pins=None):
    """Publish a completed ZIP without replacing any existing file or alias."""
    source_root, output_root = _directory(source_root), _directory(output_root)
    target = output_root/FILENAME
    if os.path.lexists(target):
        raise FileExistsError(target)
    payload = {name: _read(source_root/relative) for name, relative in SOURCES.items()}
    payload["README.md"].decode("utf-8")
    hashes = {name: sha256(data).hexdigest() for name,data in payload.items()}
    expected = PINS if pins is None else pins
    if set(expected) != set(PINS) or any(hashes[name] != expected[name] for name in PINS):
        raise ValueError("Windows candidate input digest does not match the pinned .99 artifacts")
    payload["SHA256SUMS"] = "".join(
        f"{digest}  {name}\n" for name,digest in sorted(hashes.items())).encode("ascii")
    content = BytesIO()
    with ZipFile(content,"w",compression=ZIP_STORED) as z:
        for name,data in sorted(payload.items()):
            entry = ZipInfo(name,(1980,1,1,0,0,0))
            entry.create_system = 3
            entry.external_attr = (stat.S_IFREG | 0o644) << 16
            z.writestr(entry,data)
    with TemporaryDirectory(prefix=".windows-local-",dir=output_root) as tmp:
        staged = Path(tmp)/FILENAME
        staged.write_bytes(content.getvalue())
        os.link(staged,target)
    return target


def main(argv=None):
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    root = _directory(ROOT)
    parent = _directory(root/"build")
    out = parent/"windows-local-candidate"
    out.mkdir(exist_ok=True)
    path = build(root,out)
    print(f"{path}\nsha256={sha256(path.read_bytes()).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
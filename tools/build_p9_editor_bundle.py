"""Build the standalone offline P9 editor zipapp from the current sources."""
import argparse
from io import BytesIO
import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
from zipfile import ZIP_STORED, ZipFile, ZipInfo

if __package__:
    from .build_p9_pilot import ALLOWLIST as BASE_ALLOWLIST
else:
    from build_p9_pilot import ALLOWLIST as BASE_ALLOWLIST

ROOT = Path(__file__).resolve().parents[1]
FILENAME = "Amadeus-P9-Editor.pyz"
INPUTS = {name:name for name in (*BASE_ALLOWLIST, "amadeus/p9_editor.py")}
INPUTS["__main__.py"] = "deploy/p9-editor/entry.py"
LIMIT = 256 * 1024


def _plain(path, directory):
    info = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if not kind(info.st_mode) or getattr(info,"st_file_attributes",0)&0x400:
        raise ValueError(f"Refusing linked or non-plain path: {path}")
    return info


def _directory(path):
    path = Path(path).absolute()
    if ".." in path.parts:
        raise ValueError("Parent traversal is not allowed")
    for parent in (*reversed(path.parents),path):
        _plain(parent,True)
    return path


def _read(path):
    _directory(path.parent)
    before = _plain(path,False)
    if not 0 < before.st_size <= LIMIT:
        raise ValueError("Bundled source size is invalid")
    with path.open("rb") as stream:
        opened = os.fstat(stream.fileno())
        data = stream.read(LIMIT+1)
        after = os.fstat(stream.fileno())
    current = _plain(path,False)
    def stamp(row):
        return row.st_dev,row.st_ino,row.st_size,row.st_mtime_ns,row.st_ctime_ns
    # Windows Python descriptor stat may omit the filesystem identity;
    # compare each observation method independently and bridge by size/time.
    if (stamp(before)!=stamp(current) or stamp(opened)!=stamp(after)
            or before.st_size!=opened.st_size or before.st_mtime_ns!=opened.st_mtime_ns
            or len(data)!=before.st_size):
        raise ValueError("Bundled source changed during read")
    return data


def build(source, output):
    source, output = _directory(source), _directory(output)
    target = output/FILENAME
    if os.path.lexists(target):
        raise FileExistsError(target)
    stream = BytesIO(b"#!/usr/bin/env python3\n")
    stream.seek(0,2)
    with ZipFile(stream,"w",compression=ZIP_STORED) as archive:
        for entry, input in sorted(INPUTS.items()):
            data = _read(source/input)
            compile(data,entry,"exec")
            metadata = ZipInfo(entry,(1980,1,1,0,0,0))
            metadata.create_system = 3
            metadata.external_attr = (stat.S_IFREG|0o644)<<16
            archive.writestr(metadata,data)
    with TemporaryDirectory(prefix=".editor-",dir=output) as tmp:
        staged = Path(tmp)/FILENAME
        staged.write_bytes(stream.getvalue())
        if os.name == "posix":
            staged.chmod(0o755)
        os.link(staged,target)  # publish without replacing any existing name
    return target


def main(argv=None):
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    base = ROOT/"build"
    folder = base/"p9-editor-bundle"
    _directory(ROOT)
    for path in (base,folder):
        path.mkdir(exist_ok=True)
        _directory(path)
    print(build(ROOT,folder))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

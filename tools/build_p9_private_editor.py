"""Build the offline private editor as a thin overlay on the frozen #64 bundle."""
import argparse
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import stat
from tempfile import NamedTemporaryFile
from zipfile import ZIP_STORED, ZipFile, ZipInfo

ROOT=Path(__file__).resolve().parents[1]
BASE_SHA256="e2bfee50ab1116bb13c9599240a60742dca41064a1ea1da93b696366d0b177b3"
BASE_NAMES=("__main__.py","amadeus/__init__.py","amadeus/p9_editor.py","amadeus/p9_lab.py",
            "amadeus/p9_ledger.py","amadeus/p9_pairing.py","amadeus/p9_pairing_store.py",
            "amadeus/p9_pilot.py","amadeus/p9_pilot_state.py","amadeus/p9_workspace.py")
OVERLAY="amadeus/p9_private_editor.py"
NAME="Amadeus-P9-Private-Editor.pyz"
MAIN=b"from amadeus.p9_private_editor import main\nraise SystemExit(main())\n"


def plain(path,directory=False):
    for node in (*reversed(path.parents),path):
        st=node.lstat()
        check=stat.S_ISDIR if directory or node!=path else stat.S_ISREG
        if not check(st.st_mode) or getattr(st,"st_file_attributes",0)&0x400:
            raise ValueError("Unexpected portable builder path type")


def contents(path,limit):
    plain(path)
    with path.open("rb") as stream:
        raw=stream.read(limit+1)
    if len(raw)>limit:
        raise ValueError("Builder input is too large")
    return raw


def payload(root):
    raw=contents(root/"build/p9-editor-bundle/Amadeus-P9-Editor.pyz",512*1024)
    if sha256(raw).hexdigest()!=BASE_SHA256:
        raise ValueError("Frozen #64 editor SHA-256 does not match")
    with ZipFile(BytesIO(raw)) as source:
        names=source.namelist()
        if len(names)!=len(BASE_NAMES) or set(names)!=set(BASE_NAMES):
            raise ValueError("Frozen #64 editor members do not match reviewed allowlist")
        items={name:source.read(name) for name in BASE_NAMES if name!="__main__.py"}
    items["__main__.py"]=MAIN
    items[OVERLAY]=contents(root/OVERLAY,128*1024)
    compile(items[OVERLAY],OVERLAY,"exec")
    return items


def bundle(root=ROOT):
    root=Path(root).absolute()
    build=root/"build"
    plain(build,True)
    out=build/"p9-private-editor"
    out.mkdir(exist_ok=True)
    plain(out,True)
    target=out/NAME
    if os.path.lexists(target):
        raise FileExistsError("Private editor bundle exists; not overwriting")
    items=payload(root)
    with NamedTemporaryFile(dir=out,suffix=".part",delete=False) as initial:
        stage=Path(initial.name)
    try:
        with ZipFile(stage,"w") as file:
            for name,raw in sorted(items.items()):
                entry=ZipInfo(name,(1980,1,1,0,0,0))
                entry.compress_type=ZIP_STORED
                entry.create_system=3
                entry.external_attr=0o100644<<16
                file.writestr(entry,raw)
        os.link(stage,target)  # Atomic publication, never replacing a prior artifact.
    finally:
        stage.unlink()
    return target,sha256(target.read_bytes()).hexdigest()


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    try:
        target,digest=bundle()
    except (OSError,ValueError) as exc:
        parser.exit(2,str(exc)+"\n")
    print(f"{target}\nsha256={digest}")
    return 0


if __name__=="__main__":
    raise SystemExit(main())


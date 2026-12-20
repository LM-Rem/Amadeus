"""Build the independent .100 Windows candidate without changing the .99 builder."""
from argparse import ArgumentParser
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from .build_p9_pilot_ops import _directory, _read
from .build_windows_preview import _zip_entry

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.1.0-preview.100"
PREFIX = "Amadeus-Check-Conversation"
FILENAME = f"Amadeus-Windows-Local-{VERSION}.zip"
PINS = {
    f"Amadeus-{VERSION}.zip": "a1e6326ec161be9cc70cbd06b8d1cc494e8909b9b940918ec9dddd836d696cb2",
    f"Amadeus-Manager-{VERSION}.pyz": "f0e71d6a495638f0bcf7cb704d9dda30b66917f83e023de85018578e5f91bd7c",
}
PROBES = {
    "__main__.py": "deploy/windows-conversation/check_conversation.py",
    "probe_interrupt.py": "research/clients/desktop_text_interrupt_smoke.py",
    "probe_caption.py": "research/clients/desktop_live_caption_smoke.py",
}


def pack(contents):
    out = BytesIO()
    with ZipFile(out, "w") as z:
        for name, body in sorted(contents.items()):
            _zip_entry(z, name, body)
    return out.getvalue()


def build(source_root, output_root):
    return assemble(source_root,output_root,filename=FILENAME,pins=PINS,probes=PROBES,
                    guide="doc/Windows-桌面对话候选.md")


def assemble(source_root, output_root, *, filename, pins, probes, guide, extra_sources=None):
    source, out = _directory(source_root), _directory(output_root)
    target = out / filename
    if os.path.lexists(target):
        raise FileExistsError(target)
    files = {name:_read(source/"build/windows-preview"/name) for name in pins}
    for name, digest in pins.items():
        if sha256(files[name]).hexdigest() != digest:
            raise ValueError("Input digest mismatch: " + name)
    sources = {name:_read(source / rel) for name, rel in probes.items()}
    if extra_sources:
        if sources.keys() & extra_sources.keys():
            raise ValueError("Conflicting probe sources.")
        sources.update(extra_sources)
    files[PREFIX+".pyz"] = pack(sources)
    # A conventional Windows batch file independent of checkout newline settings.
    cmd = _read(source/"deploy/windows-conversation"/(PREFIX+".cmd")).decode("ascii")
    files[PREFIX+".cmd"] = ("\r\n".join(cmd.splitlines())+"\r\n").encode("ascii")
    files["README.md"] = _read(source/guide)
    files["SHA256SUMS"] = "".join(f"{sha256(data).hexdigest()}  {name}\n"
                                  for name, data in sorted(files.items())).encode("ascii")
    with TemporaryDirectory(prefix=".conversation-build-",dir=out) as temp:
        path = Path(temp) / filename
        path.write_bytes(pack(files))
        os.link(path, target)
    return target


def main():
    ArgumentParser(description=__doc__).parse_args()
    dest = _directory(ROOT/"build")/"windows-local-candidate"
    dest.mkdir(exist_ok=True)
    out = build(ROOT, dest)
    print(out, sha256(out.read_bytes()).hexdigest(), sep="\n")


if __name__ == "__main__":
    main()

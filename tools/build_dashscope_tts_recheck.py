"""Reproduce the uncredentialed TTS72 sidecar from audited sources; no network/installation."""
import hashlib
import io
from pathlib import Path
import zipfile

from tools import dashscope_tts_recheck as probe

ROOT = Path(__file__).resolve().parents[1]
NAME = "Amadeus-TTS72-Once.pyz"


def canonical(path):
    data = path.read_bytes().replace(b"\r\n", b"\n")
    data.decode("utf8", errors="strict")
    if data.startswith(b"\xef\xbb\xbf") or b"\r" in data:
        raise ValueError("not canonical UTF-8")
    return data


def pinned_source(name, revision, expected):
    data = canonical(ROOT/"tools"/"frozen_voice_sources"/(name.rsplit(".",1)[-1]+f".{revision}.py.txt"))
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError("source pin mismatch")
    return data


def build_bytes():
    entries = {"__main__.py":canonical(ROOT/"tools"/"dashscope_tts_recheck.py")}
    for name, sha in probe.PINS.items():
        entries[probe.entry_name(name)] = pinned_source(name, 71, sha)
    return pack(entries)


def pack(entries):
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_STORED) as z:
        for path, data in sorted(entries.items()):
            info = zipfile.ZipInfo(path, date_time=(1980,1,1,0,0,0))
            info.create_system = 3
            info.external_attr = 0o100644 << 16
            z.writestr(info, data)
    return out.getvalue()


def main():
    data = build_bytes(); sha = hashlib.sha256(data).hexdigest()
    target = ROOT/"build"/"tts-only-recheck"/sha[:16]/NAME
    target.parent.mkdir(parents=True, exist_ok=True)
    try:
        with target.open("xb") as f: f.write(data)
    except FileExistsError:
        if target.is_symlink() or target.read_bytes() != data:
            raise ValueError("existing artifact differs")
    print(str(target.relative_to(ROOT)),len(data),sha)


if __name__ == "__main__":
    main()

"""Build .102 from the pinned Windows preview and extend the .101 offline self-check."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path

from .build_p9_pilot_ops import _directory
from .build_windows_conversation_candidate import assemble
from .build_windows_voice_candidate import PROBES as VOICE_PROBES

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.1.0-preview.102"
FILENAME = f"Amadeus-Windows-Local-{VERSION}.zip"
PINS = {
    f"Amadeus-{VERSION}.zip": "dfeb5c5bbdbbafd4453809c78898f847949f58b51a1f2191ff79eb11e8965ce5",
    f"Amadeus-Manager-{VERSION}.pyz": "f0e71d6a495638f0bcf7cb704d9dda30b66917f83e023de85018578e5f91bd7c",
}
PROBES = {
    **VOICE_PROBES,
    "check_voice.py": VOICE_PROBES["__main__.py"],
    "__main__.py": "deploy/windows-conversation/check_recovery.py",
    "probe_avatar_recovery.py": "research/clients/desktop_avatar_retry_smoke.py",
    "probe_voice_recovery.py": "research/clients/desktop_fixed_voice_retry_smoke.py",
}
GUIDE = "doc/Windows-对话恢复候选.md"


def build(source, out):
    constants = f"VERSION = {VERSION!r}\nPINS = {PINS!r}\n".encode("ascii")
    return assemble(source, out, filename=FILENAME, pins=PINS, probes=PROBES, guide=GUIDE,
                    extra_sources={"release_pins.py": constants})


def main():
    ArgumentParser(description=__doc__).parse_args()
    dest = _directory(ROOT/"build")/"windows-local-candidate"
    dest.mkdir(exist_ok=True)
    out = build(ROOT,dest)
    print(out,sha256(out.read_bytes()).hexdigest(),sep="\n")


if __name__ == "__main__":
    main()

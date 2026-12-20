"""Build .101 from the fixed, offline Windows preview, reusing the .100 delivery format."""
from argparse import ArgumentParser
from hashlib import sha256
from pathlib import Path

from .build_windows_conversation_candidate import PROBES as EARLIER_PROBES, assemble
from .build_p9_pilot_ops import _directory

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.1.0-preview.101"
FILENAME = f"Amadeus-Windows-Local-{VERSION}.zip"
PINS = {
    f"Amadeus-{VERSION}.zip": "65abce57829e322a5e4cf8200ebeac64c5cea85eb9e1c602dc2085efca1de405",
    f"Amadeus-Manager-{VERSION}.pyz": "f0e71d6a495638f0bcf7cb704d9dda30b66917f83e023de85018578e5f91bd7c",
}
PROBES = {
    **EARLIER_PROBES,
    "check_conversation.py": EARLIER_PROBES["__main__.py"],
    "__main__.py": "deploy/windows-conversation/check_voice.py",
    "probe_hold.py": "research/clients/desktop_hold_interrupt_smoke.py",
}
GUIDE = "doc/Windows-语音对话候选.md"


def build(source, out):
    constants = f"VERSION = {VERSION!r}\nPINS = {PINS!r}\n".encode("ascii")
    return assemble(source, out, filename=FILENAME, pins=PINS, probes=PROBES, guide=GUIDE,
                    extra_sources={"release_pins.py": constants})


def main():
    ArgumentParser(description=__doc__).parse_args()
    dest = _directory(ROOT/"build")/"windows-local-candidate"
    dest.mkdir(exist_ok=True)
    out = build(ROOT,dest)
    print(out, sha256(out.read_bytes()).hexdigest(), sep="\n")


if __name__ == "__main__":
    main()

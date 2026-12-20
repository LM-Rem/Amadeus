"""Build the isolated daily Windows candidate; never replace published artifacts."""
import argparse
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from amadeus.windows_release_policy import ALLOWED, REQUIRED
from . import build_windows_preview as preview
from . import build_windows_recovery_candidate as previous
from .build_p9_pilot_ops import _directory, _read
from .build_windows_conversation_candidate import PREFIX, assemble

ROOT = Path(__file__).resolve().parents[1]
VERSION = "0.1.0-preview.107"
BUNDLE = f"Amadeus-{VERSION}.zip"
MANAGER = f"Amadeus-Manager-{VERSION}.pyz"
FILENAME = f"Amadeus-Windows-Local-{VERSION}.zip"
GUIDE = "doc/Windows-日常候选.md"
PINS = {  # Historical entries remain available to the frozen .106 field gate.
        'Amadeus-0.1.0-preview.106.zip': '2ac6d7dcfc1ac695546f279675f2ee17ec3475e7c2a30b00c79c8a4c4211a2f7',
        'Amadeus-Manager-0.1.0-preview.106.pyz': '4fe63d47f8fa7fe200370a6224a1617fbab50eb9315ec1f477e6b47190ef8079',
        BUNDLE: "a49c21c2728daf729580fec155d7ae4ed6ccb2124475299868a780a519cd7681",
        MANAGER: "4fe63d47f8fa7fe200370a6224a1617fbab50eb9315ec1f477e6b47190ef8079"}
FRAMING = {
    "clients/live2d/index.html": "307e13a09d13d8c496eb7d2e6a414841dc9cb4ede730895388548c89767a7bba",
    "clients/live2d/viewer.js": "aac2ba8e8b7171d7d37592c7d338635d8ad53b9b7dbc5fd69d06372df5bcdcc7",
    "clients/live2d/viewer.css": "70eef6c032a189f724f846fc4c100efa1985709726be901045d8fd87528ee19f",
}
PROBES = previous.PROBES


def digest(raw):
    return sha256(raw).hexdigest()


def directory(path):
    _directory(path.parent)
    path.mkdir(exist_ok=True)
    return _directory(path)


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("xb") as stream:
        stream.write(data)


def fresh(source, stage):
    # Original builder (not zip-from-tree) and its original locked reads/allowlist.
    for name in sorted(ALLOWED):
        try:
            raw = preview._read_member(source / name)
        except FileNotFoundError:
            if name in REQUIRED:
                raise
            continue
        if len(raw) > preview.MAX_MEMBER:
            raise ValueError(f"Oversized member: {name}")
        put(stage / name, raw)
    inner, _ = preview.build(stage, VERSION)
    return inner, preview.build_manager(stage, VERSION)


def inspect_pair(inner, manager):
    raw = _read(inner)
    if digest(_read(manager)) != PINS[MANAGER]:
        raise ValueError("Manager differs from the pinned offline management code.")
    with ZipFile(BytesIO(raw)) as z:
        for name, required in FRAMING.items():
            if digest(z.read(name)) != required:
                raise ValueError(f"Not the reviewed three-frame viewer: {name}")
    return digest(raw)


def output_base(source, integration=None):
    base = directory(_directory(source) / "build")
    if integration is not None:
        if not re.fullmatch(r"daily-integration-[a-z0-9]{1,32}", integration):
            raise ValueError("Use a distinct daily-integration-<lowercase alnum> name.")
        return directory(base / integration)
    return base


def publish(files):
    # Verify the whole destination set before publishing anything. Existing matching
    # bytes are left untouched (including timestamps); no replace/rename-overwrite.
    for src, dst in files:
        _directory(dst.parent)
        if os.path.lexists(dst) and _read(dst) != _read(src):
            raise FileExistsError(f"Existing artifact differs, not overwritten: {dst.name}")
    for src, dst in files:
        if not os.path.lexists(dst):
            os.link(src, dst)


def generate(source=ROOT, *, integration=None, expected=None, inspect=False):
    source = _directory(source)
    if (expected is not None) != (integration is not None) or (expected is not None and
            not re.fullmatch(r"[0-9a-f]{64}", expected)) or (inspect and integration is not None):
        raise ValueError("A separate integration output and reviewed SHA-256 are required together.")
    base = output_base(source, integration)
    pins = {name: PINS[name] for name in (BUNDLE, MANAGER)}
    if expected is not None:
        pins[BUNDLE] = expected
    dist = base / "windows-preview"
    with TemporaryDirectory(prefix=".daily-stage-", dir=base) as tmp:
        stage = Path(tmp)
        # Canonical input may already have been produced by the main gate; only
        # accept that exact published pair. Integration always snapshots current code.
        if not inspect and integration is None and all(os.path.lexists(dist/n) for n in pins):
            for n, required in pins.items():
                raw = _read(dist/n)
                if digest(raw) != required:
                    raise ValueError(f"Published input digest mismatch: {n}")
                put(stage/"build/windows-preview"/n, raw)
            inner, manager = [stage/"build/windows-preview"/n for n in (BUNDLE, MANAGER)]
        else:
            inner, manager = fresh(source, stage)
        seen = inspect_pair(inner, manager)
        if inspect:
            return seen
        if seen != pins[BUNDLE]:
            raise ValueError(f"Source snapshot is not approved: {seen}. No artifact published.")
        for rel in sorted(set(PROBES.values()) | {GUIDE, f"deploy/windows-conversation/{PREFIX}.cmd"}):
            put(stage / rel, _read(source / rel))
        constants = f"VERSION = {VERSION!r}\nPINS = {pins!r}\n".encode("ascii")
        outer = assemble(stage, stage, filename=FILENAME, pins=pins, probes=PROBES, guide=GUIDE,
                         extra_sources={"release_pins.py": constants})
        dist = directory(dist)
        release = directory(base/"windows-local-candidate")
        outputs = [(inner, dist/BUNDLE), (manager, dist/MANAGER), (outer, release/FILENAME)]
        publish(outputs)
        return tuple(dst for _, dst in outputs)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inspect", action="store_true", help="fresh source digest only; no published outputs")
    parser.add_argument("--integration", help="fresh source in separate build/daily-integration-<label>")
    parser.add_argument("--preview-sha256", help="explicit reviewed digest for that integration only")
    args = parser.parse_args()
    try:
        result = generate(integration=args.integration, expected=args.preview_sha256, inspect=args.inspect)
        if isinstance(result, str):
            print(result)
        else:
            for path in result:
                print(path.relative_to(ROOT), digest(_read(path)))
    except (KeyError, OSError, ValueError) as err:
        parser.exit(2, f"{err}\n")


if __name__ == "__main__":
    main()

"""Build a standalone, data-free private trial with stopped-service device revocation."""
import argparse
from hashlib import sha256
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from build_p9_private_device_delivery import DELIVERY as LEGACY, zipped

ROOT = Path(__file__).resolve().parents[1]
PIN = "479df5cb2f2c119be4be07ac756783a436de35d723ea8d828189e6aba408a425"
SERVICE = "Amadeus-P9-Private-Lifecycle.pyz"
SETUP = "Amadeus-P9-Private-Lifecycle-Setup.pyz"
OUTPUT = "Amadeus-P9-Private-Lifecycle-Delivery.zip"
OLD_SERVER = "Amadeus-P9-Private-Editor.pyz"
OLD_SETUP = "Amadeus-P9-Private-Device-Setup.pyz"
APKS = ("Amadeus-P9-Private-Device.apk", "Amadeus-P9-Private-Device-Recovery.apk")


def unpack(data):
    with ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        if len(names) != len(set(names)):
            raise ValueError("Invalid duplicate archive paths")
        return {name: z.read(name) for name in names}


def names(replacement):
    if replacement:
        stem = "Amadeus-P9-Private-Replacement"
        return stem + ".pyz", stem + "-Setup.pyz", stem + "-Delivery.zip", "p9-private-replacement"
    return SERVICE, SETUP, OUTPUT, "p9-private-lifecycle"


def data(root, *, replacement=False):
    reviewed = (root / "build/p9-private-device-delivery" / LEGACY).read_bytes()
    if sha256(reviewed).hexdigest() != PIN:
        raise ValueError("Use the immutable #75 private delivery")
    old = unpack(reviewed)
    service = unpack(old[OLD_SERVER])
    overlay = "amadeus/p9_private_lifecycle.py"
    target = (root / overlay).read_bytes()
    if len(target) > 64 * 1024 or overlay in service:
        raise ValueError("Unexpected private lifecycle module")
    compile(target, overlay, "exec")
    service[overlay] = target
    program, preparation, _, _ = names(replacement)
    entry = "amadeus.p9_private_lifecycle"
    if replacement:
        entry = "amadeus.p9_private_replacement"
        member = "amadeus/p9_private_replacement.py"
        service[member] = (root / member).read_bytes()
        compile(service[member], member, "exec")
    service["__main__.py"] = f"from {entry} import main\nraise SystemExit(main())\n".encode("ascii")
    service_bytes = zipped(service)
    setup = unpack(old[OLD_SETUP])
    helper = "tool.main"
    prelude = ""
    doc = "P9-设备撤销试点.md"
    if replacement:
        member = "tools/p9_private_replacement_setup.py"
        setup[member] = (root / member).read_bytes()
        compile(setup[member], member, "exec")
        prelude = "from tools.p9_private_replacement_setup import main as replacement\n"
        helper = "replacement"
        doc = "P9-设备换机试点.md"
    setup["__main__.py"] = (
        "from tools import p9_private_device_setup as tool\n"
        f"tool.SERVICE_SHA={sha256(service_bytes).hexdigest()!r}\n"
        f"tool.PROGRAM={program!r}\n"
        f"{prelude}raise SystemExit({helper}())\n"
    ).encode("ascii")
    assets = {program: service_bytes, preparation: zipped(setup),
              "Usage.md": (root / "doc" / doc).read_bytes(),
              **{n: old[n] for n in APKS}}
    assets["artifact-manifest.json"] = json.dumps({
        "scope": "synthetic-explicit-private", "workspace_generation": (3 if replacement else 2), "auto_listen": False,
        "files": {name: sha256(raw).hexdigest() for name, raw in assets.items()},
    }, sort_keys=True).encode("ascii")
    return zipped(assets)


def build(root=ROOT, *, replacement=False):
    _, _, filename, folder = names(replacement)
    out = root / "build" / folder
    out.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=out, prefix="stage-") as temp:
        stage = Path(temp) / filename
        stage.write_bytes(data(root, replacement=replacement))
        digest = sha256(stage.read_bytes()).hexdigest()
        target = out / filename
        os.link(stage, target)
    return target, digest


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--replacement", action="store_true")
    args = parser.parse_args()
    dest, pin = build(replacement=args.replacement)
    print(f"{dest}\nsha256={pin}")

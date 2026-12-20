"""Build a data-free private pilot delivery ZIP and offline approval zipapp."""
import argparse
from hashlib import sha256
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile, ZipInfo

ROOT=Path(__file__).resolve().parents[1]
ARCH="build/p9-device-enrollment/"
SERVICE="build/p9-private-editor/Amadeus-P9-Private-Editor.pyz"
KNOWN={
    SERVICE:"5514c6c1940f2b2e41e0a9261679f3d031896d7948267c4298109439e2dbc93a",
    ARCH+"Amadeus-P9-Private-Device.apk":"21168e6ec95324851b468ce19b75a4a90a77de199ce04ae05f510feb6d3b0623",
    ARCH+"Amadeus-P9-Private-Device-Recovery.apk":"30f38f1f4fa59d5a5beb6257eba349b5d4209de0ea04ab8c973942bfa1024c21",
}
TOOL="Amadeus-P9-Private-Device-Setup.pyz"
DELIVERY="Amadeus-P9-Private-Device-Delivery.zip"


def zipped(data):
    target=io.BytesIO()
    with ZipFile(target,"w") as package:
        for name,raw in sorted(data.items()):
            info=ZipInfo(name,date_time=(2026,1,1,0,0,0))
            info.external_attr=0o100644 << 16
            package.writestr(info,raw)
    return target.getvalue()


def build():
    artifacts={}
    for name,pin in KNOWN.items():
        data=(ROOT/name).read_bytes()
        if sha256(data).hexdigest()!=pin: raise ValueError("Unexpected reviewed artifact")
        artifacts[Path(name).name]=data
    with ZipFile(io.BytesIO(artifacts[Path(SERVICE).name])) as legacy:
        inner={name:legacy.read(name) for name in legacy.namelist() if name.startswith("amadeus/")}
    for name in ("amadeus/p9_named_trial.py","tools/p9_device_certificate.py",
                 "tools/p9_device_approval_bundle.py","tools/p9_private_device_setup.py"):
        inner[name]=(ROOT/name).read_bytes()
    inner["tools/__init__.py"]=b""
    inner["__main__.py"]=b"from tools.p9_private_device_setup import main\nraise SystemExit(main())\n"
    artifacts[TOOL]=zipped(inner)
    artifacts["Amadeus-P9-Private-Prepare.cmd"]=(
        b'@echo off\r\npython -I -B "%~dp0Amadeus-P9-Private-Device-Setup.pyz" %*\r\nexit /b %errorlevel%\r\n')
    artifacts["Run-Private-Prepare.sh"]=(
        b'#!/bin/sh\nset -eu\nhere=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)\n'
        b'exec python3 -I -B "$here/Amadeus-P9-Private-Device-Setup.pyz" "$@"\n')
    artifacts["Usage.md"]=(ROOT/"doc/P9-私域设备单回包交付.md").read_bytes()
    artifacts["artifact-manifest.json"]=json.dumps({"scope":"synthetic-explicit-private","auto_listen":False,
        "files":{n:sha256(d).hexdigest() for n,d in artifacts.items()}},sort_keys=True).encode("ascii")
    out=ROOT/"build/p9-private-device-delivery"
    out.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=out,prefix="stage-") as temp:
        staged=Path(temp)/DELIVERY
        staged.write_bytes(zipped(artifacts))
        os.link(staged,out/DELIVERY)
    print(f"{out/DELIVERY}\nsha256={sha256((out/DELIVERY).read_bytes()).hexdigest()}")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.parse_args()
    build()

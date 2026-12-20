"""Produce the Windows offline trial manager with two frozen, reviewed CLI companions."""
from hashlib import sha256
import io
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from build_p9_private_device_delivery import zipped

ROOT=Path(__file__).resolve().parents[1]
REVIEWED="e61f97a1cce9c174ac99cc97bf36e9c4a1af7c924d7fbd96a64c1be952d89220"
CANDIDATE="build/p9-private-replacement/Amadeus-P9-Private-Replacement-Delivery.zip"
CLI_NAMES=("Amadeus-P9-Private-Replacement.pyz","Amadeus-P9-Private-Replacement-Setup.pyz")
APP="Amadeus-P9-Device-Manager.pyz"
START="Amadeus-P9-Device-Manager.cmd"
BUNDLE="Amadeus-P9-Device-Manager-Windows.zip"

def bundle(root=ROOT):
    v3=(root/CANDIDATE).read_bytes()
    if sha256(v3).hexdigest()!=REVIEWED:
        raise ValueError("Need the frozen #77 replacement package")
    with ZipFile(io.BytesIO(v3)) as z:
        parts={name:z.read(name) for name in CLI_NAMES}
        reviewed=json.loads(z.read("artifact-manifest.json"))
        assert reviewed["workspace_generation"]==3 and reviewed["auto_listen"] is False
        pins={name:sha256(data).hexdigest() for name,data in parts.items()}
        assert all(reviewed["files"][name]==digest for name,digest in pins.items())
    pyz={"amadeus/__init__.py":b"",
         "p9_manager_pins.py":("PINS="+repr(pins)+"\n").encode("ascii"),
         "__main__.py":b"from pathlib import Path\nimport sys\nfrom amadeus.p9_device_manager import boot\nfrom p9_manager_pins import PINS\nboot(Path(sys.argv[0]).resolve().parent,PINS)\n"}
    for name in ("amadeus/p9_device_manager.py","amadeus/p9_device_manager_backend.py"):
        pyz[name]=(root/name).read_bytes()
        compile(pyz[name],name,"exec")
    parts[APP]=zipped(pyz)
    parts[START]=b'@echo off\r\npython -I -B "%~dp0Amadeus-P9-Device-Manager.pyz"\r\nexit /b %errorlevel%\r\n'
    parts["Usage.md"]=(root/"doc/P9-Windows离线设备管理.md").read_bytes()
    parts["artifact-manifest.json"]=json.dumps({"scope":"synthetic-explicit-private", "workspace_generation":3,
        "auto_listen":False, "files":{key:sha256(data).hexdigest() for key,data in parts.items()}},sort_keys=True).encode("ascii")
    out=root/"build/p9-device-manager"
    out.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=out,prefix="stage-") as temp:
        stage=Path(temp)/BUNDLE
        payload=zipped(parts)
        stage.write_bytes(payload)
        final=out/BUNDLE
        os.link(stage,final)
    return final,sha256(payload).hexdigest()

if __name__=="__main__":
    dest,digest=bundle()
    print(f"{dest}\nsha256={digest}")


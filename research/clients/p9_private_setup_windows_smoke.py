"""Validate actual private delivery ZIP's Windows approval/setup without opening a listener."""
from collections import Counter
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from tools.p9_device_certificate import DEVICE, tool as openssl

ROOT=Path(__file__).resolve().parents[2]
PACKAGE=ROOT/"build/p9-private-device-delivery/Amadeus-P9-Private-Device-Delivery.zip"
SETUP="Amadeus-P9-Private-Device-Setup.pyz"
SERVICE="Amadeus-P9-Private-Editor.pyz"
OPENSSL=Path("D:/Code/Git/mingw64/bin/openssl.exe")

def test():
    assert os.name=="nt"
    with PACKAGE.open("rb") as stream:
        assert file_digest(stream,"sha256").hexdigest()=="479df5cb2f2c119be4be07ac756783a436de35d723ea8d828189e6aba408a425"
    with TemporaryDirectory(prefix="p9-private-windows-") as temporary:
        root=Path(temporary)
        with ZipFile(PACKAGE) as package:
            manifest=json.loads(package.read("artifact-manifest.json"))
            assert not manifest["auto_listen"]
            assert set(package.namelist())=={*manifest["files"],"artifact-manifest.json"}
            assert all(n==1 for n in Counter(package.namelist()).values())
            for name,hash_code in manifest["files"].items():
                assert "/" not in name and "\\" not in name and "key" not in name.lower()
                data=package.read(name)
                assert sha256(data).hexdigest()==hash_code
                if name in (SETUP,SERVICE): (root/name).write_bytes(data)
        req=root/"synthetic-open-request.pem"
        openssl(OPENSSL,"req","-x509","-newkey","ec","-pkeyopt","ec_paramgen_curve:prime256v1",
                "-nodes","-days","1","-sha256","-subj","/"+DEVICE,"-keyout",root/"only-fixture.key","-out",req)
        request_pin=sha256(ssl.PEM_cert_to_DER_cert(req.read_text("ascii"))).hexdigest()
        exe=[sys.executable,"-I","-B",str(root/SETUP)]
        work=root/"dedicated-synthetic-workspace"
        target=root/"one-public-response.json"
        host="10.77.76.2"
        port=46976
        def call(*args,code=0):
            proc=subprocess.run([*exe,*map(str,args)],cwd=root,encoding="utf-8",
                capture_output=True,timeout=40,creationflags=subprocess.CREATE_NO_WINDOW)
            assert proc.returncode==code,(args[0],proc.returncode,proc.stdout,proc.stderr)
            result=json.loads(proc.stdout)
            assert result["listen_started"] is False
            return result
        setup=call("prepare","--workspace",work,"--address",host,"--port",port,
                   "--desktop-ip","10.77.76.3","--mobile-ip","10.77.76.4")
        args=("--workspace",work,"--request",req)
        review=call("review",*args)
        assert review["request_sha256"]==request_pin and review["server_ca_sha256"]==setup["server_ca_sha256"]
        call("approve",*args,"--confirm-request-sha256",request_pin,"--confirm-server-ca-sha256","a"*64,
             "--out",target,code=3)
        assert not target.exists()
        result=call("approve",*args,"--confirm-request-sha256",request_pin,"--confirm-server-ca-sha256",
                    review["server_ca_sha256"],"--out",target)
        assert result["preflight"]=="passed" and sha256(target.read_bytes()).hexdigest()==result["bundle_sha256"]
        doc=json.loads(target.read_bytes())
        profile=json.loads(doc["endpoint_profile"])
        assert profile["address"]==host and profile["port"]==port and doc["request_sha256"]==request_pin
        assert b"PRIVATE KEY" not in target.read_bytes()
        print("Windows actual portable ZIP offline prepare, wrong CA refusal, approved single response, original service preflight: PASSED")


if __name__=="__main__":
    test()

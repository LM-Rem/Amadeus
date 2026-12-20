"""Acceptance of the released Editor Ops and legacy Ops ZIPs on normal-user WSL."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
from tempfile import mkdtemp
from uuid import uuid4
from zipfile import ZipFile

MODE = "p9-synthetic-tls-loopback"
PY = [sys.executable, "-I", "-B"]


class CleanupError(RuntimeError):
    """An owned test process may still need the dedicated workspace to stop."""


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def run(stage, argv, *, fail=False):
    result = subprocess.run(argv, capture_output=True, text=True, timeout=35, check=False)
    require((result.returncode != 0) == fail, f"{stage}: unexpected return code {result.returncode}")
    if fail:
        require(result.returncode == 3, f"{stage}: refusal must return 3")
        payload = json_output(stage, result.stdout)
        require(payload.get("ok") is False and payload.get("production_ready") is False
                and isinstance(payload.get("error"), str), f"{stage}: invalid refusal result")
    return result.stdout


def json_output(stage, stdout):
    try:
        # Each control/client command emits one JSON result.
        value = json.loads(stdout)
    except ValueError as exc:
        raise RuntimeError(f"{stage}: invalid JSON") from exc
    require(isinstance(value, dict), f"{stage}: invalid result type")
    return value


def unpack(source, target, app, kind):
    expected_files = {"README.md", "pilotctl.py", app, "manifest.json"}
    with ZipFile(source) as zipped:
        entries = zipped.infolist()
        require(len(entries) == len(expected_files) and {e.filename for e in entries} == expected_files,
                "ZIP must contain exactly the four expected flat entries")
        for entry in entries:
            typ = stat.S_IFMT(entry.external_attr >> 16)
            require(typ in (0, stat.S_IFREG) and 0 < entry.file_size <= 8 * 1024 * 1024,
                    "refusing unsafe entry type or size")
            with zipped.open(entry) as stream, (target / entry.filename).open("xb") as file:
                shutil.copyfileobj(stream, file)
    manifest = json_output("manifest", (target / "manifest.json").read_text(encoding="utf-8"))
    require(set(manifest) == {"schema", "kind", "files"} and type(manifest["schema"]) is int
            and manifest["schema"] == 1 and manifest["kind"] == kind
            and isinstance(manifest["files"], dict) and set(manifest["files"]) == expected_files - {"manifest.json"},
            "unexpected ops manifest contract")
    for file, expected in manifest["files"].items():
        with (target / file).open("rb") as payload:
            actual = sha256(payload.read()).hexdigest()
        require(expected == actual, "ops manifest and payload digest disagree")


def make_materials(material):
    def openssl(stage, *args):
        run(stage, ["openssl", *map(str, args)])

    ca_cert, ca_key = material / "ca.pem", material / "ca.key"
    openssl("fixture CA", "req", "-x509", "-newkey", "rsa:2048", "-noenc",
            "-keyout", ca_key, "-out", ca_cert, "-days", "1",
            "-subj", "/CN=Amadeus synthetic WSL CA",
            "-addext", "basicConstraints=critical,CA:TRUE",
            "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    for name, usage in (("server", "serverAuth"), ("desktop", "clientAuth"), ("mobile", "clientAuth"), ("editor", "clientAuth")):
        key, cert, csr, config = (material / f"{name}.{suffix}" for suffix in ("key", "pem", "csr", "ext"))
        openssl("fixture leaf CSR", "req", "-new", "-newkey", "rsa:2048", "-noenc",
                "-keyout", key, "-out", csr, "-subj", f"/CN=synthetic-{name}")
        config.write_text(
            "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
            f"extendedKeyUsage={usage}\n" + ("subjectAltName=IP:127.0.0.1\n" if name == "server" else ""),
            encoding="ascii")
        openssl("fixture leaf issuance", "x509", "-req", "-in", csr, "-CA", ca_cert,
                "-CAkey", ca_key, "-CAcreateserial", "-days", "1", "-extfile", config, "-out", cert)


def exercise(root, package, legacy_package):
    ops, old = root/"editor-ops", root/"legacy-ops"
    for path in (ops, old):
        path.mkdir()
    unpack(package, ops, "Amadeus-P9-Editor.pyz", "p9-editor-ops-linux")
    unpack(legacy_package, old, "Amadeus-P9-Pilot.pyz", "p9-pilot-ops-linux")
    app = ops/"Amadeus-P9-Editor.pyz"
    ctl, legacy = ops/"pilotctl.py", old/"pilotctl.py"
    source = root/"materials"
    source.mkdir()
    make_materials(source)
    a, b, standard = root/"editor-a", root/"editor-b", root/"legacy"

    def admin(ws, *args, fail=False, tool=ctl):
        stage = ws.name+" "+args[0]
        return json_output(stage, run(stage, [*PY, tool, "--workspace", ws, *args], fail=fail))

    def app_cmd(op, *args):
        return json_output(op, run(op, [*PY,app,op,*args]))

    def materials(ws):
        server = ws/"server"
        for src, file in (("ca.pem","client-ca.pem"),("server.key","server.key"),
                          ("server.pem","server.pem"),("editor.pem","editor.pem")):
            shutil.copyfile(source/src,server/file)
        app_cmd("make-config","--output",server/"pilot.json","--pc-cert",source/"desktop.pem",
                "--phone-cert",source/"mobile.pem","--port","0")

    for role in ("desktop","editor"):
        dst = root/role
        dst.mkdir()
        for src, file in (("ca.pem","server-ca.pem"),(role+".pem","client.pem"),(role+".key","client.key")):
            shutil.copyfile(source/src,dst/file)

    def client(role, port, op, *args):
        data = app_cmd("client","--material",root/role,"--port",str(port),op,*map(str,args))
        require(data.get("production_ready") is False and data.get("status") in (200,201), "client envelope")
        return data["response"]

    def start(ws):
        admin(ws,"preflight")
        admin(ws,"start")
        status = admin(ws,"status")
        port = status.get("port")
        require(status.get("ok") is True and status.get("running") is True
                and status.get("host") == "127.0.0.1" and status.get("production_ready") is False
                and type(port) is int and 1024 <= port <= 65535,"unexpected running status")
        health = client("editor",port,"health")
        epoch = health.get("epoch")
        require(health.get("mode") == MODE and isinstance(epoch,str) and re.fullmatch("[0-9a-f]{32}",epoch),
                "unexpected health")
        require(client("editor",port,"checkpoint","--epoch",epoch).get("scope") ==
                "reschedule-appointment-v1","wrong editor scope")
        require(client("desktop",port,"checkpoint","--epoch",epoch).get("device") == "desktop-fixture",
                "wrong desktop scope")
        return port,epoch

    def write(role, p, e, op, seq, rev, *more):
        return client(role,p,op,"--epoch",e,"--sequence",seq,"--revision",rev,
                      "--event-id",uuid4(),"--subject","sample-appointment",*more)

    def authority(ws):
        # Across read-only namespace refusal the marker and durable fixture state cannot change.
        return {str(x.relative_to(ws)):sha256(x.read_bytes()).hexdigest()
                for x in ws.rglob("*") if x.is_file()}

    initialized = []
    try:
        admin(standard,"init",tool=legacy)
        for ws in (a,b):
            admin(ws,"init")
            initialized.append(ws)
            materials(ws)
        for ws, wrong in ((a,legacy),(standard,ctl)):
            before = authority(ws)
            admin(ws,"status",fail=True,tool=wrong)
            require(authority(ws) == before,"foreign supervisor altered the workspace")

        port,epoch = start(a)
        require(write("desktop",port,epoch,"put",1,0,"--day",2,"--phase","planned")["revision"] == 1,
                "desktop seed")
        require(write("editor",port,epoch,"put",1,1,"--day",7,"--phase","rescheduled")["revision"] == 2,
                "editor reschedule")
        page = client("desktop",port,"sync","--epoch",epoch)
        require(page["records"][-1]["payload"]["day_offset"] == 7,"desktop sees the edited plan")
        admin(a,"backup","online",fail=True)
        require(not (a/"backups"/"online").exists(),"online refusal left an archive")
        admin(a,"stop")
        admin(a,"backup","before-revoke")
        admin(a,"verify-backup","before-revoke")

        port,restarted = start(a)
        require(restarted == epoch,"restart changed editor epoch")
        require(write("desktop",port,epoch,"revoke",2,2)["revision"] == 3,"withdrawal")
        page = client("editor",port,"sync","--epoch",epoch)
        require(page["kind"] == "revocations" and len(page["records"]) == 1
                and "payload" not in page["records"][0],"withdrawal not first")
        through = page["records"][0]["seq"]
        require(client("editor",port,"ack","--epoch",epoch,"--through",through)["acknowledged"] == through,
                "explicit ACK")
        admin(a,"stop")
        admin(a,"verify-backup","before-revoke",fail=True)
        admin(a,"rebuild","before-revoke","stale",fail=True)
        require(not (a/"inspection"/"stale").exists(),"stale rejection materialized inspection")
        admin(a,"backup","latest")
        admin(a,"verify-backup","latest")
        report = admin(a,"rebuild","latest","audit")
        require(report.get("result",{}).get("rebuild",{}).get("inspection_only") is True,"inspection-only")

        port,again = start(a)
        require(again == epoch and client("editor",port,"sync","--epoch",epoch)["records"] == [],
                "withdrawn data returned after restart")
        _,other_epoch = start(b)
        require(other_epoch != epoch,"independent authority shares epoch")
        admin(b,"stop")
        shutil.copytree(a/"backups"/"latest",b/"backups"/"foreign")
        admin(b,"verify-backup","foreign",fail=True)
        admin(b,"rebuild","foreign","foreign",fail=True)
        require(not (b/"inspection"/"foreign").exists(),"foreign rejection materialized inspection")
    finally:
        failed = []
        for ws in reversed(initialized):
            try:
                admin(ws,"stop")
                require(admin(ws,"status").get("running") is False,"actor remains running")
            except (RuntimeError,subprocess.TimeoutExpired):
                failed.append(ws.name)
        if failed:
            raise CleanupError("workspace retained after unverified stop: "+", ".join(failed))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package",type=Path,required=True)
    parser.add_argument("--legacy-package",type=Path,required=True)
    args = parser.parse_args()
    require(sys.platform == "linux" and "microsoft" in os.uname().release.lower() and os.getuid() != 0,
            "run in WSL as a normal user")
    package, legacy = (p.resolve(strict=True) for p in (args.package,args.legacy_package))
    for name in ("SSLKEYLOGFILE","SSL_CERT_FILE","SSL_CERT_DIR","OPENSSL_CONF","OPENSSL_MODULES"):
        os.environ.pop(name, None)
    os.umask(0o077)
    root = Path(mkdtemp(prefix="amadeus-p9-editor-ops-",dir="/tmp"))
    os.chdir(root)
    try:
        exercise(root,package,legacy)
    except CleanupError:
        print(f"Dedicated temporary fixture workspace: {root}",file=sys.stderr)
        raise
    except BaseException:
        os.chdir('/tmp')
        shutil.rmtree(root)
        raise
    else:
        shutil.rmtree(root)
    print(json.dumps({"verification":"wsl-editor-ops","package_sha256":sha256(package.read_bytes()).hexdigest(),
                      "synthetic":True,"legacy_scope_isolated":True,"editor_rescheduled":True,
                      "withdrawal_survives_restart":True,"stale_foreign_archives_rejected":True,
                      "inspection_only":True,"actors_stopped":True,"production_ready":False},sort_keys=True))


if __name__ == "__main__":
    main()
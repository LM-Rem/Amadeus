"""Offline WSL acceptance of the actual P9 synthetic pilot operations ZIP.

Run in WSL, not native Windows:
  python3 -I -B research/clients/p9_pilot_wsl_ops_smoke.py --package /mnt/d/.../ops.zip
"""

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

EXPECTED = {"README.md", "pilotctl.py", "Amadeus-P9-Pilot.pyz", "manifest.json"}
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


def unpack(source, target):
    with ZipFile(source) as zipped:
        entries = zipped.infolist()
        require(len(entries) == len(EXPECTED) and {e.filename for e in entries} == EXPECTED,
                "ZIP must contain exactly the four expected flat entries")
        for entry in entries:
            typ = stat.S_IFMT(entry.external_attr >> 16)
            require(typ in (0, stat.S_IFREG) and 0 < entry.file_size <= 8 * 1024 * 1024,
                    "refusing unsafe entry type or size")
            with zipped.open(entry) as stream, (target / entry.filename).open("xb") as file:
                shutil.copyfileobj(stream, file)
    manifest = json_output("manifest", (target / "manifest.json").read_text(encoding="utf-8"))
    require(set(manifest) == {"schema", "kind", "files"} and type(manifest["schema"]) is int
            and manifest["schema"] == 1 and manifest["kind"] == "p9-pilot-ops-linux"
            and isinstance(manifest["files"], dict) and set(manifest["files"]) == EXPECTED - {"manifest.json"},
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
    for name, usage in (("server", "serverAuth"), ("desktop", "clientAuth"), ("mobile", "clientAuth")):
        key, cert, csr, config = (material / f"{name}.{suffix}" for suffix in ("key", "pem", "csr", "ext"))
        openssl("fixture leaf CSR", "req", "-new", "-newkey", "rsa:2048", "-noenc",
                "-keyout", key, "-out", csr, "-subj", f"/CN=synthetic-{name}")
        config.write_text(
            "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
            f"extendedKeyUsage={usage}\n" + ("subjectAltName=IP:127.0.0.1\n" if name == "server" else ""),
            encoding="ascii")
        openssl("fixture leaf issuance", "x509", "-req", "-in", csr, "-CA", ca_cert,
                "-CAkey", ca_key, "-CAcreateserial", "-days", "1", "-extfile", config, "-out", cert)


def exercise(root, package):
    extracted = root / "ops"
    extracted.mkdir()
    unpack(package, extracted)
    source = root / "materials"
    source.mkdir()
    make_materials(source)
    ctl = extracted / "pilotctl.py"
    app = extracted / "Amadeus-P9-Pilot.pyz"
    a, b = root / "instance-a", root / "instance-b"

    def admin(ws, *args, fail=False):
        return run(f"{ws.name} {args[0]}", [*PY, ctl, "--workspace", ws, *args], fail=fail)

    def app_cmd(stage, *args):
        return run(stage, [*PY, app, *args])

    def install_materials(ws):
        srv = ws / "server"
        for src, filename in (("ca.pem", "client-ca.pem"), ("server.pem", "server.pem"),
                              ("server.key", "server.key")):
            shutil.copyfile(source / src, srv / filename)
        app_cmd("create fixture endpoint config", "make-config", "--output", srv / "pilot.json",
                "--pc-cert", source / "desktop.pem", "--phone-cert", source / "mobile.pem", "--port", "0")

    def make_client(name):
        dst = root / (name + "-client")
        dst.mkdir()
        for src, filename in (("ca.pem", "server-ca.pem"), (name + ".pem", "client.pem"),
                              (name + ".key", "client.key")):
            shutil.copyfile(source / src, dst / filename)
        return dst

    desktop, mobile = make_client("desktop"), make_client("mobile")

    def client(material, port, op, *args):
        result = json_output(op, app_cmd(op, "client", "--material", material, "--port", str(port), op, *args))
        body = result.get("response")
        require(result.get("production_ready") is False and type(result.get("status")) is int
                and result["status"] in (200, 201) and isinstance(body, dict),
                "pilot client wrapper returned an invalid fixture response")
        return body

    def ready(ws):
        status = json_output("running status", admin(ws, "status"))
        port = status.get("port")
        require(status.get("ok") is True and status.get("running") is True
                and status.get("host") == "127.0.0.1" and status.get("production_ready") is False
                and type(port) is int and 1024 <= port <= 65535, "unexpected run status")
        health = client(mobile, port, "health")
        epoch = health.get("epoch")
        require(health.get("mode") == MODE and isinstance(epoch, str) and re.fullmatch("[0-9a-f]{32}", epoch),
                "wrong TLS pilot health")
        return port, epoch

    def check(material, port, epoch, device):
        cp = client(material, port, "checkpoint", "--epoch", epoch)
        require(cp.get("device") == device and cp.get("lineage") == epoch, "wrong authenticated fixture")

    def visible(port, epoch):
        check(mobile, port, epoch, "mobile-fixture")
        data = client(mobile, port, "sync", "--epoch", epoch)
        require(data.get("kind") == "events" and data.get("more") is False, "unexpected fixture sync page")
        return data.get("records")

    initialized = []
    try:
        admin(a, "init")
        initialized.append(a)
        admin(a, "preflight", fail=True)
        admin(a, "start", fail=True)
        install_materials(a)
        admin(a, "preflight")
        admin(a, "start")
        port_a, epoch_a = ready(a)
        check(desktop, port_a, epoch_a, "desktop-fixture")
        receipt = client(desktop, port_a, "put", "--epoch", epoch_a, "--event-id", str(uuid4()),
               "--sequence", "1", "--revision", "0",
               "--subject", "sample-appointment", "--day", "4", "--phase", "planned")
        require(receipt == {"seq": 1, "revision": 1, "replayed": False}, "invalid fixture write receipt")
        rows = visible(port_a, epoch_a)
        require(rows == [{"seq": 1, "revision": 1, "subject": "sample-appointment",
                          "payload": {"day_offset": 4, "phase": "planned"}}], "fixture event not visible")
        admin(a, "logs")
        admin(a, "backup", "running", fail=True)
        require(not (a / "backups" / "running").exists(), "online backup rejection left an archive")
        admin(a, "stop")
        require(json_output("stopped status", admin(a, "status")).get("running") is False,
                "fixture actor did not stop")
        admin(a, "backup", "latest")
        admin(a, "verify-backup", "latest")
        report = json_output("recovery report", admin(a, "rebuild", "latest", "audit"))
        require(report.get("ok") is True
                and report.get("result", {}).get("rebuild", {}).get("inspection_only") is True, "rebuilt candidate must be inspection-only")
        admin(a, "start")
        port_a, epoch_reopened = ready(a)
        require(epoch_reopened == epoch_a and visible(port_a, epoch_a) == rows,
                "fixture event changed on reopen")

        admin(b, "init")
        initialized.append(b)
        install_materials(b)
        admin(b, "preflight")
        admin(b, "start")
        port_b, epoch_b = ready(b)
        require(epoch_b != epoch_a and port_b != port_a and visible(port_b, epoch_b) == [],
                "independent fixture workspaces shared lineage or events")
        admin(b, "stop")
        shutil.copytree(a / "backups" / "latest", b / "backups" / "foreign")
        admin(b, "verify-backup", "foreign", fail=True)
        admin(b, "rebuild", "foreign", "foreign-inspection", fail=True)
        require(not (b / "inspection" / "foreign-inspection").exists(),
                "rejected foreign backup wrote inspection state")
        require(visible(port_a, epoch_a) == rows, "stopping the separate instance touched authority A")
        check(desktop, port_a, epoch_a, "desktop-fixture")
        withdrawn = client(desktop, port_a, "revoke", "--epoch", epoch_a, "--event-id", str(uuid4()),
                           "--sequence", "2", "--revision", "1", "--subject", "sample-appointment")
        require(withdrawn.get("seq") == 2, "expected withdrawal receipt")
        admin(a, "stop")
        admin(a, "verify-backup", "latest", fail=True)
        admin(a, "rebuild", "latest", "pre-withdrawal", fail=True)
        require(not (a / "inspection" / "pre-withdrawal").exists(), "stale recovery wrote a copy")
        admin(a, "backup", "after-withdrawal")
        later = json_output("after withdrawal inspection",
                            admin(a, "rebuild", "after-withdrawal", "post-withdrawal"))
        require(later.get("result", {}).get("rebuild", {}).get("retired") == 1,
                "latest verified copy did not retain the withdrawal")
    finally:
        failed = []
        for ws in reversed(initialized):
            try:
                admin(ws, "stop")
                require(json_output("cleanup status", admin(ws, "status")).get("running") is False,
                        "actor remains running")
            except (RuntimeError, subprocess.TimeoutExpired):
                failed.append(ws.name)
        if failed:
            raise CleanupError("workspace retained after unverified stop: " + ", ".join(failed))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, required=True)
    args = parser.parse_args()
    require(sys.platform == "linux" and "microsoft" in os.uname().release.lower(),
            "run this acceptance script in WSL")
    require(os.getuid() != 0, "run without root")
    archive = args.package.resolve(strict=True)
    os.umask(0o077)
    # Always use Linux native storage (never packaging/ordinary profile directories).
    root = Path(mkdtemp(prefix="amadeus-p9-wsl-ops-", dir="/tmp"))
    try:
        exercise(root, archive)
    except CleanupError:
        # Do not throw away control files with a potentially live owned fixture actor.
        print(f"Dedicated temporary fixture workspace: {root}", file=sys.stderr)
        raise
    except BaseException:
        shutil.rmtree(root)
        raise
    else:
        shutil.rmtree(root)
    print(json.dumps({"verification": "wsl-ops-package", "synthetic": True,
                      "offline_backup": True, "stale_pre_withdrawal_backup_rejected": True, "inspection_only": True,
                      "restart_retained_fixture": True, "namespaces_isolated": True,
                      "actors_stopped": True, "production_ready": False}, sort_keys=True))


if __name__ == "__main__":
    main()

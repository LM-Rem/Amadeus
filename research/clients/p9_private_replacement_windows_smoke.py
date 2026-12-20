"""Use the Windows native portable tools without binding any interface."""
from hashlib import sha256
import json
from pathlib import Path
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[2]
ARTIFACT = ROOT / "build/p9-private-replacement/Amadeus-P9-Private-Replacement-Delivery.zip"
SERVICE = "Amadeus-P9-Private-Replacement.pyz"
SETUP = "Amadeus-P9-Private-Replacement-Setup.pyz"
OPENSSL = Path("D:/Code/Git/mingw64/bin/openssl.exe")


def main():
    with TemporaryDirectory(prefix="p9-replacement-windows-") as folder:
        root = Path(folder)
        with ZipFile(ARTIFACT) as package:
            files = json.loads(package.read("artifact-manifest.json"))["files"]
            for name in (SERVICE, SETUP):
                raw = package.read(name)
                assert sha256(raw).hexdigest() == files[name]
                (root / name).write_bytes(raw)

        def cert(name):
            output = root / (name + ".pem")
            subprocess.run([str(OPENSSL), "req", "-x509", "-newkey", "ec", "-pkeyopt",
                            "ec_paramgen_curve:prime256v1", "-nodes", "-days", "1",
                            "-subj", "/CN=Amadeus P9 Synthetic Device", "-keyout", str(root / (name + ".key")),
                            "-out", str(output)], timeout=15, capture_output=True, check=True)
            return output, sha256(ssl.PEM_cert_to_DER_cert(output.read_text("ascii"))).hexdigest()

        def cmd(app, *args, code=0):
            r = subprocess.run([sys.executable, "-I", "-B", str(root / app), *map(str, args)],
                               cwd=root, timeout=25, capture_output=True)
            assert r.returncode == code, (app, args[0], r.stdout, r.stderr)
            result = json.loads(r.stdout)
            assert result.get("listen_started", False) is False and result.get("network_checked", False) is False
            return result

        a, a_hash = cert("only-synthetic-original")
        b, b_hash = cert("only-synthetic-replacement")
        w = root / "sandbox"
        ws = ("--workspace", w / "service")
        p = cmd(SETUP, "prepare", "--workspace", w, "--address", "10.77.79.2",
                "--port", 46979, "--desktop-ip", "10.77.79.3", "--mobile-ip", "10.77.79.4")
        ca = p["server_ca_sha256"]
        cmd(SETUP, "approve", "--workspace", w, "--request", a,
            "--confirm-request-sha256", a_hash, "--confirm-server-ca-sha256", ca, "--out", root / "initial.json")
        initial = cmd(SERVICE, "device-status", *ws)
        assert initial["phone"] == "active"
        r = cmd(SERVICE, "revoke-phone", *ws, "--confirm-certificate-sha256", initial["phone_certificate_sha256"])
        assert r["phone"] == "revoked" and r["authority_generation"] == 2
        common = ("--workspace", w, "--request", b, "--mobile-ip", "10.77.79.5")
        review = cmd(SETUP, "replace-review", *common)
        assert review["request_sha256"] == b_hash and review["authority_generation"] == 2
        result = cmd(SETUP, "replace-approve", *common, "--confirm-request-sha256", b_hash,
                     "--confirm-server-ca-sha256", ca, "--confirm-revoked-generation", 2,
                     "--out", root / "public-replacement.json")
        assert result["preflight"] == "passed" and result["authority_generation"] == 3
        status = cmd(SERVICE, "device-status", *ws)
        assert status["phone"] == "active" and status["phone_ip"] == "10.77.79.5" and status["desktop"] == "retained"
    print("Windows native portable replace approval and preflight passed (no service listener)")


if __name__ == "__main__":
    main()


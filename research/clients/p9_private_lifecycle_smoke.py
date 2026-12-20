"""Exercise the actual v2 portable setup and explicit one-way device revocation."""
from contextlib import contextmanager
from hashlib import sha256
import http.client
import json
import os
from pathlib import Path
import selectors
import signal
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from urllib.parse import urlencode
from uuid import uuid4
from zipfile import ZipFile

BIND, DESKTOP, MOBILE, PORT = "10.77.77.2", "10.77.77.3", "10.77.77.4", 46977
SERVICE = "Amadeus-P9-Private-Lifecycle.pyz"
SETUP = "Amadeus-P9-Private-Lifecycle-Setup.pyz"
SUBJECT = "sample-appointment"


def main(package, previous):
    assert os.getuid() == 1000 and os.readlink("/proc/self/ns/net") != os.environ["AMADEUS_NS_PARENT"]
    assert not subprocess.check_output(["ip", "-4", "route", "show", "table", "main"]).strip()
    env = {k: v for k, v in os.environ.items()
           if k not in ("SSLKEYLOGFILE", "SSL_CERT_FILE", "SSL_CERT_DIR", "OPENSSL_CONF")}
    with TemporaryDirectory(prefix="p9-lifecycle-isolated-") as temp:
        root = Path(temp)
        with ZipFile(package) as z:
            manifest = json.loads(z.read("artifact-manifest.json"))
            assert not manifest["auto_listen"] and manifest["workspace_generation"] == 2
            for name, pin in manifest["files"].items():
                assert pin == sha256(z.read(name)).hexdigest()
                if name in (SERVICE, SETUP):
                    (root / name).write_bytes(z.read(name))
        with ZipFile(previous) as z:
            legacy = "Amadeus-P9-Private-Editor.pyz"
            reviewed_service = z.read(legacy)
            assert sha256(reviewed_service).hexdigest() == "5514c6c1940f2b2e41e0a9261679f3d031896d7948267c4298109439e2dbc93a"
            (root / legacy).write_bytes(reviewed_service)
        cert, key = root / "synthetic-phone-request.pem", root / "synthetic-phone-test.key"
        subprocess.run(["/usr/bin/openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt",
                        "ec_paramgen_curve:prime256v1", "-nodes", "-days", "1",
                        "-subj", "/CN=Amadeus P9 Synthetic Device", "-keyout", str(key), "-out", str(cert)],
                       check=True, capture_output=True, env=env, timeout=15)
        request = sha256(ssl.PEM_cert_to_DER_cert(cert.read_text("ascii"))).hexdigest()

        def invoke(program, *args, code=0):
            p = subprocess.run([sys.executable, "-I", "-B", str(root / program), *map(str, args)],
                               env=env, cwd=root, check=False, timeout=30, capture_output=True)
            assert p.returncode == code, (program, args[0], p.returncode, p.stdout, p.stderr)
            return json.loads(p.stdout)

        workspace = root / "fixture"
        prepare = invoke(SETUP, "prepare", "--workspace", workspace, "--address", BIND, "--port", PORT,
                         "--desktop-ip", DESKTOP, "--mobile-ip", MOBILE)
        assert not prepare["listen_started"]
        connect = ("--workspace", workspace, "--request", cert)
        review = invoke(SETUP, "review", *connect)
        assert review["request_sha256"] == request and not review["issued"]
        reply = root / "public.json"
        assert invoke(SETUP, "approve", *connect, "--confirm-request-sha256", request,
                      "--confirm-server-ca-sha256", prepare["server_ca_sha256"], "--out", reply)["preflight"] == "passed"
        doc = json.loads(reply.read_bytes())
        phone_pub = root / "synthetic-phone-chain.pem"
        phone_pub.write_text(doc["client_chain_pem"], encoding="ascii")
        epoch = json.loads(doc["endpoint_profile"])["lineage"]
        p9 = ("/pilot/p9/v0")
        server = workspace / "service"
        ws = ("--workspace", server)
        status = invoke(SERVICE, "device-status", *ws)
        assert status["phone"] == "active" and status["authority_generation"] == 1
        phone_pin = status["phone_certificate_sha256"]
        assert phone_pin != request
        active_before = root / "before-device-revoke"
        archived = root / "before-record-revoke"
        output = root / "read-only-inspection"
        desktop = workspace / "desktop"
        invoke(legacy, "preflight", *ws, code=3)
        legacy_ws = root / "legacy"
        invoke(legacy, "init", "--workspace", legacy_ws)
        invoke(SERVICE, "preflight", "--workspace", legacy_ws, code=3)

        @contextmanager
        def running(expected):
            proc = subprocess.Popen([sys.executable, "-I", "-B", str(root / SERVICE), "serve", *map(str, ws),
                                     "--enable-private-fixture"], env=env, cwd=root, text=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            try:
                with selectors.DefaultSelector() as ready:
                    ready.register(proc.stdout, selectors.EVENT_READ)
                    assert ready.select(10)
                status = json.loads(proc.stdout.readline())
                assert status["ready"] == "private-tls-lifecycle-fixture" and status["phone"] == expected
                assert status["host"] == BIND and status["port"] == PORT and status["production_ready"] is False
                yield
            finally:
                if proc.poll() is None:
                    proc.send_signal(signal.SIGINT)
                    try:
                        proc.wait(5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait()
                proc.stdout.close()

        def request_api(verb, path, body=None, *, role="desktop", status=200):
            material = ((desktop / "client.pem", desktop / "client.key", DESKTOP) if role == "desktop" else
                        (phone_pub, key, MOBILE))
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            tls.minimum_version = ssl.TLSVersion.TLSv1_2
            tls.hostname_checks_common_name = False
            tls.load_verify_locations(cafile=desktop / "server-ca.pem")
            tls.load_cert_chain(*material[:2])
            c = http.client.HTTPSConnection(BIND, PORT, timeout=3, context=tls, source_address=(material[2], 0))
            try:
                c.connect()
                assert ("DNS", "amadeus-editor.test") in c.sock.getpeercert()["subjectAltName"]
                headers = {"X-Amadeus-Record-Class": "synthetic-fixture", "Connection": "close"}
                if body is not None:
                    headers["Content-Type"] = "application/json"
                    body = json.dumps(body, separators=(",", ":")).encode("ascii")
                c.request(verb, p9 + path, body=body, headers=headers)
                r = c.getresponse()
                assert r.status == status, (verb, path.split("?")[0], r.status)
                return json.loads(r.read(8192))
            finally:
                c.close()

        def checkpoint(role):
            return request_api("POST", "/checkpoint", {"epoch": epoch}, role=role)

        def synced():
            return request_api("GET", "/sync?" + urlencode({"epoch": epoch, "after": 0, "limit": 8}))

        def event(role, cursor, prior, op, days=None):
            body = {"epoch": epoch, "event_id": str(uuid4()), "subject": SUBJECT,
                    "client_seq": cursor, "expected_revision": prior, "op": op}
            if days is not None:
                body["payload"] = {"day_offset": days, "phase": "planned" if not prior else "rescheduled"}
            return request_api("POST", "/events", body, role=role, status=201)

        def cannot_connect():
            try:
                checkpoint("mobile")
            except OSError:
                return
            raise AssertionError("Previously approved mobile must no longer connect")

        revoked = ("revoke-phone", *ws, "--confirm-certificate-sha256", phone_pin)
        with running("active"):
            assert checkpoint("desktop")["device"] == "desktop-fixture"
            assert checkpoint("mobile")["device"] == "mobile-fixture"
            assert event("desktop", 1, 0, "put", 2)["revision"] == 1
            assert event("mobile", 1, 1, "put", 7)["revision"] == 2
            invoke(SERVICE, *revoked, code=3)
        invoke(SERVICE, "backup", *ws, "--output", active_before)
        assert not any("authority" in p.name for p in active_before.iterdir())
        invoke(SERVICE, "revoke-phone", *ws, "--confirm-certificate-sha256", "a" * 64, code=3)
        result = invoke(SERVICE, *revoked)
        assert result["authority_generation"] == 2 and result["phone"] == "revoked" and not result["repeated"]
        assert invoke(SERVICE, *revoked)["repeated"]
        invoke(SERVICE, "rebuild", *ws, "--backup", active_before, "--output", output)
        invoke(SERVICE, "serve", "--workspace", output, "--enable-private-fixture", code=3)
        authority = server / "device-authority.sqlite3"
        preserved = root / "only-own-revoked-authority.sqlite3"
        authority.rename(preserved)
        invoke(SERVICE, "preflight", *ws, code=3)
        preserved.rename(authority)
        with running("revoked"):
            assert checkpoint("desktop")["device"] == "desktop-fixture"
            cannot_connect()
            assert [r.get("payload", {}).get("day_offset") for r in synced()["records"]] == [2, 7]
            assert event("desktop", 2, 2, "put", 5)["revision"] == 3
        invoke(SERVICE, "backup", *ws, "--output", archived)
        with running("revoked"):
            cannot_connect()
            checkpoint("desktop")
            assert event("desktop", 3, 3, "revoke")["revision"] == 4
            pending = synced()
            assert pending["kind"] == "revocations" and pending["records"][0]["seq"] == 4
            request_api("POST", "/sync/ack", {"epoch": epoch, "through": 4})
            assert synced()["records"] == []
        invoke(SERVICE, "rebuild", *ws, "--backup", archived, "--output", root / "stale-denied", code=3)
        print("Packaged synthetic approval, selectable device revocation, stopped-service lease, original desktop "
              "mTLS, former mobile blocked after two real restarts, inspection only and stale backup refusal: PASSED")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(2)
    main(*map(Path, sys.argv[1:]))


"""Exercise a stock TLS replacement using the actual portable v3 package."""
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

BIND, DESK, FIRST, NEXT, PORT = "10.77.78.2", "10.77.78.3", "10.77.78.4", "10.77.78.5", 46978
NAME = "Amadeus-P9-Private-Replacement"
SERVICE, SETUP = NAME + ".pyz", NAME + "-Setup.pyz"
SAMPLE = "sample-appointment"


def main(package, older):
    assert os.getuid() == 1000 and os.readlink("/proc/self/ns/net") != os.environ["AMADEUS_NS_PARENT"]
    assert not subprocess.check_output(["ip", "-4", "route", "show", "table", "main"]).strip()
    env = {k: v for k, v in os.environ.items()
           if k not in ("SSLKEYLOGFILE", "SSL_CERT_FILE", "SSL_CERT_DIR", "OPENSSL_CONF")}
    with TemporaryDirectory(prefix="p9-replacement-isolated-") as tmp:
        root = Path(tmp)
        with ZipFile(package) as z:
            m = json.loads(z.read("artifact-manifest.json"))
            assert m["workspace_generation"] == 3 and not m["auto_listen"]
            for name, pin in m["files"].items():
                found = z.read(name)
                assert sha256(found).hexdigest() == pin
                if name in (SERVICE, SETUP):
                    (root / name).write_bytes(found)
        legacy = "Amadeus-P9-Private-Lifecycle.pyz"
        with ZipFile(older) as z:
            (root / legacy).write_bytes(z.read(legacy))

        def identity(name):
            cert, key = root / (name + ".pem"), root / (name + ".key")
            subprocess.run(["/usr/bin/openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt",
                            "ec_paramgen_curve:prime256v1", "-nodes", "-days", "1",
                            "-subj", "/CN=Amadeus P9 Synthetic Device", "-keyout", str(key), "-out", str(cert)],
                           timeout=12, env=env, capture_output=True, check=True)
            return cert, key, sha256(ssl.PEM_cert_to_DER_cert(cert.read_text("ascii"))).hexdigest()

        old = identity("old-test-phone")
        new = identity("new-test-phone")
        work = root / "private"
        backend = work / "service"
        desktop = work / "desktop"
        ws = ("--workspace", backend)

        def invoke(exe, *args, code=0):
            p = subprocess.run([sys.executable, "-I", "-B", str(root / exe), *map(str, args)],
                               env=env, cwd=root, check=False, timeout=30, capture_output=True)
            assert p.returncode == code, (exe, args[0], p.returncode, p.stdout, p.stderr)
            return json.loads(p.stdout)

        prepared = invoke(SETUP, "prepare", "--workspace", work, "--address", BIND, "--port", PORT,
                          "--desktop-ip", DESK, "--mobile-ip", FIRST)
        assert not prepared["listen_started"]
        ca = prepared["server_ca_sha256"]
        first = root / "previous-public.json"
        c = invoke(SETUP, "approve", "--workspace", work, "--request", old[0],
                   "--confirm-request-sha256", old[2], "--confirm-server-ca-sha256", ca, "--out", first)
        assert c["preflight"] == "passed" and not c["listen_started"]
        reply = json.loads(first.read_bytes())
        epoch = json.loads(reply["endpoint_profile"])["lineage"]
        old_chain, new_chain = root / "old-chain.pem", root / "new-chain.pem"
        old_chain.write_text(reply["client_chain_pem"], encoding="ascii")
        old_pin = invoke(SERVICE, "device-status", *ws)["phone_certificate_sha256"]
        invoke(legacy, "preflight", *ws, code=3)

        @contextmanager
        def running(state):
            proc = subprocess.Popen([sys.executable, "-I", "-B", str(root / SERVICE), "serve", *map(str, ws),
                                     "--enable-private-fixture"], env=env, cwd=root, text=True,
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            try:
                with selectors.DefaultSelector() as ready:
                    ready.register(proc.stdout, selectors.EVENT_READ)
                    assert ready.select(10)
                started = json.loads(proc.stdout.readline())
                assert started["ready"] == "private-tls-replacement-fixture" and started["phone"] == state
                assert started["host"] == BIND and started["port"] == PORT and not started["production_ready"]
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

        creds = {"desk": (desktop / "client.pem", desktop / "client.key", DESK),
                 "old": (old_chain, old[1], FIRST), "new": (new_chain, new[1], NEXT)}

        def call(role, verb, path, body=None, expected=200):
            cert, key, ip = creds[role]
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.hostname_checks_common_name = False
            context.load_verify_locations(cafile=desktop / "server-ca.pem")
            context.load_cert_chain(cert, key)
            c = http.client.HTTPSConnection(BIND, PORT, timeout=3, context=context, source_address=(ip, 0))
            try:
                c.connect()
                assert ("DNS", "amadeus-editor.test") in c.sock.getpeercert()["subjectAltName"]
                h = {"Connection": "close", "X-Amadeus-Record-Class": "synthetic-fixture"}
                if body is not None:
                    h["Content-Type"] = "application/json"
                    body = json.dumps(body, separators=(",", ":")).encode("ascii")
                c.request(verb, "/pilot/p9/v0" + path, body=body, headers=h)
                r = c.getresponse()
                assert r.status == expected, r.status
                return json.loads(r.read(8192))
            finally:
                c.close()

        def checkpoint(role):
            return call(role, "POST", "/checkpoint", {"epoch": epoch})

        def blocked(role):
            try:
                checkpoint(role)
            except OSError:
                return
            raise AssertionError("Disabled phone connected")

        def put(role, seq, prior, day):
            b = {"epoch": epoch, "subject": SAMPLE, "expected_revision": prior, "client_seq": seq,
                 "event_id": str(uuid4()), "op": "put", "payload": {"phase": "rescheduled" if prior else "planned",
                                                                "day_offset": day}}
            return call(role, "POST", "/events", b, 201)

        def sync(role):
            return call(role, "GET", "/sync?" + urlencode({"epoch": epoch, "after": 0, "limit": 8}))

        def review(who, peer):
            return invoke(SETUP, "replace-review", "--workspace", work, "--request", who[0], "--mobile-ip", peer)

        def approve(who, peer, generation, path, code=0, pin=None):
            return invoke(SETUP, "replace-approve", "--workspace", work, "--request", who[0], "--mobile-ip", peer,
                          "--confirm-request-sha256", pin or who[2], "--confirm-server-ca-sha256", ca,
                          "--confirm-revoked-generation", generation, "--out", path, code=code)

        with running("active"):
            assert checkpoint("desk")["device"] == "desktop-fixture"
            assert checkpoint("old")["device"] == "mobile-fixture"
            assert put("desk", 1, 0, 2)["revision"] == 1
            assert put("old", 1, 1, 7)["revision"] == 2
            approve(new, NEXT, 2, root / "not-while-online.json", code=3)
        assert review(new, NEXT)["phone"] == "active"
        approve(new, NEXT, 2, root / "not-while-approved.json", code=3)
        gone = invoke(SERVICE, "revoke-phone", *ws, "--confirm-certificate-sha256", old_pin)
        assert gone["authority_generation"] == 2 and gone["phone"] == "revoked"
        pre = root / "prior-data"
        invoke(SERVICE, "backup", *ws, "--output", pre)
        with running("revoked"):
            checkpoint("desk")
            blocked("old")
        assert review(new, NEXT)["authority_generation"] == 2
        approve(old, NEXT, 2, root / "reject-retired-key.json", code=3)
        assert not (root / "reject-retired-key.json").exists()
        assert invoke(SERVICE, "device-status", *ws)["phone"] == "revoked"
        approve(new, NEXT, 2, root / "wrong-request.json", code=3, pin="a" * 64)
        public = root / "new-phone-response.json"
        retry = root / "exact-response-retry.json"
        enabled = approve(new, NEXT, 2, public)
        assert enabled["preflight"] == "passed" and not enabled["listen_started"] and enabled["authority_generation"] == 3
        proven = json.loads(public.read_bytes())
        assert json.loads(proven["endpoint_profile"])["lineage"] == epoch
        new_chain.write_text(proven["client_chain_pem"], encoding="ascii")
        recovered = approve(new, NEXT, 2, retry)
        assert recovered["repeated"] and retry.read_bytes() == public.read_bytes()
        with running("active"):
            checkpoint("desk")
            blocked("old")
            assert checkpoint("new")["client_seq"] == 1
            assert [r["payload"]["day_offset"] for r in sync("new")["records"]] == [2, 7]
            assert put("new", 2, 2, 5)["revision"] == 3
            assert [r["payload"]["day_offset"] for r in sync("desk")["records"]] == [2, 7, 5]
        invoke(SERVICE, "rebuild", *ws, "--backup", pre, "--output", root / "stale-refused", code=3)
        drop = invoke(SERVICE, "revoke-phone", *ws, "--confirm-certificate-sha256", enabled["phone_certificate_sha256"])
        assert drop["authority_generation"] == 4 and drop["phone"] == "revoked"
        approve(new, NEXT, 2, root / "must-not-reopen.json", code=3)
        with running("revoked"):
            checkpoint("desk")
            blocked("new")
            blocked("old")
        print("Packaged v3: explicit revoke/replace, retired key rejected, exact public recovery, old role never "
              "restored, new source edited the same ledger, desktop continued, second revoke survives restart: PASSED")


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit(2)
    main(*map(Path, sys.argv[1:]))


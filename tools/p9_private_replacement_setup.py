"""Offline approval and exact public response retry for a replacement Android identity."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory

from amadeus import p9_private_editor as base
from tools import p9_device_approval_bundle as approval
from tools import p9_device_certificate as cert
from tools import p9_private_device_setup as setup


def _validate_public(reply):
    leaf = reply["client_chain_pem"].split("-----END CERTIFICATE-----", 1)[0] + "-----END CERTIFICATE-----\n"
    return leaf.encode("ascii"), hashlib.sha256(ssl.PEM_cert_to_DER_cert(leaf)).hexdigest()


def _confirm_mobile(peer, plan):
    if base.private_ip(peer) in (plan["desktop"], plan["address"]):
        raise ValueError("Replacement phone peer must be separate")


def _receipt(root, request):
    folder = root / "replacement-receipts"
    folder.mkdir(mode=0o700, exist_ok=True)
    cert.is_plain(folder, directory=True)
    return folder / (request + ".json")


def _read_receipt(path):
    cert.is_plain(path)
    with path.open("rb") as source:
        raw = source.read(32769)
    if not raw or len(raw) > 32768:
        raise ValueError("Invalid public replacement receipt")
    return json.loads(raw.decode("ascii"))


def replace_action(args, service):
    work = args.workspace.absolute()
    plan = setup.read_plan(work)
    _confirm_mobile(args.mobile_ip, plan)
    backend = work / "service"
    ca = work / "server-ca.pem"
    profile = setup.planned_profile(work, plan)
    request = cert.fingerprint(cert.material(args.request))
    status = setup.call_service(service, "device-status", "--workspace", backend)
    if status["phone"] not in ("active", "revoked"):
        raise ValueError("No known replacement-capable identity")
    with TemporaryDirectory(dir=work, prefix="replacement-public-") as tmp:
        scratch = Path(tmp)
        profile_path = scratch / "profile.json"
        profile_path.write_text(json.dumps(profile), encoding="ascii")
        observed = approval.bundle(args.openssl, work / "device-issuer", args.request,
                                   profile_path, ca, private_trial=True)
        if args.operation == "replace-review":
            return {**observed, "listen_started": False, "phone": status["phone"],
                    "authority_generation": status["authority_generation"], "next_phone_ip": args.mobile_ip}
        assert args.operation == "replace-approve"
        if (args.confirm_request_sha256 != request or args.confirm_server_ca_sha256 != profile["ca_sha256"]):
            raise ValueError("Confirm the independently reviewed request and server CA")
        generation = args.confirm_revoked_generation
        if type(generation) is not int or not 2 <= generation <= 30 or generation % 2:
            raise ValueError("Choose a valid revoked generation")
        target = args.out.absolute()
        if (target.suffix.lower() != ".json" or target.exists() or target.is_symlink() or
                target.resolve() == work.resolve() or work.resolve() in target.resolve().parents):
            raise ValueError("Choose a new external public JSON destination")
        base.preferred_directory(target.parent)
        saved = _receipt(work, request)
        identity = {"request_sha256": request, "server_ca_sha256": profile["ca_sha256"],
                    "revoked_generation": generation, "phone_ip": args.mobile_ip}
        if saved.exists() or saved.is_symlink():
            data = _read_receipt(saved)
            if set(data) != {"identity", "response_ascii", "bundle_sha256"} or data["identity"] != identity:
                raise ValueError("Expected the same previously reviewed replacement")
            response = data["response_ascii"].encode("ascii")
            if hashlib.sha256(response).hexdigest() != data["bundle_sha256"] or len(response) > 16384:
                raise ValueError("Public replacement receipt is damaged")
        else:
            if status["phone"] != "revoked" or status["authority_generation"] != generation:
                raise ValueError("Stop and explicitly revoke the existing phone before any replacement")
            selected = scratch / "approved.json"
            result = approval.bundle(args.openssl, work / "device-issuer", args.request,
                                     profile_path, ca, request_pin=request, ca_pin=profile["ca_sha256"],
                                     out=selected, private_trial=True)
            response = selected.read_bytes()
            if hashlib.sha256(response).hexdigest() != result["bundle_sha256"] or len(response) > 16384:
                raise ValueError("Public response is invalid")
            data = {"identity": identity, "response_ascii": response.decode("ascii"),
                    "bundle_sha256": result["bundle_sha256"]}
            # Keep exact public bytes before changing permissions, for a deterministic output retry.
            base._write(saved, data)
        reply = json.loads(response)
        if reply["request_sha256"] != request or json.loads(reply["endpoint_profile"]) != profile:
            raise ValueError("Replacement response and review disagree")
        public, leaf_pin = _validate_public(reply)
        leaf = scratch / "phone-leaf.pem"
        leaf.write_bytes(public)
        enabled = setup.call_service(service, "rotate-phone", "--workspace", backend,
                                     "--openssl", args.openssl, "--editor-ip", args.mobile_ip,
                                     "--editor-cert", leaf, "--confirm-certificate-sha256", leaf_pin,
                                     "--confirm-revoked-generation", generation)
        if enabled["phone_certificate_sha256"] != leaf_pin or enabled["authority_generation"] != generation + 1:
            raise ValueError("Replacement service authority was not verified")
        checked = setup.call_service(service, "preflight", "--workspace", backend)
        verified = scratch / "verified.json"
        setup.call_service(service, "export-profile", "--workspace", backend,
                           "--server-ca", ca, "--output", verified)
        if (checked["preflight"] != "passed" or checked["network_checked"] is not False or
                checked["phone"] != "active" or json.loads(verified.read_bytes()) != profile):
            raise ValueError("Replacement authority failed final offline verification")
        with target.open("xb") as public:
            public.write(response)
        return {**observed, **enabled, "issued": True, "listen_started": False,
                "bundle_sha256": data["bundle_sha256"], "preflight": "passed"}


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not any(x in ("replace-review", "replace-approve") for x in argv):
        return setup.main(argv)
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--service", type=Path)
    default = Path("D:/Code/Git/mingw64/bin/openssl.exe") if os.name == "nt" else Path("/usr/bin/openssl")
    p.add_argument("--openssl", type=Path, default=default if default.is_file() else Path(shutil.which("openssl") or "openssl"))
    sub = p.add_subparsers(dest="operation", required=True)
    for action in ("replace-review", "replace-approve"):
        c = sub.add_parser(action)
        c.add_argument("--workspace", required=True, type=Path)
        c.add_argument("--request", required=True, type=Path)
        c.add_argument("--mobile-ip", required=True)
        if action == "replace-approve":
            c.add_argument("--confirm-request-sha256", required=True)
            c.add_argument("--confirm-server-ca-sha256", required=True)
            c.add_argument("--confirm-revoked-generation", required=True, type=int)
            c.add_argument("--out", required=True, type=Path)
    a = p.parse_args(argv)
    if os.name != "nt":
        os.umask(0o077)
    try:
        print(json.dumps(replace_action(a, setup.resolve_service(a.service))))
        return 0
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, subprocess.SubprocessError):
        print('{"error":"offline_replacement_refused","listen_started":false}')
        return 3

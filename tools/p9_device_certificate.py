"""Offline synthetic-only approval of an Android Keystore public X.509 enrollment request."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import stat
import subprocess
from tempfile import TemporaryDirectory

MARKER = ".amadeus-device-enrollment.json"
CA = "authority.pem"
KEY = "authority-key.pem"
PURPOSE = b'{"mode":"p9-synthetic-device-enrollment-v1"}\n'
DEVICE = "CN=Amadeus P9 Synthetic Device"
AUTHORITY = "CN=Amadeus P9 Synthetic Device CA"
PEM = re.compile(rb"-----BEGIN CERTIFICATE-----\r?\n[A-Za-z0-9+/=\r\n]+-----END CERTIFICATE-----\r?\n?")


def is_plain(path, directory=False):
    entry = path.lstat()
    kind = stat.S_ISDIR if directory else stat.S_ISREG
    if not kind(entry.st_mode) or getattr(entry, "st_file_attributes", 0) & 0x400:
        raise ValueError("Expected a plain local file or directory without a link")


def material(path):
    path = Path(path).absolute()
    is_plain(path)
    with path.open("rb") as stream:
        data = stream.read(8193)
    if len(data) > 8192 or not PEM.fullmatch(data):
        raise ValueError("Choose exactly one public PEM certificate")
    return data


def fingerprint(data):
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(data.decode("ascii"))).hexdigest()


def tool(openssl, *args):
    exe = Path(openssl).absolute()
    is_plain(exe)
    env = {k: v for k, v in os.environ.items() if k not in (
        "SSLKEYLOGFILE", "OPENSSL_CONF", "OPENSSL_MODULES", "SSL_CERT_FILE", "SSL_CERT_DIR")}
    made = subprocess.run([str(exe), *map(str, args)], check=False, input=b"",
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=env, timeout=15)
    if made.returncode:
        raise ValueError("OpenSSL refused the synthetic certificate operation")
    return made.stdout


def inspect_request(openssl, public_certificate, stage):
    pinned = stage / "request.pem"
    pinned.write_bytes(public_certificate)
    attrs = tool(openssl, "x509", "-in", pinned, "-noout", "-nameopt", "RFC2253", "-subject", "-issuer")
    expected = {f"subject={DEVICE}", f"issuer={DEVICE}"}
    if set(attrs.decode("ascii").splitlines()) != expected:
        raise ValueError("This is not a synthetic Android device request")
    tool(openssl, "verify", "-check_ss_sig", "-CAfile", pinned, pinned)
    public = stage / "request.pub"
    public.write_bytes(tool(openssl, "x509", "-in", pinned, "-pubkey", "-noout"))
    detail = tool(openssl, "pkey", "-pubin", "-in", public, "-text", "-noout")
    if b"ASN1 OID: prime256v1" not in detail:
        raise ValueError("Expected the Android synthetic P-256 device public key")
    return public


def new_workspace(openssl, root):
    root.mkdir(mode=0o700, exist_ok=False)
    is_plain(root, directory=True)
    tool(openssl, "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:prime256v1",
         "-nodes", "-days", "2", "-sha256", "-subj", "/"+AUTHORITY,
         "-addext", "basicConstraints=critical,CA:TRUE,pathlen:0",
         "-addext", "keyUsage=critical,keyCertSign,cRLSign", "-keyout", root/KEY, "-out", root/CA)
    (root/MARKER).write_bytes(PURPOSE)
    return {"scope":"synthetic-no-production", "authority_sha256": fingerprint(material(root/CA))}


def workspace(root):
    is_plain(root, directory=True)
    is_plain(root/MARKER)
    with (root/MARKER).open("rb") as f:
        if f.read(128)!=PURPOSE:
            raise ValueError("Not an initialized isolated synthetic enrollment workspace")
    is_plain(root/KEY)
    ca = material(root/CA)
    return ca


def approve(openssl, root, source, approved_fingerprint=None, out=None):
    ca = workspace(root)
    raw = material(source)
    pin = fingerprint(raw)
    if out is not None and (not re.fullmatch(r"[a-f0-9]{64}", approved_fingerprint or "") or approved_fingerprint != pin):
        raise ValueError("Explicitly confirm the matching request fingerprint on the phone first")
    # Never use a filename or OpenSSL option from certificate contents.
    with TemporaryDirectory(prefix="p9-enrollment-") as tmp:
        stage=Path(tmp)
        public=inspect_request(openssl, raw, stage)
        result={"scope":"synthetic-no-production","request_sha256":pin,"authority_sha256":fingerprint(ca)}
        if out is None:
            return {**result, "issued":False}
        if out.suffix.lower() != ".pem":
            raise ValueError("The output must be a new PEM file")
        leaf = stage/"approved-leaf.pem"
        ext = stage/"client-only.cnf"
        ext.write_text("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"
                       "extendedKeyUsage=critical,clientAuth\n", encoding="ascii")
        tool(openssl, "x509", "-new", "-force_pubkey", public, "-subj", "/"+DEVICE, "-sha256", "-days", "1",
             "-CA", root/CA, "-CAkey", root/KEY, "-set_serial", "0x"+secrets.token_hex(16), "-extfile", ext, "-out", leaf)
        tool(openssl, "verify", "-purpose", "sslclient", "-CAfile", root/CA, leaf)
        if tool(openssl, "x509", "-in", leaf, "-pubkey", "-noout") != public.read_bytes():
            raise ValueError("Issued public key does not match the approved request")
        raw_leaf=material(leaf)
        with out.open("xb") as stream:
            stream.write(raw_leaf.rstrip()+b"\n"+ca)
        return {**result, "issued":True,"ttl_hours":24,"issued_leaf_sha256":fingerprint(raw_leaf)}


def main(argv=None):
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--openssl",type=Path,default=Path("D:/Code/Git/mingw64/bin/openssl.exe"))
    sub=cli.add_subparsers(dest="action",required=True)
    for name in ("init","review","issue"):
        p=sub.add_parser(name)
        p.add_argument("--workspace",type=Path,required=True)
        if name!="init": p.add_argument("--request",type=Path,required=True)
        if name=="issue":
            p.add_argument("--confirm-sha256",required=True)
            p.add_argument("--out",type=Path,required=True)
    a=cli.parse_args(argv)
    if os.name!="nt":
        os.umask(0o077)
    try:
        root=a.workspace.absolute()
        if a.action=="init":
            info=new_workspace(a.openssl,root)
        else:
            info=approve(a.openssl,root,a.request,
                         getattr(a,"confirm_sha256",None),getattr(a,"out",None))
        print(json.dumps(info))
        return 0
    except (OSError, ValueError, subprocess.SubprocessError):
        print('{"error":"synthetic_enrollment_refused"}')
        return 3


if __name__=="__main__":
    raise SystemExit(main())

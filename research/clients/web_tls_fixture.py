"""Mint ephemeral loopback-only test identities in an empty scratch directory; stdlib + OpenSSL."""
from hashlib import sha256
import os
from pathlib import Path
import shutil
import ssl
import subprocess

HOST = "127.0.0.1"


def _openssl_bin(explicit=None):
    if explicit is not None:
        return str(Path(explicit).resolve(strict=True))
    direct = shutil.which("openssl")
    if direct:
        return direct
    git = shutil.which("git")
    if os.name == "nt" and git:
        for sub in ("mingw64/bin", "usr/bin"):
            exe = Path(git).resolve().parents[1] / sub / "openssl.exe"
            if exe.is_file():
                return str(exe)
    raise FileNotFoundError("Local OpenSSL executable unavailable for disposable test fixture")


def _issue(folder, openssl, *args):
    env = {k: v for k, v in os.environ.items()
           if k.upper() not in {"OPENSSL_CONF", "SSL_CERT_FILE", "SSL_CERT_DIR", "SSLKEYLOGFILE"}}
    subprocess.run([openssl, *args], cwd=folder, env=env, timeout=15, check=True,
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def _leaf(folder, exe, name, serial, role, san=None):
    _issue(folder, exe, "req", "-new", "-newkey", "rsa:2048", "-nodes", "-keyout", name+".key",
           "-out", name+".csr", "-subj", "/CN=127.0.0.1")
    (folder/(name+".ext")).write_text(
        "basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
        + "extendedKeyUsage="+role+"\n" + ("subjectAltName="+san+"\n" if san else ""),
        encoding="ascii")
    _issue(folder, exe, "x509", "-req", "-in", name+".csr", "-CA", "ca.pem", "-CAkey", "ca.key",
           "-set_serial", str(serial), "-days", "1", "-sha256", "-extfile", name+".ext",
           "-out", name+".pem")
    return {"ca": folder/"ca.pem", "cert": folder/(name+".pem"), "key": folder/(name+".key")}


def _pin(cert):
    return sha256(ssl.PEM_cert_to_DER_cert(cert.read_text(encoding="ascii"))).hexdigest()


def make_test_pair(folder, openssl=None):
    """Issue an isolated server/client pair in an existing, *empty* temporary directory."""
    folder = Path(folder)
    if not folder.is_dir() or any(folder.iterdir()):
        raise ValueError("empty_fixture_directory_required")
    exe = _openssl_bin(openssl)
    _issue(folder, exe, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-keyout", "ca.key",
           "-out", "ca.pem", "-subj", "/CN=Disposable localhost Web pair", "-days", "1", "-sha256",
           "-addext", "basicConstraints=critical,CA:TRUE",
           "-addext", "keyUsage=critical,keyCertSign,cRLSign")
    server = _leaf(folder, exe, "server", 101, "serverAuth", "IP:"+HOST)
    client = _leaf(folder, exe, "client", 102, "clientAuth")
    return ({**server, "peer_sha256": _pin(client["cert"])},
            {**client, "peer_sha256": _pin(server["cert"])})

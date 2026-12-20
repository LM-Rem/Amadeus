"""Verify the named-loopback P9 editor probe against the pinned real synthetic TLS bundle."""
import argparse
from contextlib import closing, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4
import selectors
import sqlite3
import ssl

REPO = Path(__file__).resolve().parents[2]
DNS = "amadeus-editor.test"
PIN = "e2bfee50ab1116bb13c9599240a60742dca41064a1ea1da93b696366d0b177b3"


def check(condition, label):
    if not condition:
        raise RuntimeError(label)


def exercise(root, package):
    app = root/"Amadeus-P9-Editor.pyz"
    shutil.copyfile(package, app)
    env = {key: value for key, value in os.environ.items()
           if key.upper() not in {"PYTHONPATH","PYTHONHOME","SSLKEYLOGFILE","OPENSSL_CONF",
                          "SSL_CERT_FILE","SSL_CERT_DIR","OPENSSL_MODULES"}}
    py = [sys.executable,"-I","-B",app]

    def command(argv, label, code=0):
        p = subprocess.run(argv, capture_output=True, cwd=root, env=env, text=True, timeout=25)
        check(p.returncode == code, f"{label}: unexpected exit {p.returncode}")
        return p.stdout

    def opens(*args):
        command(["openssl", *args], "synthetic certificate generation")

    ca, cak = root/"ca.pem", root/"ca.key"
    opens("req","-x509","-newkey","rsa:2048","-noenc","-days","1","-subj","/CN=Temporary P9 Editor Smoke CA",
          "-keyout",cak,"-out",ca,"-addext","basicConstraints=critical,CA:TRUE",
          "-addext","keyUsage=critical,keyCertSign,cRLSign")
    for name in ("server","wrong-server","desktop","reader","editor"):
        path = root/name
        path.mkdir()
        base = "server" if name.endswith("server") else "client"
        purpose = "serverAuth" if name.endswith("server") else "clientAuth"
        key, cert = path/(base+".key"), path/(base+".pem")
        csr, ext = root/"leaf.csr", root/"leaf.ext"
        opens("req","-new","-newkey","rsa:2048","-noenc","-subj",f"/CN=synthetic-{name}",
              "-keyout",key,"-out",csr)
        ext.write_text("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
                       f"extendedKeyUsage={purpose}\n"+
                       ("subjectAltName=DNS:"+ (DNS if name=="server" else "other-editor.test")+"\n" if name.endswith("server") else ""), encoding="ascii")
        opens("x509","-req","-in",csr,"-CA",ca,"-CAkey",cak,"-CAcreateserial",
              "-days","1","-out",cert,"-extfile",ext)
        shutil.copyfile(ca,path/("client-ca.pem" if name.endswith("server") else "server-ca.pem"))
    state = root/"state"

    def invoke(op, *opts):
        return json.loads(command([*py,op,*opts],op))

    invoke("init","--state",state)
    with closing(sqlite3.connect((state/"p9-fixtures.sqlite3").as_uri()+"?mode=ro",uri=True)) as db:
        lineage, = db.execute("SELECT epoch FROM metadata").fetchone()
    fingerprint = sha256(ssl.PEM_cert_to_DER_cert(ca.read_text(encoding="ascii"))).hexdigest()
    profile = root/"profile.json"
    # Run the actual module in an isolated process. Assert the probe never resolves a DNS name.
    entry = ("import runpy,socket,sys; sys.path.insert(0,sys.argv.pop(1)); "
             "original=socket.getaddrinfo; "
             "socket.getaddrinfo=lambda h,*a,**k: original(h,*a,**k) if h=='127.0.0.1' "
             "else (_ for _ in ()).throw(AssertionError('non-loopback resolution')); "
             "runpy.run_module('amadeus.p9_named_trial',run_name='__main__')")
    cli = [sys.executable,"-I","-B","-c",entry,REPO]

    def trial(op, data, material="editor", fails=False):
        profile.write_text(json.dumps(data),encoding="ascii")
        opts = ["--material",root/material] if op == "probe" else []
        p = json.loads(command([*cli,op,"--profile",profile,*opts],op,3 if fails else 0))
        expected = ({"error":"named_trial_rejected","production_ready":False} if fails else
                    {op.replace("-","_"):"passed","network_checked":op=="probe","production_ready":False})
        check(p == expected,"unexpected named profile/probe report")

    def valid_profile(port):
        return {"schema":1,"mode":"named-loopback-editor-fixture-v1","server_name":DNS,
                "port":port,"lineage":lineage,"ca_sha256":fingerprint}

    @contextmanager
    def service(name):
        local_cfg = root/name/"pilot.json"
        invoke("make-config","--output",local_cfg,"--pc-cert",root/"desktop"/"client.pem",
               "--phone-cert",root/"reader"/"client.pem","--port","0")
        args = ["--config",local_cfg,"--state",state,"--editor-cert",root/"editor"/"client.pem"]
        with subprocess.Popen([*py,"serve",*args],cwd=root,env=env,stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL,text=True) as child:
            try:
                with selectors.DefaultSelector() as sel:
                    sel.register(child.stdout,selectors.EVENT_READ)
                    check(sel.select(20),"TLS pilot did not report ready")
                    info = json.loads(child.stdout.readline())
                check(info.get("host")=="127.0.0.1" and info.get("scope")=="reschedule-appointment-v1"
                      and info.get("production_ready") is False,"unexpected editor readiness")
                yield info["port"]
            finally:
                if child.poll() is None:
                    child.send_signal(signal.SIGINT)
                    try:
                        child.wait(8)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait(5)
                        raise RuntimeError("owned fixture needed forced stop")
                    check(child.returncode == 0,"owned fixture shutdown failed")

    trial("profile-check",valid_profile(48191))
    trial("profile-check",{**valid_profile(48191),"server_name":"other-editor.test"},fails=True)
    with service("server") as port:
        data = valid_profile(port)
        trial("probe",data)
        trial("probe",data,material="reader",fails=True)
        trial("probe",{**data,"lineage":uuid4().hex},fails=True)
        trial("probe",{**data,"ca_sha256":"0"*64},fails=True)
    with service("wrong-server") as port:
        trial("probe",valid_profile(port),fails=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle",type=Path,required=True)
    args = parser.parse_args()
    check(sys.platform=="linux" and os.getuid()!=0,"requires non-root Linux/WSL")
    app = args.bundle.resolve(strict=True)
    check(sha256(app.read_bytes()).hexdigest()==PIN,"not the reviewed #64 editor bundle")
    os.umask(0o077)
    with TemporaryDirectory(prefix="amadeus-p9-named-trial-",dir="/tmp") as name:
        exercise(Path(name),app)
    print(json.dumps({"profile_offline":True,"named_loopback_mtls":True,"wrong_san_rejected":True,
                      "wrong_lineage_rejected":True,"legacy_reader_rejected":True,
                      "wrong_ca_digest_rejected":True,"owned_services_stopped":True,
                      "production_ready":False}))


if __name__ == "__main__":
    main()
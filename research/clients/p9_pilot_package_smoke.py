"""Cross-process synthetic-only acceptance of the built P9 TLS zipapp."""
import argparse
from contextlib import contextmanager
import http.client
import json
import os
from pathlib import Path
from queue import Queue
import shutil
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic
from uuid import uuid4


def run(bundle, openssl):
    bundle,openssl=Path(bundle).resolve(strict=True),Path(openssl).resolve(strict=True)
    executable=[sys.executable,"-I","-B","-X","utf8",str(bundle)]
    started=monotonic()
    def stage(message):
        print(f"{monotonic()-started:.2f}s {message}",flush=True)

    with TemporaryDirectory(prefix="amadeus-p9-pilot-smoke-") as temporary:
        root=Path(temporary)
        safe_env={k:v for k,v in os.environ.items() if k not in ("SSLKEYLOGFILE","OPENSSL_CONF","SSL_CERT_FILE","SSL_CERT_DIR")}
        def certify(*arguments):
            completed=subprocess.run([str(openssl),*arguments],cwd=root,env=safe_env,
                                     stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,timeout=12)
            if completed.returncode:
                raise AssertionError("Local OpenSSL fixture generation failed")

        for role in ("server","client"):
            certify("req","-x509","-newkey","rsa:2048","-nodes","-days","1","-sha256",
                    "-keyout",f"{role}-ca.key","-out",f"{role}-ca.pem",
                    "-subj",f"/CN=Disposable Amadeus {role} fixture CA",
                    "-addext","basicConstraints=critical,CA:TRUE",
                    "-addext","keyUsage=critical,keyCertSign,cRLSign")
        def material(name, ca, server=False):
            folder=root/name
            folder.mkdir()
            key = folder/("server.key" if server else "client.key")
            certificate = folder/("server.pem" if server else "client.pem")
            folder_name=folder.name
            key=os.path.relpath(key,root)
            dest=os.path.relpath(certificate,root)
            csr=f"{name}.csr"
            extension=root/(name+".ext")
            extension.write_text("basicConstraints=critical,CA:FALSE\n"
                                 "keyUsage=critical,digitalSignature,keyEncipherment\n"
                                 +("extendedKeyUsage=serverAuth\nsubjectAltName=IP:127.0.0.1\n"
                                    if server else "extendedKeyUsage=clientAuth\n"),encoding="ascii")
            certify("req","-new","-newkey","rsa:2048","-nodes","-keyout",key,"-out",csr,
                    "-subj",f"/CN=Amadeus {folder_name} synthetic fixture")
            certify("x509","-req","-in",csr,"-CA",f"{ca}-ca.pem","-CAkey",f"{ca}-ca.key",
                    "-set_serial",str({"server":21,"desktop":22,"mobile":23,"not-granted":24,"wrong-trust":25}[name]),
                    "-days","1","-sha256","-extfile",extension.name,"-out",dest)
            trust=("client" if server or name=="wrong-trust" else "server")+"-ca.pem"
            shutil.copyfile(root/trust,folder/("client-ca.pem" if server else "server-ca.pem"))
            return folder

        server=material("server","server",True)
        desktop=material("desktop","client")
        phone=material("mobile","client")
        unlisted=material("not-granted","client")
        wrong=material("wrong-trust","client")
        config=server/"pilot.json"
        state=root/"pilot-state"
        old=root/"old-copy"
        fresh=root/"current-copy"
        rebuilt=root/"inspected-copy"
        def command(*args, code=0):
            proc=subprocess.run([*executable,*map(str,args)],cwd=root,env=safe_env,encoding="utf-8",
                                stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=12)
            if proc.returncode!=code:
                raise AssertionError(f"Bundle action {args[0]} returned {proc.returncode}, "
                                     f"expected {code}; sanitized CLI: {proc.stdout[:300]}")
            return json.loads(proc.stdout)

        command("preflight","--config",config,code=3)
        command("make-config","--output",config,"--pc-cert",desktop/"client.pem",
                "--phone-cert",phone/"client.pem","--port",0)
        wrong_config=server/"not-loopback.json"
        unsafe=json.loads(config.read_text(encoding="utf-8"))
        unsafe["listen"]="0.0.0.0"
        wrong_config.write_text(json.dumps(unsafe),encoding="utf-8")
        command("preflight","--config",wrong_config,code=3)
        command("serve","--config",wrong_config,"--state",state,code=3)
        assert not state.exists()
        command("init","--state",state)
        before=command("preflight","--config",config,"--state",state)
        assert before["preflight"]=="passed" and before["network_checked"] is False
        stage("bundle preflight: missing and non-loopback configurations rejected; isolated ledger initialized")

        @contextmanager
        def running(*, fault=False):
            child=subprocess.Popen([*executable,"serve","--config",str(config),"--state",str(state)],
                                   cwd=root,env=safe_env,encoding="utf-8",stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL)
            inbox=Queue(maxsize=1)
            reader=Thread(target=lambda:inbox.put(child.stdout.readline()),daemon=True)
            reader.start()
            try:
                info=json.loads(inbox.get(timeout=10))
                assert info["ready"]=="loopback-tls-pilot" and info["host"]=="127.0.0.1"
                yield info["port"]
            finally:
                if child.poll() is None:
                    if fault:
                        child.kill()
                    else:
                        child.terminate()
                child.wait(timeout=8)
                reader.join(timeout=2)
                child.stdout.close()
                assert not reader.is_alive()

        def remote(person,port,op,*opts,http=200):
            data=command("client","--material",person,"--port",port,op,*opts, code=0 if http<400 else 3)
            assert data["status"]==http,(op,data)
            return data["response"]

        first=str(uuid4())
        with running() as port:
            trusted=remote(desktop,port,"health")
            epoch=trusted["epoch"]
            assert trusted["mode"]=="p9-synthetic-tls-loopback"
            rejected=command("client","--material",wrong,"--port",port,"health",code=3)
            assert rejected["error"]=="tls_or_protocol_rejected"
            assert remote(unlisted,port,"health",http=403)["error"]=="fixture_certificate_not_allowed"
            remote(phone,port,"sync","--epoch",epoch,http=409)
            # Old route is not served even when the peer is a valid pilot cert.
            ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.load_verify_locations(cafile=str(desktop/"server-ca.pem"))
            ctx.load_cert_chain(str(desktop/"client.pem"),str(desktop/"client.key"))
            conn=http.client.HTTPSConnection("127.0.0.1",port,timeout=3,context=ctx)
            try:
                conn.request("GET","/lab/p9/v0/health")
                assert conn.getresponse().status==403  # missing synthetic indicator
                conn.close()
                conn.request("GET","/lab/p9/v0/health",headers={"X-Amadeus-Record-Class":"synthetic-fixture"})
                assert conn.getresponse().status==404
            finally:
                conn.close()
            assert remote(desktop,port,"checkpoint","--epoch",epoch)["device"]=="desktop-fixture"
            assert remote(phone,port,"checkpoint","--epoch",epoch)["device"]=="mobile-fixture"
            opts=("--epoch",epoch,"--sequence",1,"--revision",0,"--day",2,
                  "--phase","planned","--event-id",first)
            remote(phone,port,"put",*opts,http=403)
            assert remote(desktop,port,"put",*opts,http=201)["seq"]==1
            assert remote(desktop,port,"put",*opts)["replayed"]
            seen=remote(phone,port,"sync","--epoch",epoch)
            assert seen["records"][0]["payload"]["day_offset"]==2
            command("backup","--state",state,"--output",old,code=3)
            assert not old.exists()
            stage("verified TLS and distinct certs; unknown issuer/pin/legacy route/scope denied; same event id returned its receipt")

        assert command("backup","--state",state,"--output",old)["backup"]["retired"]==0
        with running(fault=True) as port:
            assert remote(desktop,port,"health")["epoch"]==epoch
            remote(desktop,port,"checkpoint","--epoch",epoch)
            receipt=remote(desktop,port,"revoke","--epoch",epoch,"--sequence",2,"--revision",1,http=201)
            assert receipt["seq"]==2
            stage("received persisted withdrawal receipt; force-stopping only the owned pilot process")

        command("verify-backup","--state",state,"--backup",old,code=3)
        command("rebuild","--state",state,"--backup",old,"--output",rebuilt,code=3)
        assert not rebuilt.exists()
        with running() as port:
            remote(phone,port,"sync","--epoch",epoch,http=409)
            checkpoint=remote(phone,port,"checkpoint","--epoch",epoch)
            assert checkpoint["retired"]==["sample-appointment"]
            withdrawals=remote(phone,port,"sync","--epoch",epoch)
            assert withdrawals["kind"]=="revocations"
            assert withdrawals["records"]==[{"seq":2,"subject":"sample-appointment","revision":2}]
            remote(phone,port,"ack","--epoch",epoch,"--through",2)
            page=remote(phone,port,"sync","--epoch",epoch)
            assert page["kind"]=="events" and page["records"]==[]
            stage("new process required re-checkpoint; only withdrawal was sent, no old synthetic body reappeared")

        summary=command("backup","--state",state,"--output",fresh)["backup"]
        assert summary["retired"]==1 and summary["events"]==2
        assert command("verify-backup","--state",state,"--backup",fresh)["backup"]==summary
        restored=command("rebuild","--state",state,"--backup",fresh,"--output",rebuilt)["rebuild"]
        assert restored["inspection_only"] and restored["state_sha256"]==summary["state_sha256"]
        command("preflight","--config",config,"--state",rebuilt,code=3)
        command("serve","--config",config,"--state",rebuilt,code=3)
        stage("stale archive denied; latest rebuilt into inspection-only copy; copy cannot start service")

    stage("P9 TLS PILOT PACKAGE SMOKE PASSED; all synthetic processes and test material cleaned")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--bundle",required=True)
    cli.add_argument("--openssl",required=True)
    opts=cli.parse_args()
    run(opts.bundle,opts.openssl)

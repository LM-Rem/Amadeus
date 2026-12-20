"""Verify the actually unpacked setup, original private service and withdrawal recovery in a WSL namespace."""
from contextlib import contextmanager
from hashlib import file_digest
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

ADDRESS, DESK, MOBILE = "10.77.75.2", "10.77.75.3", "10.77.75.4"
PORT=46975
PACKAGE="Amadeus-P9-Private-Editor.pyz"
PREP="Amadeus-P9-Private-Device-Setup.pyz"
SUBJECT="sample-appointment"
P9="/pilot/p9/v0"
MODE="p9-synthetic-tls-private"


def run(package,request,phone_pin,copy_out):
    assert os.getuid()==1000 and os.readlink("/proc/self/ns/net")!=os.environ["AMADEUS_NS_PARENT"]
    assert not subprocess.check_output(["ip","-4","route","show","table","main"]).strip()
    active=subprocess.check_output(["ip","-brief","-4","address","show"]).decode()
    assert all(x+"/32" in active for x in (ADDRESS,DESK,MOBILE)) and len(active.strip().splitlines())==2
    env={k:v for k,v in os.environ.items() if k not in ("SSLKEYLOGFILE","SSL_CERT_FILE","SSL_CERT_DIR","OPENSSL_CONF")}
    with TemporaryDirectory(prefix="p9-private-setup-local-") as tmp:
        root=Path(tmp)
        with ZipFile(package) as source:
            files=json.loads(source.read("artifact-manifest.json"))["files"]
            assert {PACKAGE,PREP,"Amadeus-P9-Private-Device.apk","Amadeus-P9-Private-Device-Recovery.apk"} <= files.keys()
            from hashlib import sha256
            for filename in (PACKAGE,PREP):
                raw=source.read(filename)
                assert sha256(raw).hexdigest()==files[filename]
                (root/filename).write_bytes(raw)
        service_exe=[sys.executable,"-I","-B",str(root/PACKAGE)]
        setup=[sys.executable,"-I","-B",str(root/PREP)]
        work=root/"private-prepared"
        backend=work/"service"
        approval=root/"approved.json"
        def invoke(exe,*args,code=0):
            p=subprocess.run([*exe,*map(str,args)],cwd=root,env=env,encoding="utf-8",
                stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=35)
            if p.returncode!=code: raise AssertionError(f"Private setup command {args[0]} expected {code} got {p.returncode}: {p.stdout}")
            return json.loads(p.stdout)
        prepared=invoke(setup,"prepare","--workspace",work,"--address",ADDRESS,"--port",PORT,
                         "--desktop-ip",DESK,"--mobile-ip",MOBILE)
        assert prepared["listen_started"] is False and prepared["endpoint"]==f"{ADDRESS}:{PORT}"
        args=("--workspace",work,"--request",request)
        review=invoke(setup,"review",*args)
        assert review["request_sha256"]==phone_pin and review["server_ca_sha256"]==prepared["server_ca_sha256"]
        bad=("0" if phone_pin[0]!="0" else "1")+phone_pin[1:]
        invoke(setup,"approve",*args,"--confirm-request-sha256",bad,
               "--confirm-server-ca-sha256",prepared["server_ca_sha256"],"--out",approval,code=3)
        assert not approval.exists()
        issued=invoke(setup,"approve",*args,"--confirm-request-sha256",phone_pin,
               "--confirm-server-ca-sha256",prepared["server_ca_sha256"],"--out",approval)
        assert issued["preflight"]=="passed" and issued["listen_started"] is False
        doc=json.loads(approval.read_bytes())
        profile=json.loads(doc["endpoint_profile"])
        assert profile["address"]==ADDRESS and profile["lineage"]==issued["expected_lineage"]
        assert b"PRIVATE KEY" not in approval.read_bytes()
        print("Actual unpacked portable prepare/review/approve: Android public request approved, service profile and public response match; no listener during provisioning",flush=True)

        @contextmanager
        def service():
            proc=subprocess.Popen([*service_exe,"serve","--workspace",str(backend),"--enable-private-fixture"],
                cwd=root,env=env,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True)
            try:
                with selectors.DefaultSelector() as ready:
                    ready.register(proc.stdout,selectors.EVENT_READ)
                    assert ready.select(14),"Private fixture startup timed out"
                state=json.loads(proc.stdout.readline())
                assert state["host"]==ADDRESS and state["port"]==PORT and state["mode"]==MODE and not state["production_ready"]
                yield
            finally:
                if proc.poll() is None: proc.send_signal(signal.SIGINT)
                proc.wait(10)
                proc.stdout.close()

        def desktop(method,path,body=None,status=200):
            material=work/"desktop"
            tls=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            tls.minimum_version=ssl.TLSVersion.TLSv1_2
            tls.hostname_checks_common_name=False
            tls.load_verify_locations(cafile=str(material/"server-ca.pem"))
            tls.load_cert_chain(certfile=str(material/"client.pem"),keyfile=str(material/"client.key"))
            c=http.client.HTTPSConnection(ADDRESS,PORT,timeout=4,context=tls,source_address=(DESK,0))
            try:
                c.connect()
                assert ("DNS","amadeus-editor.test") in c.sock.getpeercert()["subjectAltName"]
                h={"X-Amadeus-Record-Class":"synthetic-fixture","Connection":"close"}
                if body is not None: h["Content-Type"]="application/json"; body=json.dumps(body,separators=(",",":")).encode()
                c.request(method,P9+path,body,headers=h)
                r=c.getresponse()
                assert r.status==status,(method,path.split("?")[0],r.status)
                data=r.read(8193)
                assert len(data)<=8192
                return json.loads(data)
            finally: c.close()

        epoch=profile["lineage"]
        def record(seq,rev,op,subject=SUBJECT):
            request={"epoch":epoch,"event_id":str(uuid4()),"client_seq":seq,"subject":subject,
                     "expected_revision":rev,"op":op}
            if op=="put": request["payload"]={"day_offset":2 if subject==SUBJECT else 5,"phase":"planned"}
            return desktop("POST","/events",request,201)
        def sync():
            return desktop("GET","/sync?"+urlencode({"epoch":epoch,"after":0,"limit":16}))
        def checkpoint():
            assert desktop("GET","/health")["epoch"]==epoch
            assert desktop("POST","/checkpoint",{"epoch":epoch})["device"]=="desktop-fixture"

        archive=root/"pre-withdrawal"
        with service():
            checkpoint()
            assert record(1,0,"put")["revision"]==1
            assert record(2,0,"put","sample-project")["revision"]==1
            assert [r["subject"] for r in sync()["records"]]==[SUBJECT,"sample-project"]
        w=("--workspace",backend)
        invoke(service_exe,"backup",*w,"--output",archive)
        invoke(service_exe,"verify-backup",*w,"--backup",archive)
        with service():
            checkpoint()
            assert record(3,1,"revoke")["revision"]==2
            pending=sync()
            assert pending["kind"]=="revocations" and pending["records"][0]["subject"]==SUBJECT
            desktop("POST","/sync/ack",{"epoch":epoch,"through":pending["records"][0]["seq"]})
            assert {row["subject"] for row in sync()["records"]}=={"sample-project"}
        invoke(service_exe,"rebuild",*w,"--backup",archive,"--output",root/"stale-refused",code=3)
        assert not (root/"stale-refused").exists()
        fresh=root/"after-withdrawal"
        inspected=root/"fresh-inspection"
        invoke(service_exe,"backup",*w,"--output",fresh)
        assert invoke(service_exe,"rebuild",*w,"--backup",fresh,"--output",inspected)["rebuild"]["inspection_only"]
        print("The private service itself served mTLS from permitted synthetic desktop source; reboot, withdrawal, unrelated record and stale/fresh recovery boundary passed",flush=True)
        with copy_out.open("xb") as file: file.write(approval.read_bytes())
        print(json.dumps({"ticket":issued["bundle_sha256"],"request":phone_pin,"client_ca":issued["issuer_sha256"],
            "server_ca":issued["server_ca_sha256"],"address":ADDRESS,"port":PORT,"epoch":epoch}),flush=True)


if __name__=="__main__":
    bundle,expected,request,out=sys.argv[1:]
    package=Path(bundle)
    with package.open("rb") as stream:
        assert file_digest(stream,"sha256").hexdigest()==expected
    # Review exact enrolled phone public request hash (not private key).
    import hashlib
    phone=Path(request)
    req=hashlib.sha256(ssl.PEM_cert_to_DER_cert(phone.read_text("ascii"))).hexdigest()
    run(package,phone,req,Path(out))

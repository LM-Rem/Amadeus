"""Real Android one-response enrollment + explicit read against original Windows P9 fixture."""
import argparse
from contextlib import closing, contextmanager
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
from queue import Queue
import socket
import sqlite3
import subprocess
import sys
from threading import Thread
from uuid import uuid4

from research.clients.p9_device_enrollment_smoke import APP, REVIEWED_INDEPENDENT_V2, story as start
from research.clients.p9_private_selection_smoke import run
from research.clients.p9_device_keystore_mtls_smoke import SERVICE, SERVICE_SHA
from tools.p9_device_certificate import fingerprint, tool as openssl

ROOT=Path(__file__).resolve().parents[2]
APK=ROOT/"build/p9-device-enrollment/Amadeus-P9-Approval-Bundle.apk"
RECOVERY=ROOT/"build/p9-device-enrollment/Amadeus-P9-Device-mTLS-Recovery.apk"
OPENSSL=Path("D:/Code/Git/mingw64/bin/openssl.exe")
LOCAL="127.0.0.1"
SUBJECT="sample-appointment"
REPLY="amadeus-approved-response.json"
WRONG="amadeus-wrong-public-response.json"
NO_WINDOW=subprocess.CREATE_NO_WINDOW if os.name=="nt" else 0


def hash_file(path):
    with path.open("rb") as file: return file_digest(file,"sha256").hexdigest()


def story(*,device,log,root,request,phone_pin,press,wait,ui,text,picker):
    assert hash_file(SERVICE)==SERVICE_SHA
    authority=root/"issuer"
    response=root/REPLY
    server_ca=root/"response-server-ca.pem"
    server_ca_key=root/"response-server-ca.key"
    server=root/"server"; desk_material=root/"desktop"; reader=root/"unused-reader"
    for folder in (server,desk_material,reader): folder.mkdir()
    state=root/"private-fixture"
    config=server/"pilot.json"
    safe={k:v for k,v in os.environ.items() if k not in ("SSLKEYLOGFILE","SSL_CERT_FILE","SSL_CERT_DIR","OPENSSL_CONF")}
    common=[sys.executable,"-B","-X","utf8"]
    service_cli=[sys.executable,"-I","-B","-X","utf8",str(SERVICE)]
    approval_cli=[*common,str(ROOT/"tools/p9_device_approval_bundle.py")]
    enrollment_cli=[*common,str(ROOT/"tools/p9_device_certificate.py")]
    def invoke(cli,*args,code=0):
        proc=subprocess.run([*cli,*map(str,args)],cwd=root,env=safe,encoding="utf-8",
                            capture_output=True,timeout=35,creationflags=NO_WINDOW)
        assert proc.returncode==code, f"Synthetic tool {args[0]} returned {proc.returncode}: {proc.stdout}"
        return json.loads(proc.stdout)
    invoke(enrollment_cli,"init","--workspace",authority)
    phone_ca=authority/"authority.pem"; phone_key=authority/"authority-key.pem"
    openssl(OPENSSL,"req","-x509","-newkey","ec","-pkeyopt","ec_paramgen_curve:prime256v1","-nodes","-days","1",
        "-sha256","-subj","/CN=Single response server test trust","-addext","basicConstraints=critical,CA:TRUE,pathlen:0",
        "-addext","keyUsage=critical,keyCertSign,cRLSign","-keyout",server_ca_key,"-out",server_ca)
    def issue(folder,name,ca,key,serial,is_server=False):
        key_path=folder/(name+".key"); pem=folder/(name+".pem")
        csr=folder/"ephemeral.csr"; ext=folder/"ext.cnf"
        ext.write_text("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"+
            ("extendedKeyUsage=serverAuth\nsubjectAltName=IP:127.0.0.1,DNS:amadeus-editor.test\n"
                if is_server else "extendedKeyUsage=clientAuth\n"),encoding="ascii")
        openssl(OPENSSL,"req","-new","-newkey","ec","-pkeyopt","ec_paramgen_curve:prime256v1","-nodes",
                "-subj","/CN=Public reply synthetic test "+str(serial),"-keyout",key_path,"-out",csr)
        openssl(OPENSSL,"x509","-req","-in",csr,"-days","1","-sha256","-CA",ca,"-CAkey",key,
                "-set_serial",serial,"-extfile",ext,"-out",pem)
        csr.unlink(); ext.unlink()
    issue(server,"server",server_ca,server_ca_key,111,True)
    issue(desk_material,"client",phone_ca,phone_key,112)
    issue(reader,"client",phone_ca,phone_key,113)
    (server/"client-ca.pem").write_bytes(phone_ca.read_bytes())
    (desk_material/"server-ca.pem").write_bytes(server_ca.read_bytes())
    with socket.socket() as free:
        free.bind((LOCAL,0))
        port=free.getsockname()[1]
    invoke(service_cli,"make-config","--output",config,"--pc-cert",desk_material/"client.pem",
           "--phone-cert",reader/"client.pem","--port",port)
    invoke(service_cli,"init","--state",state)
    with closing(sqlite3.connect((state/"p9-fixtures.sqlite3").as_uri()+"?mode=ro",uri=True)) as db:
        epoch=db.execute("select epoch from metadata").fetchone()[0]
    profile=root/"endpoint-profile.json"
    ca_pin=fingerprint(server_ca.read_bytes())
    profile.write_text(json.dumps({"schema":1,"mode":"named-loopback-editor-fixture-v1",
        "server_name":"amadeus-editor.test","port":port,"lineage":epoch,"ca_sha256":ca_pin}),encoding="ascii")
    args=("--workspace",authority,"--request",request,"--profile",profile,"--server-ca",server_ca)
    review=invoke(approval_cli,"review",*args)
    assert review["request_sha256"]==phone_pin and review["server_ca_sha256"]==ca_pin and not review["issued"]
    assert review["issuer_sha256"]!=ca_pin and review["expected_lineage"]==epoch
    invoke(approval_cli,"issue",*args,"--confirm-request-sha256",phone_pin,
           "--confirm-server-ca-sha256","0"*64,"--out",response,code=3)
    assert not response.exists()
    approved=invoke(approval_cli,"issue",*args,"--confirm-request-sha256",phone_pin,
                    "--confirm-server-ca-sha256",ca_pin,"--out",response)
    raw=response.read_bytes()
    assert approved["issued"] and approved["bundle_sha256"]==sha256(raw).hexdigest()
    obj=json.loads(raw)
    assert set(obj)=={"schema","mode","request_sha256","endpoint_profile","client_chain_pem","server_ca_pem"}
    assert b"PRIVATE KEY" not in raw and b"token" not in raw.lower()
    leaf=root/"mobile-approved-leaf.pem"
    leaf.write_bytes(obj["client_chain_pem"].split("-----END CERTIFICATE-----",1)[0].encode("ascii")+
                     b"-----END CERTIFICATE-----\n")
    # Only one altered PUBLIC negative fixture; never add real secret data to a test.
    altered=root/WRONG
    bad={**obj,"request_sha256":("0" if phone_pin[0]!="0" else "1")+phone_pin[1:]}
    altered.write_text(json.dumps(bad),encoding="ascii")
    for file in (response,altered):
        device("push",str(file),"/sdcard/Download/"+file.name)
    press("选择批准回包")
    picker(WRONG)
    wait("回包无效、过期或不符合本机申请/试点")
    press("选择批准回包")
    picker(REPLY)
    proof=wait("核对本次公开批准回包")
    for pin in (phone_pin,ca_pin,review["issuer_sha256"],approved["bundle_sha256"],epoch,f"127.0.0.1:{port}"):
        assert text(proof,pin),"Missing human-readable endpoint or independent fingerprint"
    press("确认批准回包")
    wait("已保存一个批准回包 · 尚未连接")
    device("shell","am","force-stop",APP)
    device("shell","am","start","-n",APP+"/.Main")
    wait("已配对")
    press("回环合成预约")
    shown=wait(f"批准端点 127.0.0.1:{port}")
    assert text(shown,"未连接") and not text(shown,"D+")
    assert not any(text(shown,name) for name in ("选择试点配置","选择 CA","选择身份","身份密码"))
    log("Windows required both fingerprints; Android rejected a wrong request, previewed the independent anchors and bundle digest and accepted just one picker file, idle after restart")
    opts=("--config",config,"--state",state,"--editor-cert",leaf)
    assert invoke(service_cli,"preflight",*opts)["preflight"]=="passed"
    def desk(*parts):
        return invoke(service_cli,"client","--material",desk_material,"--port",port,*parts)["response"]
    @contextmanager
    def service():
        proc=subprocess.Popen([*service_cli,"serve",*map(str,opts)],cwd=root,env=safe,
            encoding="utf-8",stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=NO_WINDOW)
        ready=Queue(maxsize=1); thread=Thread(target=lambda:ready.put(proc.stdout.readline()),daemon=True)
        thread.start()
        try:
            status=json.loads(ready.get(timeout=12))
            assert status["host"]==LOCAL and status["port"]==port and not status["production_ready"]
            yield
        finally:
            if proc.poll() is None: proc.terminate()
            proc.wait(10); thread.join(2); proc.stdout.close()
    mapping=f"tcp:{port}"
    assert not device("reverse","--list").strip()
    mapped=False
    try:
        with service():
            assert desk("health")["epoch"]==epoch
            desk("checkpoint","--epoch",epoch)
            desk("put","--epoch",epoch,"--event-id",str(uuid4()),"--sequence",1,"--revision",0,
                 "--subject",SUBJECT,"--day",2,"--phase","planned")
            device("reverse","--no-rebind",mapping,mapping)
            mapped=True
            assert text(wait("未连接"),"未连接")
            press("连接")
            wait("已连接")
            press("同步")
            wait("当前 D+2")
            press("断开")
            stopped=wait("未连接")
            assert not text(stopped,"当前 D+2")
            log("Actual approved non-exportable Android key plus bundled server pin completed original service mTLS and read only the seeded D+2 synthetic record")
    finally:
        if mapped: device("reverse","--remove",mapping)
        assert not device("reverse","--list").strip()
    import re
    def uid():
        return re.search(r"(?:userId|appId)=(\d+)",device("shell","dumpsys","package",APP)).group(1)
    owner=uid()
    assert "Success" in device("install","-r",str(RECOVERY),timeout=30)
    assert uid()==owner and "versionCode=4" in device("shell","dumpsys","package",APP)
    device("shell","am","start","-n",APP+"/.Main")
    nodes=wait("导入签发证书")
    assert text(nodes,phone_pin) and not text(nodes,"选择批准回包")
    press("回环合成预约")
    nodes=wait("选择试点配置")
    assert text(nodes,"选择 CA") and text(nodes,"未连接")
    log("Same-signer forward recovery v4 installed over v3, preserved Android UID and phone key fingerprint, and returned to separate public files with no auto-connection")
    log("P9 SINGLE APPROVAL RESPONSE SMOKE PASSED")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--broker",type=int,required=True)
    cli.add_argument("--console",type=int,required=True)
    cli.add_argument("--sha256",required=True)
    cli.add_argument("--recovery-sha256",required=True)
    a=cli.parse_args()
    assert hash_file(APK)==a.sha256 and hash_file(RECOVERY)==a.recovery_sha256
    run(a.broker,a.console,REVIEWED_INDEPENDENT_V2,
        scenario=lambda device,log,root: start(device,log,root,apk=APK,after_request=story))

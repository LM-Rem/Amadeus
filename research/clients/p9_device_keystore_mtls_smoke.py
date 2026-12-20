"""Approved AndroidKeyStore leaf used by real JSSE against the original P9 editor zipapp."""
import argparse
from contextlib import closing, contextmanager
from hashlib import file_digest
import json
import os
from pathlib import Path
from queue import Queue
import socket
import sqlite3
import ssl
import subprocess
import sys
from threading import Thread
from uuid import uuid4

from research.clients.p9_device_enrollment_smoke import APP, APK as V1, REQ, REVIEWED_INDEPENDENT_V2, story as enroll
from research.clients.p9_private_selection_smoke import run
from tools.p9_device_certificate import tool as openssl

ROOT=Path(__file__).resolve().parents[2]
APK=ROOT/"build/p9-device-enrollment/Amadeus-P9-Device-mTLS.apk"
V1_SHA="053791b8c861e2348b9747e7daeaf118f6ec35991f0104bc2b6c38913c619bd5"
SERVICE=ROOT/"build/p9-editor-bundle/Amadeus-P9-Editor.pyz"
SERVICE_SHA="e2bfee50ab1116bb13c9599240a60742dca41064a1ea1da93b696366d0b177b3"
OPENSSL=Path("D:/Code/Git/mingw64/bin/openssl.exe")
NUMERIC="127.0.0.1"
TITLE="P9 本机密钥回环试点"
SUBJECT="sample-appointment"
RC=subprocess.CREATE_NO_WINDOW if os.name=="nt" else 0


def sha(path):
    with path.open("rb") as stream:
        return file_digest(stream,"sha256").hexdigest()


def verify_stage(*,device,log,root,workstation,approved,phone_pin,press,wait,ui,text,tap,picker):
    for legacy, expected in ((V1,V1_SHA),(SERVICE,SERVICE_SHA)):
        assert sha(legacy)==expected
    import re
    def uid():
        info=device("shell","dumpsys","package",APP)
        return re.search(r"(?:userId|appId)=(\d+)",info).group(1)
    owner=uid()
    assert "versionCode=2" in device("shell","dumpsys","package",APP)
    device("shell","am","force-stop",APP)
    assert uid()==owner
    device("shell","am","start","-n",APP+"/.Main")
    nodes=wait("已配对")
    assert text(nodes,phone_pin)
    log("Real Android v2 retained the same approved application UID and device key after process restart; no private-key file or password")

    # Reuse the Windows synthetic approval authority only for this isolated test; server trust is independent.
    server_ca=root/"jsse-server-ca.pem"
    server_ca_key=root/"jsse-server-ca.key"
    openssl(OPENSSL,"req","-x509","-newkey","ec","-pkeyopt","ec_paramgen_curve:prime256v1","-nodes",
            "-days","1","-sha256","-subj","/CN=Synthetic local JSSE server CA",
            "-addext","basicConstraints=critical,CA:TRUE,pathlen:0","-addext","keyUsage=critical,keyCertSign,cRLSign",
            "-keyout",server_ca_key,"-out",server_ca)
    phone_ca=workstation/"authority.pem"
    phone_ca_key=workstation/"authority-key.pem"
    server=root/"server"
    desktop=root/"desktop"
    unapproved=root/"ordinary-reader"
    for directory in (server,desktop,unapproved): directory.mkdir()
    def issue(folder,who,ca,ca_key,server_use=False):
        name="server" if server_use else "client"
        leaf=folder/(name+".pem")
        key=folder/(name+".key")
        csr=folder/"fixture.csr"
        ext=folder/"fixture.cnf"
        ext.write_text("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature\n"+
            ("extendedKeyUsage=serverAuth\nsubjectAltName=IP:127.0.0.1,DNS:amadeus-editor.test\n" if server_use
             else "extendedKeyUsage=clientAuth\n"), encoding="ascii")
        openssl(OPENSSL,"req","-new","-newkey","ec","-pkeyopt","ec_paramgen_curve:prime256v1","-nodes",
                "-subj",f"/CN=Disposable JSSE {who}","-keyout",key,"-out",csr)
        openssl(OPENSSL,"x509","-req","-in",csr,"-days","1","-sha256","-CA",ca,"-CAkey",ca_key,
                "-set_serial",{"server":71,"desktop":72,"old-reader":73}[who],"-extfile",ext,"-out",leaf)
        csr.unlink(); ext.unlink()
    issue(server,"server",server_ca,server_ca_key,True)
    (server/"client-ca.pem").write_bytes(phone_ca.read_bytes())
    issue(desktop,"desktop",phone_ca,phone_ca_key)
    issue(unapproved,"old-reader",phone_ca,phone_ca_key)
    for who in (desktop,unapproved): (who/"server-ca.pem").write_bytes(server_ca.read_bytes())
    editor=root/"approved-editor-leaf.pem"
    editor.write_bytes(approved.read_bytes().split(b"-----END CERTIFICATE-----",1)[0]+b"-----END CERTIFICATE-----\n")
    assert b"PRIVATE KEY" not in editor.read_bytes()
    state=root/"ledger"
    config=server/"pilot.json"
    with socket.socket() as sock:
        sock.bind((NUMERIC,0))
        port=sock.getsockname()[1]
    guest=f"tcp:{port}"
    assert not device("reverse","--list").strip()
    env={k:v for k,v in os.environ.items() if k not in ("SSLKEYLOGFILE","SSL_CERT_FILE","SSL_CERT_DIR","OPENSSL_CONF")}
    exe=[sys.executable,"-I","-B","-X","utf8",str(SERVICE)]
    def command(*args, code=0):
        got=subprocess.run([*exe,*map(str,args)],cwd=root,env=env,capture_output=True,
                           encoding="utf-8",timeout=14,creationflags=RC)
        assert got.returncode==code, "Original service CLI action refused: "+str(args[0])+" "+got.stdout
        return json.loads(got.stdout)
    command("make-config","--output",config,"--pc-cert",desktop/"client.pem",
            "--phone-cert",unapproved/"client.pem","--port",port)
    command("init","--state",state)
    options=("--config",config,"--state",state,"--editor-cert",editor)
    assert command("preflight",*options)["preflight"]=="passed"
    def desk(*args):
        return command("client","--material",desktop,"--port",port,*args)["response"]
    @contextmanager
    def service():
        proc=subprocess.Popen([*exe,"serve",*map(str,options)],cwd=root,env=env,encoding="utf-8",
                              stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,creationflags=RC)
        ready=Queue(maxsize=1)
        thread=Thread(target=lambda:ready.put(proc.stdout.readline()),daemon=True)
        thread.start()
        try:
            info=json.loads(ready.get(timeout=10))
            assert info=={"ready":"loopback-tls-pilot","host":NUMERIC,"port":port,
                          "mode":"p9-synthetic-tls-loopback","scope":"reschedule-appointment-v1","production_ready":False}
            yield
        finally:
            if proc.poll() is None: proc.terminate()
            proc.wait(10)
            thread.join(2)
            proc.stdout.close()

    def enter():
        press("回环合成预约")
        nodes=wait(TITLE)
        assert not text(nodes,"选择身份") and not any(n.get("class")=="android.widget.EditText"
                    and n.get("text")=="身份密码" for n in nodes)
        return nodes
    def choose(label, name, result):
        press(label)
        picker(name)
        wait(result)
    def input_day(value):
        tap(wait("新日期（0–31）"),"新日期（0–31）")
        device("shell","input","text",value)
        report=device("shell","dumpsys","input_method")
        if "mInputShown=true" in report or "mShowRequested=true" in report:
            device("shell","input","keyevent","KEYCODE_BACK")
    def back():
        device("shell","input","keyevent","KEYCODE_BACK")
    mapped=False
    try:
        with service():
            denial=command("client","--material",unapproved,"--port",port,"health",code=3)
            assert denial["status"]==403
            epoch=desk("health")["epoch"]
            desk("checkpoint","--epoch",epoch)
            desk("put","--epoch",epoch,"--event-id",str(uuid4()),"--sequence",1,"--revision",0,
                    "--subject",SUBJECT,"--day",2,"--phase","planned")
            profile=root/"p9-keystore-config.json"
            from hashlib import sha256
            profile.write_text(json.dumps({"schema":1,"mode":"named-loopback-editor-fixture-v1",
                "server_name":"amadeus-editor.test","port":port,"lineage":epoch,
                "ca_sha256":sha256(ssl.PEM_cert_to_DER_cert(server_ca.read_text("ascii"))).hexdigest()}),
                encoding="ascii")
            for file in (profile,server_ca):
                device("push",str(file),"/sdcard/Download/"+file.name)
            device("reverse","--no-rebind",guest,guest)
            mapped=True
            nodes=enter()
            assert text(nodes,"本机设备证书已批准") and text(nodes,"未连接")
            choose("选择试点配置",profile.name,"配置已选择")
            choose("选择 CA",server_ca.name,"CA 已选择")
            press("连接")
            try:
                wait("已连接", seconds=9)
            except RuntimeError as error:
                statuses=[n.get("text","") for n in ui() if n.get("text","").startswith("连接失败")]
                log("Synthetic Android connection result: "+("; ".join(statuses) or "no result displayed"))
                if not statuses: raise
                raise AssertionError("Android's safe diagnostic: "+"; ".join(statuses)) from error
            press("同步")
            wait("当前 D+2")
            input_day("7")
            press("暂存改期")
            wait("待确认")
            assert desk("sync","--epoch",epoch)["records"][-1]["payload"]["day_offset"]==2
            press("确认改期")
            wait("改期已确认")
            press("同步")
            nodes=wait("当前 D+7")
            assert text(nodes,"原定 D+2")
            assert desk("sync","--epoch",epoch)["records"][-1]["payload"]["day_offset"]==7
            with closing(sqlite3.connect((state/"p9-fixtures.sqlite3").as_uri()+"?mode=ro",uri=True)) as db:
                assert db.execute("select device,revision,day_offset from events where subject=? order by seq",(SUBJECT,)).fetchall()==[
                    ("desktop-fixture",1,2),("mobile-fixture",2,7)]
            log("Real Android JSSE proved possession with the original approved Keystore key; mTLS read D+2, staged then explicitly wrote D+7; desktop saw phone role once; unapproved reader got 403")
            desktop_revoke=desk("revoke","--epoch",epoch,"--event-id",str(uuid4()),"--sequence",2,"--revision",2,"--subject",SUBJECT)
            assert desktop_revoke["revision"]==3 and desktop_revoke["seq"]==3
            press("同步")
            wait("待确认撤销")
            press("确认撤销")
            wait("已撤销")
            press("同步")
            nodes=wait("没有可见样例")
            assert not text(nodes,"当前 D+7")
            with closing(sqlite3.connect((state/"p9-fixtures.sqlite3").as_uri()+"?mode=ro",uri=True)) as db:
                assert db.execute("select rev_acked from device_state where device='mobile-fixture'").fetchone()==(3,)
            press("断开")
            nodes=wait("未连接")
            assert not text(nodes,"当前 D+7")
            back()
            wait("P9 设备证书试点")
            press("删除本机试点身份")
            press("确认删除")
            wait("已删除本机试点身份")
            nodes=enter()
            assert text(nodes,"未有已批准设备证书")
            choose("选择试点配置",profile.name,"配置已选择")
            choose("选择 CA",server_ca.name,"CA 已选择")
            nodes=ui()
            connect=[n for n in nodes if n.get("text")=="连接"]
            assert len(connect)==1 and connect[0].get("enabled")=="false" and not text(nodes,"D+7")
            log("Desktop revoked only synthetic appointment; actual mobile receipt acknowledged and projection vanished; disconnect cleared the screen and deleting local identity disabled login even with profile/CA")
    finally:
        if mapped: device("reverse","--remove",guest)
        assert not device("reverse","--list").strip()
        for file in (root/"p9-keystore-config.json",server_ca):
            device("shell","rm","-f","/sdcard/Download/"+file.name)
    log("P9 ANDROID KEYSTORE MTLS SMOKE PASSED")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--broker",type=int,required=True)
    cli.add_argument("--console",type=int,required=True)
    cli.add_argument("--sha256",required=True)
    a=cli.parse_args()
    assert sha(APK)==a.sha256
    run(a.broker,a.console,REVIEWED_INDEPENDENT_V2,
        scenario=lambda device,log,root: enroll(device,log,root,after_approval=verify_stage,apk=APK))

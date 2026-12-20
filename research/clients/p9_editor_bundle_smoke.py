"""Exercise a staged editor PYZ with short-lived synthetic Windows or Linux loopback TLS."""
import argparse
from contextlib import contextmanager, ExitStack
from hashlib import sha256
import json
import os
from pathlib import Path
from queue import Empty, Queue
import shutil
import signal
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic, sleep
from uuid import uuid4


def check(condition, label):
    if not condition:
        raise RuntimeError(label)


def exercise(root, package, *, windows_tk=False, openssl="openssl"):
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
        command([openssl, *args], "synthetic certificate generation")

    ca, cak = root/"ca.pem", root/"ca.key"
    opens("req","-x509","-newkey","rsa:2048","-noenc","-days","1","-subj","/CN=Temporary P9 Editor Smoke CA",
          "-keyout",cak,"-out",ca,"-addext","basicConstraints=critical,CA:TRUE",
          "-addext","keyUsage=critical,keyCertSign,cRLSign")
    for name in ("server","desktop","reader","editor"):
        path = root/name
        path.mkdir()
        base = "server" if name == "server" else "client"
        purpose = "serverAuth" if name == "server" else "clientAuth"
        key, cert = path/(base+".key"), path/(base+".pem")
        csr, ext = root/"leaf.csr", root/"leaf.ext"
        opens("req","-new","-newkey","rsa:2048","-noenc","-subj",f"/CN=synthetic-{name}",
              "-keyout",key,"-out",csr)
        ext.write_text("basicConstraints=critical,CA:FALSE\nkeyUsage=critical,digitalSignature,keyEncipherment\n"
                       f"extendedKeyUsage={purpose}\n"+
                       ("subjectAltName=IP:127.0.0.1\n" if name == "server" else ""), encoding="ascii")
        opens("x509","-req","-in",csr,"-CA",ca,"-CAkey",cak,"-CAcreateserial",
              "-days","1","-out",cert,"-extfile",ext)
        shutil.copyfile(ca,path/("client-ca.pem" if name == "server" else "server-ca.pem"))
    cfg, state = root/"server"/"pilot.json", root/"state"
    role = root/"editor"/"client.pem"
    args = ["--config",cfg,"--state",state,"--editor-cert",role]

    def invoke(op, *opts, code=0):
        return json.loads(command([*py,op,*opts],op,code))

    invoke("make-config","--output",cfg,"--pc-cert",root/"desktop"/"client.pem",
           "--phone-cert",root/"reader"/"client.pem","--port","0")
    invoke("init","--state",state)
    saved = cfg.read_bytes()
    try:
        raw = json.loads(saved)
        raw["listen"] = "0.0.0.0"
        cfg.write_text(json.dumps(raw),encoding="ascii")
        invoke("preflight", *args, code=3)
    finally:
        cfg.write_bytes(saved)
    ready = invoke("preflight", *args)
    check(ready.get("preflight") == "passed" and ready.get("state_checked") is True
          and ready.get("network_checked") is False, "offline preflight")

    @contextmanager
    def service():
        with subprocess.Popen([*py,"serve",*args],cwd=root,env=env,stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL,text=True) as child:
            try:
                ready_line=Queue(maxsize=1)
                Thread(target=lambda:ready_line.put(child.stdout.readline()),daemon=True).start()
                try:
                    info=json.loads(ready_line.get(timeout=20))
                except Empty:
                    raise RuntimeError("local TLS readiness timeout") from None
                check(info.get("ready") == "loopback-tls-pilot" and info.get("host") == "127.0.0.1"
                      and info.get("production_ready") is False
                      and info.get("scope") == "reschedule-appointment-v1"
                      and type(info.get("port")) is int and 1024 <= info["port"] <= 65535, "local TLS readiness")
                yield info["port"]
            finally:
                if child.poll() is None:
                    if windows_tk:
                        child.terminate()
                    else:
                        child.send_signal(signal.SIGINT)
                    try:
                        child.wait(8)
                    except subprocess.TimeoutExpired:
                        child.kill()
                        child.wait(5)
                        raise RuntimeError("owned pilot needed forced stop")
                    if not windows_tk:
                        check(child.returncode == 0, "owned pilot shutdown")

    def client(name, port, op, *opts, status=200):
        data = invoke("client","--material",root/name,"--port",str(port),op,
                      *map(str,opts),code=0 if status < 400 else 3)
        check(data["status"] == status and data.get("production_ready") is False,
              f"{name} {op}: expected HTTP {status}, got {data['status']}")
        return data["response"]

    def booking(seq, rev, event, subject="sample-appointment"):
        return ["--sequence",seq,"--revision",rev,"--event-id",event,"--subject",subject]

    def day(port, epoch, expected):
        page = client("desktop",port,"sync","--epoch",epoch)
        check(page["kind"] == "events" and page["more"] is False
              and page["records"][-1]["payload"]["day_offset"] == expected, "desktop projection")

    def tk_open(port):
        import tkinter as tk
        from amadeus.p9_pilot_desktop import DesktopPilotWindow
        ui = tk.Tk()
        window = DesktopPilotWindow(ui)
        window.material.set(str(root/"desktop"))
        window.port.set(str(port))
        window.connect_btn.invoke(); settle(window)
        check(window.role == "desktop-fixture" and window.status.get().startswith("已连接"),
              "Windows Tk trace has desktop certificate")
        return window

    def settle(window):
        deadline = monotonic()+20
        while window.busy and monotonic()<deadline:
            window.root.update()
            sleep(.025)
        check(not window.busy,"Windows native Tk request timeout")
        window.root.update()

    with service() as port, ExitStack() as ui_cleanup:
        health = client("desktop",port,"health")
        epoch = health["epoch"]
        e = ("--epoch",epoch)
        check(client("desktop",port,"checkpoint",*e)["device"] == "desktop-fixture","desktop identity")
        client("desktop",port,"put",*e,*booking(1,0,uuid4()),"--day",2,"--phase","planned",status=201)
        day(port,epoch,2)
        if windows_tk:
            window = tk_open(port)
            ui_cleanup.callback(window.close)
            window.sync_btn.invoke(); settle(window)
            check(window.rows["sample-appointment"]["payload"]["day_offset"] == 2
                  and "D+2" in window.projection.get(), "visible Tk D+2")
        client("reader",port,"checkpoint",*e,status=403)
        cp = client("editor",port,"checkpoint",*e)
        check(cp["scope"] == "reschedule-appointment-v1" and cp["device"] == "mobile-fixture"
              and cp["lineage"] == epoch, "distinct editor identity")
        client("editor",port,"put",*e,*booking(1,0,uuid4(),"sample-project"),
               "--day",7,"--phase","rescheduled",status=403)
        edit = (*e,*booking(1,1,uuid4()),"--day",7,"--phase","rescheduled")
        receipt = client("editor",port,"put",*edit,status=201)
        replay = client("editor",port,"put",*edit)
        check(receipt["revision"] == 2 and receipt["replayed"] is False
              and replay == {**receipt,"replayed":True}, "actual idempotent retry")
        refused = client("editor",port,"put",*e,*booking(2,1,uuid4()),
                         "--day",8,"--phase","rescheduled",status=409)
        check(refused.get("error") == "revision_conflict", "actual stale editor revision rejected")
        day(port,epoch,7)
        if windows_tk:
            window.sync_btn.invoke(); settle(window)
            check(window.rows["sample-appointment"]["payload"]["day_offset"] == 7
                  and "D+7" in window.projection.get(), "manual visible Tk sync D+7")
            print("Windows native visible Tk: D+2 before editor submit, manually synced D+7",flush=True)
    old = root/"formerly-current"
    invoke("backup","--state",state,"--output",old)
    with service() as port:
        client("desktop",port,"checkpoint",*e)
        if windows_tk:
            window = tk_open(port)
            try:
                window.sync_btn.invoke(); settle(window)
                window.revoke_btn.invoke()
                check(window.draft and window.draft.operation=="revoke","Windows withdrawal staged")
                day(port,epoch,7)
                window.confirm_btn.invoke(); settle(window)
                check(window.draft is None and window.status.get().startswith("已提交撤回"),"Windows withdrawal confirmed")
                window.sync_btn.invoke(); settle(window)
                check(window.pending_ack>0 and "sample-appointment" not in window.rows,
                      "Windows withdrawal applied before acknowledgement")
                window.ack_btn.invoke(); settle(window)
                check(not window.pending_ack and window.status.get().startswith("已确认本地撤回"),"Windows manual ACK")
                print("Windows native Tk: separate stage, confirm, hide and ACK",flush=True)
            finally:
                window.close()
        else:
            client("desktop",port,"revoke",*e,*booking(2,2,uuid4()),status=201)
        client("editor",port,"checkpoint",*e)
        page = client("editor",port,"sync",*e)
        check(page["kind"] == "revocations" and len(page["records"]) == 1
              and "payload" not in page["records"][0], "withdrawal first")
        through = page["records"][0]["seq"]
        check(client("editor",port,"ack",*e,"--through",through)["acknowledged"] == through,"explicit ACK")
        check(client("editor",port,"sync",*e)["records"] == [],"no withdrawn content")
    with service() as port:
        cp = client("editor",port,"checkpoint",*e)
        check(cp["retired"] == ["sample-appointment"],"known withdrawal survived restart")
        check(client("editor",port,"sync",*e)["records"] == [],"restart did not resurrect appointment")
    latest, inspection = root/"latest",root/"inspection"
    invoke("verify-backup","--state",state,"--backup",old,code=3)
    refusal = root/"refused"
    invoke("rebuild","--state",state,"--backup",old,"--output",refusal,code=3)
    check(not refusal.exists(), "refused stale archive has no destination")
    invoke("backup","--state",state,"--output",latest)
    invoke("verify-backup","--state",state,"--backup",latest)
    report = invoke("rebuild","--state",state,"--backup",latest,"--output",inspection)
    check(report.get("rebuild", {}).get("inspection_only") is True,"inspection cannot become authority")
    invoke("preflight","--config",cfg,"--state",inspection,"--editor-cert",role,code=3)
    return sha256(app.read_bytes()).hexdigest()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--bundle",required=True,type=Path)
    p.add_argument("--windows-tk",action="store_true")
    p.add_argument("--openssl",type=Path)
    args = p.parse_args()
    if args.windows_tk:
        check(os.name == "nt" and args.openssl is not None,"use Windows and explicit native OpenSSL .exe")
        openssl = args.openssl.resolve(strict=True)
        check(openssl.is_file() and openssl.suffix.lower()==".exe","native OpenSSL missing")
    else:
        check(sys.platform == "linux" and os.getuid() != 0,"use Linux/WSL non-root")
        openssl = args.openssl or "openssl"
    package = args.bundle.resolve(strict=True)
    if not args.windows_tk:
        os.umask(0o077)
    with TemporaryDirectory(prefix="p9-editor-bundle-smoke-",dir=None if args.windows_tk else "/tmp") as temp:
        digest = exercise(Path(temp),package,windows_tk=args.windows_tk,openssl=openssl)
    print(json.dumps({"synthetic_loopback":True,"windows_native_tk":args.windows_tk,"bundle_sha256":digest,"legacy_reader_denied":True,
                      "idempotent_reschedule":True,"stale_editor_revision_denied":True,"restart_no_resurrection":True,
                      "stale_backup_denied":True,"inspection_only":True,"production_ready":False}))


if __name__ == "__main__":
    main()
"""Owned LinkClean + real Android document picker against the #54 TLS zipapp."""
import argparse
from contextlib import contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
from queue import Queue
import re
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
from time import monotonic
import xml.etree.ElementTree as ET

APP="org.amadeus.p9tls"
BUNDLE=Path("build/p9-pilot/Amadeus-P9-Pilot.pyz")
APK=Path("build/p9-android-tls/Amadeus-P9-Android-TLS.apk")
VERIFIED_ZIPAPP="ab4652671f3d4d738961b7753cfcc80b1c855ae07d9d293b110658ae8e91008a"
VERIFIED_APK_55="5db053baf516288798c676702e0b392051cdbdaf8befdde7d5fcb8cb28416801"
VERIFIED_EDITOR_BUNDLE = "e2bfee50ab1116bb13c9599240a60742dca41064a1ea1da93b696366d0b177b3"
EDITOR_BUNDLE = Path("build/p9-editor-bundle/Amadeus-P9-Editor.pyz")


def fingerprint(path):
    with path.open("rb") as stream:
        return __import__("hashlib").file_digest(stream,"sha256").hexdigest()


def run(adb, openssl, broker, serial, *, scenario=None, editor=False, review_reader=False,
        packaged_editor=False, named_apk_sha256=None):
    named = named_apk_sha256 is not None
    if named and (not packaged_editor or not re.fullmatch("[a-z0-9]{64}", named_apk_sha256)):
        raise ValueError("Named APK requires the fixed packaged service and an exact reviewed digest")
    if packaged_editor and (not editor or review_reader):
        raise ValueError("Packaged backend applies only to the separate editor story")
    portable = EDITOR_BUNDLE.resolve(strict=True) if packaged_editor else None
    bundle_digest = fingerprint(portable) if portable else None
    if portable and bundle_digest != VERIFIED_EDITOR_BUNDLE:
        raise ValueError("Use the reviewed #64 mobile editor service bundle")
    if not 1024 < broker < 65536 or broker==5037 or not re.fullmatch(r"emulator-\d{4,5}",serial):
        raise ValueError("Dedicated emulator prerequisites")
    with socket.create_connection(("127.0.0.1",broker),timeout=3):
        pass
    adb,openssl=Path(adb).resolve(strict=True),Path(openssl).resolve(strict=True)
    app = APP + "named" if named else APP + "edit" if editor else APP
    artifact = (Path("build/p9-android-named-editor/Amadeus-P9-Named-Editor.apk") if named else
                Path("build/p9-android-editor/Amadeus-P9-Editor.apk") if editor else APK)
    if review_reader:
        if editor or scenario is not None:
            raise ValueError("Review build is for the standalone reader test")
        artifact = Path("build/p9-android-reader-review")/APK.name
    apk,bundle=artifact.resolve(strict=True),BUNDLE.resolve(strict=True)
    apk_hash=fingerprint(apk)
    if named:
        assert scenario is not None and apk_hash == named_apk_sha256, "Named editor APK digest changed"
    elif editor:
        assert scenario is not None and apk_hash=="4ed4cccd8a269000eef8e17509eb64d06a5cb74cc75a290b5b381ff4bba1331f"
    elif scenario is not None:
        assert apk_hash==VERIFIED_APK_55,"Use the original reviewed #55 APK for this story"
    assert fingerprint(bundle)==VERIFIED_ZIPAPP,"Use the #54 tested zipapp"
    a=[str(adb),"-H","127.0.0.1","-P",str(broker)]
    e={**os.environ,"ANDROID_ADB_SERVER_PORT":str(broker),
       "ADB_SERVER_SOCKET":f"tcp:127.0.0.1:{broker}"}
    def call(args,timeout=18):
        try:
            ret=subprocess.run(args,capture_output=True,env=e,encoding="utf-8",
                               errors="replace",timeout=timeout)
            assert ret.returncode==0,"Dedicated emulator command rejected"
            return ret.stdout
        except subprocess.SubprocessError:
            raise AssertionError("Dedicated emulator command timed out") from None
    rows=[line.split() for line in call(a+["devices"]).splitlines() if line.strip() and "List of devices" not in line]
    assert rows==[[serial,"device"]]
    def device(*args,timeout=18):
        return call(a+["-s",serial,*args],timeout)
    assert device("emu","avd","name").splitlines()[0].strip()=="LinkClean"

    start=monotonic()
    def log(message):
        print(f"{monotonic()-start:.2f}s {message}",flush=True)

    dump_path=f"/data/local/tmp/p9-tls-pilot-{secrets.token_hex(8)}.xml"

    def ui():
        device("shell","uiautomator","dump",dump_path)
        return [n.attrib for n in ET.fromstring(device("shell","cat",dump_path)).iter("node")]
    def sees(text, nodes):
        return any(text in n.get("text","") for n in nodes)
    def wait_for(text,timeout=28):
        end=monotonic()+timeout
        while monotonic()<end:
            snap=ui()
            if sees(text,snap):
                return snap
        raise AssertionError("Missing expected status: "+text)
    def tap(nodes,label,*,desc=False):
        key="content-desc" if desc else "text"
        node=next((n for n in nodes if n.get(key)==label and n.get("enabled")=="true"),None)
        if not node:
            return False
        x,y,r,b=map(int,re.findall(r"\d+",node["bounds"]))
        device("shell","input","tap",str((x+r)//2),str((y+b)//2))
        return True
    def press(text):
        assert tap(wait_for(text),text),"Expected enabled control: "+text
    def input_field(hint,value):
        assert tap(wait_for(hint),hint)
        device("shell","input","text",value)
        report=device("shell","dumpsys","input_method")
        if "mInputShown=true" in report or "mShowRequested=true" in report:
            device("shell","input","keyevent","KEYCODE_BACK")
    def close_our_picker():
        # The probe only runs on its explicit, isolated, disposable LinkClean.
        # If our own Android picker is still open, cancel it before cleanup so
        # the next smoke does not accidentally inspect a different Activity.
        focus=next((line for line in device("shell","dumpsys","window").splitlines()
                    if "mCurrentFocus=" in line), "")
        if re.search(r"com\.(?:google\.)?android\.documentsui/\S*\.picker\.PickActivity",focus):
            device("shell","input","keyevent","KEYCODE_BACK")

    def choose(button,file_name,selected):
        press(button)
        deadline=monotonic()+24
        documents={"com.android.documentsui","com.google.android.documentsui"}
        seen=set()
        while monotonic()<deadline:
            snap=ui()
            seen.update(n.get("package","") for n in snap)
            active=[n for n in snap if n.get("package") in documents]
            if tap(active,file_name):
                break
            if tap(active,"Downloads") or tap(active,"下载"):
                assert tap(wait_for(file_name),file_name),"DocumentsUI file unavailable"
                break
            if any(tap(active,desc,desc=True) for desc in
                   ("Show roots","Open navigation drawer","显示根目录","打开导航抽屉")):
                end=monotonic()+18
                while monotonic()<end:
                    active=[n for n in ui() if n.get("package") in documents]
                    if tap(active,"Downloads") or tap(active,"下载"):
                        break
                else:
                    raise AssertionError("DocumentsUI Downloads missing")
                assert tap(wait_for(file_name),file_name),"DocumentsUI file unavailable"
                break
        else:
            packages=", ".join(sorted(p for p in seen if p))
            raise AssertionError("DocumentsUI storage roots unavailable; scripted foreground packages: "+packages)
        wait_for(selected)

    safe_env={k:v for k,v in os.environ.items() if k not in ("SSLKEYLOGFILE","OPENSSL_CONF","SSL_CERT_FILE","SSL_CERT_DIR")}
    exe=[sys.executable,"-I","-B","-X","utf8",str(bundle)]
    with TemporaryDirectory(prefix="amadeus-android-p9tls-") as directory:
        root=Path(directory)
        password=secrets.token_hex(10)
        tag=secrets.token_hex(4)
        def opens(*args, text_input=None):
            proc=subprocess.run([str(openssl),*map(str,args)],cwd=root,env=safe_env,
                                input=text_input,encoding="utf-8",capture_output=True,timeout=15)
            assert proc.returncode==0,"Local synthetic certificate generation failed"

        for role in ("server","client"):
            opens("req","-x509","-newkey","rsa:2048","-nodes","-sha256","-days","1",
                  "-subj",f"/CN=Disposable {role} P9TLS 55 test CA",
                  "-addext","basicConstraints=critical,CA:TRUE",
                  "-addext","keyUsage=critical,keyCertSign,cRLSign",
                  "-keyout",f"{role}-ca.key","-out",f"{role}-ca.pem")

        def issue(name,ca,server=False,dns=None):
            target=root/name
            target.mkdir()
            key="server.key" if server else "client.key"
            leaf="server.pem" if server else "client.pem"
            ext=root/(name+".ext")
            ext.write_text("basicConstraints=critical,CA:FALSE\n"
                           "keyUsage=critical,digitalSignature,keyEncipherment\n"
                           +(("extendedKeyUsage=serverAuth\nsubjectAltName=IP:127.0.0.1"
                              + (",DNS:" + dns if dns else "") + "\n") if server
                             else "extendedKeyUsage=clientAuth\n"),encoding="ascii")
            opens("req","-new","-newkey","rsa:2048","-nodes","-keyout",f"{name}/{key}",
                  "-out",f"{name}.csr","-subj",f"/CN=Disposable P9TLS fixture {name}")
            opens("x509","-req","-in",f"{name}.csr","-days","1","-sha256","-out",f"{name}/{leaf}",
                  "-CA",f"{ca}-ca.pem","-CAkey",f"{ca}-ca.key","-extfile",ext.name,
                  "-set_serial",{"server":31,"desktop":32,"mobile":33,"reader":34,"wrong-name-server":35}[name])
            shutil.copyfile(root/("client-ca.pem" if server else "server-ca.pem"),
                            target/("client-ca.pem" if server else "server-ca.pem"))
            return target

        server=issue("server","server",True,dns="amadeus-editor.test" if named else None)
        wrong_server=issue("wrong-name-server","server",True,dns="other-editor.test") if named else None
        desktop=issue("desktop","client")
        mobile=issue("mobile","client")
        reader=issue("reader","client") if editor else mobile
        with socket.socket(socket.AF_INET,socket.SOCK_STREAM) as free:
            free.bind(("127.0.0.1",0))
            service_port=free.getsockname()[1]
        config=server/"pilot.json"
        state=root/"state"
        path=root/"identity.p12"
        opens("pkcs12","-export","-in","mobile/client.pem","-inkey","mobile/client.key",
              "-certfile","client-ca.pem","-name","amadeus-synthetic-mobile",
              "-out",path,"-passout","stdin",text_input=password+"\n")
        def command(*args,code=0):
            result=subprocess.run([*exe,*map(str,args)],cwd=root,env=safe_env,encoding="utf-8",
                                  capture_output=True,timeout=10)
            assert result.returncode==code,f"Unexpected status from pilot action {args[0]}"
            return json.loads(result.stdout)

        command("make-config","--output",config,"--pc-cert",desktop/"client.pem",
                "--phone-cert",reader/"client.pem","--port",service_port)
        if wrong_server:
            command("make-config","--output",wrong_server/"pilot.json","--pc-cert",desktop/"client.pem",
                    "--phone-cert",reader/"client.pem","--port",service_port)
        command("init","--state",state)
        if portable:
            check = subprocess.run([sys.executable,"-I","-B","-X","utf8",str(portable),"preflight",
                                    "--config",str(config),"--state",str(state),
                                    "--editor-cert",str(mobile/"client.pem")],cwd=root,
                                   env=safe_env,encoding="utf-8",capture_output=True,timeout=10)
            assert check.returncode==0,"Packaged editor preflight failed"
            verdict = json.loads(check.stdout)
            assert verdict.get("preflight") == "passed" and verdict.get("production_ready") is False
            log("separate packaged editor preflight passed; no source fallback")
        else:
            command("preflight","--config",config,"--state",state)

        @contextmanager
        def service(fault=None, *, alternate=False, wrong_name=False):
            if wrong_name and wrong_server is None:
                raise ValueError("Wrong-name certificate is only for named endpoint proof")
            certificate_config = wrong_server/"pilot.json" if wrong_name else config
            authority = state
            if alternate:
                assert editor and fault is None
                authority = root/"other-state"
                command("init", "--state", authority)
            if fault is not None and (portable or not editor or fault not in ("before", "after")):
                raise ValueError("Fault replay applies to the standalone research process, not the release artifact")
            launch = ([sys.executable,"-B","-X","utf8","-m","amadeus.p9_editor",
                       "--editor-cert",str(mobile/"client.pem")] if editor else [*exe,"serve"])
            if portable:
                assert fingerprint(portable)==bundle_digest
                launch = [sys.executable,"-I","-B","-X","utf8",str(portable),"serve",
                          "--editor-cert",str(mobile/"client.pem")]
            if fault:
                launch[5:6] = ["research.clients.p9_receipt_fault", fault]
            process=subprocess.Popen([*launch,"--config",str(certificate_config),"--state",str(authority)],
                                     cwd=Path(__file__).resolve().parents[2] if editor and not portable else root,
                                     env=safe_env,encoding="utf-8",stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL)
            q=Queue(maxsize=1)
            waiter=Thread(target=lambda:q.put(process.stdout.readline()),daemon=True)
            waiter.start()
            try:
                ready=json.loads(q.get(timeout=8))
                assert ready["ready"]=="loopback-tls-pilot" and ready["port"]==service_port
                if editor:
                    assert ready["scope"]=="reschedule-appointment-v1"
                    assert command("client","--material",reader,"--port",service_port,
                                   "health",code=3)["status"]==403
                yield
                if fault:
                    assert process.wait(timeout=8) == (71 if fault == "before" else 72)
            finally:
                if process.poll() is None:
                    process.terminate()
                process.wait(timeout=8)
                waiter.join(timeout=2)
                process.stdout.close()
                assert not waiter.is_alive()

        def snapshots(*, after_revoke=False):
            assert editor
            def storage(op, *args, code=0):
                if not portable:
                    return command(op,*args,code=code)
                assert fingerprint(portable) == bundle_digest
                launch = [sys.executable,"-I","-B","-X","utf8",str(portable),op,*map(str,args)]
                if op == "preflight":
                    launch.extend(("--editor-cert",str(mobile/"client.pem")))
                out=subprocess.run(launch,cwd=root,env=safe_env,encoding="utf-8",
                                   capture_output=True,timeout=10)
                assert out.returncode==code,f"Packaged storage action {op} unexpected status"
                return json.loads(out.stdout)

            old = root/"pre-revoke"
            if not after_revoke:
                storage("backup", "--state", state, "--output", old)
                storage("verify-backup", "--state", state, "--backup", old)
                return
            rejected = root/"rejected"
            storage("verify-backup", "--state", state, "--backup", old, code=3)
            storage("rebuild", "--state", state, "--backup", old, "--output", rejected, code=3)
            assert not rejected.exists()
            fresh, copy = root/"fresh", root/"inspection"
            storage("backup", "--state", state, "--output", fresh)
            storage("verify-backup", "--state", state, "--backup", fresh)
            result = storage("rebuild", "--state", state, "--backup", fresh, "--output", copy)
            assert result["rebuild"]["inspection_only"] is True
            storage("preflight", "--config", config, "--state", copy, code=3)

        def desk(op,*args):
            data=command("client","--material",desktop,"--port",service_port,op,*args)
            return data["response"]

        def mobile_role(op, *args, code=0):
            return command("client","--material",mobile,"--port",service_port,op,*args,code=code)

        names={name:f"p9tls55-{tag}-{name}.{suffix}" for name,suffix in
               (("wrong-ca","pem"),("server-ca","pem"),("identity","p12"))}
        transfer={"wrong-ca":root/"client-ca.pem","server-ca":root/"server-ca.pem","identity":path}
        guest=f"tcp:{service_port}"
        assert guest not in device("reverse","--list"),"Refuse existing emulator mapping"
        pushed=[]
        mapped=False
        try:
            device("install","-r",str(apk),timeout=160)
            for name,local in transfer.items():
                target="/sdcard/Download/"+names[name]
                device("push",str(local),target)
                pushed.append(target)
            device("reverse","--no-rebind",guest,guest)
            mapped=True
            device("shell","am","force-stop",app)
            device("shell","am","start","-W","-n",app+"/"+APP+".Main")
            wait_for("未连接")
            assert fingerprint(bundle)==VERIFIED_ZIPAPP and fingerprint(apk)==apk_hash
            log("actual independent Android APK opens unbound; no injected configuration")

            def restart_editor():
                assert editor
                device("shell","am","force-stop",app)
                device("shell","am","start","-W","-n",app+"/"+APP+".Main")
                return wait_for("有改期待核对")

            def login(ca,expect,*,profile=None):
                if named:
                    assert profile is not None
                    name=f"p9-profile-{tag}-{secrets.token_hex(4)}.json"
                    local=root/name
                    local.write_text(json.dumps(profile),encoding="utf-8")
                    guest_profile="/sdcard/Download/"+name
                    pushed.append(guest_profile)
                    device("push",str(local),guest_profile)
                    choose("选择试点配置",name,"配置已选择")
                choose("选择 CA",names[ca],"CA 已选择")
                choose("选择身份",names["identity"],"身份已选择")
                if not named and not sees(str(service_port),ui()):
                    input_field("端口",str(service_port))
                input_field("身份密码",password)
                press("连接")
                return wait_for(expect,timeout=25)

            if scenario is not None:
                scenario(bundle=bundle, material=desktop, port=service_port, desk=desk, mobile_role=mobile_role,
                         service=service, press=press, login=login, wait_for=wait_for,
                         sees=sees, snapshot=ui, log=log,
                         **({"input_field":input_field, "restart_editor":restart_editor, "snapshots":snapshots} if editor else {}),
                         **({"fixture_ca_sha":sha256(ssl.PEM_cert_to_DER_cert(
                             (root/"server-ca.pem").read_text(encoding="ascii"))).hexdigest()} if named else {}))
            else:
                with service():
                    epoch=desk("health")["epoch"]
                    desk("checkpoint","--epoch",epoch)
                    second=desk("put","--epoch",epoch,"--sequence",1,"--revision",0,
                                "--subject","sample-appointment","--day",2,"--phase","planned")
                    assert second["seq"]==1
                    desk("put","--epoch",epoch,"--sequence",2,"--revision",0,
                         "--subject","sample-project","--day",5,"--phase","planned")
                    assert not sees("D+",login("wrong-ca","连接失败"))
                    log("Android explicit wrong CA rejected; empty projection")
                    logged=login("server-ca","已连接")
                    assert not sees("D+",logged),"no automatic view download"
                    press("同步")
                    connected=wait_for("D+5")
                    assert sees("D+2",connected) and sees("已同步",connected)
                    assert not any(n.get("text") in ("发送","提交","写入","暂存改期","确认改期") for n in connected)
                    log("Android explicit TLS + selected certificate read both synthetic samples")
                    revoked=desk("revoke","--epoch",epoch,"--sequence",3,"--revision",1,
                                 "--subject","sample-appointment")
                    assert revoked["seq"]==3
                    press("同步")
                    before=wait_for("待确认撤销")
                    assert sees("已撤销 sample-appointment",before) and not sees("D+2",before) and not sees("D+5",before)
                    press("确认撤销")
                    wait_for("已撤销")
                    press("同步")
                    current=wait_for("D+5")
                    assert not sees("D+2",current)
                    log("withdrawal shown first, explicit mobile ACK, only unaffected sample visible")
                press("同步")
                assert not sees("D+5",wait_for("连接失败"))
                with service():
                    assert desk("health")["epoch"]==epoch
                    assert not sees("D+",wait_for("连接失败"))
                    login("server-ca","已连接")
                    press("同步")
                    recovered=wait_for("D+5")
                    assert not sees("D+2",recovered)
                    press("断开")
                    assert not sees("D+",wait_for("未连接"))
                log("service restart needed explicit re-selection; withdrawn sample absent; disconnect cleared view")
        finally:
            close_our_picker()
            device("shell","am","force-stop",app)
            if mapped:
                device("reverse","--remove",guest)
            device("shell","rm","-f",dump_path,*pushed)
            assert guest not in device("reverse","--list")
    log(("WINDOWS AND ANDROID P9 TLS AGENDA PASSED" if scenario is not None
         else "ANDROID P9 TLS PILOT PASSED") + "; owned service, test files and bridge closed")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port",type=int,required=True)
    parser.add_argument("--serial",required=True)
    parser.add_argument("--adb",default=r"D:\Code\AndroidSDK\platform-tools\adb.exe")
    parser.add_argument("--openssl",default=r"D:\Code\Git\mingw64\bin\openssl.exe")
    parser.add_argument("--review-reader",action="store_true")
    opts=parser.parse_args()
    run(opts.adb,opts.openssl,opts.port,opts.serial,review_reader=opts.review_reader)

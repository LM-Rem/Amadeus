"""User-operated SAF workflow smoke in a newly created, network-restricted Android emulator."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import secrets
import socket
import subprocess
import tempfile
import time
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parents[2]
APK_DIR = ROOT / "build/p9-android-private-editor"
V1 = APK_DIR / "Amadeus-P9-Private-Editor.apk"
V2 = APK_DIR / "Amadeus-P9-Private-Editor-v2.apk"
V1_SHA = "3a62dd4458dbc9064cef52d76c6a3b5cf698f94041a432110a3e024640a84486"
APP = "org.amadeus.p9tlsprivate"
ACTIVITY = APP + "/org.amadeus.p9tls.Main"
SDK = Path("D:/Code/AndroidSDK")
OPENSSL = Path("D:/Code/Git/mingw64/bin/openssl.exe")
DOCS = {"com.android.documentsui", "com.google.android.documentsui"}
RC = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0


class DedicatedAdbFailure(AssertionError):
    def __init__(self, kind, detail):
        super().__init__(f"{detail} ({kind})")
        self.kind = kind


def adb_failure_kind(output):
    """Classify only startup messages; never put raw stdout/stderr in fixture logs."""
    lowered = output.lower()
    if any(value in lowered for value in ("device offline", "no devices/emulators found", "transport error",
                                          "failed to read response", "error: closed")):
        return "guest-transport-not-ready"
    if ("device " in lowered and "not found" in lowered):
        return "guest-transport-not-ready"
    if any(value in lowered for value in ("can't find service", "cannot find service", "service not ready",
                                          "system is not ready")):
        return "guest-service-not-ready"
    return "adb-command-failed"


GUEST_SETUP = (
    ("wifi-off", ("svc", "wifi", "disable")),
    ("data-off", ("svc", "data", "disable")),
    ("airplane-on", ("cmd", "connectivity", "airplane-mode", "enable")),
    ("wake-display", ("input", "keyevent", "KEYCODE_WAKEUP")),
    ("dismiss-lockscreen", ("wm", "dismiss-keyguard")),
)
RETRYABLE_SETUP = {"guest-transport-not-ready", "guest-service-not-ready", "guest-command-timeout"}


def prepare_owned_guest(device, owned_ready, announce, *, monotonic=time.monotonic, delay=time.sleep):
    """Wait out known adbd/framework start-up gaps without ever skipping a check."""
    deadline = monotonic() + 36
    for phase, args in GUEST_SETUP:
        for attempt in range(1, 4):
            remain = deadline - monotonic()
            if remain <= 0:
                raise RuntimeError(f"Owned guest setup timed out before {phase}; APK not installed")
            try:
                if not owned_ready():
                    raise DedicatedAdbFailure("guest-transport-not-ready", "Dedicated guest not ready")
                remain = deadline - monotonic()
                if remain <= 0:
                    raise RuntimeError(f"Owned guest setup timed out before {phase}; APK not installed")
                device("shell", *args, timeout=min(7, remain))
                announce(f"Restricted guest setup: {phase} complete.")
                break
            except subprocess.TimeoutExpired:
                reason = "guest-command-timeout"
            except DedicatedAdbFailure as failure:
                reason = failure.kind
            if reason not in RETRYABLE_SETUP or attempt == 3:
                raise RuntimeError(f"Owned guest setup failed at {phase}: {reason}; APK not installed")
            announce(f"Restricted guest setup: {phase} retry after {reason}.")
            delay(min(.8, max(0, deadline-monotonic())))

def run(broker, console, expected, *, scenario=None):
    assert sha256(V1.read_bytes()).hexdigest() == V1_SHA
    assert re.fullmatch(r"[0-9a-f]{64}", expected) and sha256(V2.read_bytes()).hexdigest() == expected
    return _run_isolated(broker, console, scenario=scenario)


def run_linkclean(broker, console, scenario, *, settled_guest=False):
    """Run a caller's synthetic scenario without requiring the P9 editor fixtures."""
    if not callable(scenario) or not __debug__:
        raise ValueError("LinkClean requires a scenario and enabled assertions")
    return _run_isolated(broker, console, scenario=scenario, settled_guest=settled_guest)


def _run_isolated(broker, console, *, scenario, settled_guest=False):
    if not (5200 <= broker <= 5299 and 5600 <= console <= 5680 and console % 2 == 0):
        raise ValueError("Use dedicated non-default test ports")
    for port in (broker, console, console+1):
        with socket.socket() as guard:
            if os.name == "nt": guard.setsockopt(socket.SOL_SOCKET,socket.SO_EXCLUSIVEADDRUSE,1)
            guard.bind(("127.0.0.1",port))
    with tempfile.TemporaryDirectory(dir=ROOT/"build", prefix="p9-selection-avd-") as temporary:
        root = Path(temporary).resolve()
        assert root.parent == (ROOT/"build").resolve() and root.name.startswith("p9-selection-avd-")
        avd = root/"LinkClean.avd"
        avd.mkdir()
        (root/"LinkClean.ini").write_text(
            f"avd.ini.encoding=UTF-8\npath={avd.as_posix()}\n",encoding="ascii")
        (avd/"config.ini").write_text(
            "AvdId=LinkClean\navd.ini.displayname=LinkClean\nabi.type=x86_64\n"
            "hw.cpu.arch=x86_64\nhw.cpu.ncore=4\nhw.ramSize=3072\n"
            "hw.lcd.width=900\nhw.lcd.height=1800\nhw.lcd.density=240\n"
            "hw.gpu.enabled=yes\nhw.keyboard=yes\nPlayStore.enabled=true\n"
            "hw.camera.back=none\nhw.camera.front=none\n"
            "tag.id=google_apis_playstore\ntag.display=Google Play\n"
            "image.sysdir.1=system-images/android-37.0/google_apis_playstore/x86_64/\n"
            "disk.dataPartition.size=3072M\nfastboot.forceColdBoot=yes\n",
            encoding="ascii")
        serial=f"emulator-{console}"
        env={**os.environ,"ANDROID_SDK_ROOT":str(SDK),"ANDROID_HOME":str(SDK),
             "ANDROID_AVD_HOME":str(root),"ANDROID_USER_HOME":str(root),
             "ANDROID_EMULATOR_HOME":str(root),"ANDROID_ADB_SERVER_PORT":str(broker),
             "ADB_SERVER_SOCKET":f"tcp:127.0.0.1:{broker}"}
        for name in ("SSLKEYLOGFILE","OPENSSL_CONF","SSL_CERT_FILE","SSL_CERT_DIR","HTTP_PROXY","HTTPS_PROXY","http_proxy","https_proxy","ADB_VENDOR_KEYS"):
            env.pop(name,None)
        adb=str(SDK/"platform-tools/adb.exe")
        base=[adb,"-H","127.0.0.1","-P",str(broker)]
        def call(*args,timeout=18):
            process=subprocess.run(args, env=env, cwd=root, capture_output=True,
                                   encoding="utf-8",errors="replace",timeout=timeout,creationflags=RC)
            if process.returncode != 0:
                raise DedicatedAdbFailure(adb_failure_kind(process.stdout + "\n" + process.stderr),
                                          f"Dedicated command failed: {Path(args[0]).name}")
            return process.stdout
        def device(*args,timeout=18):
            return call(*base,"-s",serial,*args,timeout=timeout)
        def announce(s):
            print(s,flush=True)
        def wait(predicate,deadline=35,reason="Expected emulator state"):
            end=time.monotonic()+deadline
            while time.monotonic()<end:
                try:
                    result=predicate()
                    if result: return result
                except (AssertionError,subprocess.TimeoutExpired):
                    pass
                time.sleep(.25)
            raise RuntimeError(reason)
        p = None
        verified = False
        tag = secrets.token_hex(4)
        with (root/"avd.log").open("wb") as log:
            # Windows emulator helpers can inherit and hold stdout files after normal shutdown.
            output = log if scenario is None else subprocess.DEVNULL
            child_workdir = root if scenario is None else root.parent
            broker_process=subprocess.Popen([adb,"-P",str(broker),"nodaemon","server"],
                                            cwd=child_workdir,env=env,stdout=output,stderr=output,creationflags=RC)
            try:
                def empty_broker():
                    with socket.create_connection(("127.0.0.1",broker),timeout=1):
                        pass
                    return call(*base,"devices").strip() == "List of devices attached"
                # Startup closes the proof socket without issuing any ADB request until this broker is up.
                wait(lambda: (broker_process.poll() is not None) or _ready(empty_broker), deadline=15)
                assert broker_process.poll() is None and empty_broker()
                emulator=SDK/"emulator/emulator.exe"
                p=subprocess.Popen([str(emulator),"-avd","LinkClean","-port",str(console),
                                    "-no-window","-no-audio","-no-boot-anim","-no-snapshot",
                                    "-gpu","swiftshader_indirect","-no-metrics",
                                    "-feature","-Wifi","-qemu","-net","user,restrict=on"],
                                   cwd=child_workdir,env=env,stdout=output,stderr=output,creationflags=RC)
                def booted(timeout=18):
                    rows=[r.split() for r in call(*base,"devices",timeout=timeout).splitlines() if r.strip() and "List of devices" not in r]
                    return rows==[[serial,"device"]] and device("shell","getprop","sys.boot_completed",timeout=timeout).strip()=="1"
                wait(booted,deadline=135,reason="Owned restricted LinkClean failed to boot")
                assert device("emu","avd","name").splitlines()[0].strip()=="LinkClean"
                verified=True
                if settled_guest:
                    def same_owned_guest():
                        if p.poll() is not None or not booted(timeout=3):
                            return False
                        services = set(device("shell", "cmd", "-l", timeout=5).split())
                        return {"connectivity", "input", "window"} <= services

                    prepare_owned_guest(device,same_owned_guest,announce)
                else:
                    for _, args in GUEST_SETUP:
                        device("shell",*args)
                assert not device("reverse","--list").strip()
                assert "default" not in device("shell","ip","route","show")
                announce("Restricted dedicated emulator ready, no guest route or port reverse")
                if scenario is not None:
                    scenario(device,announce,root)
                    return
                assert "Success" in device("install",str(V1),timeout=28)
                info=device("shell","dumpsys","package",APP)
                old_uid=re.search(r"(?:userId|appId)=(\d+)",info).group(1)
                assert "versionCode=1" in info
                assert "Success" in device("install","-r",str(V2),timeout=28)
                info=device("shell","dumpsys","package",APP)
                assert re.search(r"(?:userId|appId)=(\d+)",info).group(1)==old_uid and "versionCode=2" in info
                announce("Real APK upgrade in-place: same application UID, version 1 to 2")

                password=secrets.token_hex(8)
                def opens(*args, stdin=None):
                    r=subprocess.run([str(OPENSSL),*args], cwd=root,env=env,input=stdin,
                                     capture_output=True,text=True,timeout=15,creationflags=RC)
                    assert r.returncode==0,"Synthetic credential fixture generation failed"
                    return r.stdout
                ca=root/(tag+"-server-ca.pem")
                identity=root/(tag+"-mobile.p12")
                profile=root/(tag+"-profile.json")
                other=root/(tag+"-other-profile.json")
                opens("req","-x509","-newkey","rsa:2048","-nodes","-days","1","-sha256",
                      "-subj","/CN=Only Synthetic SAF CA","-addext","basicConstraints=critical,CA:TRUE",
                      "-keyout","ca.key","-out",ca.name)
                opens("req","-x509","-newkey","rsa:2048","-nodes","-days","1","-sha256",
                      "-subj","/CN=Only Synthetic SAF Mobile","-keyout","mobile.key","-out","mobile.pem")
                opens("pkcs12","-export","-inkey","mobile.key","-in","mobile.pem","-out",identity.name,
                      "-passout","stdin",stdin=password+"\n")
                der=subprocess.run([str(OPENSSL),"x509","-in",str(ca),"-outform","DER"],cwd=root,
                                   env=env,capture_output=True,check=True,timeout=10,creationflags=RC).stdout
                config={"schema":1,"mode":"private-editor-synthetic-v1","server_name":"amadeus-editor.test",
                        "address":"10.77.70.2","port":46970,"lineage":secrets.token_hex(16),
                        "ca_sha256":sha256(der).hexdigest()}
                profile.write_text(json.dumps(config),encoding="ascii")
                other.write_text(json.dumps({**config,"lineage":secrets.token_hex(16)}),encoding="ascii")
                for file in (ca,identity,profile,other):
                    device("push",str(file),f"/sdcard/Download/{file.name}")
                dump=f"/data/local/tmp/p9-70-{tag}.xml"
                def ui():
                    device("shell","uiautomator","dump",dump,timeout=12)
                    return list(ET.fromstring(device("shell","cat",dump)).iter("node"))
                def visible(expected, *, nodes=None):
                    return any(expected in n.get("text","") for n in (nodes if nodes is not None else ui()))
                def page(expected, timeout=24):
                    return wait(lambda: _when_visible(ui,visible,expected),deadline=timeout,
                                reason="Missing expected interface: "+expected)
                def tap(nodes,label,desc=False):
                    key="content-desc" if desc else "text"
                    for node in nodes:
                        if node.get(key)==label and node.get("enabled")=="true":
                            x,y,w,h=map(int,re.findall(r"\d+",node.get("bounds","")))
                            device("shell","input","tap",str((x+w)//2),str((y+h)//2))
                            return True
                    return False
                def press(label):
                    assert tap(page(label),label), "Expected enabled control: "+label
                def choose(label,file,status):
                    press(label)
                    started=time.monotonic()
                    while time.monotonic()-started<28:
                        nodes=[n for n in ui() if n.get("package") in DOCS]
                        if tap(nodes,file.name): break
                        if tap(nodes,"Downloads") or tap(nodes,"下载"):
                            assert tap(page(file.name),file.name)
                            break
                        for title in ("Show roots","Open navigation drawer","显示根目录","打开导航抽屉"):
                            if tap(nodes,title,desc=True): break
                    else:
                        raise RuntimeError("Real DocumentsUI did not allow opening the fixture")
                    page(status)
                def launch():
                    device("shell","am","start","-n",ACTIVITY)
                def prepared():
                    nodes=page("配置已选择")
                    for text in ("CA 已选择","身份已选择","身份密码"):
                        assert visible(text,nodes=nodes), "Grant did not survive: "+text
                    assert "仅本次" not in "".join(n.get("text","") for n in nodes)
                    assert not visible("D+",nodes=nodes)
                    return nodes
                def password_entry(value):
                    press("身份密码")
                    device("shell","input","text",value)
                    report=device("shell","dumpsys","input_method")
                    if "mInputShown=true" in report or "mShowRequested=true" in report:
                        device("shell","input","keyevent","KEYCODE_BACK")
                launch()
                choose("选择试点配置", profile,"配置已选择")
                choose("选择 CA",ca,"CA 已选择")
                choose("选择身份",identity,"身份已选择")
                prepared()
                device("shell","input","keyevent","KEYCODE_HOME")
                launch()
                prepared()
                password_entry("synthetic_wrong")
                press("连接")
                page("连接失败：请检查 CA、身份文件及身份密码")
                prepared()
                password_entry(password)
                press("连接")
                page("连接失败：",timeout=20)
                prepared()
                announce("Three real SAF grants survived picker transitions, Home and failed connections; password cleared")
                old_pid=device("shell","pidof",APP).strip()
                device("shell","am","force-stop",APP)
                launch()
                prepared()
                assert old_pid and device("shell","pidof",APP).strip()!=old_pid
                announce("After force-stop and fresh process, all three verified selections restored without a connection")
                device("shell","rm",f"/sdcard/Download/{ca.name}")
                password_entry(password)
                press("连接")
                nodes=page("CA 文件已不可读，请仅重选 CA")
                assert visible("CA 未选择",nodes=nodes) and visible("身份已选择",nodes=nodes)
                device("push",str(ca),f"/sdcard/Download/{ca.name}")
                choose("选择 CA",ca,"CA 已选择")
                choose("选择试点配置",other,"已切换试点，须为新试点选择 CA 和身份")
                nodes=page("CA 未选择")
                assert visible("身份未选择",nodes=nodes)
                choose("选择 CA",ca,"CA 已选择")
                choose("选择身份",identity,"身份已选择")
                press("清除已选文件")
                page("已清除已选文件")
                device("shell","am","force-stop",APP)
                launch()
                nodes=page("配置未选择")
                assert visible("CA 未选择",nodes=nodes) and visible("身份未选择",nodes=nodes)
                grants=device("shell","dumpsys","uri_grants")
                assert not any(tag in line for line in grants.splitlines()), "Synthetic document permissions still retained"
                announce("Missing CA invalidated only itself; changed ledger invalidated old role; Clear revoked all grants")
                announce("P9 ANDROID PRIVATE SELECTION SMOKE PASSED")
            finally:
                if verified and p is not None and p.poll() is None:
                    try: device("emu","kill")
                    except Exception: pass
                for child in (p,broker_process):
                    if child is not None and child.poll() is None:
                        try: child.wait(25 if child is p else 7)
                        except subprocess.TimeoutExpired:
                            child.terminate()
                            child.wait(5)
                if not verified:
                    tail=(root/"avd.log").read_text(encoding="utf-8",errors="replace").splitlines()
                    print("\n".join(tail[-8:]),flush=True)

def _ready(predicate):
    try: return predicate()
    except OSError: return False

def _when_visible(ui,visible,text):
    nodes=ui()
    return nodes if visible(text,nodes=nodes) else None

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--broker",type=int,required=True)
    cli.add_argument("--console",type=int,required=True)
    cli.add_argument("--sha256",required=True)
    args=cli.parse_args()
    run(args.broker,args.console,args.sha256)

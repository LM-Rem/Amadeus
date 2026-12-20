"""Short actual Pocket agenda-withdrawal replay, with no model or audio tests."""
import argparse
import os
from pathlib import Path
import re
import socket
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import xml.etree.ElementTree as ET

from amadeus.phone import Bridge, Link, PORT
from amadeus.playback import Speaker
from amadeus.providers import Mock
from amadeus.session import Session
from research.clients.pocket_story_gate import wait

APP = "org.amadeus.pocket"
APK = Path("build/Amadeus-Pocket-Connected-x86_64.apk")

def run(adb, port, serial):
    if not 1024 < port < 65536 or port==5037 or not re.fullmatch(r"emulator-[0-9]{4,5}", serial):
        raise ValueError("Require isolated ADB and disposable emulator")
    with socket.create_connection(("127.0.0.1",port),timeout=2):
        pass
    command=[adb,"-H","127.0.0.1","-P",str(port)]
    env={**os.environ,"ANDROID_ADB_SERVER_PORT":str(port),"ADB_SERVER_SOCKET":f"tcp:127.0.0.1:{port}"}
    def adb_call(args, timeout=20):
        try:
            result=subprocess.run(command+args,timeout=timeout,env=env,capture_output=True,encoding="utf-8")
        except (subprocess.SubprocessError, OSError):
            raise RuntimeError("Isolated ADB transport unavailable") from None
        if result.returncode:
            # Do not include command arguments (which can hold a pairing code).
            found=(result.stderr+" "+result.stdout).casefold()
            phrases=("cannot bind","cannot rebind","already bound","connection refused","closed","offline",
                     "device not found","more than one","transport","unknown","not supported")
            diagnosis=next((x for x in phrases if x in found),"no safe diagnostic")
            operation=args[2] if len(args)>2 else args[0]
            raise RuntimeError(f"Isolated ADB {operation}, exit {result.returncode}: {diagnosis}")
        return result.stdout
    rows=[x.split() for x in adb_call(["devices"]).splitlines() if x.strip() and "List of devices" not in x]
    assert rows==[[serial,"device"]]
    def device(*args, timeout=20):
        return adb_call(["-s",serial,*args],timeout)
    assert device("emu","avd","name").splitlines()[0].strip()=="LinkClean"
    guest=f"tcp:{PORT}"
    assert guest not in device("reverse","--list")
    start=monotonic()
    def log(line):
        print(f"{monotonic()-start:.3f}s {line}",flush=True)
    def ui():
        xml="/data/local/tmp/pocket50-agenda.xml"
        device("shell","uiautomator","dump",xml)
        return [n.attrib for n in ET.fromstring(device("shell","cat",xml)).iter("node")
                if n.get("package")==APP]
    def see(text, timeout=35):
        end=monotonic()+timeout
        while monotonic()<end:
            nodes=ui()
            if any(text in node.get("text","") for node in nodes):
                return nodes
        raise AssertionError("Expected synthetic Pocket UI: "+text)
    def tap(ui_nodes,label):
        node=next(n for n in ui_nodes if n.get("text")==label and n.get("enabled")=="true")
        x,y,r,b=map(int,re.findall(r"\d+",node["bounds"]))
        device("shell","input","tap",str((x+r)//2),str((y+b)//2))
    def restart():
        device("shell","am","force-stop",APP)
        device("shell","am","start","-W","-n",APP+"/.PocketActivity")

    log("isolated read-only LinkClean emulator ready")
    device("install","-r",str(APK),timeout=150)
    restart()
    see("改期草稿")

    with TemporaryDirectory(prefix="amadeus-pocket-50-") as tmp:
        session=Session(Path(tmp)/"agenda.sqlite",Mock(0))
        speaker=Speaker(lambda *_:None)
        link=Link(session,speaker)
        session.link=link
        probes, counts = {}, {}
        decisions=[]
        handle=link.handle
        def trace(raw):
            _, op, _, key, _ = raw.split(b"\t",4)
            result=handle(raw)
            status=result[0].split(b"\t",1)[0].decode()
            if op==b"pocket_check":
                probes[key]=None
                counts[status]=counts.get(status,0)+1
            if (op==b"pocket_result" and key in probes and not probes[key]
                    and status not in ("pending","busy","unknown")):
                probes[key]=status
                if not decisions or decisions[-1]!=status:
                    decisions.append(status)
                    log(f"Bridge pocket_check -> {status}")
            return result
        link.handle=trace
        bridge=Bridge(link,0)
        bound=False
        def reverse(enabled):
            nonlocal bound
            if enabled:
                device("reverse","--no-rebind",guest,f"tcp:{bridge.server_address[1]}")
            elif bound:
                device("reverse","--remove",guest)
            bound=enabled
        def action(name,value=None):
            session.request(name,value)
            return wait(session)
        def cache(expected):
            end=monotonic()+22
            while monotonic()<end:
                state=action("center",("system","",None))["center"].cache_status
                if "已登记 1 个安装" in state and expected in state:
                    log("PC cache: "+expected)
                    return
                sleep(.5)
            raise AssertionError("Expected PC cache: "+expected)
        def connect():
            code=link.pocket.code
            assert code is not None
            tap(see("连接电脑记忆"),"连接电脑记忆")
            input=next(n for n in see("取消") if n.get("class")=="android.widget.EditText" and n.get("password")=="true")
            x,y,r,b=map(int,re.findall(r"\d+",input["bounds"]))
            device("shell","input","tap",str((x+r)//2),str((y+b)//2))
            device("shell","input","text",code)
            if "mInputShown=true" in device("shell","dumpsys","input_method"):
                device("shell","input","keyevent","KEYCODE_BACK")
            tap(see("取消"),"连接")
            see("电脑近期安排")
        def select(label,due):
            tap(see("改期草稿"),"改期草稿")
            tap(see("选一项安排留作草稿"),label+" · "+due)
            tap(see("保存草稿"),"保存草稿")
            tap(see("草稿已加密保存"),"知道了")
        def inspect_offline(label, retained):
            restart()
            tap(see("改期草稿"),"改期草稿")
            nodes=see("关闭" if retained else "先连接电脑")
            text="\n".join(n.get("text","") for n in nodes)
            if retained:
                assert "改期草稿 · "+label in text and "删除草稿" in text
                tap(nodes,"关闭")
            else:
                assert "删除草稿" not in text and "改期草稿 · "+label not in text
                tap(nodes,"知道了")
            log("cold offline encrypted draft "+("retained" if retained else "absent"))
        try:
            wait(session)
            assert "maintained" in action("maintenance","BACKUP")
            action("send","明天有面试")
            action("send","后天有会议")
            plans,_=action("agenda")["agenda"]
            dates={p.key:p.due for p in plans}
            assert {"面试","会议"}<=dates.keys(), "synthetic agenda fixtures missing"
            assert link.authorize_pocket()
            reverse(True)
            connect()

            select("面试",dates["面试"])
            cache("仍有草稿 1")
            reverse(False)
            inspect_offline("面试",True)
            action("forget","面试")
            cache("待核对 1")

            reverse(True)
            connect()
            see("电脑原安排已撤回，已清除本机草稿")
            assert "retired" in decisions
            cache("上次报告为空 1")
            reverse(False)
            inspect_offline("面试",False)
            log("same archive: withdrawn draft absent after a second app cold start")

            reverse(True)
            connect()
            select("会议",dates["会议"])
            cache("仍有草稿 1")
            assert "current" in decisions
            reverse(False)
            inspect_offline("会议",True)
            log("unrelated live-source draft remains after reconnection and cold start")

            # Reproduce #49's owner change exactly: a new backup replaces the
            # archive token before this second original source is withdrawn.
            assert "maintained" in action("maintenance","BACKUP")
            action("forget","会议")
            reverse(True)
            connect()
            see("无法核对草稿来源，草稿保留")
            assert decisions[-1]=="unverified"
            reverse(False)
            inspect_offline("会议",True)
            log("rotated archive: explicit unverified receipt; encrypted draft safely preserved")
        finally:
            reverse(False)
            bridge.close()
            session.request("exit")
            session.worker.join(8)
            speaker.close()
            assert not session.worker.is_alive()
    log("POCKET DRAFT RETIREMENT SHORT REPLAY PASSED")


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--adb",default=r"D:\Code\AndroidSDK\platform-tools\adb.exe")
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--serial", required=True)
    args=parser.parse_args()
    run(args.adb,args.port,args.serial)

"""Pocket Connected UI smoke, only against the named disposable LinkClean emulator."""
import argparse
from datetime import datetime,timedelta,timezone
import re
import subprocess
import time
import xml.etree.ElementTree as ET

from pathlib import Path
from tempfile import TemporaryDirectory
from amadeus.phone import PORT, Link, Bridge
from amadeus.playback import Speaker
from amadeus.providers import Mock
from amadeus.session import Session


def run(adb, port, serial):
    if not re.fullmatch(r"emulator-\d+",serial):
        raise ValueError("Requires disposable emulator")
    def device(*args, timeout=25):
        return subprocess.check_output([adb,"-P",str(port),"-s",serial,*args], timeout=timeout).decode("utf-8")
    assert device("emu","avd","name").splitlines()[0].strip()=="LinkClean"
    assert str(PORT) not in device("reverse","--list")
    app="org.amadeus.pocket"
    def ui():
        p="/data/local/tmp/pocket-connected.xml"
        device("shell","uiautomator","dump",p)
        return [n.attrib for n in ET.fromstring(device("shell","cat",p)).iter("node")]
    def tap(nodes,label):
        n=next(n for n in nodes if n.get("text")==label and n["enabled"]=="true")
        x,y,r,b=map(int,re.findall(r"\d+",n["bounds"]))
        device("shell","input","tap",str((x+r)//2),str((y+b)//2))
    def show(label, timeout=35):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            page=ui()
            if any(label in n.get("text","") for n in page):
                return page
        raise AssertionError("Missing expected UI: "+label)
    device("install","-r","build/Amadeus-Pocket-Connected-x86_64.apk",timeout=180)
    device("shell","am","force-stop",app)
    device("shell","am","start","-W","-n",app+"/.PocketActivity")
    show("What is 2 plus 3?",120)
    with TemporaryDirectory() as tmp:
        speaker=Speaker(lambda *_:None)
        session=Session(Path(tmp)/"connected.sqlite",Mock(0))
        link=Link(session,speaker)
        session.link=link
        def wait():
            events={}
            while True:
                kind,value=session.events.get(timeout=15)
                if kind in ("error","fatal"):
                    raise AssertionError(str(value))
                events[kind]=value
                if kind=="ready":
                    return events
        bridge=None
        bound=False
        try:
            wait()
            session.request("maintenance","BACKUP")
            wait()
            session.request("send","明天有面试")
            wait()
            code=link.authorize_pocket()
            session.request("link")
            bridge=Bridge(link)
            device("reverse","--no-rebind",f"tcp:{PORT}",f"tcp:{PORT}")
            bound=True
            def pair_phone():
                tap(show("连接电脑记忆"),"连接电脑记忆")
                page=show("取消")
                node=next(n for n in page if n.get("class")=="android.widget.EditText" and n.get("password")=="true")
                x,y,r,b=map(int,re.findall(r"\d+",node["bounds"]))
                device("shell","input","tap",str((x+r)//2),str((y+b)//2))
                device("shell","input","text",code)
                tap(show("取消"),"连接")
            pair_phone()
            show("面试")
            print("Observed live PC agenda",flush=True)
            for _ in range(12):
                session.request("center",("pocket","",None))
                page=wait()["center"]
                if any(row.value.question=="What is 2 plus 3?" for row in page.rows):
                    break
                time.sleep(1)
            else:
                raise AssertionError("Pocket row not committed by Session")
            tap(show("改期草稿"),"改期草稿")
            page=show("选一项安排留作草稿")
            choice=next(n["text"] for n in page if n.get("text","").startswith("面试 · "))
            tap(page,choice)
            tap(show("保存草稿"),"保存草稿")
            tap(show("草稿已加密保存"),"知道了")
            tap(show("断开电脑记忆"),"断开电脑记忆")
            device("reverse","--remove",f"tcp:{PORT}")
            bound=False
            print("Selected one encrypted draft and disconnected USB reverse",flush=True)
            tap(show("改期草稿"),"改期草稿")
            tap(show("修改草稿日期"),"修改草稿日期")
            node=next(n for n in show("保存草稿") if n.get("class")=="android.widget.EditText")
            x,y,r,b=map(int,re.findall(r"\d+",node["bounds"]))
            device("shell","input","tap",str((x+r)//2),str((y+b)//2))
            device("shell","input","keyevent","123",*(["67"]*10))
            due=(datetime.now(timezone(timedelta(hours=8))).date()+timedelta(days=5)).isoformat()
            device("shell","input","text",due)
            tap(show("保存草稿"),"保存草稿")
            tap(show("草稿已加密保存"),"知道了")
            device("shell","am","force-stop",app)
            device("shell","am","start","-W","-n",app+"/.PocketActivity")
            tap(show("改期草稿"),"改期草稿")
            assert not any(n.get("text")=="核对并提交" for n in show(due))
            tap(show("关闭"),"关闭")
            device("reverse","--no-rebind",f"tcp:{PORT}",f"tcp:{PORT}")
            bound=True
            pair_phone()
            show("面试")
            session.request("agenda")
            assert wait()["agenda"][0][0].due!=due
            print("Draft survived restart without automatic submission",flush=True)
            tap(show("改期草稿"),"改期草稿")
            tap(show("核对并提交"),"核对并提交")
            tap(show("确认提交"),"确认提交")
            tap(show("电脑已确认"),"知道了")
            session.request("agenda")
            assert wait()["agenda"][0][0].due==due
            session.request("forget","面试")
            wait()
            assert not any("面试" in n.get("text","") for n in show("暂无"))
            tap(show("私密"),"私密")
            private=show("返回普通")
            assert not any(n.get("text")=="连接电脑记忆" and n["enabled"]=="true" for n in private)
            assert not any("电脑近期安排" in n.get("text","") for n in private)
            print("Connected APK + actual PC Session/USB/DPAPI: same-signature history, pair, upload, offline encrypted draft restart, no auto commit, confirm, agenda withdrawal, private wipe OK.")
        finally:
            if bound:
                device("reverse","--remove",f"tcp:{PORT}")
            if bridge is not None:
                bridge.close()
            session.request("exit")
            session.worker.join(5)
            speaker.close()

if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--adb",default=r"D:\Code\AndroidSDK\platform-tools\adb.exe")
    cli.add_argument("--port",type=int,required=True)
    cli.add_argument("--serial",required=True)
    args=cli.parse_args()
    run(args.adb,args.port,args.serial)


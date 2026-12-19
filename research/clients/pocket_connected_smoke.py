"""Pocket Connected UI smoke, only against the named disposable LinkClean emulator."""
import argparse
from datetime import datetime,timedelta,timezone
import re
import subprocess
import time
import xml.etree.ElementTree as ET

from pathlib import Path
from tempfile import TemporaryDirectory
from amadeus.phone import PORT, Link, Bridge, reply
from amadeus.playback import Speaker
from amadeus.providers import Mock
from amadeus.session import Session


def run(adb, port, serial, *, lose_receipt=False, unified=False):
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
    if unified:
        tap(show("私密"),"私密")
        page=show("返回普通")
        assert any(n.get("text")=="联机对话与朗读" and n["enabled"]=="false" for n in page)
        tap(page,"在手机上提问")
        device("shell","input","text","What%sis%s3%splus%s4?")
        if "mInputShown=true" in device("shell","dumpsys","input_method"):
            device("shell","input","keyevent","KEYCODE_BACK")
        tap(show("发送"),"发送")
        page=show("Amadeus",180)
        assert any("What is 3 plus 4?" in n.get("text","") and n.get("class")=="android.widget.TextView"
                   for n in page)
        assert any(n.get("text")=="发送" and n["enabled"]=="true" for n in page)
        tap(page,"返回普通")
        assert not any("What is 3 plus 4?" in n.get("text","") for n in show("What is 2 plus 3?"))
        print("Unified APK: offline inference with no USB, private mode isolated",flush=True)
    with TemporaryDirectory() as tmp:
        speaker=Speaker(lambda *_:None)
        session=Session(Path(tmp)/"connected.sqlite",Mock(0))
        link=Link(session,speaker)
        hide_receipt=lose_receipt
        if lose_receipt:
            handle=link.handle
            def simulate_missing_receipt(data):
                result=handle(data)
                if hide_receipt and result[0].split(b"\t",1)[0] in (b"applied",b"confirmed"):
                    return reply("unknown")
                return result
            link.handle=simulate_missing_receipt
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
            original=wait()["agenda"][0][0].due
            assert original!=due
            print("Draft survived restart without automatic submission",flush=True)
            tap(show("改期草稿"),"改期草稿")
            tap(show("核对并提交"),"核对并提交")
            tap(show("确认提交"),"确认提交")
            if lose_receipt:
                tap(show("尚未确认改期"),"知道了")
                tap(show("断开电脑记忆"),"断开电脑记忆")
                code=link.authorize_pocket()
                hide_receipt=False
                pair_phone()
                show("电脑已确认上次改期，已清除本机草稿")
                session.request("center",("facts","面试",None))
                assert len(wait()["center"].rows)==2
                print("Missing receipt reconciled after fresh pairing without duplicate revision",flush=True)
            else:
                tap(show("电脑已确认"),"知道了")
            session.request("agenda")
            assert wait()["agenda"][0][0].due==due
            if unified:
                tap(show("联机对话与朗读"),"联机对话与朗读")
                page=show("返回手机对话")
                assert not any("面试" in n.get("text","") for n in page)
                assert any(n.get("text")=="核对日期" and n["enabled"]=="false" for n in page)
                field=next(n for n in page if n.get("password")=="true")
                x,y,r,b=map(int,re.findall(r"\d+",field["bounds"]))
                device("shell","input","tap",str((x+r)//2),str((y+b)//2))
                device("shell","input","text",link.code)
                if "mInputShown=true" in device("shell","dumpsys","input_method"):
                    device("shell","input","keyevent","KEYCODE_BACK")
                tap(show("连接"),"连接")
                tap(show("面试"),"核对日期")
                tap(show("选择要核对的电脑安排"),due+"  面试")
                preview=show("发送问题")
                assert not link.seen and any("原定哪天" in n.get("text","") for n in preview)
                tap(preview,"发送问题")
                page=show("现在定在")
                assert len(link.blocks)==2 and original in link.blocks[0] and due in link.blocks[1]
                tap(page,"接续朗读")
                end=time.monotonic()+90
                while time.monotonic()<end:
                    if link.cursor==2 and link.outputs.pc_active:
                        break
                    time.sleep(.1)
                assert link.cursor==2 and link.outputs.pc_active
                tap(show("本轮已全部播完"),"返回手机对话")
                page=show("连接电脑记忆")
                assert not any("现在定在" in n.get("text","") for n in page)
                assert len(link.seen)==1
                print("Same APK: separate Link authorization, two verified dates read, lease returned",flush=True)
                pair_phone()
                show("面试")
            # Keep a second encrypted draft offline while its PC source disappears.
            tap(show("改期草稿"),"改期草稿")
            page=show("选一项安排留作草稿")
            tap(page,"面试 · "+due)
            tap(show("保存草稿"),"保存草稿")
            tap(show("草稿已加密保存"),"知道了")
            tap(show("断开电脑记忆"),"断开电脑记忆")
            session.request("forget","面试")
            wait()
            tap(show("改期草稿"),"改期草稿")
            tap(show("关闭"),"关闭")
            pair_phone()
            show("电脑原安排已撤回，已清除本机草稿")
            assert not any("面试" in n.get("text","") for n in show("暂无"))
            tap(show("改期草稿"),"改期草稿")
            tap(show("先连接电脑"),"知道了")
            print("Offline draft removed after verified PC withdrawal on reconnect",flush=True)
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
    cli.add_argument("--lose-receipt",action="store_true")
    cli.add_argument("--unified",action="store_true")
    args=cli.parse_args()
    run(args.adb,args.port,args.serial,lose_receipt=args.lose_receipt,unified=args.unified)


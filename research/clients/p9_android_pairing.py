"""Run the Android P9 Lab with a disposable LinkClean AVD through the synthetic pairing broker."""
import argparse
import re
import subprocess
from time import monotonic,sleep
import xml.etree.ElementTree as ET

from amadeus.p9_lab import running_lab
from amadeus.p9_transport import Transport

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial",required=True)
    parser.add_argument("--adb-port",type=int,required=True)
    args=parser.parse_args()
    if not re.fullmatch(r"emulator-\d+",args.serial) or args.adb_port==5037:
        raise ValueError("Isolated emulator and ADB required")
    def device(*argv):
        try:
            return subprocess.check_output([r"D:\Code\AndroidSDK\platform-tools\adb.exe","-P",str(args.adb_port),"-s",args.serial,*argv],
                                           timeout=35,stderr=subprocess.DEVNULL).decode("utf8","replace")
        except (subprocess.SubprocessError,OSError):
            raise RuntimeError("Isolated emulator command failed: "+" ".join(argv[:2])) from None
    if device("emu","avd","name").splitlines()[0].strip()!="LinkClean":
        raise ValueError("Wrong test AVD")
    app="org.amadeus.p9lab"
    def page(text,exact=False,timeout=50):
        end=monotonic()+timeout
        while monotonic()<end:
            path="/data/local/tmp/p9-lab.xml"
            try:
                if "dumped" not in device("shell","uiautomator","dump",path):
                    sleep(.2);continue
                nodes=ET.fromstring(device("shell","cat",path)).iter("node")
            except (RuntimeError,ET.ParseError):
                sleep(.2);continue
            for node in nodes:
                value=node.get("text","")
                if (value==text if exact else text in value) and node.get("enabled")=="true":
                    return node
            sleep(.2)
        raise AssertionError("No expected synthetic UI: "+text)
    def click(text):
        try:
            n=page(text,True,timeout=6)
        except AssertionError:
            if text not in ("核对并提交","建立草稿","同步合成日程"):
                n=page(text,True)
            else:
                path="/data/local/tmp/p9-lab.xml"
                xml=ET.fromstring(device("shell","cat",path))
                scroll=next(node for node in xml.iter("node") if node.get("scrollable")=="true")
                a,b,c,d=map(int,re.findall(r"\d+",scroll.get("bounds")))
                mid=str((a+c)//2)
                device("shell","input","swipe",mid,str(b+(d-b)*3//4),mid,str(b+(d-b)//4),"350")
                n=page(text,True)
        a,b,c,d=map(int,re.findall(r"\d+",n.get("bounds")))
        device("shell","input","tap",str((a+c)//2),str((b+d)//2))
    from amadeus.p9_pairing import PairingController
    from amadeus.p9_pair_window import PairWindow
    import tkinter as tk

    clock=[0.]
    controller=PairingController(clock=lambda:clock[0])
    with running_lab(pairing=controller) as lab:
        desktop_invite=controller.create_invite("desktop-fixture","read-write")
        # Use the same public broker routes, not injected bearer credentials.
        broker=Transport(lab.port,lab.epoch,"")
        status,reply=broker.request("POST","/pair/claim",{"invitation":desktop_invite})
        assert status==200
        controller.approve(reply["request_id"])
        status,reply=broker.request("POST","/pair/finish",{"claim":reply["claim"]})
        assert status==200
        desktop=Transport(lab.port,lab.epoch,reply["token"])
        assert desktop.request("POST","/checkpoint",{"epoch":lab.epoch})[0]==200
        assert desktop.push(desktop.event(1,"sample-appointment",0,day=2,phase="planned"))[0]==201
        port=f"tcp:{lab.port}"
        def launch():
            device("shell","am","force-stop",app)
            device("shell","am","start","-W","-n",app+"/.Main","--es","epoch",lab.epoch,
                   "--es","lineage",lab.lineage,"--ez","pairing","true","--ei","port",str(lab.port))
        root=tk.Tk();root.withdraw()
        errors=[]
        root.report_callback_exception=lambda _,exc,tb:errors.append(exc)
        window=PairWindow(root,lab,controller)
        def pair(scope,waiting=False):
            window.device.set("mobile-fixture");window.scope.set(scope)
            window.invite.invoke();root.update()
            assert window.invite_entry is not None
            invite=window.invite_entry.get()
            click("输入电脑生成的一次性实验邀请")
            device("shell","input","text",invite)
            device("shell","input","keyevent","4")
            click("请求设备配对")
            page("请求编号：")
            request,=controller.pending()
            assert request["device"]=="mobile-fixture" and request["scope"]==scope
            page(request["request_id"])
            if waiting:
                click("领取已批准连接");page("请求尚未获批")
            window.reload.invoke()
            assert window.review.size()==1 and request["request_id"] in window.review.get(0)
            window.review.selection_set(0);window._buttons();root.update()
            window.approve.invoke();root.update();assert not errors
            click("领取已批准连接");page("请手动绑定端点")
        def bind():
            click("绑定本次实验端点");click("确认");page("D+2 planned")
        def revoke_mobile():
            window.reload.invoke()
            row=next(i for i in range(window.devices.size()) if "mobile-fixture" in window.devices.get(i))
            window.devices.selection_set(row);window._buttons();root.update()
            window.revoke.invoke();root.update();assert not errors
        def hidden(text):
            content=device("shell","cat","/data/local/tmp/p9-lab.xml")
            assert text not in content,text
        device("install","-r","build/p9-android-lab/Amadeus-P9-Android-Lab.apk")
        if "Success" not in device("shell","pm","clear",app):raise AssertionError("Could not clear isolated lab")
        device("reverse","--no-rebind",port,port)
        try:
            launch();page("请求设备配对",True)
            pair("read",True)
            hidden("D+2 planned")
            bind();page("权限：只读");hidden("建立草稿");hidden("核对并提交")
            print("Android+Windows pairing: pending/approval, explicit bind, read-only UI",flush=True)
            device("reverse","--remove",port)
            click("同步合成日程");page("操作未确认")
            device("reverse","--no-rebind",port,port)
            bind()
            clock[0]+=901
            click("同步合成日程");page("本次凭据已失效")
            hidden("D+2 planned")
            print("Android pairing: disconnect, rebind with existing session, expiry hid cache",flush=True)
            pair("read-write");bind();page("权限：读写")
            click("建立草稿");page("草稿待确认")
            click("核对并提交");click("确认");page("D+5 planned")
            launch();page("请求设备配对",True)
            hidden("D+5 planned");hidden("草稿待确认")
            window.device.set("mobile-fixture");window.scope.set("read")
            window.invite.invoke();root.update()
            assert window.invite_entry is None and not errors
            revoke_mobile()
            pair("read")
            click("绑定本次实验端点");click("确认");page("D+5 planned")
            revoke_mobile()
            click("同步合成日程");page("本次凭据已失效")
            hidden("D+5 planned")
            print("Android P9 actual pairing: manual claim/pending/approval, checkpoint-bound read-only, loss/reconnect, expiry, re-pair read-write/confirmed submit, no restart credential reuse.")
        finally:
            window.close()
            device("shell","am","force-stop",app)
            device("reverse","--remove",port)
if __name__=="__main__":main()

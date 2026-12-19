"""Run the Android P9 Lab on a disposable LinkClean AVD across a Windows-only synthetic host restart."""
import argparse
import re
import subprocess
from time import monotonic,sleep
import xml.etree.ElementTree as ET

from pathlib import Path
from tempfile import TemporaryDirectory

from amadeus.p9_workspace import running_recoverable_lab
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
    from amadeus.p9_pair_window import PairWindow
    import tkinter as tk

    def hidden(text):
        assert text not in device("shell","cat","/data/local/tmp/p9-lab.xml"),text

    def approve(window,root,request_id):
        window.reload.invoke()
        row=next(i for i in range(window.review.size()) if request_id in window.review.get(i))
        window.review.selection_set(row);window._buttons();root.update()
        window.approve.invoke();root.update()

    def invite(window,root,role,scope):
        window.device.set(role);window.scope.set(scope)
        window.invite.invoke();root.update()
        assert window.invite_entry is not None
        return window.invite_entry.get()

    device("install","-r","build/p9-android-lab/Amadeus-P9-Android-Lab.apk")
    if "Success" not in device("shell","pm","clear",app):
        raise AssertionError("Could not clear isolated synthetic lab")
    reverse=None
    try:
        with TemporaryDirectory(prefix="amadeus-p9-restart-") as tmp:
            workspace=Path(tmp)/"workspace"
            with running_recoverable_lab(workspace) as lab:
                port,epoch,lineage=lab.port,lab.epoch,lab.lineage
                controller=lab.pairing
                root=tk.Tk();root.withdraw()
                errors=[]
                root.report_callback_exception=lambda _,exc,tb:errors.append(exc)
                window=PairWindow(root,lab,controller)
                try:
                    code=invite(window,root,"desktop-fixture","read-write")
                    broker=Transport(port,epoch,"")
                    status,reply=broker.request("POST","/pair/claim",{"invitation":code})
                    assert status==200
                    approve(window,root,reply["request_id"])
                    status,reply=broker.request("POST","/pair/finish",{"claim":reply["claim"]})
                    assert status==200
                    desktop=Transport(port,epoch,reply["token"])
                    assert desktop.request("POST","/checkpoint",{"epoch":epoch})[0]==200
                    assert desktop.push(desktop.event(1,"sample-appointment",0,day=2,phase="planned"))[0]==201
                    reverse=f"tcp:{port}"
                    device("reverse","--no-rebind",reverse,reverse)
                    device("shell","am","start","-W","-n",app+"/.Main","--es","epoch",epoch,
                           "--es","lineage",lineage,"--ez","pairing","true","--ei","port",str(port))
                    code=invite(window,root,"mobile-fixture","read")
                    click("输入电脑生成的一次性实验邀请")
                    device("shell","input","text",code)
                    device("shell","input","keyevent","4")
                    click("请求设备配对");page("请求编号：")
                    pending,=controller.pending()
                    assert pending["device"]=="mobile-fixture" and pending["scope"]=="read"
                    page(pending["request_id"]);approve(window,root,pending["request_id"])
                    click("领取已批准连接");page("请手动绑定端点")
                    click("绑定本次实验端点");click("确认");page("D+2 planned")
                    page("权限：只读");hidden("建立草稿")
                    # Write the unrelated row before the tombstone: the synthetic
                    # revocation barrier also gates further writes by this peer.
                    assert desktop.push(desktop.event(2,"sample-project",0,day=4,phase="planned"))[0]==201
                    assert desktop.push(desktop.event(3,"sample-appointment",1))[0]==201
                    click("同步合成日程");page("已撤销");page("请先确认本地撤销")
                    hidden("D+2 planned");hidden("D+4 planned")
                    window.reload.invoke()
                    row=next(i for i in range(window.devices.size()) if "desktop-fixture" in window.devices.get(i))
                    window.devices.selection_set(row);window._buttons();root.update()
                    window.revoke.invoke();root.update()
                    assert not errors and desktop.request("POST","/checkpoint",{"epoch":epoch})[0]==401
                    print("Android restart: read-only client rendered source, removed it before ACK; Windows revoked desktop grant.",flush=True)
                finally:
                    window.close()
            # While the host is truly down, the phone keeps its in-memory grant,
            # never marks ACK as complete, and invalidates the displayed binding.
            click("确认本地撤销");click("确认")
            page("操作未确认");page("请先确认本地撤销")
            hidden("D+2 planned");hidden("D+4 planned")
            print("Android restart: real host shutdown interrupted ACK, preserving pending barrier.",flush=True)
            with running_recoverable_lab(workspace,port=port) as reopened:
                assert (reopened.port,reopened.epoch,reopened.lineage)==(port,epoch,lineage)
                assert desktop.request("POST","/checkpoint",{"epoch":epoch})[0]==401
                grants=tuple(reopened.pairing.grants())
                assert len(grants)==1 and (grants[0]["device"],grants[0]["scope"])==("mobile-fixture","read")
                click("绑定本次实验端点");click("确认")
                page("已撤销");page("请先确认本地撤销");page("权限：只读")
                hidden("D+2 planned");hidden("D+4 planned");hidden("建立草稿")
                click("确认本地撤销");click("确认");page("可继续普通同步")
                click("同步合成日程");page("D+4 planned");page("已撤销")
                hidden("D+2 planned");hidden("请先确认本地撤销")
                assert desktop.request("POST","/checkpoint",{"epoch":epoch})[0]==401
                print("Android P9 actual host restart: same-port explicit rebind, recovered read scope and tombstone, revoked desktop stayed 401, ACK unlocked unrelated live record without resurrection.",flush=True)
    finally:
        device("shell","am","force-stop",app)
        if reverse is not None:
            device("reverse","--remove",reverse)

if __name__=="__main__":main()

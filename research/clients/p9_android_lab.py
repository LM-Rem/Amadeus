"""Run the Android P9 Lab with a disposable LinkClean AVD and two synthetic authorities."""
import argparse
from contextlib import ExitStack
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic,sleep
import xml.etree.ElementTree as ET

from amadeus.p9_lab import running_lab
from amadeus.p9_transfer import PrimaryPair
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
            raise RuntimeError("Isolated emulator command failed") from None
    if device("emu","avd","name").splitlines()[0].strip()!="LinkClean":
        raise ValueError("Wrong test AVD")
    app="org.amadeus.p9lab"
    def page(text,exact=False):
        end=monotonic()+50
        while monotonic()<end:
            path="/data/local/tmp/p9-lab.xml"
            if "dumped" not in device("shell","uiautomator","dump",path):
                sleep(.2);continue
            nodes=ET.fromstring(device("shell","cat",path)).iter("node")
            for node in nodes:
                value=node.get("text","")
                if (value==text if exact else text in value) and node.get("enabled")=="true":
                    return node
            sleep(.2)
        raise AssertionError("No expected synthetic UI: "+text)
    def click(text):
        n=page(text,True)
        a,b,c,d=map(int,re.findall(r"\d+",n.get("bounds")))
        device("shell","input","tap",str((a+c)//2),str((b+d)//2))
    with TemporaryDirectory() as tmp, ExitStack() as stack:
        pair=PrimaryPair(Path(tmp))
        old=stack.enter_context(running_lab(pair=pair,node="pc"))
        desktop=Transport(old.port,old.epoch,old.tokens["desktop-fixture"])
        assert desktop.push(desktop.event(1,"sample-appointment",0,day=2,phase="planned"))[0]==201
        def launch(lab,lineage=None):
            device("shell","am","force-stop",app)
            device("shell","am","start","-W","-n",app+"/.Main","--es","epoch",lab.epoch,
                   "--es","lineage",lineage or lab.lineage,"--es","token",lab.tokens["mobile-fixture"],"--ei","port",str(lab.port))
        def bind():
            click("绑定本次实验端点");click("确认")
        ports=set()
        def reverse(lab):
            port=f"tcp:{lab.port}"
            device("reverse","--no-rebind",port,port);ports.add(port)
        def cut(lab):
            port=f"tcp:{lab.port}"
            device("reverse","--remove",port);ports.discard(port)
        try:
            device("install","-r","build/p9-android-lab/Amadeus-P9-Android-Lab.apk")
            if "Success" not in device("shell","pm","clear",app):raise AssertionError("Could not clear isolated P9 fixture app")
            reverse(old);launch(old);bind();page("D+2 planned")
            click("断线演练");cut(old);click("建立草稿");page("草稿待确认")
            launch(old);page("未绑定时不显示缓存");page("草稿待确认")
            assert pair.freeze("pc",old.epoch)==1
            pair.promote("cloud",old.epoch)
            reverse(old);bind();page("操作未确认");page("草稿待确认")
            assert desktop.request("POST","/checkpoint",{"epoch":old.epoch})[0]==503
            cut(old)
            unrelated=stack.enter_context(running_lab())
            reverse(unrelated); launch(unrelated,old.lineage); bind()
            page("操作未确认");page("草稿待确认")
            stranger=Transport(unrelated.port,unrelated.epoch,unrelated.tokens["mobile-fixture"])
            assert stranger.request("POST","/checkpoint",{"epoch":unrelated.epoch})[1]["client_seq"]==0
            cut(unrelated)
            cloud=stack.enter_context(running_lab(pair=pair,node="cloud"))
            reverse(cloud);launch(cloud);bind();page("D+2 planned");page("草稿待确认")
            mobile=Transport(cloud.port,cloud.epoch,cloud.tokens["mobile-fixture"])
            assert mobile.request("POST","/checkpoint",{"epoch":cloud.epoch})[1]["client_seq"]==0
            click("核对并提交");click("确认");page("D+5 planned")
            desk=Transport(cloud.port,cloud.epoch,cloud.tokens["desktop-fixture"])
            assert desk.push(desk.event(2,"sample-appointment",2))[0]==201
            click("同步合成日程");page("等待确认");page("已撤销")
            launch(cloud);page("请先确认本地撤销");bind();page("等待确认");page("已撤销")
            click("确认本地撤销");click("确认");page("可继续普通同步")
            click("同步合成日程");page("同步完成")
            print("Android P9 actual: offline draft and barrier survived restart, frozen authority refused, same-lineage explicit rebind & guarded submit, revocation applied before explicit ack.")
        finally:
            device("shell","am","force-stop",app)
            for port in ports:device("reverse","--remove",port)
if __name__=="__main__":main()


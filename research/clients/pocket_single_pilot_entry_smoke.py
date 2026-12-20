"""Actual installed Pocket -> selected real P9 companions; isolated emulator has no network."""
import argparse
from hashlib import file_digest
from pathlib import Path
import re
import time
import xml.etree.ElementTree as ET

from research.clients.p9_private_selection_smoke import V2, run

ROOT=Path(__file__).resolve().parents[2]
PREVIOUS=ROOT/"build/Amadeus-Pocket-P9-Candidate-x86_64.apk"
CURRENT=ROOT/"build/Amadeus-Pocket-P9-Single-x86_64.apk"
KIT=ROOT/"build/p9-device-enrollment"
OLD_ENROLL=KIT/"Amadeus-P9-Device-mTLS-Recovery.apk"
V5=KIT/"Amadeus-P9-Private-Device.apk"
COMPAT=KIT/"Amadeus-P9-Private-Device-Android10-r2.apk"
POCKET="org.amadeus.pocket.p9candidate"
OTHER={"org.amadeus.p9enroll", "org.amadeus.p9enroll.qcompat", "org.amadeus.p9tlsprivate"}
V2_SHA="1fde57384d0f5b6eddaeb1bdbc7763882041d4cbed527ae4eeb52d020c1579ac"
PILOT="私域试点（仅合成）"
CHOOSE="选择独立私域试点"
ONE="单回包 · 私域 v5（推荐）"
Q="单回包 · Android 10 r2"
LEGACY="旧版兼容 · v2（三文件）"
DRAFT="fixture-pocket-no-transfer-81"


def sha(path):
    with path.open("rb") as f:
        return file_digest(f,"sha256").hexdigest()


def story(device,log,root):
    def install(artifact,*args):
        assert "Success" in device("install",*args,str(artifact),timeout=100)
    def back():
        device("shell","input","keyevent","KEYCODE_BACK")
    def view():
        dump="/data/local/tmp/p9-single-pocket-entry.xml"
        device("shell","uiautomator","dump",dump,timeout=14)
        return [e.attrib for e in ET.fromstring(device("shell","cat",dump)).iter("node")]
    def visible(nodes,label):
        return any(label.casefold() in node.get("text","").casefold() for node in nodes)
    def wait(label,timeout=32):
        stop=time.monotonic()+timeout
        while time.monotonic()<stop:
            nodes=view()
            if visible(nodes,label):
                return nodes
        raise AssertionError("Missing expected UI: "+label)
    def touch(node):
        x,y,r,b=map(int,re.findall(r"\d+",node["bounds"]))
        device("shell","input","tap",str((x+r)//2),str((y+b)//2))
    def press(label):
        nodes=wait(label)
        result=next((n for n in nodes if n.get("text","").casefold()==label.casefold() and
                     n.get("enabled")=="true"),None)
        assert result,("Missing enabled control",label)
        touch(result)
    def packages(nodes):
        return {n.get("package") for n in nodes}
    def this_pocket(nodes):
        assert POCKET in packages(nodes) and not (packages(nodes)&OTHER)
    def uid(app):
        result=device("shell","dumpsys","package",app)
        number=re.search(r"(?:userId|appId)=(\d+)",result)
        assert number
        return int(number.group(1))
    def start_pocket():
        device("shell","am","start","-n",POCKET+"/org.amadeus.pocket.PocketActivity")
        return wait(PILOT)
    def choose(option,yes=True):
        press(PILOT)
        targets=wait(CHOOSE)
        this_pocket(targets)
        assert all(visible(targets,x) for x in (ONE,Q,LEGACY))
        press(option)
        take=wait("打开所选独立应用？")
        assert visible(take,option) and visible(take,"不会传对话、草稿或凭据")
        press("打开所选应用" if yes else "留在 Pocket")
    def disconnected(name,p=POCKET):
        nodes=wait(name)
        assert p in packages(nodes) and not visible(nodes,DRAFT)
        assert visible(nodes,"未连接")
        control=next(n for n in nodes if n.get("text")=="连接")
        assert control.get("enabled")=="false"

    install(PREVIOUS)
    original=uid(POCKET)
    install(CURRENT,"-r")
    assert uid(POCKET)==original and "versionCode=2" in device("shell","dumpsys","package",POCKET)
    this_pocket(start_pocket())
    log("Actual Pocket candidate update preserves its UID and is version 2")
    install(V2)
    choose(ONE)
    this_pocket(wait("没有找到所选的独立试点"))
    press("知道了")
    install(OLD_ENROLL)
    choose(ONE)
    this_pocket(wait("所选应用不是已核验的确切版本"))
    press("知道了")
    install(V5,"-r")
    install(COMPAT)
    assert len({uid(app) for app in {POCKET,*OTHER}})==4
    log("Missing and unreviewed v4 did not fall back to installed legacy; all four applications use different UIDs")

    choose(ONE,yes=False)
    this_pocket(wait(PILOT))
    press("私密")
    assert not visible(wait("返回普通"),PILOT)
    press("返回普通")
    nodes=wait(PILOT)
    field=next(n for n in nodes if n.get("class")=="android.widget.EditText")
    touch(field)
    device("shell","input","text",DRAFT)
    assert visible(wait(DRAFT),DRAFT)
    kbd=device("shell","dumpsys","input_method")
    if "mInputShown=true" in kbd or "mShowRequested=true" in kbd:
        back()

    for option,app in ((ONE,"org.amadeus.p9enroll"),(Q,"org.amadeus.p9enroll.qcompat")):
        choose(option)
        status=wait("选择批准回包")
        assert app in packages(status) and not (packages(status)&(OTHER-{app})) and not visible(status,DRAFT)
        press("私域合成预约")
        disconnected("回包未批准或已失效",app)
        back()
        wait("选择批准回包")
        back()
        restored=wait(PILOT)
        this_pocket(restored)
        assert visible(restored,DRAFT) and visible(restored,"连接电脑记忆") and not visible(restored,"断开电脑记忆")
        log(option+" individually opened its own approved-entry activity, no data, no automatic connection")

    choose(LEGACY)
    disconnected("配置未选择","org.amadeus.p9tlsprivate")
    back()
    restored=wait(PILOT)
    this_pocket(restored)
    assert visible(restored,DRAFT)
    assert "default" not in device("shell","ip","route","show") and not device("reverse","--list").strip()
    log("Explicit legacy three-file route stays disconnected; Pocket's private gate and its own draft remain unchanged")


if __name__=="__main__":
    a=argparse.ArgumentParser(description=__doc__)
    a.add_argument("--sha256", required=True)
    args=a.parse_args()
    expected={
        PREVIOUS:"e21850387da5266716cbc3e672af06b785faba924c9b01555fa786303c13bc0e",
        V2:V2_SHA,
        OLD_ENROLL:"aec655f6b26d59fda90b6ca8ce3fbf6baa8b7ed613eb7fc0a7de5b723700cc31",
        V5:"21168e6ec95324851b468ce19b75a4a90a77de199ce04ae05f510feb6d3b0623",
        COMPAT:"212828b880b7ee586db08f97aa156716ad7b304e6ba5dd057ce8cbfccbfaa8b2",
        CURRENT:args.sha256,
    }
    assert all(sha(p)==pin for p,pin in expected.items())
    run(5262,5664,V2_SHA,scenario=story)


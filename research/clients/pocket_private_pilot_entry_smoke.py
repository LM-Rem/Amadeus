"""True Pocket candidate -> reviewed independent P9 app, offline and synthetic only."""
import argparse
from pathlib import Path
import re
import time
import xml.etree.ElementTree as ET

from research.clients.p9_private_selection_smoke import V1, V2, run

ROOT = Path(__file__).resolve().parents[2]
POCKET = "org.amadeus.pocket.p9candidate"
TRIAL = "org.amadeus.p9tlsprivate"
APX = ROOT/"build/Amadeus-Pocket-P9-Candidate-x86_64.apk"
PILOT = "私域试点（仅合成）"
DRAFT = "fixture-pocket-local-only"
V2_SHA = "1fde57384d0f5b6eddaeb1bdbc7763882041d4cbed527ae4eeb52d020c1579ac"


def story(device, log, root):
    def install(artifact, *args):
        assert "Success" in device("install", *args, str(artifact), timeout=100)
    def start(app):
        device("shell", "am", "start", "-n", app+"/org.amadeus.pocket.PocketActivity")
    def back():
        device("shell","input","keyevent","KEYCODE_BACK")
    def view():
        path="/data/local/tmp/p9-pocket-entry.xml"
        device("shell","uiautomator","dump",path,timeout=14)
        return [e.attrib for e in ET.fromstring(device("shell","cat",path)).iter("node")]
    def has(nodes,text):
        return any(text.casefold() in e.get("text","").casefold() for e in nodes)
    def wait(text, timeout=42):
        end=time.monotonic()+timeout
        while time.monotonic()<end:
            nodes=view()
            if has(nodes,text): return nodes
        raise AssertionError("Missing expected synthetic screen: "+text)
    def tap(nodes,label):
        node=next((e for e in nodes if e.get("text","").casefold()==label.casefold() and e.get("enabled")=="true"),None)
        assert node, "Missing enabled control: "+label
        x,y,r,b=map(int,re.findall(r"\d+",node["bounds"]))
        device("shell","input","tap",str((x+r)//2),str((y+b)//2))
    def press(label):
        tap(wait(label),label)
    def assert_pocket(nodes):
        assert any(e.get("package")==POCKET for e in nodes) and not any(e.get("package")==TRIAL for e in nodes)
    def enter():
        press(PILOT)
        nodes=wait("打开独立私域试点？")
        assert has(nodes,"虚构预约") and has(nodes,"不会传给试点")
        press("打开独立试点")
    def package_uid(app):
        result=device("shell","dumpsys","package",app)
        match=re.search(r"(?:userId|appId)=(\d+)",result)
        assert match
        return int(match.group(1))

    install(APX)
    start(POCKET)
    nodes=wait(PILOT)
    assert_pocket(nodes)
    assert has(nodes,"连接电脑记忆") and not has(nodes,"断开电脑记忆")
    enter()
    assert_pocket(wait("尚未安装独立的私域试点 v2"))
    press("知道了")
    install(V1)
    enter()
    assert_pocket(wait("此候选仅打开已核验的私域试点 v2"))
    press("知道了")
    install(V2,"-r")
    assert package_uid(POCKET)!=package_uid(TRIAL)
    log("Pocket stayed local with missing companion and rejected the actual old v1; installed reviewed v2 has a separate Android UID")

    press(PILOT)
    wait("打开独立私域试点？")
    press("留在 Pocket")
    assert_pocket(wait(PILOT))
    press("私密")
    nodes=wait("返回普通")
    assert not has(nodes,PILOT)
    press("返回普通")
    nodes=wait(PILOT)
    assert_pocket(nodes)
    source_field=next(e for e in nodes if e.get("class")=="android.widget.EditText")
    x,y,r,b=map(int,re.findall(r"\d+",source_field["bounds"]))
    device("shell","input","tap",str((x+r)//2),str((y+b)//2))
    device("shell","input","text",DRAFT)
    assert has(wait(DRAFT),DRAFT)
    ime=device("shell","dumpsys","input_method")
    if "mInputShown=true" in ime or "mShowRequested=true" in ime: back()
    enter()
    nodes=wait("P9 私域合成试点")
    assert any(e.get("package")==TRIAL for e in nodes)
    assert has(nodes,"未连接") and has(nodes,"配置未选择")
    assert not has(nodes,DRAFT) and not has(nodes,"D+")
    connect=next(e for e in nodes if e.get("text")=="连接")
    assert connect.get("enabled")=="false"
    back()
    nodes=wait(PILOT)
    assert_pocket(nodes)
    assert has(nodes,DRAFT) and has(nodes,"连接电脑记忆")
    assert not has(nodes,"断开电脑记忆")
    assert not device("reverse","--list").strip()
    log("Manual launch only, private button hidden, no draft in disconnected P9, Back restores the original local draft and unchanged USB")
    log("POCKET PRIVATE PILOT ENTRY SMOKE PASSED")


if __name__=="__main__":
    cli=argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--broker",type=int,required=True)
    cli.add_argument("--console",type=int,required=True)
    cli.add_argument("--sha256",required=True)
    args=cli.parse_args()
    with APX.open("rb") as stream:
        from hashlib import file_digest
        assert file_digest(stream,"sha256").hexdigest()==args.sha256
    run(args.broker,args.console,V2_SHA,scenario=story)

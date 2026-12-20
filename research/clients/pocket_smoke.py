"""Exercise Pocket on a fresh disposable emulator only. No PC inference or tunnel."""
import argparse
import json
import re
import subprocess
import time
import xml.etree.ElementTree as ET


def run(adb, serial, port, *, seed_only=False):
    if not re.fullmatch(r"emulator-\d+", serial):
        raise ValueError("emulator required")

    def device(*args):
        return subprocess.check_output([adb, "-P", str(port), "-s", serial, *args],
                                       timeout=20).decode("utf-8","replace")

    def check(result, label):
        if not result:
            raise AssertionError(label)

    check(device("emu","avd","name").splitlines()[0].strip() == "LinkClean", "test AVD only")
    check(not device("reverse","--list").strip(), "unexpected reverse tunnel")
    app = "org.amadeus.pocket"

    def ui():
        path = "/data/local/tmp/pocket.xml"
        device("shell","uiautomator","dump",path)
        return [n.attrib for n in ET.fromstring(device("shell","cat",path)).iter("node")
                if n.get("package") in (app,"android","com.google.android.documentsui","com.android.documentsui")]

    def tap(nodes, label):
        node = next((n for n in nodes if n["text"] == label),None)
        check(node and node["enabled"]=="true", "missing button "+label)
        a,b,c,d = map(int,re.findall(r"\d+",node["bounds"]))
        device("shell","input","tap",str((a+c)//2),str((b+d)//2))

    def launch():
        device("shell","am","force-stop",app)
        device("shell","am","start","-W","-n",app+"/.PocketActivity")
        for _ in range(12):
            nodes = ui()
            if any(n["text"]=="发送" and n["enabled"]=="true" for n in nodes):
                return nodes
        raise AssertionError("startup")

    def text(nodes):
        return "\n".join(n["text"] for n in nodes)

    def ask(nodes, question):
        tap(nodes,"在手机上提问")
        device("shell","input","text",question.replace(" ","%s"))
        if "mInputShown=true" in device("shell","dumpsys","input_method"):
            device("shell","input","keyevent","KEYCODE_BACK")
        time.sleep(.5)
        tap(nodes,"发送")
        deadline = time.monotonic()+180
        while time.monotonic() < deadline:
            page = ui()
            if "发送" in text(page):
                answer = text(page).rsplit("Amadeus",1)[-1].split("在手机上提问")[0].strip()
                check(question in text(page) and "Amadeus" in text(page) and answer, "offline response")
                print("synthetic answer",answer[:120],flush=True)
                return page
        raise AssertionError("inference timed out")

    nodes = launch()
    if not seed_only and "What is 2 plus 3?" in text(nodes) and "Amadeus" in text(nodes):
        tap(nodes,"清空")
        tap(ui(),"删除")
        time.sleep(.5)
        nodes = launch()
    check("今天想聊点什么" in text(nodes), "need empty test app")
    ask(nodes,"What is 2 plus 3?")
    nodes = launch()
    check("What is 2 plus 3?" in text(nodes),"reopen")
    nodes = ask(nodes,"What did I just ask?")
    check("What is 2 plus 3?" in text(nodes),"retained history")
    if "What did I just ask?" not in text(nodes):
        raise AssertionError("missing second synthetic turn")
    if seed_only:
        print("Two synthetic offline turns ready; no export or deletion", flush=True)
        return
    tap(nodes,"导出手机对话")
    choices = ui()
    choice = next(n["text"] for n in choices if "What is 2 plus 3?" in n["text"])
    tap(choices,choice)
    tap(ui(),"下一步")
    tap(ui(),"选择本地位置")
    for _ in range(8):
        page = ui()
        save = next((n["text"] for n in page if n.get("resource-id","").endswith("/save_button") or n["text"].casefold() in ("save","保存")),None)
        if save:
            tap(page,save)
            break
    else:
        raise AssertionError("Android local file picker save button not found")
    for _ in range(8):
        page=ui()
        if "已导出 1 轮普通对话" in text(page):
            break
    else:
        raise AssertionError("export not confirmed: "+text(page))
    payload = json.loads(device("shell","cat","/sdcard/Download/Amadeus-Pocket-History.json"))
    check(set(payload)=={"format","turns"} and payload["format"]=="amadeus-pocket-history-v1","export format")
    check(len(payload["turns"])==1 and payload["turns"][0]["question"]=="What is 2 plus 3?" and
          payload["turns"][0]["at"]>0 and payload["turns"][0]["answer"], "explicit normal selection")
    print("Pocket SAF UTF-8 JSON export of one selected round OK",flush=True)
    nodes=page
    tap(nodes,"在手机上提问")
    device("shell","input","text","Write%sa%slong%sstory")
    if "mInputShown=true" in device("shell","dumpsys","input_method"):
        device("shell","input","keyevent","KEYCODE_BACK")
    time.sleep(.5)
    tap(nodes,"发送")
    tap(nodes,"发送")  # Same button switches to Stop while inference is running.
    time.sleep(.5)
    nodes = launch()
    check("long story" not in text(nodes),"stopped turn was saved")
    tap(nodes,"私密")
    nodes = ui()
    check("What is" not in text(nodes),"private isolation")
    check(any(n["text"]=="导出手机对话" and n["enabled"]=="false" for n in nodes),"private export must be disabled")
    ask(nodes,"HelloPrivate")
    nodes = launch()
    check("HelloPrivate" not in text(nodes) and "What is" in text(nodes),"private persistence")
    tap(nodes,"清空")
    tap(ui(),"删除")
    time.sleep(.5)
    check("今天想聊点什么" in text(launch()), "clear")
    print("Pocket offline, encrypted reopen, follow-up, cancellation, private isolation, deletion OK")
    device("shell","am","force-stop",app)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--adb",default=r"D:\Code\AndroidSDK\platform-tools\adb.exe")
    parser.add_argument("--serial",required=True)
    parser.add_argument("--port",type=int,default=5037)
    args = parser.parse_args()
    run(args.adb,args.serial,args.port)

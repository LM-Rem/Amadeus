"""Explicit emulator-only USB acceptance. Uses a disposable store and simulated chat."""
import argparse
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from threading import Event
import time
import xml.etree.ElementTree as ET

from amadeus.phone import Bridge, Link, PORT
from amadeus.local import GEMMA, Ollama
from amadeus.ollama_service import LocalOllama
from amadeus.playback import Speaker
from amadeus.providers import Mock
from amadeus.session import Session


def run(adb, serial, port, provider, *, resume=False, reclaim=False, dates=False):
    if not re.fullmatch(r"emulator-\d+", serial):
        raise ValueError("requires a test emulator")

    def device(*args):
        return subprocess.check_output([adb, "-P", str(port), "-s", serial, *args],
                                       timeout=15).decode("utf-8", "replace")

    def check(value, label):
        if not value:
            raise AssertionError(label)

    check(device("emu", "avd", "name").splitlines()[0].strip() == "LinkClean", "test AVD only")
    route = f"tcp:{PORT}"
    app = "org.amadeus.link"
    device("shell", "am", "force-stop", app)
    device("shell", "am", "start", "-W", "-n", app+"/org.amadeus.preview.LinkActivity")

    def ui():
        path = "/data/local/tmp/amadeus.xml"
        device("shell", "uiautomator", "dump", path)
        root = ET.fromstring(device("shell", "cat", path))
        return [n.attrib for n in root.iter("node") if n.get("package") == app]

    def tap(nodes, label):
        node = next(n for n in nodes if n["text"] == label)
        check(node["enabled"] == "true", "button disabled: "+label)
        a,b,c,d = map(int,re.findall(r"\d+",node["bounds"]))
        device("shell","input","tap",str((a+c)//2),str((b+d)//2))

    def enter(nodes, hint, value):
        tap(nodes,hint)
        device("shell","input","text",value)
        if "mInputShown=true" in device("shell","dumpsys","input_method"):
            device("shell","input","keyevent","KEYCODE_BACK")
        time.sleep(.4)

    def contains(nodes, value):
        return any(value in n["text"] for n in nodes)

    def action(name, value=None):
        session.request(name, value)
        while True:
            kind, data = session.events.get(timeout=5)
            check(kind not in ("fatal","error","phone_error"),kind)
            if kind == "ready":
                return

    def connect():
        device("reverse","--no-rebind",route,f"tcp:{bridge.server_address[1]}")
        time.sleep(.5)
        nodes = ui()
        enter(nodes,"电脑端 16 位连接码",link.code)
        tap(nodes,"连接")
        time.sleep(1)
        return ui()

    with TemporaryDirectory() as tmp:
        check(route not in device("reverse","--list"), "test port already in use")
        session = Session(Path(tmp)/"t.sqlite", provider)
        while session.events.get(timeout=5)[0] != "ready":
            pass
        speaker = Speaker(lambda *_: None)
        link = Link(session, speaker)
        session.link = link
        bridge = Bridge(link, 0) if dates else Bridge(link)
        beats = []
        starts, releases = [], []
        stalled = True
        dispatch = link.handle

        def delay_renewal(data):
            if stalled and data.split(b"\t", 2)[1] == b"beat":
                time.sleep(3)
                return b"stale\t0\t", b""
            response = dispatch(data)
            if data.split(b"\t", 2)[1] == b"take" and response[0].startswith(b"ok\t"):
                starts.append(time.monotonic())
            return response

        link.handle = delay_renewal
        original = link.outputs.control

        def observe(op, epoch):
            ok = original(op,epoch)
            if ok and op == "beat":
                beats.append(time.monotonic())
            if ok and op == "release":
                releases.append(time.monotonic())
            return ok

        link.outputs.control = observe
        try:
            if dates:
                check(isinstance(provider, Mock) and port != 5037, "isolated mock only")
                def show(value):
                    deadline = time.monotonic() + 25
                    while time.monotonic() < deadline:
                        nodes = ui()
                        if contains(nodes, value):
                            return nodes
                    raise AssertionError("Missing control: " + value)
                def choose():
                    tap(show("核对日期"), "核对日期")
                    nodes = show("选择要核对的电脑安排")
                    row, = [n["text"] for n in nodes if n["text"].endswith("  面试")]
                    tap(nodes, row)
                    return show("面试改了几次？")
                action("send", "明天有面试")
                action("send", "面试改到后天，因为考官出差")
                check(contains(connect(), "考官出差"), "initial synthetic projection")
                tap(choose(), "取消")
                check(not link.seen, "cancel sent a message")
                tap(choose(), "面试改了几次？")
                check(not link.seen, "radio selection sent a message")
                tap(show("发送问题"), "发送问题")
                show("改期有1次")
                answer = link.snapshot.rsplit("Amadeus  ·  ", 1)[-1]
                check("改期有1次" in answer and "考官出差" not in answer, "count disclosed a reason")
                check(len(link.seen) == 1, "unexpected extra request")
                action("forget", "面试")
                nodes = show("已连接，开始聊天吧")
                check(not any(contains(nodes, value) for value in ("面试","考官出差","改期有1次")), "stale answer")
                check(not link.blocks, "forgotten reading")
                print("Link canceled preview, count only, live withdrawal and audio reset passed", flush=True)
                return
            if resume:
                stalled = False
                check(isinstance(provider, Mock), "fixture provider required")
                provider.stream = lambda messages, emit: emit(
                    "今日はいい天気ね。｜今天天气不错。\n"
                    "庭で紙飛行機を飛ばしましょう。｜我们去院子里放纸飞机吧。\n"
                    "風の向きをよく見てから、紙飛行機の翼をゆっくり調整して、もう一度飛ばしてみて。"
                    "｜先看看风向，慢慢调整纸飞机的机翼，再试着飞一次。")
                second = Event()
                calls = []
                def silent_sink(samples, rate, stop):
                    calls.append(len(samples))
                    if len(calls)==2:
                        second.set()
                        stop.wait(70)
                speaker.sink = silent_sink
                ticket = link.cancel_pc(starting=True)
                action("send", "讲讲纸飞机")
                check(len(link.blocks)==3, "three delivered sentences")
                nodes = connect()
                for i,line in enumerate(link.blocks,1):
                    check(link.outputs.submit(ticket,i,line), "PC queue")
                check(second.wait(60), "second sentence started")
                tap(nodes,"接续朗读")
                deadline=time.monotonic()+80
                while time.monotonic()<deadline:
                    if link.cursor==2 and link.issued and link.issued[1]=="3":
                        break
                    time.sleep(.05)
                else:
                    raise AssertionError(f"missing phone receipt or third clip: {link.cursor}, {link.issued}")
                check(ticket.is_set() and len(calls)==2 and not link.outputs.pc_active,"single owner")
                time.sleep(.45)
                nodes=ui()
                check(contains(nodes,"第 3 句"),"third sentence UI")
                claim = None
                if reclaim:
                    claim = link.request_return()
                    check(claim is not None and link.poll_return(claim) is None,"return must wait")
                else:
                    tap(nodes,"停止")
                for _ in range(100):
                    if releases:
                        break
                    time.sleep(.03)
                check(releases and link.cursor==2, "partial sentence not acknowledged")
                resumed, _ = link.poll_return(claim) if reclaim else link.resume_pc()
                check(resumed is not None, "PC resumed")
                for _ in range(600):
                    if speaker.drained_for(resumed):
                        break
                    time.sleep(.05)
                check(speaker.drained_for(resumed)=={3} and len(calls)==3,"PC only needed third sentence")
                print("PC drained 1, Android drained 2, Android interrupted 3, PC drained only 3",flush=True)
                return
            action("send", "明天有面试")
            action("memory")
            nodes = connect()
            check(contains(nodes,"明天有面试") and contains(nodes,"近期安排"),"PC to phone")
            print("PC -> Android OK",flush=True)
            enter(nodes,"输入消息 · 离线仅保留草稿","HelloUSB")
            tap(nodes,"发送")
            for _ in range(1300):
                if link.seen and link.pending is None:
                    break
                time.sleep(.1)
            check(any(state == "done" for _,state in link.seen.values()), "completed provider reply")
            time.sleep(1.5)
            nodes = ui()
            check(contains(nodes,"你  ·  HelloUSB"),"phone send")
            check("HelloUSB" in link.snapshot and len(link.seen) == 1,"phone to PC")
            print("Android -> PC OK",provider.name,flush=True)
            action("send","面试是哪天？")
            time.sleep(1.5)
            nodes = ui()
            check(contains(nodes,"面试是哪天"),"live poll")
            tap(nodes,"朗读最新首句")
            for _ in range(500):
                if releases:
                    break
                time.sleep(.1)
            check(starts and releases and 1.5 < releases[0]-starts[0] < 2.3, "watchdog deadline")
            print("No renewal, handset released after", round(releases[0]-starts[0],3),"s",flush=True)
            nodes = ui()
            check(contains(nodes,"已同步") and contains(nodes,"面试是哪天"),"sync independent of audio")
            stalled = False
            tap(nodes,"朗读最新首句")
            for _ in range(500):
                if beats:
                    break
                time.sleep(.1)
            check(beats, "Android output did not renew")
            device("reverse","--remove",route)
            time.sleep(2.3)
            nodes = ui()
            check(contains(nodes,"连接中断") and not contains(nodes,"面试"),"disconnect")
            check(any(n["text"]=="停止" and n["enabled"]=="false" for n in nodes), "still playing")
            print("F1 playback, heartbeat and lost link OK",flush=True)
            action("forget","面试")
            check("面试" not in link.snapshot and "HelloUSB" in link.snapshot, "PC after forget")
            nodes = connect()
            if not contains(nodes,"HelloUSB"):
                print("Reconnect UI", [(n["text"],n["bounds"]) for n in nodes
                                      if n["class"] == "android.widget.TextView"], flush=True)
            check(not contains(nodes,"面试") and contains(nodes,"HelloUSB"),"reconnect after forget")
            action("private")
            time.sleep(1.4)
            nodes = ui()
            check(contains(nodes,"暂停共享") and not contains(nodes,"HelloUSB"), "private")
            print("reconnect, deletion and private OK",flush=True)
        finally:
            bridge.close()
            session.request("exit")
            session.worker.join(5)
            speaker.close()
            if route in device("reverse","--list"):
                device("reverse","--remove",route)
            device("shell","am","force-stop",app)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--adb", default=r"D:\Code\AndroidSDK\platform-tools\adb.exe")
    parser.add_argument("--serial", required=True)
    parser.add_argument("--port", type=int, default=5037)
    parser.add_argument("--gemma", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--reclaim", action="store_true")
    parser.add_argument("--dates", action="store_true")
    options = parser.parse_args()
    if options.dates and (options.gemma or options.reclaim or options.resume or options.port == 5037):
        parser.error("dates requires dedicated ADB with Mock only")
    service = LocalOllama() if options.gemma else None
    try:
        if service and not service.start():
            raise RuntimeError("local Ollama not available")
        run(options.adb, options.serial, options.port, Ollama(GEMMA) if service else Mock(0),
            resume=options.resume or options.reclaim, reclaim=options.reclaim, dates=options.dates)
    finally:
        if service:
            service.close()

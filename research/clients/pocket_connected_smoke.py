"""Pocket Connected UI smoke, only against the named disposable LinkClean emulator."""
import argparse
from datetime import date,datetime,timedelta,timezone
import re
import subprocess
from subprocess import CalledProcessError
import time
import xml.etree.ElementTree as ET

from pathlib import Path
from tempfile import TemporaryDirectory
from amadeus.phone import PORT, Link, Bridge, reply
from amadeus.playback import Speaker
from amadeus.providers import Mock
from amadeus.session import Session


def read_screen(device):
    """Retry only a failed read, never a tap, submission or pairing."""
    path = "/data/local/tmp/pocket-connected.xml"
    for attempt in range(3):
        try:
            device("shell", "uiautomator", "dump", path)
            break
        except CalledProcessError as exc:
            if exc.returncode != 1 or attempt == 2:
                raise
            print("UI dump failed; retrying read only", flush=True)
            time.sleep(.4 * (attempt + 1))
    return [n.attrib for n in ET.fromstring(device("shell", "cat", path)).iter("node")]


def run(adb, port, serial, *, lose_receipt=False, unified=False, fresh_upload=False, voice_probe=None, before_withdrawal_draft=None, conflict=False):
    if not re.fullmatch(r"emulator-\d+",serial):
        raise ValueError("Requires disposable emulator")
    def device(*args, timeout=25):
        return subprocess.check_output([adb,"-P",str(port),"-s",serial,*args], timeout=timeout).decode("utf-8")
    assert device("emu","avd","name").splitlines()[0].strip()=="LinkClean"
    assert str(PORT) not in device("reverse","--list")
    app="org.amadeus.pocket"
    def ui():
        return read_screen(device)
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
    if fresh_upload:
        assert not (unified or lose_receipt)
        page=show("今天想聊点什么",120)
        tap(page,"在手机上提问")
        device("shell","input","text","What%sis%s10/2?")
        if "mInputShown=true" in device("shell","dumpsys","input_method"):
            device("shell","input","keyevent","KEYCODE_BACK")
        tap(show("发送"),"发送")
        show("Amadeus",180)
    else:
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
        uploads=[]
        reason_ops=[]
        operations=set()
        original_handle=link.handle
        def count_uploads(data):
            op=data.split(b"\t",2)[1]
            if conflict and op==b"pocket_check":
                import json
                operations.add(json.loads(data.split(b"\t",4)[4])["operation"])
            if b"RoomBusy" in data:
                reason_ops.append(op)
            if op in (b"pocket_put",b"pocket_add"):
                uploads.append(op)
            return original_handle(data)
        link.handle=count_uploads
        suppressed = set()
        hide_receipt=lose_receipt
        if lose_receipt:
            handle=link.handle
            def simulate_missing_receipt(data):
                result=handle(data)
                if hide_receipt and result[0].split(b"\t",1)[0] in (b"applied",b"confirmed"):
                    suppressed.add(result[0].split(b"\t",1)[0])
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
        def expect_cache(label):
            for _ in range(15):
                session.request("center",("system","",None))
                status=wait()["center"].cache_status
                if "已登记 1 个安装" in status and label in status:
                    print("PC received "+label,flush=True)
                    return
                time.sleep(1)
            raise AssertionError(status)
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
                if "mInputShown=true" in device("shell","dumpsys","input_method"):
                    device("shell","input","keyevent","KEYCODE_BACK")
                tap(show("取消"),"连接")
            pair_phone()
            show("面试")
            print("Observed live PC agenda",flush=True)
            if fresh_upload:
                session.request("center",("pocket","",None))
                row,=wait()["center"].rows
                assert row.value.question=="What is 10/2?" and row.value.answer
                tap(show("断开电脑记忆"),"断开电脑记忆")
                pair_phone()
                page=show("面试")
                assert uploads==[b"pocket_add"] and not any("冲突" in n.get("text","") for n in page)
                tap(show("断开电脑记忆"),"断开电脑记忆")
                print("New ordinary inference uploaded once and matched on reconnect",flush=True)
                return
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
            tap(show("修改日期和原因"),"修改日期和原因")
            def edit_date(target):
                node=next(n for n in show("保存草稿") if n.get("class")=="android.widget.EditText")
                x,y,r,b=map(int,re.findall(r"\d+",node["bounds"]))
                device("shell","input","tap",str((x+r)//2),str((y+b)//2))
                device("shell","input","keyevent","123",*(["67"]*10))
                device("shell","input","text",target)
            due=(datetime.now(timezone(timedelta(hours=8))).date()+timedelta(days=5)).isoformat()
            edit_date(due)
            if voice_probe is not None:
                fields=[n for n in show(due) if n.get("class")=="android.widget.EditText"]
                x,y,r,b=map(int,re.findall(r"\d+",fields[1]["bounds"]))
                device("shell","input","tap",str((x+r)//2),str((y+b)//2))
                device("shell","input","text","RoomBusy")
                if "mInputShown=true" in device("shell","dumpsys","input_method"):
                    device("shell","input","keyevent","KEYCODE_BACK")
            tap(show("保存草稿"),"保存草稿")
            tap(show("草稿已加密保存"),"知道了")
            device("shell","am","force-stop",app)
            device("shell","am","start","-W","-n",app+"/.PocketActivity")
            tap(show("改期草稿"),"改期草稿")
            assert not any(n.get("text")=="核对并提交" for n in show(due))
            tap(show("关闭"),"关闭")
            if conflict:
                assert voice_probe and lose_receipt
                session.request("send",f"面试改到{due}")
                wait()
            device("reverse","--no-rebind",f"tcp:{PORT}",f"tcp:{PORT}")
            bound=True
            pair_phone()
            show("面试")
            session.request("agenda")
            current=wait()["agenda"][0][0].due
            original=choice.split(" · ")[1]
            if conflict:
                assert current==due and original!=due
                show("核对差异")
                tap(show("改期草稿"),"改期草稿")
                menu=show("核对改期差异")
                assert not any(n.get("text")=="核对并提交" for n in menu)
                tap(menu,"核对改期差异")
                page=show("日期已一致")
                assert any(n.get("text")=="删除本机草稿" for n in page)
                tap(page,"保留原稿")
                current=(date.fromisoformat(due)-timedelta(days=2)).isoformat()
                session.request("send",f"面试改到{current}")
                wait()
                show(current)
                tap(show("改期草稿"),"改期草稿")
                tap(show("核对改期差异"),"核对改期差异")
                page=show("按新版起草")
                assert any(all(v in n["text"] for v in (original,current,due,"RoomBusy","草稿依据 #","电脑最新 #"))
                           for n in page)
                assert len(operations)==1 and not reason_ops
                tap(page,"按新版起草")
                tap(show("已按新版起草"),"知道了")
                show("草稿来源有效")
                assert len(operations)==2 and not reason_ops
                session.request("agenda")
                assert wait()["agenda"][0][0].due==current
                print("Same-date retained; divergence reviewed; new operation, no automatic write",flush=True)
            else:
                assert original==current!=due
            print("Draft survived restart without automatic submission",flush=True)
            tap(show("改期草稿"),"改期草稿")
            tap(show("核对并提交"),"核对并提交")
            if voice_probe is not None:
                preview=show("原因：RoomBusy")
                assert any(current in n["text"] and due in n["text"] for n in preview)
                tap(preview,"取消")
                tap(show("改期草稿"),"改期草稿")
                tap(show("核对并提交"),"核对并提交")
                assert not reason_ops
            tap(show("确认提交"),"确认提交")
            if lose_receipt:
                # Reconciliation runs every 1.8 s and may dismiss the transient
                # dialog before a slow UI dump. Require both server evidence
                # and the corresponding visible unconfirmed state.
                deadline = time.monotonic() + 35
                while time.monotonic() < deadline:
                    nodes = ui()
                    labels = [n.get("text", "") for n in nodes]
                    if b"applied" in suppressed:
                        if "尚未确认改期" in labels and "知道了" in labels:
                            tap(nodes, "知道了")
                            print("Unconfirmed reschedule dialog verified", flush=True)
                            break
                        if b"confirmed" in suppressed and any(
                                "草稿暂未核对，未自动提交" in t for t in labels):
                            print("Both receipts suppressed; unverified draft visible after refresh", flush=True)
                            break
                else:
                    raise AssertionError(f"No unconfirmed state; applied hidden={b'applied' in suppressed}, "
                                         f"confirmation hidden={b'confirmed' in suppressed}")
                tap(show("断开电脑记忆"),"断开电脑记忆")
                code=link.authorize_pocket()
                hide_receipt=False
                pair_phone()
                show("电脑已确认上次改期，已清除本机草稿")
                session.request("center",("facts","面试",None))
                assert len(wait()["center"].rows)==(4 if conflict else 2)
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
                if voice_probe is not None:
                    voice_probe(link, speaker, page, show, tap)
                    assert reason_ops == [b"pocket_plan"]
                    print("Offline reason survived restart; only confirmed plan sent it",flush=True)
                    tap(show("核对日期"),"核对日期")
                    tap(show("选择要核对的电脑安排"),due+"  面试")
                    details = "面试改了几次，分别为什么？"
                    preview = show(details)
                    tap(preview, details)
                    assert len(link.seen) == 1
                    tap(show("发送问题"),"发送问题")
                    count_answer="改期有3次" if conflict else "改期有1次"
                    page = show(count_answer)
                    assert any("当时记录的原因是「RoomBusy」" in n.get("text","") for n in page)
                    assert len(link.seen) == 2 and link.blocks
                    tap(page, "核对日期")
                    tap(show("选择要核对的电脑安排"),due+"  面试")
                    show("发送问题")
                    session.request("mute",("面试",True))
                    wait()
                    end = time.monotonic() + 18
                    while time.monotonic() < end:
                        page = ui()
                        if not any(item in n.get("text","") for n in page
                                   for item in ("面试","RoomBusy","发送问题",count_answer,due)):
                            break
                    else:
                        raise AssertionError("Muted agenda or question still on screen")
                    assert not link.blocks and not link.reading
                    session.request("mute",("面试",False))
                    wait()
                    tap(show(count_answer),"返回手机对话")
                    print("Pocket change count, latest reason, stale dialog removal and muted playback cleared",flush=True)
                else:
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
                assert len(link.seen)==(2 if voice_probe is not None else 1)
                print("Same APK: separate Link authorization, two verified dates read, lease returned",flush=True)
                pair_phone()
                show("面试")
            if conflict:
                # Exercise the destructive choice on a fresh, disposable draft only.
                target=(date.fromisoformat(due)+timedelta(days=1)).isoformat()
                tap(show("改期草稿"),"改期草稿")
                tap(show("选一项安排留作草稿"),"面试 · "+due)
                edit_date(target)
                if "mInputShown=true" in device("shell","dumpsys","input_method"):
                    device("shell","input","keyevent","KEYCODE_BACK")
                tap(show("保存草稿"),"保存草稿")
                tap(show("草稿已加密保存"),"知道了")
                expect_cache("仍有草稿 1")
                tap(show("断开电脑记忆"),"断开电脑记忆")
                session.request("send",f"面试改到{target}")
                wait()
                pair_phone()
                show("核对差异")
                tap(show("改期草稿"),"改期草稿")
                tap(show("核对改期差异"),"核对改期差异")
                tap(show("日期已一致"),"删除本机草稿")
                tap(show("本机草稿已删除"),"知道了")
                expect_cache("上次报告为空 1")
                device("shell","am","force-stop",app)
                device("shell","am","start","-W","-n",app+"/.PocketActivity")
                tap(show("改期草稿"),"改期草稿")
                tap(show("先连接电脑"),"知道了")
                pair_phone()
                show("面试")
                session.request("center",("facts","面试",None))
                assert len(wait()["center"].rows)==5
                session.request("agenda")
                assert wait()["agenda"][0][0].due==target
                due=target
                print("Same-date draft deleted locally; cold restart empty; no extra PC revision",flush=True)
            if before_withdrawal_draft is not None:
                # The new checkpoint changes archive provenance. Re-pair and
                # read the fresh projection before saving a bound draft.
                tap(show("断开电脑记忆"),"断开电脑记忆")
                before_withdrawal_draft(session)
                pair_phone()
                show("面试")
            # Keep a second encrypted draft offline while its PC source disappears.
            tap(show("改期草稿"),"改期草稿")
            page=show("选一项安排留作草稿")
            tap(page,"面试 · "+due)
            tap(show("保存草稿"),"保存草稿")
            tap(show("草稿已加密保存"),"知道了")
            expect_cache("仍有草稿 1")
            tap(show("断开电脑记忆"),"断开电脑记忆")
            session.request("forget","面试")
            wait()
            expect_cache("待核对 1")
            tap(show("改期草稿"),"改期草稿")
            tap(show("关闭"),"关闭")
            pair_phone()
            show("电脑原安排已撤回，已清除本机草稿")
            expect_cache("上次报告为空 1")
            assert not any("面试" in n.get("text","") for n in show("暂无"))
            tap(show("改期草稿"),"改期草稿")
            tap(show("先连接电脑"),"知道了")
            print("Offline draft removed after verified PC withdrawal on reconnect",flush=True)
            def history_status(expected):
                for _ in range(16):
                    session.request("center",("system","",None))
                    status=wait()["center"].history_status
                    if "共登记 1 个安装" in status and expected in status:
                        return
                    time.sleep(1)
                raise AssertionError(status)
            def remove_pc(question):
                session.request("center",("pocket","",None))
                seq,=[r.seq for r in wait()["center"].rows if r.value.question==question]
                session.request("pocket_remove",seq)
                plan=wait()["confirm_erase"]
                session.request("erase",plan)
                assert wait()["erased"]==1
            def review_copy(question,choice):
                tap(show("核对撤回 (1)"),"核对撤回 (1)")
                row=next(n["text"] for n in show("选择本机副本") if n.get("text","").endswith(question))
                tap(show("选择本机副本"),row)
                tap(show("删除这条手机对话"),choice)
            assert uploads==[b"pocket_add"]*2, uploads
            first,second="What is 2 plus 3?","What did I just ask?"
            history_status("上次未命中 1")
            remove_pc(second)
            history_status("仍有撤回项 1")
            review_copy(second,"删除本机副本")
            history_status("上次未命中 1")
            device("shell","am","force-stop",app)
            device("shell","am","start","-W","-n",app+"/.PocketActivity")
            assert not any(second in n.get("text","") for n in show(first))
            print("Online withdrawal: encrypted journal retained only the unrelated turn",flush=True)
            remove_pc(first)
            history_status("待复查 1")
            pair_phone()
            history_status("仍有撤回项 1")
            review_copy(first,"保留")
            show(first)
            review_copy(first,"删除本机副本")
            history_status("上次未命中 1")
            show("今天想聊点什么")
            device("shell","am","force-stop",app)
            device("shell","am","start","-W","-n",app+"/.PocketActivity")
            show("今天想聊点什么")
            pair_phone()
            show("暂无")
            session.request("center",("pocket","",None))
            assert not wait()["center"].rows and uploads==[b"pocket_add"]*2
            print("Offline withdrawal: retain, confirm, cold restart, zero repeated bodies",flush=True)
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
    cli.add_argument("--fresh-upload",action="store_true")
    args=cli.parse_args()
    run(args.adb,args.port,args.serial,lose_receipt=args.lose_receipt,unified=args.unified,fresh_upload=args.fresh_upload)


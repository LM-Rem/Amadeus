"""Exact ordinary Connected v1 -> signed v2, isolated x86_64 retention gate.

Only use the dedicated offline emulator. Never reads signing material, a daily
store, an actual handset, or any personal Android installation.
"""
import argparse
from contextlib import closing
from functools import partial
import json
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory
import time

from research.clients.pocket_package_compat import ORDINARY, ORDINARY_SIGNER, ACTIVITY, PACKAGES, file_sha

ROOT = Path(__file__).resolve().parents[2]
OLD, OLD_SHA = PACKAGES[ORDINARY]["x86_64"]
NEW = ROOT / "build/pocket-connected-upgrade-candidate-v2/Amadeus-Pocket-Connected-Upgrade-v2-x86_64.apk"
NEW_SHA = "de26ffafe6b5b390632da0e2335d5d39e8d07b80471ec1479df12fa98dc27fb4"
QUESTION = "Reply only OK: silver-lighthouse."
PRIVATE_DRAFT = "UNSENT-PRIVATE-SYNTHETIC-SHELL"
ACT = ORDINARY + "/" + ACTIVITY


def run(device, log, root, *, outcome):
    from datetime import date, timedelta
    from amadeus.phone import Bridge, Link, reply
    from amadeus.playback import Speaker
    from amadeus.providers import Mock
    from amadeus.session import Session
    from research.clients.p9_private_selection_smoke import DedicatedAdbFailure
    from research.clients.pocket_field_visible_usb import REMOTE
    from research.clients.pocket_unified_gate import pocket_controls

    def package(version):
        uid = re.findall(r"^package:org\.amadeus\.pocket uid:(\d+)$",
                         device("shell", "pm", "list", "packages", "-U", ORDINARY), re.M)
        assert len(uid) == 1
        info = device("shell", "dumpsys", "package", ORDINARY)
        first = re.findall(r"\bfirstInstallTime=([^\r\n]+)", info)
        assert len(set(first)) == 1 and re.search(rf"\bversionCode={version}\b", info)
        return uid[0], first[0]

    def start(reuse=False):
        out = device("shell", "am", "start", "-W", "-a", "android.intent.action.MAIN",
                     "-c", "android.intent.category.LAUNCHER", "-f",
                     "0x10200000" if reuse else "0x10008000", "-n", ACT)
        assert "Status: ok" in out

    def process():
        try:
            return device("shell", "pidof", ORDINARY).strip()
        except (AssertionError, DedicatedAdbFailure):
            return ""

    def record():
        results = set()
        for row in device("shell", "dumpsys", "activity", "activities").splitlines():
            if ACT in row or (ORDINARY + "/.PocketActivity") in row:
                m = re.search(r"ActivityRecord[{]([A-Fa-f0-9]+) [^}]*? t([0-9]+)[}\s]", row)
                if m:
                    results.add(m.groups())
        return next(iter(results)) if len(results) == 1 else None

    assert not device("reverse", "--list").strip()
    assert "default" not in device("shell", "ip", "route", "show")
    assert not device("shell", "pm", "list", "packages", ORDINARY).strip()
    assert "Success" in device("install", str(OLD), timeout=150)
    baseline = package(1)
    start()
    wait, see, all_text, visible, point, tap, enter = pocket_controls(device, package=ORDINARY)

    def screen(label, seconds=37):
        return see(lambda page: label in all_text(page), "Missing expected isolated UI: "+label, seconds)

    def wait_reply():
        def answer(page):
            texts = [n.get("text", "") for n in page if n.get("class") == "android.widget.TextView"]
            if QUESTION not in "\n".join(texts) or "Amadeus" not in texts or not visible(page, "发送"):
                return None
            index = texts.index("Amadeus")
            candidate = (texts[index+1].strip() if len(texts)>index+1 else "")
            return candidate or None
        page = see(answer, "No readable completed synthetic turn", 155)
        return answer(page)

    def pair(token):
        tap("连接电脑记忆", screen("连接电脑记忆"))
        nodes = [n for n in screen("取消") if n.get("class") == "android.widget.EditText"
                 and n.get("password") == "true"]
        assert len(nodes) == 1
        point(nodes[0])
        try:
            device("shell", "input", "text", token)
        except Exception:
            raise RuntimeError("Unable to insert temporary synthetic pairing value") from None
        tap("连接")
        screen("电脑近期安排")

    see(lambda page: bool(visible(page,"发送")) and "今天想聊点什么" in all_text(page),
        "Old isolated Pocket model was not ready", 150)
    enter(QUESTION.replace(" ","%s"), QUESTION)
    tap("发送")
    original_answer = wait_reply()
    log("Exact v1 produced a single genuine local synthetic question/answer before the upgrade.")

    wire_trace, install_ids = [], {}
    stage = "v1"
    with TemporaryDirectory(dir=root, prefix="ordinary-pocket-upgrade-") as folder:
        path = Path(folder)/"synthetic-only.sqlite"
        provider = Mock(0)
        session = Session(path,provider)
        speaker = Speaker(lambda *_:None)
        def no_audio():
            raise RuntimeError("Data only")
        link = Link(session, speaker, voice=no_audio)
        session.link = link
        original = link.handle
        bridge = None
        mapped = False

        def ready(action=None, value=None):
            if action:
                session.request(action,value)
            collected={}
            while True:
                kind, data = session.events.get(timeout=13)
                assert kind not in ("error","fatal","phone_error"), (kind,action)
                if kind=="ready":
                    return collected
                collected[kind]=data

        def observed(frame):
            _, op, _, _, body = frame.decode().split("\t",4)
            wire_trace.append((stage,op))
            if op not in {"pocket_view","pocket_cache","pocket_history","pocket_result","pocket_add","pocket_check"}:
                return reply("locked")
            if op in {"pocket_cache","pocket_history","pocket_add"}:
                obj=json.loads(body)
                if op=="pocket_history":
                    assert isinstance(obj.get("rows"),list) and len(obj["rows"]) == 1
                if op=="pocket_add":
                    assert obj.get("question")==QUESTION and obj.get("answer")==original_answer
                if op=="pocket_cache" and obj.get("state")=="enroll":
                    identify=obj["client"]
                    assert re.fullmatch("[0-9a-f]{32}",identify)
                    install_ids.setdefault(stage,set()).add(identify)
            return original(frame)

        def agenda_still_original(due):
            with closing(sqlite3.connect(path.as_uri()+"?mode=ro",uri=True,timeout=3)) as db:
                saved=db.execute("SELECT x.due FROM facts f JOIN extraction x USING(revision) "
                                 "WHERE f.scope='mock' AND f.name='面试'").fetchall()
                writes=db.execute("SELECT count(*) FROM turns WHERE id LIKE 'pocket-plan-%'").fetchone()[0]
            assert saved==[(due,)] and writes==0 and not any(op=="pocket_plan" for _,op in wire_trace)

        try:
            ready()
            ready("maintenance","BACKUP")
            ready("send","明天有面试")
            items=ready("agenda")["agenda"][0]
            assert len(items)==1 and items[0].key=="面试"
            original_day=items[0].due
            proposed_day=(date.fromisoformat(original_day)+timedelta(days=3)).isoformat()
            access=link.authorize_pocket()
            assert access
            link.handle=observed
            bridge=Bridge(link,0)
            host,port=bridge.server_address
            assert host=="127.0.0.1" and port!=38194
            device("reverse","--no-rebind",REMOTE,f"tcp:{port}")
            mapped=True
            pair(access)
            assert len(install_ids.get("v1",set()))==1
            tap("改期草稿")
            tap("面试 · "+original_day,screen("选一项安排留作草稿"))
            tap("保存草稿",screen("保存草稿"))
            tap("知道了",screen("草稿已加密保存"))
            tap("断开电脑记忆")
            screen("连接电脑记忆")
            tap("改期草稿")
            tap("修改日期和原因",screen("修改日期和原因"))
            fields=[n for n in screen("保存草稿") if n.get("class")=="android.widget.EditText"
                    and n.get("text")==original_day]
            assert len(fields)==1
            point(fields[0])
            device("shell","input","keyevent","123",*(["67"]*10))
            device("shell","input","text",proposed_day)
            tap("保存草稿",screen("保存草稿"))
            tap("知道了",screen("草稿已加密保存"))
            agenda_still_original(original_day)
            assert "Success" in device("install","-r",str(NEW),timeout=150)
            assert package(2)==baseline
            stage="v2"
            start()
            assert wait_reply()==original_answer
            screen("连接电脑记忆")
            tap("改期草稿")
            plan=screen(original_day+" → "+proposed_day)
            assert "面试" in all_text(plan)
            tap("关闭",plan)
            assert not any(a=="v2" for a,_ in wire_trace), "New launch must never auto-pair"
            pair(access)
            screen("草稿来源有效")
            assert install_ids.get("v2")==install_ids.get("v1")
            assert len(install_ids["v2"])==1
            assert sum(op=="pocket_add" for _,op in wire_trace)==1
            agenda_still_original(original_day)
            outcome.update(sameUidAndInstallTime=True, versionCode=2, sameEncryptedTurn=True,
                           sameDraft=True, sameInstallationIdentity=True, autoPair=False, agendaWrites=0)
            log("Real install -r succeeded: identical UID/first install time, exact old encrypted turn and draft, same manual enrollment identity, no auto-pair/write.")
            tap("断开电脑记忆")
            screen("连接电脑记忆")
            tap("私密")
            assert "私密 · " in all_text(screen("返回普通"))
            enter(PRIVATE_DRAFT,PRIVATE_DRAFT)
            old_pid, old_record = process(), record()
            if not old_pid or not old_record:
                outcome["sameTaskPrivate"]="not verified: original process/activity identity ambiguous"
                log(outcome["sameTaskPrivate"])
                return
            device("shell","input","keyevent","KEYCODE_HOME")
            time.sleep(2)
            try:
                def gone():
                    if process():
                        device("shell","am","kill",ORDINARY)
                    return not process()
                wait(gone,"No witnessed background reclamation",30)
                start(True)
                new_pid=wait(process,"No reconstructed process ID",24)
                new_record=wait(record,"No reconstructed activity identity",24)
            except (AssertionError,DedicatedAdbFailure):
                outcome["sameTaskPrivate"]="not verified: isolated OS did not reproduce the saved task"
                log(outcome["sameTaskPrivate"])
                return
            log("Independent v2 lifecycle identity: changedPid="+str(old_pid!=new_pid)
                +"; sameTask="+str(old_record[1]==new_record[1])+"; sameActivityRecord="+str(old_record==new_record))
            if (old_pid==new_pid or old_record!=new_record):
                outcome["sameTaskPrivate"]="not verified: different or unproven task/activity record"
                log(outcome["sameTaskPrivate"])
                return
            private=screen("返回普通")
            assert "私密 · " in all_text(private)
            assert all(label not in all_text(private) for label in (QUESTION, PRIVATE_DRAFT))
            assert all(visible(private,label,False) for label in
                       ("连接电脑记忆","联机对话与朗读","改期草稿","导出手机对话"))
            tap("返回普通",private)
            assert wait_reply()==original_answer
            agenda_still_original(original_day)
            outcome["sameTaskPrivate"]=True
            log("New v2 separately passed an actual different-PID same-task/activity private shell; no ordinary text until manual return.")
        finally:
            try:
                if mapped:
                    device("reverse","--remove",REMOTE)
                    assert not device("reverse","--list").strip()
            finally:
                try:
                    if bridge is not None:
                        bridge.close()
                finally:
                    session.request("exit")
                    session.worker.join(8)
                    speaker.close()
                    assert not session.worker.is_alive()


def main():
    assert __debug__
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--emulator",action="store_true")
    if not p.parse_args().emulator:
        p.print_help()
        return
    from research.clients.p9_private_selection_smoke import run_linkclean
    assert file_sha(OLD)==OLD_SHA and file_sha(NEW)==NEW_SHA
    result={"package":ORDINARY,"expectedPublicCertificate":ORDINARY_SIGNER,"physical":False}
    run_linkclean(5254,5660,partial(run,outcome=result),settled_guest=True)
    assert result.get("sameUidAndInstallTime") and file_sha(OLD)==OLD_SHA and file_sha(NEW)==NEW_SHA
    print(json.dumps(result,ensure_ascii=True),flush=True)
    print("EXACT ORDINARY CONNECTED V1 TO V2 RETENTION PASS after isolated cleanup.")


if __name__=="__main__":
    main()

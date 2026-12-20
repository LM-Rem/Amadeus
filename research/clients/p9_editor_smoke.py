"""Appointment-only Android write through the dedicated loopback service."""
import argparse
from functools import partial
from uuid import uuid4

from research.clients.p9_android_tls_smoke import run


def story(*, desk, mobile_role, service, press, login, wait_for, sees, log, input_field,
          snapshots, with_archives=False, **unused):
    appointment, project = "sample-appointment", "sample-project"

    def write(key, seq, rev, day):
        return desk("put", "--epoch", epoch, "--event-id", str(uuid4()), "--sequence", seq,
                    "--revision", rev, "--subject", key, "--day", day, "--phase", "planned")

    def projection():
        response = desk("sync", "--epoch", epoch)
        assert response["kind"] == "events"
        return {row["subject"]: (row["revision"], row["payload"]["day_offset"])
                for row in response["records"]}

    def stage():
        input_field("新日期（0–31）", "7")
        press("暂存改期")
        wait_for("待确认")

    with service():
        epoch = desk("health")["epoch"]
        desk("checkpoint", "--epoch", epoch)
        assert write(appointment, 1, 0, 2)["revision"] == 1
        assert write(project, 2, 0, 5)["revision"] == 1
        login("server-ca", "已连接")
        press("同步")
        assert sees("D+2", wait_for("D+5"))
        for op, key in (("put", project), ("revoke", appointment)):
            args = ["--day", "6", "--phase", "rescheduled"] if op == "put" else []
            assert mobile_role(op, "--epoch", epoch, "--event-id", str(uuid4()),
                               "--sequence", 1, "--revision", 1, "--subject", key,
                               *args, code=3)["status"] == 403
        stage()
        assert projection()[appointment] == (1, 2)
        assert write(appointment, 3, 1, 3)["revision"] == 2
        press("确认改期")
        wait_for("草稿已失效")
        assert projection()[appointment] == (2, 3)
        log("Out-of-scope writes denied, staging inert, stale draft refused")
        press("同步")
        wait_for("D+3")
        stage()
        press("放弃草稿")
        wait_for("草稿已放弃")
        assert projection()[appointment] == (2, 3)
        # No desktop client running from here through receipt and phone sync.
        press("暂存改期")
        press("确认改期")
        wait_for("改期已确认")
        press("同步")
        assert sees("D+5", wait_for("D+7"))
        press("断开")
        assert not sees("D+", wait_for("未连接"))
        log("Android independently committed D+7, explicit sync and disconnect passed")

    if with_archives:
        snapshots()
        log("Packaged backend stored and verified a pre-withdrawal fixture snapshot")

    with service():
        assert desk("health")["epoch"] == epoch
        desk("checkpoint", "--epoch", epoch)
        assert projection() == {appointment: (3, 7), project: (1, 5)}
        login("server-ca", "已连接")
        press("同步")
        wait_for("D+7")
        stage_day = "新日期（0–31）"
        input_field(stage_day, "9")
        press("暂存改期")
        assert desk("revoke", "--epoch", epoch, "--event-id", str(uuid4()), "--sequence", 4,
                    "--revision", 3, "--subject", appointment)["revision"] == 4
        press("确认改期")
        wait_for("草稿已失效")
        press("同步")
        assert not sees("D+7", wait_for("待确认撤销"))
        press("确认撤销")
        wait_for("已撤销")
        press("同步")
        rows = wait_for("D+5")
        assert not any(sees(s, rows) for s in ("D+7", "D+9", "暂存改期"))
        log("Restart, desktop readback, Android reconnect, tombstone and ACK passed")

    if with_archives:
        snapshots(after_revoke=True)
        log("Packaged backend rejected stale restore and refused to run the fresh inspection copy")


def recovery(*, desk, mobile_role, service, press, login, wait_for, sees, log, input_field,
             restart_editor, snapshots, **unused):
    def submit_without_response():
        input_field("新日期（0–31）", "7")
        press("暂存改期")
        press("确认改期")
        assert not sees("D+", wait_for("未获改期回执"))
        assert not sees("D+", restart_editor())

    def checkpoint(sequence):
        assert desk("health")["epoch"] == epoch
        desk("checkpoint", "--epoch", epoch)
        state = mobile_role("checkpoint", "--epoch", epoch)["response"]
        assert state["client_seq"] == sequence
        return state["last_event_id"]

    def clear():
        press("清除核对记录")
        press("确认清除")
        wait_for("已清除核对记录")

    def desktop_write(seq, rev, day):
        result = desk("put", "--epoch", epoch, "--event-id", str(uuid4()), "--sequence", seq,
                      "--revision", rev, "--subject", "sample-appointment",
                      "--day", day, "--phase", "rescheduled" if rev else "planned")
        assert result["revision"] == rev + 1

    with service("before"):
        epoch = desk("health")["epoch"]
        desk("checkpoint", "--epoch", epoch)
        desktop_write(1, 0, 2)
        login("server-ca", "已连接")
        press("同步")
        wait_for("当前 D+2")
        submit_without_response()
    log("Service exited before commit, Android process restarted with marker only")

    with service("after"):
        assert checkpoint(0) is None
        assert not sees("D+", login("server-ca", "尚未查到上次改期"))
        press("同步")
        assert not sees("暂存改期", wait_for("当前 D+2"))
        clear()
        assert checkpoint(0) is None
        submit_without_response()
    log("No automatic resend; second explicit change committed before response loss")

    snapshots()
    with service(alternate=True):
        assert desk("health")["epoch"] != epoch
        rows = login("server-ca", "账本不同")
        assert sees("有改期待核对", rows) and not sees("D+", rows)
        assert not any(n.get("text") in ("同步", "确认撤销") and n.get("enabled") == "true"
                       for n in rows)
        log("Same port and certificates, foreign ledger blocked and pending marker retained")

    with service():
        event = checkpoint(1)
        assert event
        newer = str(uuid4())
        update = mobile_role("put", "--epoch", epoch, "--event-id", newer, "--sequence", 2,
                             "--revision", 2, "--subject", "sample-appointment",
                             "--day", 8, "--phase", "rescheduled")
        assert update["response"]["revision"] == 3 and checkpoint(2) == newer
        desktop_write(2, 3, 9)
        assert not sees("D+", login("server-ca", "之后还有新修订"))
        press("同步")
        rows = wait_for("当前 D+9")
        assert sees("原定 D+2", rows) and not sees("D+7", rows) and not sees("暂存改期", rows)
        assert checkpoint(2) == newer
        history = desk("sync", "--epoch", epoch)["records"]
        assert [(r["revision"], r["payload"]["day_offset"]) for r in history] == [(1,2),(2,7),(3,8),(4,9)]
        log("Historical receipt matched after a later phone write and a desktop write")
        assert desk("revoke", "--epoch", epoch, "--event-id", str(uuid4()), "--sequence", 3,
                    "--revision", 4, "--subject", "sample-appointment")["revision"] == 5
        press("同步")
        rows = wait_for("待确认撤销")
        assert not sees("D+", rows) and not sees("上次改期已写入", rows)
        press("确认撤销")
        wait_for("已撤销")
        press("同步")
        assert not sees("D+", wait_for("没有可见样例"))
        restart_editor()
    snapshots(after_revoke=True)
    log("Stale backup denied, fresh inspection copy cannot serve")
    with service():
        assert checkpoint(2) == newer
        rows = login("server-ca", "预约已撤回")
        assert not sees("D+", rows) and not sees("上次改期已写入", rows)
        press("同步")
        assert not sees("D+", wait_for("没有可见样例"))
        clear()
        assert checkpoint(2) == newer
        press("断开")
        assert not sees("有改期待核对", wait_for("未连接"))
        log("Revocation survived both restarts and offline backup checks; no resubmission")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, required=True)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--adb", default=r"D:/Code/AndroidSDK/platform-tools/adb.exe")
    parser.add_argument("--openssl", default=r"D:/Code/Git/mingw64/bin/openssl.exe")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--recovery", action="store_true")
    mode.add_argument("--packaged", action="store_true", help="Use the fixed #64 editor zipapp, not source")
    args = parser.parse_args()
    scenario = recovery if args.recovery else partial(story, with_archives=args.packaged)
    run(args.adb, args.openssl, args.port, args.serial, scenario=scenario,
        editor=True, packaged_editor=args.packaged)

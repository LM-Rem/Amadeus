"""Offline candidate verification and restricted manual field-acceptance receipts."""
import argparse
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
import uuid

from amadeus.windows_release import ReleaseError, _chain
from tools.first_story_gate import BASE, GateFailure, path_check

# .106 static verification and same-story replay are tied strictly to
# the tested candidate. A renamed or newer build needs new evidence, not a
# permissive CLI override. The digests are artifact identities, not signatures.
CANDIDATE = "0.1.0-preview.106"
FILES = {
    "windows": ("windows-preview/Amadeus-0.1.0-preview.106.zip",
                "2ac6d7dcfc1ac695546f279675f2ee17ec3475e7c2a30b00c79c8a4c4211a2f7"),
    "manager": ("windows-preview/Amadeus-Manager-0.1.0-preview.106.pyz",
                "4fe63d47f8fa7fe200370a6224a1617fbab50eb9315ec1f477e6b47190ef8079"),
    "pocket-arm64": ("Amadeus-Pocket-Connected.apk",
                     "1a56c4d8c384e8da870491f69622f9af540db89a97f2c266998a5320dbe9c03a"),
    "pocket-x86_64": ("Amadeus-Pocket-Connected-x86_64.apk",
                      "a84890ab5d8b6161c6cf7a3c60b3e7c99684a7039490e5c6dc81f9c177b8ca7b"),
}
TRACKS = {
    "phone": {
        "offline-launch": "在自己授权的 ARM64 手机上核对安装包并冷启动；关闭网络和电脑连接后仍能进行文字对话。",
        "usb-private": "可信 USB 配对。普通模式允许操作、私密模式不传内容，退出后可回撤配对。",
        "draft-reason": "断线填写合成原因，冷启动再配对，取消预览不写入，确认后只改一次，跨端可核对原文与原因。",
        "agenda-history": "联机页取消预览不写入，确认次数与原因后核对答复；电脑暂停主题后手机移除旧弹窗、文字和朗读。",
        "draft-withdrawal": "先断线留草稿，电脑删除合成来源后再重连。对应草稿确已清除，未撤回的草稿保留。",
        "voice-handoff": "用实际手机音频和蓝牙分别检查打断与交接，从未确认语句接续，不让双端同时播放。",
        "lockscreen-background": "正式端支持后，检查锁屏不显示私人详情、撤回不触发旧提醒、后台退出后不采集。",
    },
    "conflict": {
        "same-date-delete": "手机离线留稿，电脑改到草稿同日。重连核对后删除本机草稿，重启后仍为空，电脑无新增修订。",
        "same-date-keep": "另建合成日程重复同日冲突，选择保留原稿。重开仍有原日期、草稿日期和合成原因，未自动提交。",
        "review-divergence": "电脑再改到第三天。手机核对依据、电脑最新和草稿三日期及原因，取消后电脑与草稿均不变。",
        "rebase-draft": "重新核对后按新版起草，重启核对新依据和保留的目标日期、原因。确认前电脑仍为第三天。",
        "reconnect-once": "明确确认后断线再配对，电脑只多一次改期，手机不残留已完成草稿。核对最终日期、改期次数与最新原因。",
    },
    "cloud": {
        "authorization-budget": "经用户确认服务商、区域、费用上限、公开范围和响应人；先只准合成数据。",
        "tls-auth": "正式配置经批准后，核对 TLS、各端登录权限、按设备撤销、到期和重连拒绝边界。",
        "takeover-without-pc": "只用合成日程，在电脑真正关机时经移动网络明确提交和检查原日期/新日期。",
        "restart-restore": "用隔离试点验证授权和撤销在服务重启、备份恢复后不复活；不读取真实资料。",
        "rollback-budget": "验证单主冻结与可撤销回退，监测费用和拒绝超预算。不启动自动生产调度。",
    },
}
OUTCOMES = ("not-run", "passed", "failed", "blocked")
ID = re.compile(r"[0-9a-f]{32}")
DATE = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z")
LIMIT = 8192


class ReceiptError(ValueError):
    pass


def artifact_identity():
    return {role: digest for role, (_, digest) in FILES.items()}


def inventory(base):
    rows = {}
    for role, (name, expected) in FILES.items():
        try:
            location = path_check(base/"build"/name, Path(name).suffix)
            if not 0 < location.stat().st_size <= 800*1024**2:
                rows[role] = "wrong-size"
                continue
            with location.open("rb") as stream:
                observed = hashlib.file_digest(stream, "sha256").hexdigest()
            rows[role] = "matched" if observed == expected else "digest-mismatch"
        except (GateFailure, ReleaseError, OSError):
            rows[role] = "missing-or-unsafe"
    return rows


def inventory_matches(rows):
    return set(rows) == set(FILES) and all(v == "matched" for v in rows.values())


def timestamp():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_receipt(track, ident):
    if track not in TRACKS or not isinstance(ident, str) or not ID.fullmatch(ident):
        raise ReceiptError("验收类型或记录 ID 无效。")
    return {"schema": 1, "candidate": CANDIDATE, "track": track, "id": ident,
            "artifact_identity": artifact_identity(),
            "observations": {step: {"outcome": "not-run", "utc": None} for step in TRACKS[track]}}


def validate(data, ident):
    heads = ("schema", "candidate", "track", "id", "artifact_identity", "observations")
    if (type(data) is not dict or set(data) != set(heads) or type(data["schema"]) is not int
            or data["schema"] != 1 or not isinstance(data["track"], str)
            or data["track"] not in TRACKS or data["id"] != ident):
        raise ReceiptError("记录格式或 ID 无效；不读取自由文本、日志或附件。")
    if data["candidate"] != CANDIDATE or data["artifact_identity"] != artifact_identity():
        raise ReceiptError("记录绑定另一候选版，不沿用旧结果。")
    entries = data["observations"]
    if type(entries) is not dict or set(entries) != set(TRACKS[data["track"]]):
        raise ReceiptError("只接受对应验收卡上的固定步骤。")
    for item in entries.values():
        if type(item) is not dict or set(item) != {"outcome", "utc"} or item["outcome"] not in OUTCOMES:
            raise ReceiptError("只接受固定结果字段，不接受私人数据或注释。")
        utc = item["utc"]
        if item["outcome"] == "not-run":
            if utc is not None:
                raise ReceiptError("未执行的步骤不能带实测时间。")
        elif not isinstance(utc, str) or not DATE.fullmatch(utc):
            raise ReceiptError("回报时间须为固定 UTC 格式。")
        else:
            try:
                datetime.strptime(utc, "%Y-%m-%dT%H:%M:%SZ")
            except ValueError:
                raise ReceiptError("回报时间无效。") from None
    return data


def unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ReceiptError("验收记录包含重复字段。")
        result[k] = v
    return result


def receipt_path(base, ident, *, create=False):
    if not isinstance(ident, str) or not ID.fullmatch(ident):
        raise ReceiptError("必须使用新建验收卡时显示的记录 ID，不能指定目录或文件名。")
    root = path_check(base/"build", directory=True)/"field-acceptance"
    _chain(root)
    if create:
        root.mkdir(exist_ok=True)
    path = root/(ident+".json")
    _chain(path)
    return path


def load_receipt(path, ident):
    if not path.is_file():
        raise ReceiptError("找不到验收卡。请先新建；不会读取其它目录。")
    with path.open("rb") as stream:
        payload = stream.read(LIMIT + 1)
    if not 0 < len(payload) <= LIMIT:
        raise ReceiptError("验收卡大小不合规，不导入外部日志。")
    try:
        data = json.loads(payload.decode("utf-8"), object_pairs_hook=unique)
    except (UnicodeError, json.JSONDecodeError, RecursionError):
        raise ReceiptError("验收卡内容无效；不会输出原文件内容。") from None
    return validate(data, ident)


def write_new(path, receipt):
    with path.open("x", encoding="utf-8", newline="\n") as f:
        json.dump(receipt, f, ensure_ascii=True, separators=(",", ":"))
        f.write("\n")


@contextmanager
def writer_lock(path):
    lock = path.with_suffix(".lock")
    _chain(lock)
    with lock.open("xb"):
        pass
    try:
        yield
    finally:
        lock.unlink()


def record(base, ident, step, outcome):
    if not inventory_matches(inventory(base)):
        raise ReceiptError("本机候选文件已变化或缺失。本次不写回执。")
    path = receipt_path(base, ident)
    with writer_lock(path):
        data = load_receipt(path, ident)
        if step not in data["observations"] or outcome not in OUTCOMES:
            raise ReceiptError("验收项不适用于当前卡。")
        data["observations"][step] = {"outcome": outcome, "utc": None if outcome == "not-run" else timestamp()}
        with NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", delete=False,
                                prefix=ident+"-", suffix=".tmp", dir=path.parent) as f:
            temporary = Path(f.name)
            try:
                json.dump(data, f, ensure_ascii=True, separators=(",", ":"))
                f.write("\n")
            except BaseException:
                f.close()
                temporary.unlink(missing_ok=True)
                raise
        try:
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)
    return data


def result(rows, receipt=None):
    same = inventory_matches(rows)
    report = {
        "candidate": CANDIDATE,
        "inventory": rows,
        "phone_candidate_matches_prior_local_evidence": same,
        "artifact_reference": {k: {"name": Path(name).name, "sha256": digest}
                               for k, (name, digest) in FILES.items()},
        "physical_device_automatically_verified": False,
        "production_ready": False,
        "cloud_trial_automatically_enabled": False,
        "cloud_blocker": "未有已核验生产/试点服务；本命令不询问云账号、服务器或密钥。",
    }
    if receipt is not None:
        results = receipt["observations"]
        report["manual_receipt"] = {
            "id": receipt["id"],
            "track": receipt["track"],
            "relative_path": "build/field-acceptance/"+receipt["id"]+".json",
            "evidence_level": "self_reported_not_independently_verified",
            "steps": {name: {"check": text, **results[name]} for name, text in TRACKS[receipt["track"]].items()},
            "checklist_all_reported_pass": same and all(e["outcome"] == "passed" for e in results.values()),
        }
    return report


def main(argv=None, *, base=BASE):
    cli = argparse.ArgumentParser(description="离线核对候选安装文件，建立只带状态的人工验收卡。不接手机、服务器或资料。")
    sub = cli.add_subparsers(dest="action")
    sub.add_parser("status", help="只核对本机产物（默认）")
    new = sub.add_parser("new", help="在 build/field-acceptance 新建一份验收卡")
    new.add_argument("track", choices=tuple(TRACKS))
    show = sub.add_parser("show", help="核对并展示自己记录的步骤")
    show.add_argument("id")
    op = sub.add_parser("record", help="只记录人工观察到的结果")
    op.add_argument("id")
    op.add_argument("step", choices=tuple(step for track in TRACKS.values() for step in track))
    op.add_argument("outcome", choices=OUTCOMES)
    args = cli.parse_args(argv)
    rows = inventory(base)
    try:
        receipt = None
        if args.action == "new":
            if not inventory_matches(rows):
                raise ReceiptError("本机候选文件未对齐，不能开新卡。")
            ident = uuid.uuid4().hex
            receipt = new_receipt(args.track, ident)
            write_new(receipt_path(base, ident, create=True), receipt)
        elif args.action == "show":
            receipt = load_receipt(receipt_path(base, args.id), args.id)
        elif args.action == "record":
            receipt = record(base, args.id, args.step, args.outcome)
        print(json.dumps(result(rows, receipt), ensure_ascii=False, indent=2))
        return 0 if inventory_matches(rows) else 3
    except (ReceiptError, GateFailure, ReleaseError) as exc:
        reason = str(exc) if isinstance(exc, ReceiptError) else "验收卡目录未通过本机校验。"
        print(json.dumps({"error": reason, "production_ready": False}, ensure_ascii=False))
        return 3
    except OSError:
        print(json.dumps({"error": "无法读取或写入验收卡，可能另有进程正在更新。", "production_ready": False},
                         ensure_ascii=False))
        return 3


if __name__ == "__main__":
    raise SystemExit(main())

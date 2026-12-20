"""Run the explicit local Amadeus first-story release checks on synthetic data."""
import argparse
from collections import deque
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from threading import Thread
from zipfile import BadZipFile, ZipFile

from amadeus.windows_release import _chain, ReleaseError
from amadeus.windows_release_policy import ALLOWED

BASE = Path(__file__).absolute().parents[1]
OUTPUT = BASE / "build/windows-preview"
ARM = BASE / "build/Amadeus-Pocket-Connected.apk"
X64 = BASE / "build/Amadeus-Pocket-Connected-x86_64.apk"
DEFAULT_SDK = Path(r"D:\Code\AndroidSDK")
DEFAULT_JAVA = Path(r"D:\Code\Android Studio\jbr\bin\java.exe")
OLD = "0.1.0-preview.93"
NEW = "0.1.0-preview.106"
UNVERIFIED = (
    "实体 ARM64 手机、物理 USB/蓝牙和实际端到端听感",
    "电脑真正关机后的移动网络独立同步、生产主节点、TLS 和账号授权",
    "实际锁屏遮挡、来电/通知/静默 SLA",
    "真实资料、跨设备备份恢复和跨机部署",
)
STORY_SOURCES = tuple("amadeus/" + name + ".py" for name in (
    "archive", "calendar_reply", "cognition", "core", "extraction", "mobile_agenda", "phone", "phone_memory",
    "pocket_import", "recovery", "reflection", "review", "session", "timeline",
    "work_brief", "work_inbox", "playback", "speech", "speech_resume",
))
DAILY_SOURCES = tuple(sorted(name for name in ALLOWED if name.startswith(
    ("amadeus/", "clients/live2d/", "native/performance/")) or name == "Amadeus-Live2D.cmd"))
CERT_RE = re.compile(r"^Signer #[1-9][0-9]* certificate SHA-256 digest: ([a-fA-F0-9]{64})$", re.MULTILINE)


CONFLICT_PROOF = "Same-date retained; divergence reviewed; new operation, no automatic write"


SAME_DATE_DELETE_PROOF = "Same-date draft deleted locally; cold restart empty; no extra PC revision"
CONFLICT_MILESTONES = (CONFLICT_PROOF, SAME_DATE_DELETE_PROOF)


class GateFailure(RuntimeError):
    pass


def path_check(raw, kind=None, directory=False):
    path = Path(raw).absolute()
    if ".." in Path(raw).parts:
        raise GateFailure("不接受上级路径跳转。")
    if os.name == "nt":
        if not re.fullmatch(r"[A-Za-z]:", path.drive) or any(":" in p or p.rstrip(" .") != p for p in path.parts[1:]):
            raise GateFailure("仅接受本机固定盘合法路径。")
        from ctypes import WinDLL, wintypes
        drive = WinDLL("kernel32").GetDriveTypeW
        drive.argtypes, drive.restype = [wintypes.LPCWSTR], wintypes.UINT
        if drive(path.anchor) != 3:
            raise GateFailure("仅接受本机固定盘合法路径。")
    _chain(path)
    if directory:
        if not path.is_dir():
            raise GateFailure("缺少本机工具目录：" + path.name)
    elif not path.is_file() or kind and path.suffix.casefold() != kind:
        raise GateFailure("缺少指定的本机产物：" + path.name)
    return path


def run_tool(args, timeout=120):
    result = subprocess.run([str(a) for a in args], cwd=BASE, capture_output=True,
                            encoding="utf-8", errors="replace", timeout=timeout,
                            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if result.returncode:
        raise GateFailure("退出码 " + str(result.returncode) + "： " +
                          (result.stderr or result.stdout)[-1100:].strip())
    return result.stdout


def run_story_tool(args, timeout=360):
    # Surface the last reached stage while the child is live. If the terminal
    # disconnects, old partial output is evidence of only those stages.
    tail = deque(maxlen=35)
    seen_milestones = set()
    with subprocess.Popen([str(a) for a in args], cwd=BASE, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as child:
        def forward():
            for line in child.stdout:
                marker = line.rstrip("\r\n")
                if marker in CONFLICT_MILESTONES:
                    seen_milestones.add(marker)
                tail.append(line)
                print(line.rstrip(), flush=True)

        thread = Thread(target=forward, daemon=True)
        thread.start()
        try:
            status = child.wait(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            child.kill()
            child.wait()
            thread.join(3)
            raise GateFailure("专用模拟器回放超时；最后阶段：" + "".join(tail)[-900:].strip()) from exc
        thread.join(5)
        if thread.is_alive():
            raise GateFailure("专用模拟器进程未关闭输出流；不认可终态。")
        output = "".join(tail)
        if status:
            raise GateFailure(f"模拟器回放退出码 {status}：" + output[-1400:].strip())
        evicted = [m for m in CONFLICT_MILESTONES if m in seen_milestones and m not in output.splitlines()]
        if evicted:
            output = "\n".join(evicted) + "\n" + output
        return output


def shared_android_code(path):
    with ZipFile(path) as apk:
        names = sorted(n for n in apk.namelist() if re.fullmatch(r"classes(?:[2-9]|[1-9][0-9]+)?\.dex", n))
        if not names or "classes.dex" not in names:
            raise GateFailure("Pocket 缺少应用代码。")
        info = {}
        for name in ("AndroidManifest.xml", *names):
            member = apk.getinfo(name)
            if not 1 <= member.file_size <= 40 * 1024**2:
                raise GateFailure("Pocket 应用代码超出允许范围。")
            with apk.open(member) as stream:
                info[name] = hashlib.file_digest(stream, "sha256").hexdigest()
        return info


def assert_matching_android(arm, x64, arm_signers, x64_signers):
    if len(arm_signers) != 1 or arm_signers != x64_signers:
        raise GateFailure("两套 ABI 没有匹配的单一签名证书。")
    if shared_android_code(arm) != shared_android_code(x64):
        raise GateFailure("两套 ABI 的应用代码或 Manifest 不同，不宜当成同一版本交付。")


def apk_check(opts):
    arm, x64 = path_check(opts.pocket_arm64, ".apk"), path_check(opts.pocket_x64, ".apk")
    if arm == x64 or any(p.stat().st_size > 800 * 1024**2 for p in (arm,x64)):
        raise GateFailure("应提供两个正常大小、对应不同 ABI 的安装包。")
    sdk, java = path_check(opts.sdk, directory=True), path_check(opts.java, ".exe")
    signer = path_check(sdk / "build-tools/36.0.0/lib/apksigner.jar", ".jar")
    certs, fingerprints = [], {}
    for path, abi in ((arm,"arm64-v8a"),(x64,"x86_64")):
        checked = run_tool([sys.executable, "-B", "-X", "utf8", "tools/check_android.py",
                            "--pocket-connected", "--sdk", sdk, "--java", java, "--abi", abi, "--apk", path], 180)
        last = checked.strip().splitlines()[-1]
        marker = re.search(r" bytes ([a-f0-9]{64})$", last)
        if not marker:
            raise GateFailure("未找到已核验 APK 的精确摘要。")
        fingerprints[abi] = marker[1]
        output = run_tool([java,"-jar",signer,"verify","--print-certs",path],120)
        certs.append(tuple(s.casefold() for s in CERT_RE.findall(output.replace("\r\n","\n"))))
    assert_matching_android(arm,x64,*certs)
    return {"artifacts":[arm.name,x64.name], "same_signer":True, "same_manifest_and_dex":True,
            "verified_abi_alignment_permissions_assets":True, "physical_device_tested":False,
            "fingerprints":fingerprints}


class ExplicitPath(argparse.Action):
    """Remember even an explicit default path; candidate mode accepts no overrides."""
    def __call__(self, parser, namespace, value, option_string=None):
        setattr(namespace, self.dest, value)
        namespace.explicit_path = option_string


def candidate_paths():
    from tools import build_windows_daily_candidate as daily
    return (OUTPUT / f"Amadeus-{daily.VERSION}.zip",
            OUTPUT / f"Amadeus-Manager-{daily.VERSION}.pyz")


def frozen_identity(opts):
    from tools.field_acceptance import artifact_identity
    pins = artifact_identity()
    if opts.daily_candidate:
        from tools import build_windows_daily_candidate as daily
        after, manager = candidate_paths()
        if (opts.after, opts.manager) != (after, manager):
            raise GateFailure("日常候选路径与生成器的固定版本不符。")
        for role, path in (("windows", after), ("manager", manager)):
            digest = daily.PINS.get(path.name)
            if not isinstance(digest, str) or not re.fullmatch(r"[a-f0-9]{64}", digest):
                raise GateFailure("日常候选缺少冻结摘要：" + path.name)
            pins[role] = digest
    return pins


def prepare():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manager", type=Path, action=ExplicitPath, default=OUTPUT/f"Amadeus-Manager-{NEW}.pyz")
    p.add_argument("--before", type=Path, action=ExplicitPath, default=OUTPUT/f"Amadeus-{OLD}.zip")
    p.add_argument("--after", type=Path, action=ExplicitPath, default=OUTPUT/f"Amadeus-{NEW}.zip")
    p.add_argument("--pocket-arm64", type=Path, action=ExplicitPath, default=ARM)
    p.add_argument("--pocket-x64", type=Path, action=ExplicitPath, default=X64)
    p.add_argument("--sdk", type=Path, action=ExplicitPath, default=DEFAULT_SDK)
    p.add_argument("--java", type=Path, action=ExplicitPath, default=DEFAULT_JAVA)
    p.add_argument("--adb-port", type=int, help="optional caller-owned dedicated ADB server, not default")
    p.add_argument("--serial", help="optional disposable LinkClean emulator, not a physical device")
    p.add_argument("--daily-candidate", action="store_true",
                   help="使用生成器固定的 Windows 日常候选；要求隔离模拟器及完整日常源码，不接受自选路径")
    p.add_argument("--require-simulator", action="store_true")
    p.add_argument("--require-daily", action="store_true",
                   help="要求 Windows 日常入口相关源码在安装及验收结束时均与候选一致")
    p.add_argument("--conflict", action="store_true",
                   help="要求隔离模拟器实测改期冲突；同时要求冻结产物及全部日常源码一致")
    p.add_argument("--isolated-emulator", action="store_true",
                   help="在本机新建受限临时 LinkClean，自动运行并关闭，使用独立端口 5231/5616")
    return p


def source_differences(bundle, names, project=BASE):
    differences = []
    with ZipFile(bundle) as z:
        members = z.namelist()
        for name in names:
            local = project / name
            _chain(local)
            if (members.count(name) != 1 or not local.is_file()
                    or z.getinfo(name).file_size > 2*1024**2
                    or local.stat().st_size != z.getinfo(name).file_size
                    or z.read(name) != local.read_bytes()):
                differences.append(name)
    return differences


def bridge_sources_match(bundle, project=BASE):
    # Current developer sources participate in the Android replay.
    return not source_differences(bundle, STORY_SOURCES, project)


def windows_fingerprints(opts):
    result = {}
    for key, file, suffix in (("manager", opts.manager, ".pyz"), ("before", opts.before, ".zip"),
                              ("after", opts.after, ".zip")):
        with path_check(file, suffix).open("rb") as stream:
            result[key] = hashlib.file_digest(stream, "sha256").hexdigest()
    return result


def window_story(opts):
    fingerprints = windows_fingerprints(opts)
    if opts.conflict or opts.daily_candidate:
        pins = frozen_identity(opts)
        if fingerprints["manager"] != pins["manager"] or fingerprints["after"] != pins["windows"]:
            raise GateFailure("冲突验收的 Windows 构建或管理器不匹配；未执行安装。")
    manager = path_check(opts.manager, ".pyz")
    before, after = path_check(opts.before, ".zip"), path_check(opts.after, ".zip")
    result = run_tool([sys.executable,"-B","-X","utf8","-m","research.clients.windows_story_upgrade",
                       "--manager",manager,"--before",before,"--after",after], 240)
    evidence = json.loads(result.strip().splitlines()[-1])
    expected = ("recovered_old_snapshot_plus_latest_deltas", "withdrawal_preserved",
                "diary_review_work_rebuilt", "memory_schema_migrated",
                "pointer_only_rollback", "ordinary_and_old_profile_unchanged")
    if not isinstance(evidence,dict) or any(evidence.get(k) is not True for k in expected):
        raise GateFailure("安装版恢复没有提供全部必需的隔离证据。")
    if opts.daily_candidate:
        from tools import build_windows_daily_candidate as daily
        if evidence.get("versions") != [OLD, daily.VERSION, OLD]:
            raise GateFailure("安装或回退版本不符；不认可日常候选。")
    evidence["bridge_source_matches_current_checkout"] = bridge_sources_match(after)
    evidence["daily_source_differences"] = source_differences(after, DAILY_SOURCES)
    if fingerprints != windows_fingerprints(opts):
        raise GateFailure("安装期间 Windows 候选文件变化。")
    evidence["fingerprints"] = fingerprints
    return evidence


def actual_pocket_story(opts, expected_apk):
    from importlib.util import find_spec
    from amadeus.speech import TTS_DIR
    missing = tuple(name for name in ("numpy", "onnxruntime", "supertonic")
                    if find_spec(name) is None)
    if missing or not TTS_DIR.is_dir():
        raise GateFailure("现有本机 F1 测试材料或 Python 依赖不齐；请用项目 .venv 运行，未触碰模拟器。")
    # The existing full phone probe installs the exact existing project build.
    # Do not silently validate one package and install a different file.
    if path_check(opts.pocket_x64, ".apk") != X64:
        raise GateFailure("模拟器验收只会使用已检查的项目内置 x86_64 产物，不接受替换路径。")
    def check_apk():
        with X64.open("rb") as stream:
            if hashlib.file_digest(stream,"sha256").hexdigest() != expected_apk:
                raise GateFailure("项目 x86_64 包在资格检查后变化；不能把模拟器结果对应给它。")
    check_apk()
    adb = path_check(Path(opts.sdk)/"platform-tools/adb.exe", ".exe")
    command = [sys.executable,"-B","-X","utf8","-u","-m","research.clients.pocket_story_gate",
                       "--adb",adb,"--port",opts.adb_port,"--serial",opts.serial]
    if opts.conflict:
        command.append("--conflict")
    output = run_story_tool(command, 480)
    if opts.conflict and CONFLICT_PROOF not in output.splitlines():
        raise GateFailure("未收到同日保留、异日审阅和新操作未自动提交的冲突证据。")
    if opts.conflict and SAME_DATE_DELETE_PROOF not in output.splitlines():
        raise GateFailure("未收到同日草稿删除、冷启动无草稿且电脑无额外修订的完整证据。")
    proof = next((line for line in reversed(output.splitlines())
                  if line.startswith("Actual Android/Windows journey ") and "same-store DPAPI" in line), None)
    if "Offline reason survived restart; only confirmed plan sent it" not in output:
        raise GateFailure("未收到离线改期原因经确认才发送的证据。")
    if "Pocket change count, latest reason, stale dialog removal and muted playback cleared" not in output:
        raise GateFailure("未收到手机改期次数、原因与暂停清屏证据。")
    if not proof:
        raise GateFailure("未收到实际跨端接续且同库恢复的完成证据。")
    check_apk()
    if not bridge_sources_match(path_check(opts.after, ".zip")):
        raise GateFailure("模拟器运行期间已安装版所对应的工作区代码发生变化。")
    return {**({"conflict_proof": CONFLICT_PROOF, "same_date_delete_proof": SAME_DATE_DELETE_PROOF} if opts.conflict else {}),
            "probe":proof, "windows_bridge_source_matches_package":True,
            "physical_device_tested":False}


def replay(opts, apk, fingerprints):
    def verify():
        if opts.conflict or opts.daily_candidate:
            observed = {"windows": fingerprints["after"], "manager": fingerprints["manager"],
                        "pocket-arm64": apk["arm64-v8a"], "pocket-x86_64": apk["x86_64"]}
            if observed != frozen_identity(opts) or source_differences(opts.after, DAILY_SOURCES):
                raise GateFailure("冲突验收要求冻结四件和完整日常源码一致。")
        if windows_fingerprints(opts) != fingerprints or not bridge_sources_match(opts.after):
            raise GateFailure("Windows 候选或参与回放的源码已更改。")
        for path, abi in ((opts.pocket_arm64, "arm64-v8a"), (opts.pocket_x64, "x86_64")):
            with path_check(path, ".apk").open("rb") as stream:
                if hashlib.file_digest(stream, "sha256").hexdigest() != apk[abi]:
                    raise GateFailure("Pocket 候选文件变化：" + abi)

    verify()
    if opts.isolated_emulator:
        from research.clients.p9_private_selection_smoke import run_linkclean, SDK
        if opts.sdk != SDK or opts.pocket_x64 != X64:
            raise GateFailure("临时模拟器只使用既定 SDK 和项目 x86_64 包。")
        evidence = {}
        def story(device, announce, root):
            from research.clients import pocket_smoke
            verify()
            if "Success" not in device("install", str(X64), timeout=180):
                raise GateFailure("空白模拟器未成功安装 Pocket。")
            announce("Pocket installed on fresh emulator; starting two local synthetic turns")
            pocket_smoke.run(str(SDK/"platform-tools/adb.exe"), opts.serial, opts.adb_port,
                             seed_only=True)
            evidence.update(actual_pocket_story(opts, apk["x86_64"]))
        try:
            run_linkclean(opts.adb_port, int(opts.serial.split("-")[1]), story)
        except (AssertionError, RuntimeError) as exc:
            raise GateFailure(f"隔离模拟器未通过：{exc}") from exc
        if not evidence:
            raise GateFailure("临时模拟器没有返回回放证据。")
    else:
        evidence = actual_pocket_story(opts, apk["x86_64"])
    verify()
    return evidence


def main(argv=None):
    p = prepare()
    opts = p.parse_args(argv)
    if opts.daily_candidate:
        if (not opts.isolated_emulator or not opts.require_daily
                or getattr(opts, "explicit_path", None)):
            p.error("--daily-candidate requires --isolated-emulator --require-daily; "
                    "path overrides are not allowed")
        opts.after, opts.manager = candidate_paths()
    if opts.conflict:
        if not opts.isolated_emulator:
            p.error("--conflict requires --isolated-emulator")
        opts.require_daily = True
    if opts.isolated_emulator:
        if opts.adb_port is not None or opts.serial is not None:
            p.error("--isolated-emulator owns its ports and cannot target an existing device")
        opts.adb_port, opts.serial = 5231, "emulator-5616"
    if (opts.adb_port is None) != (opts.serial is None):
        p.error("--adb-port and --serial must be supplied together")
    if opts.adb_port is not None and (opts.adb_port == 5037 or not 1024 < opts.adb_port < 65536
                                     or not re.fullmatch(r"emulator-[0-9]{4,5}",opts.serial)):
        p.error("only a dedicated ADB port and disposable emulator are supported")
    if os.name != "nt":
        p.error("Windows DPAPI and existing Windows Android toolchain required")
    steps = {}
    def phase(name, fn):
        try:
            steps[name] = {"status":"passed","evidence":fn()}
        except (GateFailure,ReleaseError,OSError,KeyError,ValueError,BadZipFile,subprocess.SubprocessError) as exc:
            steps[name] = {"status":"blocked","why":str(exc)}
        print(name + ": " + steps[name]["status"], flush=True)
    windows_step = "Windows installed archival story"
    phase(windows_step, lambda: window_story(opts))
    phase("Pocket ARM64 plus x86_64 artifact parity", lambda: apk_check(opts))
    if opts.serial is None:
        steps["Actual Android emulator and Windows story"] = {"status":"not-run",
            "why":"必须显式选择自己启动的专用 LinkClean 和独立 ADB；默认不操作设备。"}
    elif steps["Pocket ARM64 plus x86_64 artifact parity"]["status"] != "passed":
        steps["Actual Android emulator and Windows story"] = {"status":"blocked","why":"APK 资格不足，未装到模拟器。"}
    elif not steps[windows_step].get("evidence", {}).get("bridge_source_matches_current_checkout"):
        steps["Actual Android emulator and Windows story"] = {
            "status":"blocked","why":"Windows 当前桥接/恢复源不匹配已检测的新包，不能用于该包的跨端资格。"}
    elif (opts.conflict or opts.daily_candidate) and steps[windows_step]["evidence"].get("daily_source_differences") != []:
        steps["Actual Android emulator and Windows story"] = {
            "status":"blocked","why":"安装时日常源码不符；未运行冲突模拟器。"}
    else:
        apk = steps["Pocket ARM64 plus x86_64 artifact parity"]["evidence"]["fingerprints"]
        hashes = steps[windows_step]["evidence"]["fingerprints"]
        phase("Actual Android emulator and Windows story", lambda: replay(opts, apk, hashes))
    if opts.require_daily:
        def daily_evidence():
            installed = steps[windows_step].get("evidence")
            if not installed or installed.get("daily_source_differences") != []:
                raise GateFailure("Windows 未安装通过或安装时日常源码存在差异。")
            if (windows_fingerprints(opts) != installed["fingerprints"]
                    or source_differences(opts.after, DAILY_SOURCES)):
                raise GateFailure("日常源码或候选文件在验收期间更改。")
            return {"source_files": len(DAILY_SOURCES), "physical_device_tested": False}
        phase("Daily Windows source parity", daily_evidence)
    required = [v for k,v in steps.items() if k != "Actual Android emulator and Windows story"]
    if opts.serial or opts.require_simulator:
        required.append(steps["Actual Android emulator and Windows story"])
    ready = all(s["status"] == "passed" for s in required)
    daily = steps[windows_step].get("evidence", {}).get("daily_source_differences")
    if daily:
        print("日常入口与候选源码不同：" + "、".join(daily), flush=True)
    print(json.dumps({"local_requested_checks_passed":ready,"production_ready":False,
                      "conflict_requested": opts.conflict,
                      "daily_candidate_requested": opts.daily_candidate,
                      "daily_sources_match_at_install": daily == [],
                      "steps":steps,"unverified_production":UNVERIFIED},ensure_ascii=False))
    return 0 if ready else 3


if __name__ == "__main__":
    raise SystemExit(main())

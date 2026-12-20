"""A copied, offline Windows conversation acceptance tool, not a daily launcher."""
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory


VERSION = "0.1.0-preview.100"
BUNDLE = f"Amadeus-{VERSION}.zip"
MANAGER = f"Amadeus-Manager-{VERSION}.pyz"
PINS = {
    BUNDLE: "a1e6326ec161be9cc70cbd06b8d1cc494e8909b9b940918ec9dddd836d696cb2",
    MANAGER: "f0e71d6a495638f0bcf7cb704d9dda30b66917f83e023de85018578e5f91bd7c",
}
PROBES = (("probe_interrupt", "one-shot handoff"), ("probe_caption", "four modes"))

# Loaded only in a fresh -I child, after a pinned manager has verified and
# installed the code in an empty temporary root created by this invocation.
CHILD = """
import importlib, pathlib, sys
def isolated(event, args):
    if event in ('socket.bind', 'socket.connect', 'subprocess.Popen', 'os.startfile', 'os.system'):
        raise RuntimeError('Device-free conversation check cannot start a service, browser or connection')
sys.addaudithook(isolated)
here = pathlib.Path.cwd().resolve()
sys.path[:0] = [str(here), sys.argv[1]]
from amadeus import desktop
if pathlib.Path(desktop.__file__).resolve() != here / 'amadeus' / 'desktop.py':
    raise RuntimeError('Not testing the installed desktop')
importlib.import_module(sys.argv[2]).run()
"""


def execute(args, cwd, env, timeout=45):
    child = subprocess.run(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                           capture_output=True, encoding="utf-8", errors="replace", timeout=timeout)
    if child.returncode:
        raise RuntimeError((child.stderr or child.stdout or f"exit {child.returncode}")[-1500:])
    return child.stdout


def run():
    if os.name != "nt" or sys.flags.optimize:
        raise ValueError("需要 Windows 和未关闭断言的本机 Python。")
    app = Path(sys.argv[0]).resolve()
    folder = app.parent
    for name, expected in PINS.items():
        p = folder / name
        if not p.is_file() or sha256(p.read_bytes()).hexdigest() != expected:
            raise ValueError("文件缺失或摘要不符，请重新完整解压候选包：" + name)
    python = [sys.executable, "-I", "-B", "-X", "utf8"]
    with TemporaryDirectory(prefix="amadeus-conversation-check-") as directory:
        case = Path(directory)
        profile = case / "fake-appdata"
        profile.mkdir()
        # Never consult an existing preview installation or application profile.
        env = {k:v for k,v in os.environ.items() if k.upper() not in
               ("APPDATA", "LOCALAPPDATA", "PYTHONPATH", "PYTHONHOME", "PYTHONUSERBASE", "PYTHONSTARTUP")}
        env.update(APPDATA=str(profile), LOCALAPPDATA=str(profile))
        root = case / "preview"
        manager = [*python, str(folder / MANAGER), "--root", str(root)]
        def command(*args):
            return json.loads(execute([*manager, *args], folder, env))
        if command("verify", str(folder / BUNDLE))["verified"] != VERSION:
            raise ValueError("候选版本不匹配。")
        command("install", str(folder / BUNDLE))
        if command("activate", VERSION)["active"] != VERSION:
            raise ValueError("临时安装未被正确激活。")
        installed = root / "versions" / VERSION
        for module, evidence in PROBES:
            log = execute([*python, "-c", CHILD, str(app), module], installed, env)
            if evidence not in log:
                raise RuntimeError("未取得独立子进程的预期检查结果：" + module)
        if any(profile.iterdir()):
            raise RuntimeError("检查写入了测试中不应使用的应用资料目录。")
    print("通过：临时安装、打断后只发送一次、四态字幕、私密清除。")
    print("已清理临时目录。未启动模型、角色浏览器、网络、麦克风或声卡。")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(run())
    except (OSError, ValueError, KeyError, RuntimeError, subprocess.TimeoutExpired) as err:
        print("检查未通过：" + str(err), file=sys.stderr)
        raise SystemExit(2)

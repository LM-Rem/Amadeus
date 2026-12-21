"""Exercise two trusted local releases and seed/replay only their disposable profiles."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from shutil import copyfile
import subprocess
import sys
from tempfile import TemporaryDirectory

from amadeus.windows_release import _chain

# Runs from the verified, installed version, not the original checkout. The
# manager's real check/smoke also runs independently during every activation.
_FIXTURE = r"""
import json, os, sys
from pathlib import Path
sys.path.insert(0, os.getcwd())
import amadeus
from amadeus.archive import digest
from amadeus.core import Chat, cli_store
from amadeus.providers import Mock
root = Path(os.environ["LOCALAPPDATA"])
lab = Path(sys.argv[1])
if root.parent.parent != lab or not (lab / ".amadeus-preview-root").is_file():
    raise SystemExit("not the disposable preview root")
if Path(amadeus.__file__).parent.parent != Path.cwd() or Path.cwd().parent.parent != lab:
    raise SystemExit("fixture must use verified installed package")
if Path.cwd().name != root.name or Path(os.environ["APPDATA"]) != root:
    raise SystemExit("installed package/profile mismatch")
op, marker = sys.argv[2:4]
db_path = root / "Amadeus/p1.sqlite3"
expected = ("合成预览" + marker + "原稿", "合成预览" + marker + "更新")
if op == "dates":
    from tempfile import TemporaryDirectory
    import tkinter as tk
    from time import monotonic, sleep
    from amadeus.desktop import Window
    from amadeus.session import Session
    with TemporaryDirectory(dir=root) as work:
        path = Path(work)/"schedule.sqlite"
        with cli_store(path) as store:
            chat = Chat(store, Mock(0), "dual")
            for message in ("明天有面试", "面试改到后天，因为考官出差", "面试改了几次，分别为什么？"):
                output = []
                if chat.send(message, output.append) != "done":
                    raise RuntimeError("calendar fixture not delivered")
            if not all(part in "".join(output) for part in ("改期有1次", "考官出差")):
                raise RuntimeError("missing calendar evidence")
        ui = tk.Tk()
        ui.withdraw()
        session = Session(path, Mock(0))
        window = Window(ui, session)
        def wait(check):
            deadline = monotonic()+6
            while monotonic() < deadline:
                ui.update()
                if not window.busy and check():
                    return
                sleep(.01)
            raise RuntimeError("installed work sidebar timed out")
        try:
            wait(lambda: True)
            window.toggle_work()
            wait(lambda: window.work is not None)
            button, = [b for b in window.work.cards.winfo_children() if isinstance(b, tk.Button)
                       and b["text"] == "核对日期与改期原因"]
            button.invoke()
            wait(lambda: window.work_source is not None)
            dialog = window.work_source
            report, = [w.get("1.0", "end") for w in dialog.winfo_children() if isinstance(w, tk.Text)]
            if not all(part in report for part in ("最早可核对日期", "考官出差", "当前日期")):
                raise RuntimeError("installed work report incomplete")
            window.start("private")
            wait(lambda: window.private and not dialog.winfo_exists())
        finally:
            window.close()
            window.speaker.close()
            session.worker.join(5)
    print(json.dumps({"calendar": True, "sidebar": True, "private_close": True}))
    raise SystemExit(0)
if op == "seed":
    if db_path.exists():
        raise SystemExit("profile was not empty")
    with cli_store(db_path) as store:
        chat = Chat(store, Mock(0), "dual")
        if chat.send(expected[0], lambda _: None) != "done":
            raise SystemExit("failed to seed first fixture")
        archive = store.archive
        archive.export()
        if chat.send(expected[1], lambda _: None) != "done" or archive.verify() < 1:
            raise SystemExit("failed to append verified fixture")
elif op == "private":
    from amadeus import desktop, pipelined_voice
    if not Path(pipelined_voice.__file__).resolve().is_relative_to(Path.cwd()):
        raise RuntimeError("missing installed speech support")
    private_text = "synthetic_private_marker_release_roundtrip"
    with cli_store(db_path) as store:
        chat = Chat(store, Mock(0), "dual")
        if not chat.history():
            raise RuntimeError("ordinary synthetic rows missing")
        chat.toggle_private()
        if chat.history() or chat.send(private_text, lambda _: None) != "done" or not chat.history():
            raise RuntimeError("ordinary/private view boundary failed")
        chat.toggle_private()
        if (private_text in repr(chat.history())
                or any(private_text in line for line in store.db.iterdump())):
            raise RuntimeError("private synthetic marker persisted")
elif op == "read":
    pass
elif op == "recover":
    tomb = db_path.with_name("isolated-fixture-removed.sqlite3")
    if not db_path.is_file() or tomb.exists():
        raise SystemExit("invalid fixture for reconstruction")
    db_path.rename(tomb)
else:
    raise SystemExit("unknown fixture step")
with cli_store(db_path, recover=op == "recover") as store:
    seen = tuple(row[0] for row in store.db.execute("SELECT question FROM turns ORDER BY seq"))
    if seen != expected:
        raise SystemExit("profile contents differed or mixed")
    print(json.dumps({"fixture_turns":len(seen),"digest":digest(store.db).hex(),"archive_verified":store.archive.verify() > 0}))
"""


def _parse(stdout):
    lines = [line.strip() for line in stdout.splitlines() if line.strip().startswith("{")]
    if not lines:
        raise RuntimeError("the installed launcher did not report a structured result")
    return json.loads(lines[-1])


def run(manager, before, after, *, dates=False, private_probe=False, installed_check=None, return_check=None):
    if os.name != "nt":
        raise RuntimeError("this probe requires Windows DPAPI")
    package = (manager.absolute(), before.absolute(), after.absolute())
    for path, suffix in zip(package, (".pyz", ".zip", ".zip"), strict=True):
        _chain(path)
        if not path.is_file() or path.suffix != suffix:
            raise RuntimeError("explicit trusted local pyz and two preview ZIPs required")
    with TemporaryDirectory(prefix="amadeus-installed-roundtrip-") as temp:
        case = Path(temp)
        dist = case / "copy"
        dist.mkdir()
        copies = [dist / filename for filename in ("manager.pyz", "before.zip", "after.zip")]
        for original, copied in zip(package, copies, strict=True):
            copyfile(original, copied)
        profile_root = case / "installed"
        normal = case / "normal-synthetic-profile"
        sentinel = normal / "Amadeus/p1.sqlite3"
        sentinel.parent.mkdir(parents=True)
        sentinel.write_bytes(b"fixture: pretend this is the unrelated ordinary profile")
        initial = sha256(sentinel.read_bytes()).hexdigest()
        env = {**os.environ, "APPDATA": str(normal), "LOCALAPPDATA": str(normal)}
        manager_cmd = [sys.executable, "-I", "-B", "-X", "utf8", str(copies[0]), "--root", str(profile_root)]

        def execute(args, cwd=dist, environ=env, allowed=(0,)):
            child = subprocess.run(args, cwd=cwd, env=environ, capture_output=True,
                                   encoding="utf-8", errors="replace", timeout=45)
            if child.returncode not in allowed:
                raise RuntimeError("installed subprocess did not pass: " + (child.stderr or child.stdout)[-1700:])
            return child.stdout

        def command(*args):
            return _parse(execute([*manager_cmd, *map(str, args)]))

        def make_visible(version):
            if command("activate", version)["active"] != version:
                raise RuntimeError("unexpected active version")
            # No models are present in either code-only ZIP. This check creates
            # the active preview profile via the real launcher's APPDATA routing.
            check = execute([*manager_cmd, "launch", "check"], allowed=(0, 2))
            if "普通桌面窗口：清单通过" not in check:
                raise RuntimeError("installed GUI dependency check failed")
            result = command("launch", "smoke")
            if result != {"synthetic_windows_tk": True, "history_rows": 1}:
                raise RuntimeError("original installed Tk smoke failed")
            active = profile_root / "profiles" / version
            if not active.is_dir():
                raise RuntimeError("real launcher did not initialize active profile")
            return active

        def fixture(version, mode, name):
            path = profile_root / "profiles" / version
            installed = profile_root / "versions" / version
            isolated = {**env, "APPDATA": str(path), "LOCALAPPDATA": str(path)}
            return _parse(execute([sys.executable, "-I", "-B", "-X", "utf8", "-c",
                                   _FIXTURE, str(profile_root), mode, name], installed, isolated))

        old, new = (command("verify", path)["verified"] for path in copies[1:])
        if old == new:
            raise RuntimeError("two distinct versions required")
        command("install", copies[1])
        prior = make_visible(old)
        before_result = fixture(old, "seed", "甲")
        db_name = "Amadeus/p1.sqlite3"
        prior_hash = sha256((prior / db_name).read_bytes()).hexdigest()
        command("install", copies[2])
        active = make_visible(new)
        if (active / db_name).exists() or sha256((prior / db_name).read_bytes()).hexdigest() != prior_hash:
            raise RuntimeError("activating the next release touched the previous profile")
        date_result = fixture(new, "dates", "日程") if dates else None
        extra = None
        if installed_check is not None:
            installed = profile_root / "versions" / new
            new_env = {**env, "LOCALAPPDATA": str(active), "APPDATA": str(active), "TEMP": temp, "TMP": temp}
            extra = installed_check(execute, installed, new_env, case)
        after_result = fixture(new, "seed", "乙")
        if private_probe and fixture(new, "private", "乙") != after_result:
            raise RuntimeError("private use altered ordinary history")
        after_hash = sha256((active / db_name).read_bytes()).hexdigest()
        if before_result["digest"] == after_result["digest"]:
            raise RuntimeError("fixture content was not distinguishable")
        make_visible(old)
        if command("status") != {"active": old, "installed": sorted([old, new])}:
            raise RuntimeError("rolled-back release membership changed")
        restored = fixture(old, "recover", "甲")
        if (restored != before_result or
                sha256((active / db_name).read_bytes()).hexdigest() != after_hash or
                sha256(sentinel.read_bytes()).hexdigest() != initial):
            raise RuntimeError("rollback/recovery changed another profile or lost a turn")
        revisited = None
        if return_check is not None:
            restored_hash = sha256((prior / db_name).read_bytes()).hexdigest()
            revisited = return_check(execute,case,profile_root,old,new,env,make_visible)
            if (command("status")["active"] != new or fixture(new, "read", "乙") != after_result
                    or sha256((prior / db_name).read_bytes()).hexdigest() != restored_hash
                    or sha256((active / db_name).read_bytes()).hexdigest() != after_hash
                    or sha256(sentinel.read_bytes()).hexdigest() != initial):
                raise RuntimeError("return to new release failed or changed another profile")
        return {**({"rollback_and_return": revisited} if revisited is not None else {}),
                **({"installed_combined_checks": extra} if extra is not None else {}),
                **({"installed_private_isolation": True} if private_probe else {}), **({"installed_dates": date_result} if dates else {}),
                "versions": [old, new, old, *([new] if return_check is not None else [])],
                "installed_tk_smoke": 4 if return_check is not None else 3,
                "separate_dpapi_profiles": True, "older_archive_replayed": True,
                "older_fixture_turns": restored["fixture_turns"], "ordinary_fixture_untouched": True}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manager", type=Path, required=True)
    parser.add_argument("--before", type=Path, required=True)
    parser.add_argument("--after", type=Path, required=True)
    parser.add_argument("--dates", action="store_true", help="Check installed calendar and Tk work sidebar")
    opts = parser.parse_args()
    print(json.dumps(run(opts.manager, opts.before, opts.after, dates=opts.dates)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

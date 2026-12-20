"""Exercise the final, copied Windows batch entry and its missing-input failure."""
import argparse
from hashlib import sha256
from pathlib import Path
import os
import subprocess
import tempfile
from zipfile import ZipFile

from tools import build_windows_conversation_candidate as candidate


def run(bundle, *, release=candidate, wrong_bundle=None, verify_voice=False, verify_recovery=False):
    if os.name != "nt":
        raise RuntimeError("This check requires native Windows Tk and DPAPI.")
    with tempfile.TemporaryDirectory(prefix="amadeus-copy-gate-") as temporary:
        case=Path(temporary)
        # A destination with spaces proves the supplied double-click entry quotes paths.
        folder=case/"copied package"
        folder.mkdir()
        expected=set(release.PINS)|{candidate.PREFIX+ext for ext in (".cmd",".pyz")}|{"README.md","SHA256SUMS"}
        with ZipFile(bundle) as z:
            if len(z.infolist())!=len(expected) or set(z.namelist())!=expected or z.testzip():
                raise RuntimeError("Candidate is not the expected flat delivery.")
            payload={name:z.read(name) for name in expected}
        checks="".join(f"{sha256(payload[n]).hexdigest()}  {n}\n" for n in sorted(expected-{"SHA256SUMS"}))
        if checks.encode("ascii")!=payload["SHA256SUMS"] or any(
                sha256(payload[k]).hexdigest()!=v for k,v in release.PINS.items()):
            raise RuntimeError("Candidate input/checksum mismatch.")
        for name,data in payload.items():
            (folder/name).write_bytes(data)
        normal=case/"dummy nonproject profile"
        sentinel=normal/"Amadeus"/"p1.sqlite3"
        sentinel.parent.mkdir(parents=True)
        sentinel.write_bytes(b"unrelated synthetic sentinel")
        env={**os.environ,"APPDATA":str(normal),"LOCALAPPDATA":str(normal)}
        def launch():
            return subprocess.run(["cmd.exe","/d","/c",candidate.PREFIX+".cmd","--no-pause"],
                cwd=folder,env=env,capture_output=True,encoding="utf-8",errors="replace",
                creationflags=subprocess.CREATE_NO_WINDOW,timeout=105)
        result=launch()
        if result.returncode or "通过：临时安装" not in result.stdout:
            raise RuntimeError("Final .cmd failed: "+(result.stderr or result.stdout)[-2100:])
        if (verify_voice or verify_recovery) and "通过：鼠标和键盘按住插话" not in result.stdout:
            raise RuntimeError("Installed voice check missing.")
        if verify_recovery and "通过：角色可原位重试；固定声只重试未确认的日语语句块。" not in result.stdout:
            raise RuntimeError("Installed recovery probes missing.")
        print(result.stdout.strip(),flush=True)
        inner=folder/next(iter(release.PINS))
        inner.unlink()
        missing=launch()
        if missing.returncode!=2 or "文件缺失或摘要不符" not in missing.stderr:
            raise RuntimeError("Incomplete delivery was not refused.")
        if wrong_bundle is not None:
            inner.write_bytes(wrong_bundle.read_bytes())
            wrong=launch()
            if wrong.returncode!=2 or "文件缺失或摘要不符" not in wrong.stderr:
                raise RuntimeError("A valid older preview substituted into .101 was not refused.")
            print("Older inner ZIP rejected.",flush=True)
        if sentinel.read_bytes()!=b"unrelated synthetic sentinel" or set(normal.rglob("*"))!={sentinel.parent,sentinel}:
            raise RuntimeError("Ordinary sentinel changed.")
    print("Final copied .cmd, missing-input refusal and ordinary profile isolation passed.")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("bundle",type=Path)
    variants=p.add_mutually_exclusive_group()
    variants.add_argument("--voice",action="store_true")
    variants.add_argument("--recovery",action="store_true")
    p.add_argument("--wrong-bundle",type=Path)
    args=p.parse_args()
    if args.recovery:
        from tools import build_windows_recovery_candidate as recovery
        run(args.bundle,release=recovery,wrong_bundle=args.wrong_bundle,verify_recovery=True)
    elif args.voice:
        from tools import build_windows_voice_candidate as voice
        run(args.bundle, release=voice, wrong_bundle=args.wrong_bundle, verify_voice=True)
    else:
        run(args.bundle, wrong_bundle=args.wrong_bundle)

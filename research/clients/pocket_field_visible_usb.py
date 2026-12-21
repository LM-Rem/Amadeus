"""Visible-console, one-device adapter for the already authorized Field83 USB check."""
import argparse
import ctypes
from datetime import datetime, timedelta, timezone
import json
from pathlib import Path
import re
import socket
import subprocess
import sys
from time import monotonic

from research.clients.pocket_field_operator import serve

ROOT = Path(__file__).resolve().parents[2]
ADB = Path("D:/Code/AndroidSDK/platform-tools/adb.exe")
REMOTE = "tcp:38194"
PACKAGE = "org.amadeus.pocket.field83"
APK = "9a80ad686782cff9337e3ccb7480d68fbe88e064e09cabf0040d798f67d7752e"
TITLE = "Amadeus Pocket 83 - USB synthetic acceptance"


class PhysicalUSB:
    def __init__(self, token):
        self.path = ROOT / "build" / ("pocket-field84-" + token + ".json")
        if self.path.exists() or self.path.is_symlink():
            raise RuntimeError("Readiness filename already exists")
        self.serial = None
        self.target = None
        self.owned = False
        self.cleaned = False

    def record(self, state, **safe):
        scratch = self.path.with_suffix(".tmp")
        scratch.write_text(json.dumps({"state": state, **safe}, ensure_ascii=False), encoding="utf-8")
        scratch.replace(self.path)

    @staticmethod
    def adb(*args):
        result = subprocess.run(
            [str(ADB), *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=14, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        if result.returncode:
            raise RuntimeError("Could not verify the exact device/USB route. No retry is automatic.")
        return result.stdout.strip()

    def device(self, *args):
        if not self.serial:
            raise RuntimeError("No authorized USB serial selected")
        return self.adb("-s", self.serial, *args)

    def preflight(self):
        if not sys.stdout.isatty() or not sys.stdin.isatty():
            raise RuntimeError("No local interactive console; no code issued")
        ctypes.windll.kernel32.GetConsoleWindow.restype = ctypes.c_void_p
        ctypes.windll.user32.IsWindowVisible.argtypes = [ctypes.c_void_p]
        hwnd = ctypes.windll.kernel32.GetConsoleWindow()
        if not hwnd or not ctypes.windll.user32.IsWindowVisible(hwnd):
            raise RuntimeError("Console is not directly visible; no code issued")
        ctypes.windll.kernel32.SetConsoleTitleW(TITLE)
        rows = [line.split() for line in self.adb("devices").splitlines()[1:] if line.strip()]
        if len(rows) != 1 or len(rows[0]) != 2 or rows[0][1] != "device":
            raise RuntimeError("Expected one authorized USB handset")
        candidate = rows[0][0]
        if not re.fullmatch(r"[A-Za-z0-9_-]{5,96}", candidate) or candidate.startswith("emulator-"):
            raise RuntimeError("Not a verified physical USB identity")
        self.serial = candidate
        if (self.device("shell", "getprop", "ro.product.model") != "RMX5080" or
            self.device("shell", "getprop", "ro.vendor.oplus.market.name") != "真我Neo7 SE"):
            raise RuntimeError("This is not the verified Neo7 SE")
        installed = re.fullmatch(r"package:(/data/app/[A-Za-z0-9_./~+=-]+/base\.apk)",
                                 self.device("shell", "pm", "path", PACKAGE))
        if not installed or self.device("shell", "sha256sum", installed[1]).partition(" ")[0] != APK:
            raise RuntimeError("The verified Field83 ARM64 candidate is not installed")
        if not re.search(r"(?:topResumedActivity|mResumedActivity).*org\.amadeus\.pocket\.field83/",
                         self.device("shell", "dumpsys", "activity", "activities")):
            raise RuntimeError("The verified Field83 candidate is not foreground")
        if self.remote_rows():
            raise RuntimeError("An existing 38194 route is occupied; leave it unchanged")

    def remote_rows(self):
        rows = [x.split() for x in self.device("reverse", "--list").splitlines() if x.strip()]
        return [r[-2:] for r in rows if len(r) >= 2 and r[-2] == REMOTE]

    def establish(self):
        with socket.socket() as reserve:
            reserve.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
            reserve.bind(("127.0.0.1", 0))  # reserve only; not listening
            port = reserve.getsockname()[1]
            if port == 38194 or self.remote_rows():
                raise RuntimeError("Existing mapping or invalid fixture port; no changes made")
            self.target = f"tcp:{port}"
            try:
                self.device("reverse", "--no-rebind", REMOTE, self.target)
            finally:
                self.owned = self.remote_rows() == [[REMOTE, self.target]]
            if not self.owned:
                raise RuntimeError("Could not verify exact newly created mapping")
        return port

    def ready(self, deadline):
        end = datetime.now(timezone.utc) + timedelta(seconds=max(0, deadline - monotonic()))
        self.record("ready", expiresUTC=end.isoformat(), title=TITLE, ownedMapping=True, audio=False)

    def close(self):
        if self.owned:
            rows = self.remote_rows()
            if rows == [[REMOTE, self.target]]:
                self.device("reverse", "--remove", REMOTE)
                if self.remote_rows() == [[REMOTE, self.target]]:
                    raise RuntimeError("The owned route still exists")
            elif rows:
                self.record("route_changed", ownedMapping=False)
                return  # never remove a replacement route
        self.cleaned = True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--synthetic-only", action="store_true", required=True)
    parser.add_argument("--token", required=True)
    args = parser.parse_args()
    if not re.fullmatch(r"[a-f0-9]{16}", args.token):
        parser.error("Invalid local readiness token")
    handset = PhysicalUSB(args.token)
    try:
        handset.preflight()
        serve(handset)
    except Exception as error:
        try:
            handset.close()
        except Exception:
            handset.record("cleanup_needed", error="Cannot verify removal of exact owned test route")
            raise
        handset.record("failed", error=str(error), ownedMappingRemaining=not handset.cleaned)
        print("合成验收未能开始或完成。未在对话中传输凭据。", flush=True)
        raise
    else:
        handset.record("closed", ownedMappingRemaining=not handset.cleaned, audio=False)
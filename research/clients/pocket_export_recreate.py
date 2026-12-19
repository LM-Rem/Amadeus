"""Reproduce/restage a Pocket SAF result after Activity destruction; fixture emulator only."""
import argparse
import json
import re
import subprocess
import time
from xml.etree import ElementTree


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--empty", action="store_true", help="Expect the unfixed build's zero-byte reproduction")
    parser.add_argument("--adb", default=r"D:\Code\AndroidSDK\platform-tools\adb.exe")
    args = parser.parse_args()
    binary = args.adb
    app = "org.amadeus.pocket"
    name = "Amadeus-Pocket-History.json"

    def command(*parts):
        return subprocess.check_output([binary, "-P", "5045", "-s", "emulator-5570", *parts], timeout=20)

    if command("emu", "avd", "name").splitlines()[0].strip() != b"LinkClean" or command("reverse", "--list").strip():
        raise RuntimeError("Only the isolated LinkClean emulator without tunnels is allowed")
    run_id = "empty" if args.empty else "fixed"
    path = "/sdcard/Download/" + name

    def ui():
        p = "/data/local/tmp/amadeus-export-recreation.xml"
        command("shell", "uiautomator", "dump", p)
        return list(ElementTree.fromstring(command("shell", "cat", p)).iter("node"))

    def item_of(lookup):
        wait = time.monotonic() + 30
        while time.monotonic() < wait:
            for n in ui():
                if lookup(n):
                    return n
        raise AssertionError("Expected UI element missing")

    def tap_node(n):
        x, y, r, b = map(int, re.findall(r"\d+", n.get("bounds")))
        assert n.get("enabled") == "true"
        command("shell", "input", "tap", str((x+r)//2), str((y+b)//2))

    def tap(label):
        tap_node(item_of(lambda n: n.get("text", "") == label))

    command("shell", "svc", "wifi", "disable")
    command("shell", "svc", "data", "disable")
    original = command("shell", "settings", "get", "global", "always_finish_activities").strip()
    try:
        # This path in the isolated AVD contains only our generated fixture.
        command("shell", "rm", "-f", path)
        command("shell", "settings", "put", "global", "always_finish_activities", "1")
        command("shell", "am", "start", "-W", "-n", app + "/.PocketActivity")
        item_of(lambda n: "What is 2 plus 3?" in n.get("text", ""))
        tap("导出手机对话")
        tap_node(item_of(lambda n: "What is 2 plus 3?" in n.get("text", "")))
        tap("下一步")
        previous_pid = command("shell", "pidof", app).strip()
        tap("选择本地位置")
        item_of(lambda n: n.get("package") in ("com.android.documentsui", "com.google.android.documentsui"))
        # Request a cached-process kill, never force-stop (which erases the activity-result route).
        command("shell", "am", "kill", app)
        time.sleep(1)
        try:
            current_pid = command("shell", "pidof", app).strip()
        except subprocess.CalledProcessError:
            current_pid = b""
        print("Before selection result, cached app PID", previous_pid, "->", current_pid, flush=True)
        if not previous_pid or current_pid == previous_pid:
            raise AssertionError("Cached process was not reclaimed; cannot claim recreation was tested")
        picker = item_of(lambda n: n.get("text", "").casefold() in ("save", "保存"))
        tap_node(picker)
        item_of(lambda n: n.get("package") == app and n.get("text") == "导出手机对话")
        time.sleep(1)
        body = command("shell", "cat", path)
        if args.empty:
            assert body == b""
        else:
            rows = json.loads(body)
            assert rows["format"] == "amadeus-pocket-history-v1"
            assert len(rows["turns"]) == 1 and rows["turns"][0]["question"] == "What is 2 plus 3?"
        print(f"Activity destruction test {run_id}: {len(body)} bytes")
    finally:
        if original == b"null":
            command("shell", "settings", "delete", "global", "always_finish_activities")
        else:
            command("shell", "settings", "put", "global", "always_finish_activities", original.decode("ascii"))


if __name__ == "__main__":
    main()


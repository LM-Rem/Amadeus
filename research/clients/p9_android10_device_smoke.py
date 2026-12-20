"""Static Android-10 API/packaging review and optional offline installed-app smoke."""
import argparse
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import struct
import subprocess
import sys
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from research.clients.p9_device_enrollment_smoke import REVIEWED_INDEPENDENT_V2, story as enroll
from research.clients.p9_private_selection_smoke import run

ROOT = Path(__file__).resolve().parents[2]
APK = ROOT / "build/p9-device-enrollment/Amadeus-P9-Private-Device-Android10-r2.apk"
SERVICE = ROOT / "build/p9-private-replacement/Amadeus-P9-Private-Replacement-Delivery.zip"
API = Path("D:/Code/AndroidSDK/platforms/android-37.0/data/api-versions.xml")
APP = "org.amadeus.p9enroll.qcompat"
ACTIVITY = "org.amadeus.p9enroll.Main"
SETUP = "Amadeus-P9-Private-Replacement-Setup.pyz"
PROGRAM = "Amadeus-P9-Private-Replacement.pyz"
ALLOW_GUARDED = ("method", "android/widget/LinearLayout", "setImportantForContentCapture(I)V", 30)


def dex_references(raw):
    def table(p, fmt):
        total, offset = struct.unpack_from("<II", raw, p)
        step = struct.calcsize("<" + fmt)
        return [struct.unpack_from("<" + fmt, raw, offset + i * step) for i in range(total)]

    def string(i):
        while raw[i] & 128:
            i += 1
        i += 1
        return raw[i:raw.index(b"\0", i)].decode("utf-8", "replace")

    strings = [string(i) for (i,) in table(56, "I")]
    types = [strings[i] for (i,) in table(64, "I")]

    def proto(result, off):
        count = struct.unpack_from("<I", raw, off)[0] if off else 0
        args = struct.unpack_from("<" + "H" * count, raw, off + 4) if count else ()
        return "(" + "".join(types[i] for i in args) + ")" + types[result]

    sigs = [proto(r, p) for _, r, p in table(72, "III")]
    refs = {("class", c[1:-1], "") for c in types if c.startswith("L")}
    refs.update(("method", types[c][1:-1], strings[n] + sigs[p]) for c, p, n in table(88, "HHI"))
    refs.update(("field", types[c][1:-1], strings[n]) for c, _, n in table(80, "HHI"))
    return refs


def static():
    assert sha256((APK.parent / "Amadeus-P9-Private-Device.apk").read_bytes()).hexdigest() == (
        "21168e6ec95324851b468ce19b75a4a90a77de199ce04ae05f510feb6d3b0623")
    sdk = {e.get("name"): e for e in ET.parse(API).getroot().findall("class")}

    def since(item, default=1):
        return int(item.get("since", str(default)).split(".")[0])

    @lru_cache(None)
    def api_level(kind, cls, name):
        node = sdk.get(cls)
        if node is None:
            return None
        origin = since(node)
        if kind == "class":
            return origin
        for m in node.findall(kind):
            if m.get("name") == name:
                return since(m, origin)
        for edge in [*node.findall("extends"), *node.findall("implements")]:
            value = api_level(kind, edge.get("name"), name)
            if value is not None:
                return max(value, origin, since(edge, origin))
        return None

    with ZipFile(APK) as z:
        assert not any(n.startswith("lib/") or n.endswith(".so") for n in z.namelist())
        refs = [r for r in dex_references(z.read("classes.dex"))
                if r[1].startswith(("android/", "java/", "javax/", "org/json/"))]
    future = set()
    for kind, cls, name in refs:
        since_version = api_level(kind, cls, name)
        assert since_version is not None, (kind, cls, name)
        if since_version > 29:
            future.add((kind, cls, name, since_version))
    assert future == {ALLOW_GUARDED}, future
    src = (ROOT / "clients/android/p9tls/Main.java").read_text(encoding="utf-8")
    assert ("if (Build.VERSION.SDK_INT >= 30) {\n            panel.setImportantForContentCapture"
            in src and "getWindow().addFlags(WindowManager.LayoutParams.FLAG_SECURE);" in src)
    print(f"Android SDK direct references reviewed: {len(refs)}; the only API30 call is version-guarded.",
          flush=True)


def smoke(*, device, log, root, request, phone_pin, press, wait, ui, text, picker):
    with ZipFile(SERVICE) as package:
        manifest = json.loads(package.read("artifact-manifest.json"))
        for leaf in (SETUP, PROGRAM):
            data = package.read(leaf)
            assert sha256(data).hexdigest() == manifest["files"][leaf]
            (root / leaf).write_bytes(data)
    work = root / "android10-synthetic-work"
    def setup(*args):
        p = subprocess.run([sys.executable, "-I", "-B", str(root / SETUP), *map(str, args)],
                           capture_output=True, cwd=root, timeout=30)
        assert p.returncode == 0, (args[0], p.stdout, p.stderr)
        return json.loads(p.stdout)
    started = setup("prepare", "--workspace", work, "--address", "10.78.10.2", "--port", 47010,
                    "--desktop-ip", "10.78.10.3", "--mobile-ip", "10.78.10.4")
    inspect = setup("review", "--workspace", work, "--request", request)
    assert inspect["request_sha256"] == phone_pin and not inspect["issued"]
    result = root / "android10-public-approval.json"
    approved = setup("approve", "--workspace", work, "--request", request,
                     "--confirm-request-sha256", phone_pin,
                     "--confirm-server-ca-sha256", started["server_ca_sha256"], "--out", result)
    assert approved["preflight"] == "passed" and not approved["listen_started"]
    device("push", str(result), "/sdcard/Download/" + result.name)
    press("选择批准回包")
    picker(result.name)
    viewed = wait("核对本次公开批准回包")
    for label in (phone_pin, approved["bundle_sha256"], approved["server_ca_sha256"], approved["issuer_sha256"]):
        assert text(viewed, label)
    press("确认批准回包")
    wait("已保存一个批准回包 · 尚未连接")
    device("shell", "am", "force-stop", APP)
    device("shell", "am", "start", "-n", APP + "/" + ACTIVITY)
    assert text(wait("已配对"), phone_pin)
    press("私域合成预约")
    state = wait("批准端点 10.78.10.2:47010")
    assert text(state, "未连接") and not text(state, "D+")
    assert not device("reverse", "--list").strip()
    assert "default" not in device("shell", "ip", "route", "show")
    log("API37 test only: separate APK launch, real Keystore, one public v3 response import, restart and no connection PASSED")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--emulator", action="store_true")
    args = p.parse_args()
    static()
    if args.emulator:
        run(5258, 5660, REVIEWED_INDEPENDENT_V2, scenario=lambda device, log, root:
            enroll(device, log, root, apk=APK, app=APP, component=ACTIVITY, after_request=smoke))


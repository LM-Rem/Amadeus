"""Offline Android SDK gate for two frozen Pocket product identities."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
from zipfile import ZipFile

from research.clients.p9_private_selection_smoke import SDK, run_linkclean
from research.clients.pocket_unified_gate import APP as NEXT, HERE as NEXT_DIR, PINNED, SIGNER as NEXT_SIGNER, pocket_controls

ROOT = Path(__file__).resolve().parents[2]
ORDINARY = "org.amadeus.pocket"
ORDINARY_SIGNER = "e7cacfc31401e113acd10fd9af983ac5ffbfd8f4b0d95378229185d97f3646e2"
ACTIVITY = "org.amadeus.pocket.PocketActivity"
ANDROID_BT = SDK / "build-tools/36.0.0"
ANDROID_JAVA = SDK.parent / "Android Studio/jbr/bin/java.exe"
ABI = ("arm64-v8a", "x86_64")
OLD = {
    "arm64-v8a": ("Amadeus-Pocket-Connected.apk", "1a56c4d8c384e8da870491f69622f9af540db89a97f2c266998a5320dbe9c03a"),
    "x86_64": ("Amadeus-Pocket-Connected-x86_64.apk", "a84890ab5d8b6161c6cf7a3c60b3e7c99684a7039490e5c6dc81f9c177b8ca7b"),
}
PACKAGES = {
    ORDINARY: {a: (ROOT / "build" / file, digest) for a, (file, digest) in OLD.items()},
    NEXT: {a: (NEXT_DIR / f"Amadeus-Pocket-Private-Recovery-{file}.apk", digest) for a, (file, digest) in PINNED.items()},
}


def sdk(*args):
    return subprocess.run(
        [str(x) for x in args], capture_output=True, text=True, encoding="utf-8", errors="replace",
        check=True, timeout=150, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout


def file_sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def static():
    result = {}
    for package, version in ((ORDINARY, 1), (NEXT, 2)):
        assert set(PACKAGES[package]) == set(ABI)
        records = {}
        for abi, (apk, digest) in PACKAGES[package].items():
            assert file_sha(apk) == digest, "The input is not the exact frozen APK"
            badging = sdk(ANDROID_BT / "aapt2.exe", "dump", "badging", apk)
            assert f"package: name='{package}' versionCode='{version}' " in badging
            assert "minSdkVersion:'30'" in badging and "targetSdkVersion:'36'" in badging
            assert f"launchable-activity: name='{ACTIVITY}'" in badging
            assert [x for x in badging.splitlines() if x.startswith("native-code:")] == [f"native-code: '{abi}'"]
            assert [x for x in badging.splitlines() if x.startswith("uses-permission")] == [
                "uses-permission: name='android.permission.INTERNET'"
            ]
            xml = sdk(ANDROID_BT / "aapt2.exe", "dump", "xmltree", apk, "--file", "AndroidManifest.xml")
            assert not re.search(r"sharedUserId\b", xml)
            signed = sdk(ANDROID_JAVA, "-jar", ANDROID_BT / "lib/apksigner.jar", "verify", "--verbose", "--print-certs", apk)
            scheme = "v3" if package == ORDINARY else "v2"
            assert f"Verified using {scheme} scheme (APK Signature Scheme {scheme}): true" in signed
            assert "Number of signers: 1" in signed
            signers = re.findall(r"^Signer #1 certificate SHA-256 digest: ([0-9a-f]{64})$", signed, re.M)
            assert len(signers) == 1
            with ZipFile(apk) as z:
                libs = [s for s in z.namelist() if s.startswith("lib/")]
                assert len(libs) == 4 and all(s.startswith(f"lib/{abi}/") and s.endswith(".so") for s in libs)
                dex = hashlib.sha256(z.read("classes.dex")).hexdigest()
            sdk(ANDROID_BT / "zipalign.exe", "-c", "-P", "16", "4", apk)
            records[abi] = {"sha256":digest, "certificateSha256":signers[0], "scheme":scheme, "dex":dex,
                            "versionCode":version, "minSdk":30, "targetSdk":36, "file":apk.name}
        assert len({x["certificateSha256"] for x in records.values()}) == 1
        assert len({x["dex"] for x in records.values()}) == 1
        result[package] = records
        print(f"Verified both pinned APKs for {package}.", flush=True)
    a,b = (result[key]["x86_64"]["certificateSha256"] for key in (ORDINARY,NEXT))
    assert a == ORDINARY_SIGNER and b == NEXT_SIGNER and a != b
    return result


def scenario(device, log, root, *, results):
    def disconnected():
        assert "default" not in device("shell","ip","route","show")
        assert not device("reverse","--list").strip()

    def packages():
        raw = device("shell","pm","list","packages","-U",ORDINARY)
        return {p:int(uid) for p,uid in re.findall(r"^package:(\S+) uid:(\d+)$",raw,re.M)}

    def start(package):
        device("shell","am","force-stop",package)
        out = device("shell","am","start","-W","-a","android.intent.action.MAIN",
                     "-c","android.intent.category.LAUNCHER","-f","0x10008000","-n",package+"/"+ACTIVITY)
        assert "Status: ok" in out and package in out
        return pocket_controls(device, package)

    question = {ORDINARY:"Reply only OK: amber.", NEXT:"Reply only OK: azure."}

    def screen(ops, own=None, absent=None):
        _,see,_,visible,_,_,_ = ops
        def marker_on_screen(nodes,package):
            return any(question[package] in n.get("text","") for n in nodes)
        def ready(nodes):
            if not visible(nodes,"发送"): return False
            if own is None: return any("今天想聊点什么" in n.get("text","") for n in nodes)
            texts = [n.get("text","") for n in nodes if n.get("class") == "android.widget.TextView"]
            if not marker_on_screen(nodes,own) or "Amadeus" not in texts: return False
            pos = texts.index("Amadeus")
            return pos+1<len(texts) and bool(texts[pos+1].strip())
        nodes = see(ready, "Fresh shell or persisted synthetic completed turn not shown", 150)
        assert (absent is None or not marker_on_screen(nodes,absent))
        if own is None: assert not any(marker_on_screen(nodes,k) for k in question)

    def add(ops, package):
        *_,tap,enter=ops
        enter(question[package].replace(" ","%s"),question[package])
        tap("发送")
        screen(ops, own=package, absent=NEXT if package==ORDINARY else ORDINARY)

    disconnected()
    assert not packages()
    assert "Success" in device("install",str(PACKAGES[ORDINARY]["x86_64"][0]),timeout=150)
    first=packages()
    assert set(first)=={ORDINARY}
    old = start(ORDINARY)
    screen(old)
    add(old,ORDINARY)
    screen(start(ORDINARY),own=ORDINARY,absent=NEXT)
    device("shell","am","force-stop",ORDINARY)
    log("Ordinary app persisted one synthetic offline turn after cold start.")
    assert "Success" in device("install",str(PACKAGES[NEXT]["x86_64"][0]),timeout=150)
    pair=packages()
    assert set(pair)=={ORDINARY,NEXT} and pair[ORDINARY]==first[ORDINARY] and pair[ORDINARY]!=pair[NEXT]
    log("Both package identities visible with independent UIDs; ordinary UID unchanged.")
    new=start(NEXT)
    screen(new,absent=ORDINARY)
    add(new,NEXT)
    device("shell","am","force-stop",NEXT)
    screen(start(ORDINARY),own=ORDINARY,absent=NEXT)
    device("shell","am","force-stop",ORDINARY)
    screen(start(NEXT),own=NEXT,absent=ORDINARY)
    assert packages()==pair
    disconnected()
    results.update({"freshCandidateNoOrdinaryTurn":True,"ordinaryUidUnchanged":True,"separateUid":True,
                    "eachColdStartShowsOnlyOwnSyntheticTurn":True,"guestWithNoDefaultRoute":True,
                    "physicalPhone":False,"inPlaceUpgrade":False,"migrationImplemented":False})
    log("Both apps cold-started with only their own synthetic turn, without bridge, network, or import.")


if __name__ == "__main__":
    if not __debug__:
        raise RuntimeError("This gate requires assertions")
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--coinstall",action="store_true",help="Run isolated x86_64 emulator after static checks")
    args=p.parse_args()
    proof=static()
    print(json.dumps({"frozenApks":proof,"inPlaceUpgrade":False},ensure_ascii=True),flush=True)
    if args.coinstall:
        results={}
        run_linkclean(5248,5648,lambda *a: scenario(*a,results=results))
        assert results and all(file_sha(apk)==d for package in PACKAGES.values() for apk,d in package.values())
        print(json.dumps(results,ensure_ascii=True),flush=True)
        print("POCKET FROZEN COINSTALL PASS after cleanup.",flush=True)
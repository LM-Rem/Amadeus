"""Build and verify an independent, local-only Pocket field candidate using the installed SDK.

Requires the exact frozen #48 ABIs and the original #28/#42 patch artifacts.
No ordinary APK or prior candidate is modified. A fresh disposable certificate
is intentionally NOT an upgrade identity, and its key is never delivered.
"""
import argparse
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET
from zipfile import ZIP_STORED, ZipFile

from research.clients.pocket_package_compat import PACKAGES, file_sha
from research.clients.pocket_package_compat import ORDINARY
from research.clients.pocket_pairing_gate import ANDROID, JBR, KOTLIN, MODULES, PLATFORM, ROOT, SDK, STDLIB
from research.clients.pocket_unified_gate import APP as PRIOR, SIGNER as PRIOR_CERT

BUILD = ROOT / "build"
OUT = BUILD / "pocket-field-83"
PACKAGE = "org.amadeus.pocket.field83"
VERSION = "0.3-field-acceptance"
CODE = "3"
NS = "http://schemas.android.com/apk/res/android"
ACTIVITY = "org.amadeus.pocket.PocketActivity"
LINK = "org.amadeus.preview.LinkActivity"
BT = SDK / "build-tools/36.0.0"
JAVA = JBR / "java.exe"
SIGNER = BT / "lib/apksigner.jar"
ABI_NAMES = {"arm64-v8a": "ARM64", "x86_64": "x86_64"}
NAMES = {abi: f"Amadeus-Pocket-Field83-{slug}.apk" for abi, slug in ABI_NAMES.items()}
PATCHES = {
    "pocket-recovery-next/pocket-recovery.patch": "e87992869a3ee9815cdc9ec252bd58a0cf3b9c302c76e632d1ee5069798c4eab",
    "pocket-lifecycle-next/pocket-lifecycle.patch": "489a2ced36f9fc26f6760caaff625294c9969bf869f624272e78ed45bdcd585f",
}
P82 = Path("clients/android/pocket/org/amadeus/pocket")
GUIDE = {
    P82 / "PocketSync.kt": "ab464d4b22a68e0b4a441594c55a878695233f37a0fb0ed619f21e448a4675cc",
    P82 / "PocketPairing.kt": "dd70b0e7ad81f34aa9a03945ab41cea9d456b561f5bc871b38d12227a6290eb5",
}
ASSETS = {"assets/model.gguf", "assets/Qwen-LICENSE", "assets/llama-LICENSE"}
META = {"AndroidManifest.xml", "classes.dex", "resources.arsc"}
LIBS = {"libamadeus_pocket.so", "libamadeus_motion.so", "libamadeus_motion_jni.so", "libc++_shared.so"}


def check(ok, why):
    if not ok:
        raise RuntimeError(why)


def cmd(*parts, capture=False, env=None):
    return subprocess.run(
        [str(x) for x in parts], cwd=ROOT, check=True, capture_output=capture, env=env,
        text=True, encoding="utf-8", errors="replace", timeout=180,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ).stdout


def guarded_inputs():
    check(cmd("git", "rev-parse", "--short", "HEAD", capture=True).strip() == "1832260", "Unexpected review baseline")
    dirty = cmd("git", "status", "--porcelain", "--untracked-files=all", "--",
                *[p.relative_to(ROOT).as_posix() for p in MODULES], capture=True)
    check({Path(line[3:]) for line in dirty.splitlines()} <= set(GUIDE), "Unreviewed Android inputs")
    for p, sha in GUIDE.items():
        check(file_sha(ROOT / p) == sha, "Different #82 source from verified input")
    for p, sha in PATCHES.items():
        check(file_sha(BUILD / p) == sha, "Missing historical patch or mismatched SHA")
    for variants in PACKAGES.values():
        for p, sha in variants.values():
            check(file_sha(p) == sha, "A preserved input APK changed")


def manifest(target):
    ET.register_namespace("android", NS)
    doc = ET.parse(ANDROID / "app/src/main/AndroidManifest.xml")
    doc.getroot().set("package", PACKAGE)
    doc.getroot().insert(0, ET.Element("uses-permission", {f"{{{NS}}}name": "android.permission.INTERNET"}))
    app = doc.find("application")
    app.set(f"{{{NS}}}label", "Amadeus · Pocket 验收 83")
    app.set(f"{{{NS}}}extractNativeLibs", "false")
    app.find("activity").set(f"{{{NS}}}name", ACTIVITY)
    ET.SubElement(app, "activity", {f"{{{NS}}}name": LINK, f"{{{NS}}}exported": "false",
                                    f"{{{NS}}}label": "Amadeus · 联机"})
    doc.write(target, encoding="utf-8", xml_declaration=True)


def sources(temp):
    copies = [temp / p.relative_to(ROOT) for p in MODULES]
    for src, dst in zip(MODULES, copies):
        shutil.copytree(src, dst)
    patch_dir = temp.relative_to(ROOT).as_posix()
    patches = [BUILD / p for p in PATCHES]
    cmd("git", "apply", "--check", "--whitespace=error", "--directory=" + patch_dir, *patches)
    cmd("git", "apply", "--whitespace=error", "--directory=" + patch_dir, *patches)
    java = sorted(p for module in copies for p in module.rglob("*.java"))
    kotlin = sorted(p for module in copies for p in module.rglob("*.kt"))
    check(len(java) == 4 and len(kotlin) == 9, "Unexpected compiler inputs")
    classes = temp / "classes"
    classes.mkdir()
    cmd(JBR / "javac.exe", "-encoding", "UTF-8", "--release", "17", "-d", classes, *java)
    cmd(JAVA, "-cp", KOTLIN / "*", "org.jetbrains.kotlin.cli.jvm.K2JVMCompiler", "-no-stdlib", "-no-reflect",
        "-jvm-target", "17", "-classpath", f"{classes};{PLATFORM};{STDLIB}", "-d", classes, *kotlin)
    jar = temp / "app.jar"
    cmd(JBR / "jar.exe", "cf", jar, "-C", classes, ".")
    cmd(JAVA, "-cp", BT / "lib/d8.jar", "com.android.tools.r8.D8", "--min-api", "30",
        "--lib", PLATFORM, "--output", temp, jar, STDLIB)
    return temp / "classes.dex"


def verify(apk, abi, dex, stock):
    cmd(BT / "zipalign.exe", "-c", "-P", "16", "4", apk)
    signature = cmd(JAVA, "-jar", SIGNER, "verify", "--verbose", "--print-certs", apk, capture=True)
    certs = re.findall(r"^Signer #1 certificate SHA-256 digest: ([0-9a-f]{64})$", signature, re.M)
    check(len(certs) == 1 and "Number of signers: 1" in signature and
          "Verified using v2 scheme (APK Signature Scheme v2): true" in signature and
          certs[0] not in {PRIOR_CERT, "e7cacfc31401e113acd10fd9af983ac5ffbfd8f4b0d95378229185d97f3646e2"},
          "Not an independent single-test APK identity")
    flags = cmd(BT / "aapt2.exe", "dump", "badging", apk, capture=True)
    check(f"package: name='{PACKAGE}' versionCode='{CODE}' versionName='{VERSION}'" in flags and
          f"launchable-activity: name='{ACTIVITY}'" in flags and f"native-code: '{abi}'" in flags and
          "minSdkVersion:'30'" in flags and "targetSdkVersion:'36'" in flags, "Candidate manifest/ABI mismatch")
    check([x for x in flags.splitlines() if x.startswith("uses-permission")] ==
          ["uses-permission: name='android.permission.INTERNET'"], "Permission expansion")
    tree = cmd(BT / "aapt2.exe", "dump", "xmltree", apk, "--file", "AndroidManifest.xml", capture=True)
    activities = tree.split("E: activity ")[1:]
    links = [x for x in activities if LINK in x]
    check(len(activities) == 2 and len(links) == 1 and "E: intent-filter" not in links[0] and
          any("android:exported" in line and line.strip().endswith(("=false", "0x0")) for line in links[0].splitlines()),
          "Link Activity must remain internal")
    for flag in ("allowBackup", "usesCleartextTraffic", "extractNativeLibs"):
        check(any(f"android:{flag}" in line and line.strip().endswith(("=false", "0x0")) for line in tree.splitlines()),
              "Unexpected manifest security default")
    check(all(name not in tree for name in ("sharedUserId", "android:debuggable", "E: provider ", "E: service ", "E: receiver ")),
          "Unexpected sharing boundary")
    expected = ASSETS | {f"lib/{abi}/{name}" for name in LIBS}
    with ZipFile(apk) as new, ZipFile(stock) as prior:
        entries = new.namelist()
        check(len(entries) == len(set(entries)) and set(entries) == expected | META, "Unexpected signed payload")
        final = new.read("classes.dex")
        check(final == dex.read_bytes() and all(token in final for token in
              (b"PocketPrivateRestore;", b"PocketDraftRecovery;", b"PocketPairingKt;", b"PocketReadInterrupted;",
               b"AgendaDraftStore;", b"LinkActivity;", b"127.0.0.1")), "Missing actual compiled features")
        check(not any(label in final for label in (b"SYNTHETIC-RECREATE-REPLY", b"org.amadeus.p9tlsprivate")),
              "Unexpected test activity or P9 client")
        for member in sorted(expected):
            import hashlib
            with new.open(member) as a, prior.open(member) as b:
                check(hashlib.file_digest(a, "sha256").digest() == hashlib.file_digest(b, "sha256").digest(),
                      "Non-code asset differs from #48: " + member)
    return {"apk": NAMES[abi], "sha256": file_sha(apk), "signerSha256": certs[0], "bytes": apk.stat().st_size}


def build():
    check(not OUT.exists() and not OUT.is_symlink(), "Never replace an existing candidate directory")
    guarded_inputs()
    print("Pinned Android sources, historic overlays, #48 and ordinary APK inputs verified.", flush=True)
    with TemporaryDirectory(prefix="pocket-field83-stage-", dir=BUILD) as temp_s:
        temp = Path(temp_s)
        dex = sources(temp)
        print("Compiled 4 Java and 9 Kotlin sources with both overlays plus #82.", flush=True)
        xml = temp / "AndroidManifest.xml"
        manifest(xml)
        template = temp / "template.apk"
        cmd(BT / "aapt2.exe", "link", "-o", template, "-I", PLATFORM, "--manifest", xml,
            "--min-sdk-version", "30", "--target-sdk-version", "36", "--version-code", CODE, "--version-name", VERSION)
        env = dict(os.environ, AMADEUS_FIELD_PASS=secrets.token_hex(24))
        key = temp / "field-only.p12"
        cmd(JBR / "keytool.exe", "-genkeypair", "-storetype", "PKCS12", "-keystore", key, "-alias", "field83-test-only",
            "-storepass:env", "AMADEUS_FIELD_PASS", "-keyalg", "RSA", "-keysize", "2048", "-validity", "365",
            "-dname", "CN=Amadeus Pocket Field 83 Independent Test", capture=True, env=env)
        result = {}
        for abi, name in NAMES.items():
            stock = PACKAGES[PRIOR][abi][0]
            unaligned, aligned, signed = [temp / label for label in ("raw.apk", "aligned.apk", name)]
            shutil.copyfile(template, unaligned)
            with ZipFile(unaligned, "a", compression=ZIP_STORED) as out, ZipFile(stock) as prior:
                out.write(dex, "classes.dex")
                for member in sorted(set(prior.namelist()) - META):
                    with prior.open(member) as src, out.open(member, "w") as dst:
                        shutil.copyfileobj(src, dst, 1024 * 1024)
            cmd(BT / "zipalign.exe", "-f", "-P", "16", "4", unaligned, aligned)
            cmd(JAVA, "-jar", SIGNER, "sign", "--ks", key, "--ks-pass", "env:AMADEUS_FIELD_PASS",
                "--v1-signing-enabled", "false", "--v2-signing-enabled", "true", "--v3-signing-enabled", "false",
                "--v4-signing-enabled", "false", "--out", signed, aligned, env=env)
            result[abi] = verify(signed, abi, dex, stock)
            unaligned.unlink()
            aligned.unlink()
            print(f"Verified {abi}: {result[abi]['sha256']}", flush=True)
        check(len({r["signerSha256"] for r in result.values()}) == 1, "Variants must share one independent signer")
        guarded_inputs()
        OUT.mkdir()
        for name in NAMES.values():
            os.link(temp / name, OUT / name)
        (OUT / "manifest.json").write_text(json.dumps({"package": PACKAGE, "version": VERSION, "versionCode": 3,
            "minSDK": 30, "targetSDK": 36, "abis": result, "sourceDexSha256": file_sha(dex),
            "upgrade": False, "production": False}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("FIELD83 BUILD PASS: independent ABIs, no signer material retained.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.parse_args()
    build()
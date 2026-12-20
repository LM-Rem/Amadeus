"""Offline known-source builder for the independently signed P9 Android TLS pilot."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import re
import stat
import subprocess
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "org.amadeus.p9tls"
APK = "Amadeus-P9-Android-TLS.apk"
ANDROID = "{http://schemas.android.com/apk/res/android}"
SOURCES = ("Main.java", "TlsPilot.java", "PendingReceipt.java","TrialProfile.java","DeviceLink.java")
TOOLS = "36.0.0"
KEY_ALIAS = "p9tlssynthetic"


def _plain(path, *, directory=False):
    entry = path.lstat()
    expected = stat.S_ISDIR if directory else stat.S_ISREG
    if not expected(entry.st_mode) or getattr(entry,"st_file_attributes",0) & 0x400:
        raise ValueError(f"Unexpected builder path type: {path}")


def _manifest(path, *, package=PACKAGE, label="Amadeus P9 TLS 合成试点", activity_name=".Main"):
    root = ElementTree.parse(path).getroot()
    if (root.tag != "manifest" or root.attrib != {"package": package}
            or [n.tag for n in root] != ["uses-permission", "application"]):
        raise ValueError("Unexpected pilot manifest entry")
    perm, app = root
    if (len(perm) or perm.attrib != {ANDROID+"name":"android.permission.INTERNET"}
            or app.attrib != {ANDROID+"label":label,
                              ANDROID+"allowBackup":"false", ANDROID+"usesCleartextTraffic":"false"}
            or [n.tag for n in app] != ["activity"]):
        raise ValueError("Unexpected pilot platform permission or application flags")
    activity, = app
    if (activity.attrib != {ANDROID+"name":activity_name, ANDROID+"exported":"true"}
            or [n.tag for n in activity] != ["intent-filter"]):
        raise ValueError("Unexpected exported component")
    filt, = activity
    if (filt.attrib or [n.tag for n in filt] != ["action", "category"]
            or any(len(n) for n in filt)
            or filt[0].attrib != {ANDROID+"name":"android.intent.action.MAIN"}
            or filt[1].attrib != {ANDROID+"name":"android.intent.category.LAUNCHER"}):
        raise ValueError("Unexpected launcher filter")


def _run(*args, capture=False):
    completed = subprocess.run([str(x) for x in args], check=True, timeout=120,
                               stdout=subprocess.PIPE if capture else None)
    return completed.stdout.decode("utf-8", errors="replace") if capture else None


def main(argv=None):
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--sdk", type=Path, default=Path(r"D:\Code\AndroidSDK"))
    cli.add_argument("--studio", type=Path, default=Path(r"D:\Code\Android Studio"))
    variant_cli = cli.add_mutually_exclusive_group()
    variant_cli.add_argument("--review-reader", action="store_true", help="Build reader without replacing #55")
    variant_cli.add_argument("--editor", action="store_true", help="Separate appointment-only pilot")
    variant_cli.add_argument("--named-editor", action="store_true",
                             help="Independently signed named trial editor")
    variant_cli.add_argument("--private-editor", action="store_true", help="Independent private-network editor")
    cli.add_argument("--selection-update", action="store_true", help="Build version 2 using the same private pilot signer")
    args = cli.parse_args(argv)
    if args.selection_update and not args.private_editor:
        cli.error("--selection-update requires --private-editor")
    named = args.named_editor or args.private_editor
    package = PACKAGE + ("private" if args.private_editor else "named" if named else "edit" if args.editor else "")
    editor = args.editor or named
    alias = "p9tlsprivatesynthetic" if args.private_editor else "p9tlsnamedsynthetic" if named else KEY_ALIAS
    src = ROOT/"clients/android/p9tls"
    _plain(src, directory=True)
    for name in (*SOURCES,"AndroidManifest.xml"):
        _plain(src/name)
    _manifest(src/"AndroidManifest.xml")
    build = ROOT/"build"
    out = build/("p9-android-editor" if args.editor else "p9-android-tls")
    if args.named_editor:
        out = build/"p9-android-named-editor"
    if args.private_editor:
        out = build/"p9-android-private-editor"
    if args.review_reader:
        out = build/"p9-android-reader-review"
    for directory in (build, out):
        directory.mkdir(exist_ok=True)
        _plain(directory, directory=True)

    tools = args.sdk/"build-tools"/TOOLS
    java = args.studio/"jbr/bin"
    jar = ROOT/"build/android-tools/android-36/android.jar"
    key = out/"test.keystore"
    apk = out/("Amadeus-P9-Private-Editor-v2.apk" if args.selection_update
               else "Amadeus-P9-Private-Editor.apk" if args.private_editor
               else "Amadeus-P9-Named-Editor.apk" if args.named_editor
               else "Amadeus-P9-Editor.apk" if args.editor else APK)
    if args.selection_update and not key.is_file():
        raise FileNotFoundError("The existing private pilot signer is required; not generating a new identity.")
    if named and os.path.lexists(apk):
        raise FileExistsError("Trial editor APK already exists; not overwriting.")
    with TemporaryDirectory(prefix="stage-",dir=out) as name:
        stage = Path(name)
        variant = stage/"Variant.java"
        variant.write_text(f"package {PACKAGE}; final class Variant {{ static final boolean "
                           f"EDITOR = {str(editor).lower()}; static final boolean "
                           f"NAMED = {str(named).lower()}; static final boolean "
                           f"PRIVATE = {str(args.private_editor).lower()}; static final boolean DEVICE = false, BUNDLE = false; }}", encoding="ascii")
        manifest = src/"AndroidManifest.xml"
        if editor:
            tree = ElementTree.parse(manifest)
            tree.getroot().set("package", package)
            app = tree.find("application")
            label = ("Amadeus P9 私网改期试点" if args.private_editor
                     else "Amadeus P9 具名改期试点" if named else "Amadeus P9 合成改期")
            app.set(ANDROID+"label", label)
            app.find("activity").set(ANDROID+"name", PACKAGE+".Main")
            manifest = stage/"AndroidManifest.xml"
            tree.write(manifest, encoding="utf-8")
            _manifest(manifest, package=package, label=label, activity_name=PACKAGE+".Main")
        classes = stage/"classes"
        classes.mkdir()
        _run(java/"javac.exe","-encoding","UTF-8","--release","17","-cp",jar,"-d",classes,variant,*(src/n for n in SOURCES))
        _run(java/"jar.exe","cf",stage/"classes.jar","-C",classes,".")
        _run(java/"java.exe","-cp",tools/"lib/d8.jar","com.android.tools.r8.D8","--min-api","30",
             "--lib",jar,"--output",stage,stage/"classes.jar")
        raw, aligned, signed = (stage/n for n in ("raw.apk","aligned.apk","signed.apk"))
        _run(tools/"aapt2.exe","link","-o",raw,"-I",jar,"--manifest",manifest,
             "--min-sdk-version","30","--target-sdk-version","36","--version-code",
             "2" if args.selection_update else "1")
        with ZipFile(raw,"a") as archive:
            archive.write(stage/"classes.dex","classes.dex")
        _run(tools/"zipalign.exe","-f","4",raw,aligned)
        if not key.exists():
            _run(java/"keytool.exe","-genkeypair","-keystore",key,"-alias",alias,
                 "-storepass",alias,"-keypass",alias,"-keyalg","RSA","-keysize","2048",
                 "-validity","3650","-dname",
                 "CN=P9 Private Synthetic Trial" if args.private_editor
                 else "CN=P9 Named Synthetic Trial" if named else "CN=P9 TLS Synthetic Test")
        _plain(key)
        signer = (java/"java.exe","-jar",tools/"lib/apksigner.jar")
        _run(*signer,"sign","--ks",key,"--ks-pass",f"pass:{alias}",
             "--v1-signing-enabled","false","--out",signed,aligned)
        _run(*signer,"verify",signed)
        _run(tools/"zipalign.exe","-c","4",signed)
        permissions = _run(tools/"aapt2.exe","dump","permissions",signed,capture=True)
        lines = set(permissions.strip().splitlines())
        if lines != {f"package: {package}", "uses-permission: name='android.permission.INTERNET'"}:
            raise ValueError("Compiled APK package or permission mismatch")
        with ZipFile(signed) as archive:
            names = archive.namelist()
            if len(names) != len(set(names)) or set(names) not in (
                    {"AndroidManifest.xml","classes.dex"},
                    {"AndroidManifest.xml","classes.dex","resources.arsc"}):
                raise ValueError("Unexpected payload in P9 TLS APK")
        # Publish only to this lab's own ignored target, after signing/inspection.
        if named:
            # Atomically publish without replacing an existing named artifact.
            os.link(signed,apk)
        else:
            os.replace(signed,apk)
    print(f"{apk}\nsha256={sha256(apk.read_bytes()).hexdigest()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

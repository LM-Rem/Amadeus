"""Validate the local motion preview APK without installing it or opening devices."""
import argparse
from hashlib import sha256
from pathlib import Path
import struct
import subprocess
from zipfile import ZipFile

BASE = Path(__file__).resolve().parents[1]
DEFAULT = BASE / "clients/android/app/build/outputs/apk/debug/app-debug.apk"
MODEL = "qwen2.5-0.5b-instruct-q4_k_m.gguf"
MODEL_HASH = "74a4da8c9fdbcd15bd1f6d01d621410d31c6fc00986f5eb687824e7b93d7a9db"


def file_hash(path):
    with path.open("rb") as stream:
        return stream_hash(stream)


def stream_hash(stream):
    digest = sha256()
    for chunk in iter(lambda: stream.read(1024*1024), b""):
        digest.update(chunk)
    return digest.hexdigest()


def check(condition, error):
    if not condition:
        raise ValueError(error)


def check_elf(data, machine):
    check(data[:6] == b"\x7fELF\x02\x01", "Expected little-endian ELF64")
    check(struct.unpack_from("<H", data, 18)[0] == machine, "Unexpected ABI")
    offset, = struct.unpack_from("<Q", data, 32)
    size, count = struct.unpack_from("<HH", data, 54)
    check(size >= 56 and count > 0 and offset + count*size <= len(data), "Invalid program headers")
    segments = 0
    for i in range(count):
        kind, _, file_offset, address, _, _, _, alignment = struct.unpack_from("<IIQQQQQQ",data,offset+i*size)
        if kind == 1:
            segments += 1
            check(alignment >= 16384 and (file_offset-address)%16384 == 0, "Native segment alignment")
    check(segments, "No loadable native segments")


def inspect(apk, sdk, java, linked=False, abi="arm64-v8a", pocket=False, connected=False, pilot=False, single=False):
    pilot = pilot or single
    connected = connected or pilot
    pocket = pocket or connected
    tools = sdk / "build-tools/36.0.0"
    subprocess.run([java, "-jar", tools/"lib/apksigner.jar", "verify", "--verbose", apk],check=True)
    subprocess.run([tools/"zipalign.exe","-c","-P","16","4",apk],check=True)
    manifest = subprocess.check_output([tools/"aapt2.exe","dump","badging",apk]).decode("utf-8","replace")
    app = "pocket.p9candidate" if pilot else "pocket" if pocket else "link" if linked else "preview"
    if connected:
        tree = subprocess.check_output([tools/"aapt2.exe","dump","xmltree",apk,
                                        "--file","AndroidManifest.xml"]).decode("utf-8","replace")
        if pilot:
            reviewed = ("org.amadeus.p9tlsprivate", "org.amadeus.p9enroll", "org.amadeus.p9enroll.qcompat") if single else ("org.amadeus.p9tlsprivate",)
            check(tree.count("E: queries ")==1 and tree.count("E: package ")==len(reviewed)
                  and all(tree.count(f'="{package}"')==1 for package in reviewed),
                  "Candidate may query only the reviewed P9 companions")
            check(f"versionCode='{2 if single else 1}'" in manifest,"Wrong independent candidate generation")
            check(all("E: "+kind+" " not in tree for kind in ("service","receiver","provider"))
                  and tree.count("E: activity ")==2 and "sharedUserId" not in tree
                  and any("android:allowBackup" in l and l.strip().endswith(("=false","0x0")) for l in tree.splitlines())
                  and any("android:usesCleartextTraffic" in l and l.strip().endswith(("=false","0x0")) for l in tree.splitlines()),
                  "Unexpected candidate data sharing, background entry or transport policy")
        else:
            check("E: queries " not in tree, "Ordinary Pocket must not discover trial packages")
        entries = tree.split("E: activity ")[1:]
        internal = [entry for entry in entries if "org.amadeus.preview.LinkActivity" in entry]
        check(len(entries) == 2 and len(internal) == 1 and "E: intent-filter" not in internal[0]
              and any("android:exported" in line and line.strip().endswith(("=false","0x0"))
                      for line in internal[0].splitlines()), "Link must be an internal activity")
    launcher = "pocket.PocketActivity" if pocket else "preview.LinkActivity" if linked else "preview.MainActivity"
    check(f"package: name='org.amadeus.{app}'" in manifest,"Unexpected app id")
    check(f"launchable-activity: name='org.amadeus.{launcher}'" in manifest,"Launcher missing")
    permissions = [s.strip() for s in manifest.splitlines() if "uses-permission" in s]
    check(permissions == (["uses-permission: name='android.permission.INTERNET'"] if (linked or connected) else []),
          "Unexpected Android permissions")
    check(("minSdkVersion:'30'" in manifest or "sdkVersion:'30'" in manifest)
          and "targetSdkVersion:'36'" in manifest,"SDK mismatch")
    with ZipFile(apk) as data:
        check(data.testzip() is None,"Invalid zip data")
        check(len(data.namelist()) == len(set(data.namelist())), "Duplicate APK members")
        dex = data.read("classes.dex")
        check((b"org.amadeus.p9tlsprivate" in dex)==pilot and b"org/amadeus/p9tls/TlsPilot;" not in dex
              and b"Lorg/amadeus/p9enroll/ApprovedIdentity;" not in dex
              and (b"org.amadeus.p9enroll\x00" in dex)==single
              and (b"org.amadeus.p9enroll.qcompat\x00" in dex)==single,
              "Unexpected P9 discovery or embedded trial transport")
        check(not any(name.endswith((".pem",".key",".p12",".apk")) for name in data.namelist()),
              "Do not include credentials or a companion APK")
        for name in (b"LinkActivity;", b"UsbClient;", b"LeaseWatch;"):
            check((name in dex) == (linked or connected), "Incorrect USB variant")
        libs = []
        if pocket:
            check(b"org/amadeus/pocket/PocketActivity;" in dex, "Missing offline UI")
            with data.open("assets/model.gguf") as model:
                check(stream_hash(model) == MODEL_HASH, "Wrong model")
            check(b"MIT License" in data.read("assets/llama-LICENSE") and
                  b"Apache License" in data.read("assets/Qwen-LICENSE"), "Missing license")
            libs.append("amadeus_pocket")
        else:
            check(data.read("assets/greeting.pcm") == (BASE/"clients/android/private/voice/greeting.pcm").read_bytes(),
                  "Unexpected greeting")
        if not pocket or connected:
            for name in (b"org/amadeus/preview/MainActivity;", b"org/amadeus/motion/NativeMotion;",
                         b"org/amadeus/motion/PlaybackGate;"):
                check(name in dex, "Missing Android class")
            libs.extend(["amadeus_motion","amadeus_motion_jni"])
        check({name for name in data.namelist() if name.startswith("lib/") and name.endswith(".so")}
              == {f"lib/{abi}/lib{name}.so" for name in [*libs,"c++_shared"]}, "Unexpected native libraries")
        for name in [*libs,"c++_shared"]:
            lib = data.read(f"lib/{abi}/lib{name}.so")
            check_elf(lib,183 if abi == "arm64-v8a" else 62)
            if name == "amadeus_pocket":
                for method in (b"generate", b"cancel"):
                    check(b"Java_org_amadeus_pocket_Engine_"+method in lib,"Offline JNI missing")
            if name.endswith("_jni"):
                for method in (b"sample",b"envelope"):
                    check(b"Java_org_amadeus_motion_NativeMotion_"+method in lib,"JNI entry missing")
    print(app, abi, "APK signature, 16 KiB alignment, launcher, permissions and assets OK")
    print(apk.name, apk.stat().st_size, "bytes", file_hash(apk))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    variant = parser.add_mutually_exclusive_group()
    variant.add_argument("--link",action="store_true")
    variant.add_argument("--pocket",action="store_true")
    variant.add_argument("--pocket-connected",action="store_true")
    variant.add_argument("--pocket-p9-candidate",action="store_true")
    variant.add_argument("--pocket-p9-single",action="store_true")
    parser.add_argument("--abi",choices=("arm64-v8a","x86_64"),default="arm64-v8a")
    parser.add_argument("--sdk", type=Path, required=True)
    parser.add_argument("--java", default="java")
    parser.add_argument("--apk", type=Path, default=DEFAULT)
    args = parser.parse_args()
    inspect(args.apk, args.sdk, args.java,args.link,args.abi,args.pocket,args.pocket_connected,args.pocket_p9_candidate,args.pocket_p9_single)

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


def inspect(apk, sdk, java, linked=False, abi="arm64-v8a", pocket=False, connected=False):
    pocket = pocket or connected
    tools = sdk / "build-tools/36.0.0"
    subprocess.run([java, "-jar", tools/"lib/apksigner.jar", "verify", "--verbose", apk],check=True)
    subprocess.run([tools/"zipalign.exe","-c","-P","16","4",apk],check=True)
    manifest = subprocess.check_output([tools/"aapt2.exe","dump","badging",apk]).decode("utf-8","replace")
    app = "pocket" if pocket else "link" if linked else "preview"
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
        for name in (b"LinkActivity;", b"UsbClient;", b"LeaseWatch;"):
            check((name in dex) == linked, "Incorrect USB variant")
        if pocket:
            check(b"org/amadeus/pocket/PocketActivity;" in dex, "Missing offline UI")
            with data.open("assets/model.gguf") as model:
                check(stream_hash(model) == MODEL_HASH, "Wrong model")
            check(b"MIT License" in data.read("assets/llama-LICENSE") and
                  b"Apache License" in data.read("assets/Qwen-LICENSE"), "Missing license")
            libs = ["amadeus_pocket"]
        else:
            check(data.read("assets/greeting.pcm") == (BASE/"clients/android/private/voice/greeting.pcm").read_bytes(),
                  "Unexpected greeting")
            for name in (b"org/amadeus/preview/MainActivity;", b"org/amadeus/motion/NativeMotion;",
                         b"org/amadeus/motion/PlaybackGate;"):
                check(name in dex, "Missing Android class")
            libs = ["amadeus_motion","amadeus_motion_jni"]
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
    parser.add_argument("--abi",choices=("arm64-v8a","x86_64"),default="arm64-v8a")
    parser.add_argument("--sdk", type=Path, required=True)
    parser.add_argument("--java", default="java")
    parser.add_argument("--apk", type=Path, default=DEFAULT)
    args = parser.parse_args()
    inspect(args.apk, args.sdk, args.java,args.link,args.abi,args.pocket,args.pocket_connected)

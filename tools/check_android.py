"""Validate the local motion preview APK without installing it or opening devices."""
import argparse
from hashlib import sha256
from pathlib import Path
import struct
import subprocess
from zipfile import ZipFile

BASE = Path(__file__).resolve().parents[1]
DEFAULT = BASE / "clients/android/app/build/outputs/apk/debug/app-debug.apk"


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


def inspect(apk, sdk, java):
    tools = sdk / "build-tools/36.0.0"
    subprocess.run([java, "-jar", tools/"lib/apksigner.jar", "verify", "--verbose", apk],check=True)
    subprocess.run([tools/"zipalign.exe","-c","-P","16","4",apk],check=True)
    manifest = subprocess.check_output([tools/"aapt2.exe","dump","badging",apk]).decode("utf-8","replace")
    check("package: name='org.amadeus.preview'" in manifest,"Unexpected app id")
    check("launchable-activity: name='org.amadeus.preview.MainActivity'" in manifest,"Launcher missing")
    check("uses-permission" not in manifest, "Preview should request no Android permissions")
    check(("minSdkVersion:'30'" in manifest or "sdkVersion:'30'" in manifest)
          and "targetSdkVersion:'36'" in manifest,"SDK mismatch")
    with ZipFile(apk) as data:
        check(data.testzip() is None,"Invalid zip data")
        check(len(data.namelist()) == len(set(data.namelist())), "Duplicate APK members")
        check(data.read("assets/greeting.pcm") == (BASE/"clients/android/private/voice/greeting.pcm").read_bytes(),
              "Unexpected greeting")
        dex = data.read("classes.dex")
        for name in (b"org/amadeus/preview/MainActivity;", b"org/amadeus/motion/NativeMotion;",
                     b"org/amadeus/motion/PlaybackGate;"):
            check(name in dex, "Missing Android class")
        for name in ("amadeus_motion","amadeus_motion_jni","c++_shared"):
            lib = data.read(f"lib/arm64-v8a/lib{name}.so")
            check_elf(lib,183)
            if name.endswith("_jni"):
                for method in (b"sample",b"envelope"):
                    check(b"Java_org_amadeus_motion_NativeMotion_"+method in lib,"JNI entry missing")
    print("APK signature, ARM64, 16 KiB alignment, launcher, offline permissions and audio OK")
    print(apk.name, apk.stat().st_size, "bytes", sha256(apk.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sdk", type=Path, required=True)
    parser.add_argument("--java", default="java")
    parser.add_argument("--apk", type=Path, default=DEFAULT)
    args = parser.parse_args()
    inspect(args.apk, args.sdk, args.java)

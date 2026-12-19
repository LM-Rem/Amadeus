"""Offline build of the standalone, locally signed ARM64 preview on Windows."""
import argparse
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET
from zipfile import ZIP_STORED, ZipFile

from check_android import inspect
from prepare_preview import prepare

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
PACKAGES = BUILD / "android-tools"
APP = ROOT / "clients/android"


def run(*args):
    subprocess.run([str(a) for a in args], cwd=ROOT, check=True)


def build(sdk, studio):
    java_bin = studio / "jbr/bin"
    java = java_bin / "java.exe"
    kotlin = PACKAGES / "gradle-9.1.0/lib"
    stdlib = kotlin / "kotlin-stdlib-2.2.0.jar"
    tools = sdk / "build-tools/36.0.0"
    platform = PACKAGES / "android-36/android.jar"
    cmake = PACKAGES / "cmake/bin"
    ndk = PACKAGES / "android-ndk-r28c"
    out = BUILD / "android-preview"
    out.mkdir(parents=True,exist_ok=True)
    prepare()
    with TemporaryDirectory(dir=out) as classes:
        run(java_bin / "javac.exe","--release","17","-d",classes,
            *sorted((APP/"motion/src/main/java").rglob("*.java")))
        run(java,"-cp",kotlin/"*","org.jetbrains.kotlin.cli.jvm.K2JVMCompiler",
            "-no-stdlib","-no-reflect","-jvm-target","17","-classpath",f"{classes};{platform};{stdlib}",
            "-d",classes,*sorted((APP/"app/src/main/java").rglob("*.kt")))
        run(java_bin / "jar.exe","cf",out/"app.jar","-C",classes,".")
    run(java,"-cp",tools/"lib/d8.jar","com.android.tools.r8.D8","--min-api","30",
        "--lib",platform,"--output",out,out/"app.jar",stdlib)

    native = out / "arm64-v8a"
    run(cmake/"cmake.exe","-G","Ninja","-S",ROOT/"native/performance","-B",native,
        "-DCMAKE_MAKE_PROGRAM="+(cmake/"ninja.exe").as_posix(),
        "-DCMAKE_TOOLCHAIN_FILE="+(ndk/"build/cmake/android.toolchain.cmake").as_posix(),
        "-DCMAKE_BUILD_TYPE=Release","-DANDROID_ABI=arm64-v8a","-DANDROID_PLATFORM=android-30",
        "-DANDROID_STL=c++_shared","-DANDROID_SUPPORT_FLEXIBLE_PAGE_SIZES=ON")
    run(cmake/"cmake.exe","--build",native)
    android = "http://schemas.android.com/apk/res/android"
    ET.register_namespace("android",android)
    manifest = ET.parse(APP/"app/src/main/AndroidManifest.xml")
    manifest.getroot().set("package","org.amadeus.preview")
    manifest.find("application").set(f"{{{android}}}extractNativeLibs","false")
    manifest.write(out/"AndroidManifest.xml",encoding="utf-8",xml_declaration=True)
    raw = out/"raw.apk"
    run(tools/"aapt2.exe","link","-o",raw,"-I",platform,"--manifest",out/"AndroidManifest.xml",
        "--min-sdk-version","30","--target-sdk-version","36","--version-code","1",
        "--version-name","0.1-preview")
    runtime = ndk/"toolchains/llvm/prebuilt/windows-x86_64/sysroot/usr/lib/aarch64-linux-android/libc++_shared.so"
    with ZipFile(raw,"a",compression=ZIP_STORED) as apk:
        apk.write(out/"classes.dex","classes.dex")
        apk.write(APP/"private/voice/greeting.pcm","assets/greeting.pcm")
        for lib in (native/"libamadeus_motion.so",native/"libamadeus_motion_jni.so",runtime):
            apk.write(lib,"lib/arm64-v8a/"+lib.name)
    run(tools/"zipalign.exe","-f","-P","16","4",raw,out/"aligned.apk")
    key = out/"debug.keystore"
    if not key.exists():
        run(java_bin/"keytool.exe","-genkeypair","-keystore",key,"-alias","androiddebugkey",
            "-storepass","android","-keypass","android","-keyalg","RSA","-keysize","2048",
            "-validity","3650","-dname","CN=Android Debug,O=Android,C=US")
    target = BUILD/"Amadeus-Preview.apk"
    run(java,"-jar",tools/"lib/apksigner.jar","sign","--ks",key,"--ks-pass","pass:android",
        "--out",target,out/"aligned.apk")
    inspect(target,sdk,java)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sdk",type=Path,required=True)
    parser.add_argument("--studio",type=Path,required=True)
    args = parser.parse_args()
    build(args.sdk.resolve(),args.studio.resolve())

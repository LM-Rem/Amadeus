"""Offline build of the standalone, locally signed ARM64 preview on Windows."""
import argparse
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET
from zipfile import ZIP_STORED, ZipFile

from check_android import inspect, MODEL, MODEL_HASH, file_hash
from prepare_preview import prepare

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
PACKAGES = BUILD / "android-tools"
APP = ROOT / "clients/android"


def run(*args):
    subprocess.run([str(a) for a in args], cwd=ROOT, check=True)


def build(sdk, studio, linked=False, abi="arm64-v8a", pocket=False, connected=False):
    pocket = pocket or connected
    java_bin = studio / "jbr/bin"
    java = java_bin / "java.exe"
    kotlin = PACKAGES / "gradle-9.1.0/lib"
    stdlib = kotlin / "kotlin-stdlib-2.2.0.jar"
    tools = sdk / "build-tools/36.0.0"
    platform = PACKAGES / "android-36/android.jar"
    cmake = PACKAGES / "cmake/bin"
    ndk = PACKAGES / "android-ndk-r28c"
    out = BUILD / ("android-pocket-connected" if connected else "android-pocket" if pocket else "android-link" if linked else "android-preview")
    out.mkdir(parents=True,exist_ok=True)
    if pocket:
        if file_hash(BUILD/MODEL) != MODEL_HASH:
            raise ValueError("Unexpected offline model")
    else:
        prepare()
    modules = []
    if pocket:
        modules.append(APP/"pocket")
    if linked or connected:
        modules.append(APP/"link")
    if not pocket or connected:
        modules.extend([APP/"motion/src/main/java", APP/"app/src/main/java"])
    with TemporaryDirectory(dir=out) as classes:
        java_sources = sorted(f for module in modules for f in module.rglob("*.java"))
        if java_sources:
            run(java_bin / "javac.exe","--release","17","-d",classes,*java_sources)
        run(java,"-cp",kotlin/"*","org.jetbrains.kotlin.cli.jvm.K2JVMCompiler",
            "-no-stdlib","-no-reflect","-jvm-target","17","-classpath",f"{classes};{platform};{stdlib}",
            "-d",classes,*sorted(f for module in modules for f in module.rglob("*.kt")))
        run(java_bin / "jar.exe","cf",out/"app.jar","-C",classes,".")
    run(java,"-cp",tools/"lib/d8.jar","com.android.tools.r8.D8","--min-api","30",
        "--lib",platform,"--output",out,out/"app.jar",stdlib)

    native = out / abi
    run(cmake/"cmake.exe","-G","Ninja","-S",ROOT/("native/pocket" if pocket else "native/performance"),"-B",native,
        *(["-DLLAMA_SOURCE="+(BUILD/"llama.cpp-b5046").as_posix()] if pocket else []),
        *(["-DAMADEUS_LINK="+("ON" if connected else "OFF")] if pocket else []),
        "-DCMAKE_MAKE_PROGRAM="+(cmake/"ninja.exe").as_posix(),
        "-DCMAKE_TOOLCHAIN_FILE="+(ndk/"build/cmake/android.toolchain.cmake").as_posix(),
        "-DCMAKE_BUILD_TYPE=Release","-DANDROID_ABI="+abi,"-DANDROID_PLATFORM=android-30",
        "-DANDROID_STL=c++_shared","-DANDROID_SUPPORT_FLEXIBLE_PAGE_SIZES=ON")
    run(cmake/"cmake.exe","--build",native,"--parallel","6")
    android = "http://schemas.android.com/apk/res/android"
    ET.register_namespace("android",android)
    manifest = ET.parse(APP/"app/src/main/AndroidManifest.xml")
    manifest.getroot().set("package","org.amadeus.preview")
    if pocket:
        manifest.getroot().set("package","org.amadeus.pocket")
        manifest.find("application").set(f"{{{android}}}label","Amadeus · 离线")
        manifest.find("application/activity").set(f"{{{android}}}name","org.amadeus.pocket.PocketActivity")
    if connected:
        manifest.find("application").set(f"{{{android}}}label","Amadeus · Pocket")
        ET.SubElement(manifest.find("application"), "activity", {
            f"{{{android}}}name":"org.amadeus.preview.LinkActivity",
            f"{{{android}}}exported":"false",
            f"{{{android}}}label":"Amadeus · 联机"})
        manifest.getroot().insert(0,ET.Element("uses-permission",{f"{{{android}}}name":"android.permission.INTERNET"}))
    if linked:
        manifest.getroot().set("package","org.amadeus.link")
        permission = ET.Element("uses-permission", {f"{{{android}}}name":"android.permission.INTERNET"})
        manifest.getroot().insert(0,permission)
        manifest.find("application").set(f"{{{android}}}label","Amadeus · USB")
        manifest.find("application/activity").set(f"{{{android}}}name","org.amadeus.preview.LinkActivity")
    manifest.find("application").set(f"{{{android}}}extractNativeLibs","false")
    manifest.write(out/"AndroidManifest.xml",encoding="utf-8",xml_declaration=True)
    raw = out/"raw.apk"
    run(tools/"aapt2.exe","link","-o",raw,"-I",platform,"--manifest",out/"AndroidManifest.xml",
        "--min-sdk-version","30","--target-sdk-version","36","--version-code","1",
        "--version-name","0.1-preview")
    arch = "aarch64" if abi == "arm64-v8a" else "x86_64"
    runtime = ndk/f"toolchains/llvm/prebuilt/windows-x86_64/sysroot/usr/lib/{arch}-linux-android/libc++_shared.so"
    with ZipFile(raw,"a",compression=ZIP_STORED) as apk:
        apk.write(out/"classes.dex","classes.dex")
        if pocket:
            apk.write(BUILD/MODEL,"assets/model.gguf")
            apk.write(BUILD/"llama.cpp-b5046/LICENSE","assets/llama-LICENSE")
            apk.write(BUILD/"Qwen-Apache-2.0.txt","assets/Qwen-LICENSE")
            libraries = [native/"libamadeus_pocket.so"]
            if connected:
                libraries.extend([native/"motion/libamadeus_motion.so", native/"motion/libamadeus_motion_jni.so"])
        else:
            apk.write(APP/"private/voice/greeting.pcm","assets/greeting.pcm")
            libraries = [native/"libamadeus_motion.so",native/"libamadeus_motion_jni.so"]
        for lib in [*libraries,runtime]:
            apk.write(lib,f"lib/{abi}/"+lib.name)
    run(tools/"zipalign.exe","-f","-P","16","4",raw,out/"aligned.apk")
    key = (BUILD/"android-pocket" if connected else out)/"debug.keystore"
    key.parent.mkdir(exist_ok=True)
    if not key.exists():
        run(java_bin/"keytool.exe","-genkeypair","-keystore",key,"-alias","androiddebugkey",
            "-storepass","android","-keypass","android","-keyalg","RSA","-keysize","2048",
            "-validity","3650","-dname","CN=Android Debug,O=Android,C=US")
    name = "Amadeus-Pocket-Connected" if connected else "Amadeus-Pocket" if pocket else "Amadeus-Link" if linked else "Amadeus-Preview"
    target = BUILD/(name + ("" if abi == "arm64-v8a" else "-x86_64") + ".apk")
    run(java,"-jar",tools/"lib/apksigner.jar","sign","--ks",key,"--ks-pass","pass:android",
        "--out",target,out/"aligned.apk")
    inspect(target,sdk,java,linked,abi,pocket,connected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    variant = parser.add_mutually_exclusive_group()
    variant.add_argument("--link",action="store_true")
    variant.add_argument("--pocket",action="store_true")
    variant.add_argument("--pocket-connected",action="store_true")
    parser.add_argument("--abi",choices=("arm64-v8a","x86_64"),default="arm64-v8a")
    parser.add_argument("--sdk",type=Path,required=True)
    parser.add_argument("--studio",type=Path,required=True)
    args = parser.parse_args()
    build(args.sdk.resolve(),args.studio.resolve(),args.link,args.abi,args.pocket,args.pocket_connected)

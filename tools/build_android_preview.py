"""Offline build of the standalone, locally signed ARM64 preview on Windows."""
import argparse
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET
from zipfile import ZIP_STORED, ZipFile

from check_android import inspect, MODEL, MODEL_HASH, file_hash
from prepare_preview import prepare
from pocket_connected_upgrade import keep_unsigned, update_target

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "build"
PACKAGES = BUILD / "android-tools"
APP = ROOT / "clients/android"


def run(*args):
    subprocess.run([str(a) for a in args], cwd=ROOT, check=True)


def build(sdk, studio, linked=False, abi="arm64-v8a", pocket=False, connected=False, pilot=False, single=False,
          *, connected_update_version=None):
    if connected_update_version is not None:
        if not connected or linked or pocket or pilot or single:
            raise ValueError("无签升级仅用于显式 --pocket-connected")
        target=update_target(BUILD,connected_update_version,abi)
        target.parent.mkdir(parents=True,exist_ok=True)
        # Preserve all existing work directories and run no signing command.
        with TemporaryDirectory(dir=target.parent,prefix=".stage-") as stage:
            return _build(sdk,studio,linked,abi,pocket,connected,pilot,single,
                          unsigned=(Path(stage),target,connected_update_version))
    return _build(sdk,studio,linked,abi,pocket,connected,pilot,single)


def _build(sdk, studio, linked, abi, pocket, connected, pilot, single, *, unsigned=None):
    pilot = pilot or single
    connected = connected or pilot
    pocket = pocket or connected
    java_bin = studio / "jbr/bin"
    java = java_bin / "java.exe"
    kotlin = PACKAGES / "gradle-9.1.0/lib"
    stdlib = kotlin / "kotlin-stdlib-2.2.0.jar"
    tools = sdk / "build-tools/36.0.0"
    platform = PACKAGES / "android-36/android.jar"
    cmake = PACKAGES / "cmake/bin"
    ndk = PACKAGES / "android-ndk-r28c"
    out = BUILD / ("android-pocket-p9-single-"+abi if single else "android-pocket-p9-candidate" if pilot else "android-pocket-connected" if connected else "android-pocket" if pocket else "android-link" if linked else "android-preview")
    name = ("Amadeus-Pocket-P9-Single" if single else "Amadeus-Pocket-P9-Candidate" if pilot else "Amadeus-Pocket-Connected" if connected
            else "Amadeus-Pocket" if pocket else "Amadeus-Link" if linked else "Amadeus-Preview")
    target = BUILD/(name + ("" if abi == "arm64-v8a" else "-x86_64") + ".apk")
    if unsigned is not None:
        out,target,version_code=unsigned
    else:
        version_code=2 if single else 1
    out.mkdir(parents=True,exist_ok=True)
    if pilot and (target.exists() or target.is_symlink()):
        raise FileExistsError("Candidate already exists; keep the earlier artifact unchanged")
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
    kotlin_sources = sorted(f for module in modules for f in module.rglob("*.kt"))
    if pilot:
        stub = APP/"pocket/org/amadeus/pocket/PocketPilotEntry.kt"
        kotlin_sources.remove(stub)
        source = "pocket-p9-single" if single else "pocket-p9"
        kotlin_sources.append(APP/source/"org/amadeus/pocket/PocketPilotEntry.kt")
    with TemporaryDirectory(dir=out) as classes:
        java_sources = sorted(f for module in modules for f in module.rglob("*.java"))
        if java_sources:
            run(java_bin / "javac.exe","--release","17","-d",classes,*java_sources)
        run(java,"-cp",kotlin/"*","org.jetbrains.kotlin.cli.jvm.K2JVMCompiler",
            "-no-stdlib","-no-reflect","-jvm-target","17","-classpath",f"{classes};{platform};{stdlib}",
            "-d",classes,*kotlin_sources)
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
    if pilot:
        manifest.getroot().set("package","org.amadeus.pocket.p9candidate")
        manifest.find("application").set(f"{{{android}}}label",
            "Amadeus · Pocket 单回包试点" if single else "Amadeus · Pocket 试点候选")
        queries = ET.Element("queries")
        reviewed = ("org.amadeus.p9tlsprivate", "org.amadeus.p9enroll", "org.amadeus.p9enroll.qcompat") if single else ("org.amadeus.p9tlsprivate",)
        for package in reviewed:
            ET.SubElement(queries, "package", {f"{{{android}}}name": package})
        manifest.getroot().insert(1, queries)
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
        "--min-sdk-version","30","--target-sdk-version","36","--version-code",str(version_code),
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
    if unsigned is not None:
        keep_unsigned(out/"aligned.apk",target)
        print("Unsigned input only; not installable or published:",target)
        return target
    key = (BUILD/"android-pocket-p9-candidate" if single else BUILD/"android-pocket" if connected and not pilot else out)/"debug.keystore"
    if single and not key.is_file():
        raise FileNotFoundError("Use the prior independent Pocket candidate signer; do not regenerate")
    key.parent.mkdir(exist_ok=True)
    if not key.exists():
        run(java_bin/"keytool.exe","-genkeypair","-keystore",key,"-alias","androiddebugkey",
            "-storepass","android","-keypass","android","-keyalg","RSA","-keysize","2048",
            "-validity","3650","-dname","CN=Android Debug,O=Android,C=US")
    if pilot:
        # Keep partially built candidates out of the user's retrieval path.
        import os
        with TemporaryDirectory(dir=out) as stage:
            signed = Path(stage)/target.name
            run(java,"-jar",tools/"lib/apksigner.jar","sign","--ks",key,"--ks-pass","pass:android",
                "--v4-signing-enabled","false","--out",signed,out/"aligned.apk")
            inspect(signed,sdk,java,linked,abi,pocket,connected,pilot,single)
            if single:
                prior = BUILD/("Amadeus-Pocket-P9-Candidate" + ("" if abi == "arm64-v8a" else "-x86_64") + ".apk")
                digest = (
                    "b3d8422bf4edad5ac1e7221091262804db863d0f62a0530b2cf543ead85636d5" if abi=="arm64-v8a"
                    else "e21850387da5266716cbc3e672af06b785faba924c9b01555fa786303c13bc0e")
                if file_hash(prior)!=digest:
                    raise ValueError("Prior Pocket candidate byte hash mismatch")
                def signer(file):
                    output=subprocess.check_output([java,"-jar",tools/"lib/apksigner.jar","verify","--print-certs",file])
                    found=[x for x in output.splitlines() if x.startswith(b"Signer #1 certificate SHA-256 digest: ")]
                    if len(found)!=1:
                        raise ValueError("A single candidate signer is required")
                    return found[0]
                if signer(signed)!=signer(prior):
                    raise ValueError("Candidate update signer changed")
            os.link(signed,target)
        print("Installed candidate path:",target)
    else:
        run(java,"-jar",tools/"lib/apksigner.jar","sign","--ks",key,"--ks-pass","pass:android",
            "--out",target,out/"aligned.apk")
        inspect(target,sdk,java,linked,abi,pocket,connected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    variant = parser.add_mutually_exclusive_group()
    variant.add_argument("--link",action="store_true")
    variant.add_argument("--pocket",action="store_true")
    variant.add_argument("--pocket-connected",action="store_true")
    variant.add_argument("--pocket-p9-candidate",action="store_true")
    variant.add_argument("--pocket-p9-single",action="store_true")
    parser.add_argument("--abi",choices=("arm64-v8a","x86_64"),default="arm64-v8a")
    parser.add_argument("--connected-update-version-code",type=int,
                        help="explicitly build unsigned, non-installable Connected input with a higher version code")
    parser.add_argument("--sdk",type=Path,required=True)
    parser.add_argument("--studio",type=Path,required=True)
    args = parser.parse_args()
    if args.connected_update_version_code is not None and not args.pocket_connected:
        parser.error("--connected-update-version-code requires --pocket-connected")
    try:
        build(args.sdk.resolve(),args.studio.resolve(),args.link,args.abi,args.pocket,args.pocket_connected,
              args.pocket_p9_candidate,args.pocket_p9_single,
              connected_update_version=args.connected_update_version_code)
    except (FileExistsError,ValueError) as exc:
        if args.connected_update_version_code is None:
            raise
        parser.error(str(exc))

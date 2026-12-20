"""Build the isolated Android synthetic enrollment tool without network permission."""
import argparse
from hashlib import sha256
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

ET.register_namespace("android", "http://schemas.android.com/apk/res/android")
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parents[1]
APP="org.amadeus.p9enroll"
ANDROID10_APP=APP + ".qcompat"
ANDROID10_APK="Amadeus-P9-Private-Device-Android10-r2.apk"
NS="{http://schemas.android.com/apk/res/android}"
APK="Amadeus-P9-Device-Enrollment.apk"


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sdk",type=Path,default=Path("D:/Code/AndroidSDK"))
    parser.add_argument("--studio",type=Path,default=Path("D:/Code/Android Studio"))
    parser.add_argument("--loopback-mtls",action="store_true",help="version 2, same UID, named synthetic loopback")
    choice=parser.add_mutually_exclusive_group()
    choice.add_argument("--approval-bundle",action="store_true",help="version 3, one bounded approval response")
    choice.add_argument("--rollback-loopback",action="store_true",help="version 4 recovery with previous separate-file workflow")
    choice.add_argument("--private-bundle",action="store_true",help="version 5 explicit private response, independent from loopback")
    choice.add_argument("--private-recovery",action="store_true",help="version 6 recovery to loopback one-file workflow")
    choice.add_argument("--private-android10",action="store_true",help="separate Android 10 private fixture, original trust and signer")
    args=parser.parse_args()
    private_bundle=args.private_bundle or args.private_android10
    api_floor="29" if args.private_android10 else "30"
    package=ANDROID10_APP if args.private_android10 else APP
    if (args.approval_bundle or args.rollback_loopback or private_bundle or args.private_recovery) and not args.loopback_mtls:
        parser.error("Upgrade/recovery modes require --loopback-mtls")
    bundling=args.approval_bundle or private_bundle or args.private_recovery
    src=ROOT/"clients/android/p9enroll"
    java=args.studio/"jbr/bin"
    jar=ROOT/"build/android-tools/android-36/android.jar"
    tools=args.sdk/"build-tools/36.0.0"
    out=ROOT/"build/p9-device-enrollment"
    out.mkdir(parents=True,exist_ok=True)
    if args.rollback_loopback and not (out/"Amadeus-P9-Device-mTLS.apk").is_file():
        raise FileNotFoundError("The original loopback v2 artifact is required for recovery")
    if args.private_recovery and not (out/"Amadeus-P9-Approval-Bundle.apk").is_file():
        raise FileNotFoundError("The original loopback one-file artifact is required for recovery")
    output=out/(ANDROID10_APK if args.private_android10 else "Amadeus-P9-Private-Device.apk" if args.private_bundle else
        "Amadeus-P9-Private-Device-Recovery.apk" if args.private_recovery else
        "Amadeus-P9-Approval-Bundle.apk" if args.approval_bundle else
        "Amadeus-P9-Device-mTLS-Recovery.apk" if args.rollback_loopback else
        "Amadeus-P9-Device-mTLS.apk" if args.loopback_mtls else APK)
    if os.path.lexists(output):
        raise FileExistsError("Do not overwrite the existing enrollment APK")
    manifest=src/"AndroidManifest.xml"
    base=ET.parse(manifest).getroot()
    app=base.find("application")
    assert base.attrib=={"package":APP} and len(base)==1 and len(app)==1
    assert app.attrib[NS+"allowBackup"]=="false" and app.attrib[NS+"usesCleartextTraffic"]=="false"
    assert app[0].attrib=={NS+"name":".Main",NS+"exported":"true"}
    if args.private_android10:
        base.set("package",package)
        app[0].set(NS+"name",APP+".Main")
        app.set(NS+"label","Amadeus · Android 10 设备试点")
    def run(*cmd,capture=False):
        ret=subprocess.run([str(x) for x in cmd],check=True,timeout=100,capture_output=capture)
        return ret.stdout.decode("utf-8","replace") if capture else None
    with TemporaryDirectory(dir=out,prefix="stage-") as tmp:
        s=Path(tmp)
        classes=s/"classes"
        classes.mkdir()
        shared=ROOT/"clients/android/p9tls"
        flag=s/"BundleBuild.java"
        flag.write_text("package org.amadeus.p9enroll; public final class BundleBuild { public static final boolean ENABLED="
            +("true" if bundling else "false")+"; public static final String APP_PACKAGE=\""+package+"\"; public static final boolean PRIVATE="
            +("true" if private_bundle else "false")+";}",encoding="ascii")
        sources=[src/"org/amadeus/p9enroll/Main.java",src/"org/amadeus/p9enroll/ApprovalIntake.java",
                 shared/"TrialProfile.java",flag]
        selected_manifest=manifest
        if args.loopback_mtls:
            if not (out/"test.keystore").is_file() or not (out/APK).is_file():
                raise ValueError("Use the original enrollment signer and reviewed v1 artifact; no key regeneration")
            selected_manifest=s/"AndroidManifest.xml"
            ET.SubElement(app,"activity",{NS+"name":"org.amadeus.p9tls.Main",NS+"exported":"false"})
            base.insert(0,ET.Element("uses-permission",{NS+"name":"android.permission.INTERNET"}))
            ET.ElementTree(base).write(selected_manifest,encoding="utf-8")
            variant=s/"Variant.java"
            variant.write_text("package org.amadeus.p9tls; final class Variant {"
                "static final boolean EDITOR=true,NAMED=true,DEVICE=true,PRIVATE="
                +("true" if private_bundle else "false")+",BUNDLE="
                +("true" if bundling else "false")+";}",encoding="ascii")
            sources.extend([src/"org/amadeus/p9enroll/ApprovedIdentity.java",
                src/"org/amadeus/p9tls/DeviceLink.java",variant,
                *(shared/n for n in ("Main.java","TlsPilot.java","PendingReceipt.java"))])
        run(java/"javac.exe","-encoding","UTF-8","--release","17","-cp",jar,"-d",classes,*sources)
        run(java/"jar.exe","cf",s/"app.jar","-C",classes,".")
        run(java/"java.exe","-cp",tools/"lib/d8.jar","com.android.tools.r8.D8","--min-api",api_floor,
            "--lib",jar,"--output",s,s/"app.jar")
        raw, aligned, signed = (s/n for n in ("raw.apk","aligned.apk","signed.apk"))
        run(tools/"aapt2.exe","link","-o",raw,"-I",jar,"--manifest",selected_manifest,
            "--min-sdk-version",api_floor,"--target-sdk-version","36","--version-code",
            "2" if args.private_android10 else "6" if args.private_recovery else "5" if args.private_bundle else
            "4" if args.rollback_loopback else "3" if args.approval_bundle else "2" if args.loopback_mtls else "1")
        with ZipFile(raw,"a") as apk: apk.write(s/"classes.dex","classes.dex")
        run(tools/"zipalign.exe","-f","4",raw,aligned)
        key=out/"test.keystore"
        alias="p9enrollsynthetic"
        if not key.exists():
            run(java/"keytool.exe","-genkeypair","-keystore",key,"-alias",alias,"-storepass",alias,"-keypass",alias,
                "-keyalg","RSA","-keysize","2048","-validity","3650","-dname","CN=P9 Synthetic Offline Enrollment")
        signer=(java/"java.exe","-jar",tools/"lib/apksigner.jar")
        extended=("--v2-signing-enabled","true","--v3-signing-enabled","true") if args.private_android10 else ()
        run(*signer,"sign","--ks",key,"--ks-pass",f"pass:{alias}","--v1-signing-enabled","false",
            *extended,"--v4-signing-enabled","false","--out",signed,aligned)
        run(*signer,"verify",signed)
        run(tools/"zipalign.exe","-c","4",signed)
        permissions=run(tools/"aapt2.exe","dump","permissions",signed,capture=True)
        expected={f"package: {package}"}
        if args.loopback_mtls:
            expected.add("uses-permission: name='android.permission.INTERNET'")
        assert set(permissions.strip().splitlines())==expected
        if args.loopback_mtls:
            xml=run(tools/"aapt2.exe","dump","xmltree",signed,"--file","AndroidManifest.xml",capture=True)
            entries=xml.split("E: activity ")[1:]
            assert len(entries)==2 and "org.amadeus.p9tls.Main" in entries[1]
            assert "android:exported" in entries[1] and any("android:exported" in line and
                line.strip().endswith(("=false","0x0")) for line in entries[1].splitlines())
            assert "intent-filter" not in entries[1]
            def signer_hash(apk):
                data=run(*signer,"verify","--print-certs",apk,capture=True)
                rows=[line for line in data.splitlines() if line.startswith("Signer #1 certificate SHA-256 digest: ")]
                assert len(rows)==1
                return rows[0]
            assert signer_hash(signed)==signer_hash(out/APK)
        with ZipFile(signed) as apk:
            assert set(apk.namelist()) in ({"AndroidManifest.xml","classes.dex"},
                {"AndroidManifest.xml","classes.dex","resources.arsc"})
        os.link(signed,output)
    print(f"{output}\nsha256={sha256(output.read_bytes()).hexdigest()}")


if __name__=="__main__":
    main()

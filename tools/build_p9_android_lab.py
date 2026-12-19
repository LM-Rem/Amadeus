"""Offline Java-only builder for the independently signed synthetic Android P9 lab."""
from pathlib import Path
from zipfile import ZipFile
from tempfile import TemporaryDirectory
import argparse
import subprocess

ROOT=Path(__file__).resolve().parents[1]
def main():
    cli=argparse.ArgumentParser()
    cli.add_argument("--sdk",type=Path,default=Path(r"D:\Code\AndroidSDK"))
    cli.add_argument("--studio",type=Path,default=Path(r"D:\Code\Android Studio"))
    a=cli.parse_args()
    out=ROOT/"build/p9-android-lab"
    out.mkdir(parents=True,exist_ok=True)
    src=ROOT/"clients/android/p9lab"
    tools=a.sdk/"build-tools/36.0.0"
    java=a.studio/"jbr/bin"
    jar=ROOT/"build/android-tools/android-36/android.jar"
    def run(*args):subprocess.run([str(x) for x in args],check=True)
    with TemporaryDirectory(dir=out) as tmp:
        run(java/"javac.exe","--release","17","-cp",jar,"-d",tmp,src/"Main.java")
        run(java/"jar.exe","cf",out/"class.jar","-C",tmp,".")
    run(java/"java.exe","-cp",tools/"lib/d8.jar","com.android.tools.r8.D8","--min-api","30","--lib",jar,"--output",out,out/"class.jar")
    raw=out/"raw.apk"
    run(tools/"aapt2.exe","link","-o",raw,"-I",jar,"--manifest",src/"AndroidManifest.xml","--min-sdk-version","30","--target-sdk-version","36","--version-code","1")
    with ZipFile(raw,"a") as f:f.write(out/"classes.dex","classes.dex")
    run(tools/"zipalign.exe","-f","4",raw,out/"aligned.apk")
    key=out/"test.keystore"
    if not key.exists():
        run(java/"keytool.exe","-genkeypair","-keystore",key,"-alias","p9synthetic","-storepass","p9synthetic","-keypass","p9synthetic","-keyalg","RSA","-keysize","2048","-validity","3650","-dname","CN=P9 Synthetic Lab")
    apk=out/"Amadeus-P9-Android-Lab.apk"
    run(java/"java.exe","-jar",tools/"lib/apksigner.jar","sign","--ks",key,"--ks-pass","pass:p9synthetic","--out",apk,out/"aligned.apk")
    run(java/"java.exe","-jar",tools/"lib/apksigner.jar","verify",apk)
    print(apk)
if __name__=="__main__":main()


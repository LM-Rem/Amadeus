"""Offline identity gate for a future ordinary Pocket Connected upgrade; no signing or installing."""
import argparse
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import stat
import subprocess

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "org.amadeus.pocket"
ACTIVITY = PACKAGE+".PocketActivity"
BASE_VERSION = 1
MAX_VERSION = 2_100_000_000
BASE_CERT = "e7cacfc31401e113acd10fd9af983ac5ffbfd8f4b0d95378229185d97f3646e2"
BASELINES = {
    "arm64-v8a": ("Amadeus-Pocket-Connected.apk", "1a56c4d8c384e8da870491f69622f9af540db89a97f2c266998a5320dbe9c03a"),
    "x86_64": ("Amadeus-Pocket-Connected-x86_64.apk", "a84890ab5d8b6161c6cf7a3c60b3e7c99684a7039490e5c6dc81f9c177b8ca7b"),
}
SIGNER = re.compile(r"Signer #1 certificate SHA-256 digest: ([0-9a-f]{64})")
PACKAGE_ROW = re.compile(r"package: name='([^']+)' versionCode='([0-9]+)'(?: .*)?")
REPARSE = getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0x400)


def require_new_code(version,installed=BASE_VERSION):
    if type(installed) is not int or not BASE_VERSION<=installed<MAX_VERSION:
        raise ValueError("已安装构建号超出支持范围")
    if type(version) is not int or not installed<version<=MAX_VERSION:
        raise ValueError("升级构建号须明确且严格高于普通基准和已安装构建号")
    return version


def plain_chain(path):
    path=Path(path).absolute()
    if ".." in path.parts:
        raise ValueError("拒绝含上级跳转的路径")
    for node in (path,*path.parents):
        try:
            mode=node.lstat()
        except FileNotFoundError:
            continue
        if stat.S_ISLNK(mode.st_mode) or getattr(mode,"st_file_attributes",0)&REPARSE:
            raise ValueError("拒绝链接或重解析路径")
    return path


def update_target(build_root,version,abi):
    require_new_code(version)
    if abi not in BASELINES:
        raise ValueError("未知 Connected ABI")
    folder=plain_chain(Path(build_root)/"pocket-connected-unsigned-updates"/f"v{version}")
    target=plain_chain(folder/f"Amadeus-Pocket-Connected-v{version}-{abi}.apk.unsigned")
    if target.exists():
        raise FileExistsError("无签升级素材已经存在，不覆盖")
    return target


def keep_unsigned(staged,target):
    staged,target=(plain_chain(p) for p in (staged,target))
    if not staged.is_file() or not target.name.endswith(".apk.unsigned"):
        raise ValueError("只保存明确标记为不可安装的无签素材")
    # Same-volume create-only commit; a concurrent writer cannot cause overwrite.
    os.link(staged,target)


def run_sdk(*args):
    return subprocess.run([str(arg) for arg in args],check=True,text=True,encoding="utf8",
                          capture_output=True,timeout=150,
                          creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0)).stdout


def one(lines,prefix,expected):
    return [row for row in lines if row.startswith(prefix)]==[expected]


def inspect_public(apk,sdk,java,abi,version):
    apk=plain_chain(apk)
    if apk.suffix.lower()!=".apk" or not apk.is_file():
        raise ValueError("只核验完整的已签 .apk 文件，不接收无签素材")
    tools=Path(sdk)/"build-tools/36.0.0"
    badging=run_sdk(tools/"aapt2.exe","dump","badging",apk).splitlines()
    packages=[PACKAGE_ROW.fullmatch(row) for row in badging if row.startswith("package:")]
    if len(packages)!=1 or packages[0] is None or packages[0].groups()!=(PACKAGE,str(version)):
        raise ValueError("包名或实际 versionCode 和所选普通 Connected 升级不一致")
    launchers=[row for row in badging if row.startswith("launchable-activity:")]
    if (len(launchers)!=1 or not launchers[0].startswith(f"launchable-activity: name='{ACTIVITY}' ")
            or not one(badging,"native-code:",f"native-code: '{abi}'")
            or [row for row in badging if row.startswith(("minSdkVersion:", "sdkVersion:"))] not in
               (["minSdkVersion:'30'"],["sdkVersion:'30'"])
            or not one(badging,"targetSdkVersion:","targetSdkVersion:'36'")
            or not one(badging,"uses-permission", "uses-permission: name='android.permission.INTERNET'")):
        raise ValueError("ABI、最低/目标 SDK、入口或 Connected 权限不同")
    report=run_sdk(java,"-jar",tools/"lib/apksigner.jar","verify","--verbose","--print-certs",apk).splitlines()
    certs=[match[1] for row in report if (match:=SIGNER.fullmatch(row))]
    if (len(certs)!=1 or [row for row in report if row.startswith("Number of signers:")]!=["Number of signers: 1"]
            or not one(report,"Verified using v3 scheme ","Verified using v3 scheme (APK Signature Scheme v3): true")):
        raise ValueError("需要经过验证的 v3 单一当前签名证书")
    if certs[0]!=BASE_CERT:
        raise ValueError("签名不等于原普通 Connected 公开证书；禁止原位升级或卸载重装")
    return certs[0]


def public_sha(apk):
    with apk.open("rb") as stream:
        return file_digest(stream,"sha256").hexdigest()


def verify_baselines(sdk,java,*,build_root=ROOT/"build"):
    verified={}
    for abi,(filename,expected) in BASELINES.items():
        apk=plain_chain(Path(build_root)/filename)
        if public_sha(apk)!=expected:
            raise ValueError("普通 Connected 原件的完整摘要与已知基准不同")
        cert=inspect_public(apk,sdk,java,abi,BASE_VERSION)
        if public_sha(apk)!=expected:
            raise ValueError("普通 Connected 原件在核验期间改变")
        verified[abi]={"versionCode":BASE_VERSION,"certificateSha256":cert,"sha256":expected}
    return verified


def check_pair(sdk,java,candidates,version,installed=BASE_VERSION):
    require_new_code(version,installed)
    if set(candidates)!=set(BASELINES):
        raise ValueError("需要明确的 ARM64 和 x86_64 成套候选")
    # Preserve the two actual origination anchors, not a caller-supplied certificate.
    verify_baselines(sdk,java)
    verified={}
    for abi,path in candidates.items():
        apk=plain_chain(path)
        if not apk.is_file() or apk.suffix.lower()!=".apk":
            raise ValueError("候选不是已签 .apk 文件")
        before=public_sha(apk)
        cert=inspect_public(apk,sdk,java,abi,version)
        if public_sha(apk)!=before:
            raise ValueError("候选在核验期间改变")
        verified[abi]={"versionCode":version,"certificateSha256":cert,"sha256":before}
    return verified


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--sdk",type=Path,required=True,help="trusted installed Android SDK")
    p.add_argument("--java",required=True,help="trusted installed JBR Java executable")
    modes=p.add_subparsers(dest="mode",required=True)
    modes.add_parser("baseline",help="read-only verification of pinned old public APKs")
    check=modes.add_parser("check",help="read-only verification of already signed candidates, no release")
    check.add_argument("--version-code",type=int,required=True)
    check.add_argument("--installed-version-code",type=int,required=True,help="known version of the target installation")
    check.add_argument("--arm64",type=Path,required=True)
    check.add_argument("--x86-64",type=Path,required=True)
    args=p.parse_args(argv)
    try:
        if args.mode=="baseline":
            result=verify_baselines(args.sdk,args.java)
        else:
            result=check_pair(args.sdk,args.java,{"arm64-v8a":args.arm64,"x86_64":args.x86_64},
                              args.version_code,args.installed_version_code)
    except (OSError,ValueError,subprocess.SubprocessError) as exc:
        p.exit(2,f"拒绝：{exc}\n")
    print(json.dumps({"mode":args.mode,"package":PACKAGE,"identityOnly":True,
                      "installed":False,"published":False,"apks":result},ensure_ascii=False))
    return 0


if __name__=="__main__":
    raise SystemExit(main())

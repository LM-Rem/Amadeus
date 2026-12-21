"""Ordinary Connected update tests use only small, disposable synthetic inputs."""
from contextlib import redirect_stdout
from importlib.util import module_from_spec, spec_from_file_location
from io import StringIO
from pathlib import Path
import shutil
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from tools import check_android, pocket_connected_upgrade as gate, prepare_preview


def load_builder():
    spec=spec_from_file_location("fixture_android_builder",gate.ROOT/"tools/build_android_preview.py")
    builder=module_from_spec(spec)
    with patch.dict(sys.modules,{"check_android":check_android,"prepare_preview":prepare_preview,
                                "pocket_connected_upgrade":gate}):
        spec.loader.exec_module(builder)
    return builder


def manifest(abi,version=3,package=gate.PACKAGE):
    return "\n".join((f"package: name='{package}' versionCode='{version}' versionName='fixture'",
                      "minSdkVersion:'30'","targetSdkVersion:'36'",
                      "uses-permission: name='android.permission.INTERNET'",
                      f"launchable-activity: name='{gate.ACTIVITY}' label='fixture'",
                      f"native-code: '{abi}'"))


def signer(cert=gate.BASE_CERT,count=1,v3="true"):
    return "\n".join((f"Verified using v3 scheme (APK Signature Scheme v3): {v3}",
                      f"Number of signers: {count}",f"Signer #1 certificate SHA-256 digest: {cert}"))


class PocketConnectedUpgradeTest(unittest.TestCase):
    def setUp(self):
        self.temp=Path(self.enterContext(TemporaryDirectory(prefix="pocket-upgrade-fixture-")))
        self.candidates={abi:self.temp/f"{abi}.apk" for abi in gate.BASELINES}
        for abi,path in self.candidates.items():
            path.write_bytes(f"fixture only {abi}".encode())
        self.sdk=self.temp/"sdk"
        self.java=self.temp/"java.exe"

    def test_version_must_be_explicit_and_strictly_above_installed(self):
        for version,installed in ((1,1),(2,2),(2,9),(True,1),(-1,1),(3,0),
                                  (gate.MAX_VERSION+1,1),(5,gate.MAX_VERSION),("2",1)):
            with (self.subTest(version=version,installed=installed),
                  patch.object(gate,"verify_baselines") as baseline):
                with self.assertRaises(ValueError):
                    gate.check_pair(self.sdk,self.java,self.candidates,version,installed)
                baseline.assert_not_called()
        self.assertEqual(gate.require_new_code(3,2),3)

    def check(self,*,manifests=None,signs=None):
        manifests=manifests or {}
        signs=signs or {}
        def sdk(tool,*args):
            abi=next(key for key,apk in self.candidates.items() if apk==args[-1])
            if tool.name=="aapt2.exe":
                self.assertEqual(args[:2],("dump","badging"))
                return manifests.get(abi,manifest(abi))
            self.assertIn("verify",args)
            self.assertNotIn("sign",args)
            return signs.get(abi,signer())
        with patch.object(gate,"verify_baselines") as baseline,patch.object(gate,"run_sdk",side_effect=sdk):
            result=gate.check_pair(self.sdk,self.java,self.candidates,3,2)
        baseline.assert_called_once_with(self.sdk,self.java)
        return result

    def test_mocked_public_pair_is_read_only(self):
        before={p:p.read_bytes() for p in self.temp.iterdir()}
        result=self.check()
        self.assertEqual(set(result),set(self.candidates))
        for abi,info in result.items():
            self.assertEqual(info,{"versionCode":3,"certificateSha256":gate.BASE_CERT,
                                   "sha256":gate.public_sha(self.candidates[abi])})
        self.assertEqual({p:p.read_bytes() for p in self.temp.iterdir()},before)

    def test_wrong_package_mixed_versions_abi_or_permission_refuse(self):
        abi="x86_64"
        for report in (manifest(abi,package=gate.PACKAGE+".field83"),manifest(abi,version=2),
                       manifest("arm64-v8a"),manifest(abi).replace("android.permission.INTERNET","android.permission.CAMERA")):
            with self.subTest(report=report),self.assertRaises(ValueError):
                self.check(manifests={abi:report})
        self.assertEqual(set(self.temp.iterdir()),set(self.candidates.values()))

    def test_wrong_multiple_or_unverified_signers_refuse_without_output(self):
        before=set(self.temp.iterdir())
        for report in (signer(cert="a"*64),signer(count=2),signer(v3="false"),signer()+"\n"+signer()):
            with self.subTest(report=report),self.assertRaises(ValueError):
                self.check(signs={"x86_64":report})
        self.assertEqual(set(self.temp.iterdir()),before)

    def test_missing_abi_and_altered_frozen_anchor_refuse(self):
        with patch.object(gate,"verify_baselines") as baseline:
            with self.assertRaisesRegex(ValueError,"成套"):
                gate.check_pair(self.sdk,self.java,{"x86_64":self.candidates["x86_64"]},3,2)
            baseline.assert_not_called()
        for name,_ in gate.BASELINES.values():
            (self.temp/name).write_bytes(b"not the pinned APK")
        with patch.object(gate,"run_sdk") as sdk:
            with self.assertRaisesRegex(ValueError,"原件"):
                gate.verify_baselines(self.sdk,self.java,build_root=self.temp)
            sdk.assert_not_called()

    def test_unsigned_output_name_atomic_and_never_a_candidate(self):
        aligned=self.temp/"staged.apk"
        aligned.write_bytes(b"synthetic aligned input")
        target=gate.update_target(self.temp,3,"arm64-v8a")
        target.parent.mkdir(parents=True)
        gate.keep_unsigned(aligned,target)
        self.assertEqual(target.read_bytes(),b"synthetic aligned input")
        other=self.temp/"another.apk"
        other.write_bytes(b"incompatible concurrent writer")
        with self.assertRaises(FileExistsError):
            gate.keep_unsigned(other,target)
        self.assertEqual(target.read_bytes(),b"synthetic aligned input")
        with self.assertRaises(FileExistsError):
            gate.update_target(self.temp,3,"arm64-v8a")
        with patch.object(gate,"run_sdk") as sdk:
            with self.assertRaisesRegex(ValueError,"不接收无签"):
                gate.inspect_public(target,self.sdk,self.java,"arm64-v8a",3)
            sdk.assert_not_called()

    def test_candidate_changed_during_verified_read_is_rejected(self):
        def sdk(tool,*args):
            apk=args[-1]
            abi=next(key for key,path in self.candidates.items() if path==apk)
            if tool.name=="aapt2.exe":
                return manifest(abi)
            apk.write_bytes(b"changed after initial digest")
            return signer()
        with patch.object(gate,"verify_baselines"),patch.object(gate,"run_sdk",side_effect=sdk):
            with self.assertRaisesRegex(ValueError,"核验期间改变"):
                gate.check_pair(self.sdk,self.java,self.candidates,3,2)
        self.assertEqual(set(self.temp.iterdir()),set(self.candidates.values()))

    def test_same_entry_runs_fixture_unsigned_route_without_key_or_old_output(self):
        builder=load_builder()
        root=self.temp/"fake-repo"
        build,app=root/"build",root/"clients/android"
        package_tools=build/"android-tools"
        source=app/"app/src/main/AndroidManifest.xml"
        source.parent.mkdir(parents=True)
        source.write_text('<manifest xmlns:android="http://schemas.android.com/apk/res/android"><application>'
                          '<activity android:name="org.example.Fixture"/></application></manifest>',encoding="utf8")
        originals={build/name:b"original package bytes" for name,_ in gate.BASELINES.values()}
        for path,value in originals.items():
            path.parent.mkdir(exist_ok=True,parents=True)
            path.write_bytes(value)
        engine=build/builder.MODEL
        engine.write_bytes(b"fake model")
        licenses={build/"llama.cpp-b5046/LICENSE":b"fixture",build/"Qwen-Apache-2.0.txt":b"fixture"}
        for p,value in licenses.items():
            p.parent.mkdir(exist_ok=True,parents=True)
            p.write_bytes(value)
        rt=(package_tools/"android-ndk-r28c/toolchains/llvm/prebuilt/windows-x86_64/sysroot/usr/lib"
            /"aarch64-linux-android/libc++_shared.so")
        rt.parent.mkdir(parents=True)
        rt.write_bytes(b"fixture")
        calls=[]
        def run(*args):
            string=[str(x) for x in args]
            name=Path(string[0]).name
            if name in ("keytool.exe","adb.exe") or any("apksigner" in a or "keystore" in a for a in string):
                self.fail("Unsigned path reached signer or device")
            calls.append(name)
            if name=="java.exe" and "com.android.tools.r8.D8" in string:
                (Path(string[string.index("--output")+1])/"classes.dex").write_bytes(b"fixture")
            elif name=="cmake.exe" and "--build" in string:
                native=Path(string[2])
                (native/"motion").mkdir(parents=True)
                for file in ("libamadeus_pocket.so","motion/libamadeus_motion.so","motion/libamadeus_motion_jni.so"):
                    (native/file).write_bytes(b"fixture")
            elif name=="aapt2.exe":
                self.assertEqual(string[string.index("--version-code")+1],"3")
                with ZipFile(string[string.index("-o")+1],"x") as apk:
                    apk.writestr("fixture-manifest",manifest("arm64-v8a"))
            elif name=="zipalign.exe":
                shutil.copyfile(args[-2],args[-1])
        with patch.multiple(builder,ROOT=root,BUILD=build,PACKAGES=package_tools,APP=app,
                            MODEL_HASH=gate.public_sha(engine),run=run),redirect_stdout(StringIO()) as log:
            target=builder.build(self.sdk,self.temp/"studio",connected=True,connected_update_version=3)
        self.assertIn("not installable or published",log.getvalue())
        self.assertIn("aapt2.exe",calls)
        self.assertEqual(target.name,"Amadeus-Pocket-Connected-v3-arm64-v8a.apk.unsigned")
        self.assertEqual({p:p.read_bytes() for p in originals},originals)
        self.assertEqual(list(target.parent.iterdir()),[target])
        self.assertFalse(list(build.rglob("*.keystore")))
        self.assertFalse((build/"android-pocket-connected").exists())

    def test_non_upgrade_variants_keep_original_entry_routing(self):
        builder=load_builder()
        with patch.object(builder,"_build") as inherited:
            builder.build(self.sdk,self.temp,connected=True)
            inherited.assert_called_once_with(self.sdk,self.temp,False,"arm64-v8a",False,True,False,False)
        for options in ({},{"pilot":True},{"linked":True},{"pocket":True},{"connected":True,"single":True}):
            with self.subTest(options=options),patch.object(builder,"_build") as inherited:
                with self.assertRaisesRegex(ValueError,"显式"):
                    builder.build(self.sdk,self.temp,connected_update_version=3,**options)
                inherited.assert_not_called()


if __name__=="__main__":
    unittest.main()

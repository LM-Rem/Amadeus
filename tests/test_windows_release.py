from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch
from zipfile import ZipFile

from amadeus.windows_release import ReleaseError, activate, install, launch, status, validate_bundle
from amadeus.windows_release_policy import REQUIRED


class WindowsReleaseTest(unittest.TestCase):
    def setUp(self):
        box=TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.folder=Path(box.name)
        self.root=self.folder/"installed"
        self.extra={"amadeus/startup_check.py","amadeus/windows_release.py","amadeus/windows_release_policy.py"}

    def make(self,n, *, wrong=False, unrelated=False):
        version=f"0.1.0-preview.{n}"
        archive=self.folder/(version+".zip")
        entries={name:("synthetic:"+name).encode() for name in REQUIRED|self.extra}
        manifest={"schema":1,"version":version,"files":[
            {"path":key,"size":len(data),"sha256":sha256(data).hexdigest()}
            for key,data in entries.items()]}
        if wrong:
            entries["amadeus/desktop.py"]=b"x"*len(entries["amadeus/desktop.py"])
        with ZipFile(archive,"w") as z:
            z.writestr("manifest.json",json.dumps(manifest))
            for key,data in entries.items():
                z.writestr(key,data)
            if unrelated:
                z.writestr("assets/real-fixture.txt","not allowed")
        return archive,version

    def test_two_versions_rollback_only_switches_pointer_and_keeps_isolated_profile(self):
        a,v1=self.make(1)
        b,v2=self.make(2)
        self.assertEqual(install(self.root,a),v1)
        self.assertEqual(status(self.root)["active"],None)
        activate(self.root,v1)
        profile=self.root/"profiles"/v1
        profile.mkdir(parents=True)
        scenario=profile/"fixture.txt"
        scenario.write_text("local fixture",encoding="utf-8")
        install(self.root,b)
        activate(self.root,v2)
        with patch("amadeus.windows_release.subprocess.run",return_value=Mock(returncode=0)) as run:
            self.assertEqual(launch(self.root,"mock"),0)
        self.assertEqual(Path(run.call_args.kwargs["env"]["LOCALAPPDATA"]),self.root/"profiles"/v2)
        self.assertNotEqual(run.call_args.kwargs["env"]["LOCALAPPDATA"],os.getenv("LOCALAPPDATA"))
        activate(self.root,v1)
        self.assertEqual(status(self.root),{"active":v1,"installed":[v1,v2]})
        self.assertEqual(scenario.read_text(encoding="utf-8"),"local fixture")
        with self.assertRaises(ReleaseError):
            install(self.root,a)

    def test_invalid_bundle_cannot_modify_current_or_publish_partly_copied_version(self):
        a,v1=self.make(1)
        install(self.root,a)
        activate(self.root,v1)
        for bad in (self.make(2,wrong=True)[0],self.make(3,unrelated=True)[0]):
            with self.assertRaises(ReleaseError):
                validate_bundle(bad)
            with self.assertRaises(ReleaseError):
                install(self.root,bad)
        self.assertEqual(status(self.root),{"active":v1,"installed":[v1]})
        self.assertEqual(len(tuple((self.root/"versions").iterdir())),1)

    def test_launch_and_rollback_refuse_tampering_and_non_preview_root(self):
        foreign=self.folder/"foreign"
        foreign.mkdir()
        protected=foreign/"ordinary.sqlite3"
        protected.write_bytes(b"untouched synthetic store")
        a,v1=self.make(1)
        with self.assertRaises(ReleaseError):
            install(foreign,a)
        self.assertEqual(tuple(foreign.iterdir()),(protected,))
        self.assertEqual(protected.read_bytes(),b"untouched synthetic store")
        install(self.root,a)
        activate(self.root,v1)
        path=self.root/"versions"/v1/"amadeus/desktop.py"
        path.write_bytes(b"tampered fixture")
        with self.assertRaises(ReleaseError):
            activate(self.root,v1)
        with patch("amadeus.windows_release.subprocess.run") as run:
            with self.assertRaises(ReleaseError):
                launch(self.root,"mock")
            run.assert_not_called()

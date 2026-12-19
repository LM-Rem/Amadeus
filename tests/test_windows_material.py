from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from amadeus.windows_material import _load, material_root
from amadeus.windows_release import ReleaseError


@unittest.skipUnless(os.name=="nt","Windows fixed local materials")
class WindowsMaterialTest(unittest.TestCase):
    def test_plain_verified_bytes_and_bounded_exact_names(self):
        with TemporaryDirectory() as tmp:
            root=material_root(Path(tmp))
            (root/"known.json").write_bytes(b"{}")
            self.assertEqual(_load(root,"known.json",sha256(b"{}").hexdigest(),2),b"{}")
            with self.assertRaises(ReleaseError):
                _load(root,"known.json",sha256(b"{}").hexdigest(),1)
            with self.assertRaises(ReleaseError):
                _load(root,"known.json",sha256(b"unrelated").hexdigest(),8)
            with self.assertRaises(ReleaseError):
                _load(root,"not-present.json",sha256(b"{}").hexdigest(),8)

    def test_no_remote_redirect_parent_or_application_profile(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            with self.assertRaises(ReleaseError):
                material_root(Path(r"\\example.invalid\share"))
            with self.assertRaises(ReleaseError):
                material_root(root/".."/"other")
            with self.assertRaises(ReleaseError):
                material_root(root, (root.parent,))
            target=root/"link"
            try:
                target.symlink_to(root,target_is_directory=True)
            except OSError:
                return
            with self.assertRaises(ReleaseError):
                material_root(target)


    def test_qualification_uses_silent_motion_output_and_leaves_unrelated_models(self):
        import numpy as np
        from threading import Event
        from unittest.mock import patch
        from amadeus.local_readiness import LocalReadiness
        from amadeus.motion import Output
        from amadeus.windows_material import resident_check, SilentDriver, PortablePose
        with patch("amadeus.local_readiness.inspect",return_value=LocalReadiness("responsive",True,False)), \
                patch("amadeus.local_readiness._get",return_value={"models":[{"name":"other:local"}]}):
            self.assertFalse(resident_check()["ready_for_qualification"])
        with patch("amadeus.local_readiness.inspect",return_value=LocalReadiness("responsive",True,False)), \
                patch("amadeus.local_readiness._get",return_value={"models":[]}):
            state=resident_check()
            self.assertTrue(state["ready_for_qualification"])
            self.assertFalse(state["resident"])
        driver=SilentDriver()
        output=Output(PortablePose(),driver=driver)
        output(np.full(960,.2,dtype=np.float32),24000,Event())
        self.assertEqual(driver.frames,960)
        self.assertTrue(driver.signalled)
        self.assertIsNone(output.active)


"""Strict public bundle desktop gates, no actual network."""
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from tools import p9_device_approval_bundle as package


class ApprovalBundlePolicy(TestCase):
    def test_malformed_profile_is_refused_before_any_public_approval(self):
        with TemporaryDirectory() as directory:
            root=Path(directory); profile=root/"endpoint.json"
            profile.write_bytes(b'{"schema":1,"schema":1}')
            with mock.patch.object(package.enrollment,"approve") as approve:
                with self.assertRaises(ValueError):
                    package.bundle(root/"tool.exe",root,root/"request.pem",profile,root/"ca.pem")
                approve.assert_not_called()

    def test_ca_role_and_profile_pin_are_not_interchangeable(self):
        with TemporaryDirectory() as directory:
            root=Path(directory); profile=root/"endpoint.json"; profile.touch()
            with mock.patch.object(package,"parse_profile",return_value={"ca_sha256":"a"*64}), \
                 mock.patch.object(package.enrollment,"material",return_value=b"test-public-ca"), \
                 mock.patch.object(package.enrollment,"fingerprint",return_value="b"*64), \
                 mock.patch.object(package.enrollment,"approve") as approve:
                with self.assertRaisesRegex(ValueError,"match"):
                    package.bundle(root/"tool.exe",root,root/"request.pem",profile,root/"ca.pem")
                approve.assert_not_called()
            with mock.patch.object(package,"parse_profile",return_value={"ca_sha256":"b"*64}), \
                 mock.patch.object(package.enrollment,"material",return_value=b"test-public-ca"), \
                 mock.patch.object(package.enrollment,"fingerprint",return_value="b"*64), \
                 mock.patch.object(package.enrollment,"approve",return_value={"authority_sha256":"b"*64}):
                with self.assertRaisesRegex(ValueError,"independent"):
                    package.bundle(root/"tool.exe",root,root/"request.pem",profile,root/"ca.pem")

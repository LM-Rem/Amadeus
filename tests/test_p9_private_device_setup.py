"""Scope of the private Device Setup and private versus loopback response."""
import json
import unittest

from tools.p9_device_approval_bundle import resolve_profile
from tools.p9_private_device_setup import MODE, valid_plan

PRIVATE={"schema":1,"mode":"private-editor-synthetic-v1","server_name":"amadeus-editor.test",
         "address":"10.77.75.2","port":46975,"lineage":"1"*32,"ca_sha256":"2"*64}
PLAN={"mode":MODE,"address":"10.77.75.2","desktop":"10.77.75.3","mobile":"10.77.75.4","port":46975}

class PrivateScope(unittest.TestCase):
    def test_profile_explicit_mode_with_no_public_addresses_or_unknown_fields(self):
        raw=lambda target: json.dumps(target).encode("ascii")
        self.assertEqual(resolve_profile(raw(PRIVATE),True),PRIVATE)
        with self.assertRaises(ValueError): resolve_profile(raw(PRIVATE),False)
        for address in ("127.0.0.1","0.0.0.0","192.0.2.88","10.077.75.2","169.254.75.2"):
            with self.subTest(address=address), self.assertRaises(ValueError):
                resolve_profile(raw({**PRIVATE,"address":address}),True)
        with self.assertRaises(ValueError):
            resolve_profile(raw({**PRIVATE,"endpoint_override":"none"}),True)

    def test_no_implicit_binding_or_peer_role_overlap(self):
        valid_plan(PLAN)
        for override in ({"mobile":PLAN["desktop"]},{"mobile":PLAN["address"]},
                         {"port":443},{"address":"0.0.0.0"},{"mode":"production"}):
            with self.subTest(override=override),self.assertRaises(ValueError):
                valid_plan({**PLAN,**override})

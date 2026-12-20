from email.message import Message
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from amadeus import p9_private_editor as p
from amadeus.p9_lab import RequestError
from amadeus.p9_ledger import DEVICES
from amadeus.p9_pilot_state import open_state


class PrivateEditorTest(unittest.TestCase):
    def test_explicit_rfc1918_only(self):
        for okay in ("10.5.0.1","172.31.15.4","192.168.15.4"):
            self.assertEqual(p.private_ip(okay),okay)
        for bad in ("0.0.0.0","127.0.0.1","100.64.22.1","172.32.1.2","169.254.1.1",
                    "::1","::ffff:10.5.1.2","10.05.1.2","10.5.1.2."," 10.5.1.2","8.8.8.8"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                p.private_ip(bad)

    def test_source_allow_list_before_tls(self):
        server = object.__new__(p.PrivateHTTP)
        server.context = Mock()
        server.allowed_peers = {"10.8.0.2"}
        raw = Mock()
        with patch.object(p.LabHTTP,"get_request",return_value=(raw,("10.8.0.3",2500))):
            with self.assertRaises(ConnectionAbortedError):
                server.get_request()
        raw.close.assert_called_once()
        server.context.wrap_socket.assert_not_called()
        with patch.object(p.LabHTTP,"get_request",return_value=(raw,("10.8.0.2",2500))):
            self.assertEqual(server.get_request()[1],("10.8.0.2",2500))
        server.context.wrap_socket.assert_called_once_with(raw,server_side=True)

    def test_exact_host_and_authenticated_role_source(self):
        handler = object.__new__(p.PrivateHandler)
        handler.server = SimpleNamespace(server_address=("10.8.0.1",1025),server_port=1025,
            peer_by_role=dict(zip(DEVICES,("10.8.0.2","10.8.0.3"))),
            client_pins=dict(zip(DEVICES,(sha256(b"desktop").hexdigest(),sha256(b"editor").hexdigest()))))
        handler.connection = Mock()
        handler.connection.getpeercert.return_value = b"editor"
        handler.client_address = ("10.8.0.3",2490)
        handler.headers = Message()
        handler.headers["Host"] = "10.8.0.1:1025"
        handler.headers["X-Amadeus-Record-Class"] = "synthetic-fixture"
        handler._boundary()
        self.assertEqual(handler.fixture_device,DEVICES[1])
        self.assertEqual(handler.headers["Host"],"10.8.0.1:1025")
        handler.client_address = ("10.8.0.2",2490)
        with self.assertRaisesRegex(RequestError,"fixture_peer_not_allowed"):
            handler._boundary()
        handler.headers.replace_header("Host","amadeus-editor.test:1025")
        with self.assertRaisesRegex(RequestError,"private_origin_required"):
            handler._boundary()

    def test_private_profile_stop_only_nonoverwriting(self):
        with TemporaryDirectory() as temp:
            parent = Path(temp)
            root = p.init(parent/"dedicated")
            self.assertEqual(p._workspace(root),root)
            with self.assertRaises((ValueError,RuntimeError)):
                p._workspace(root/"state")
            target = parent/"profile.json"
            with patch.object(p,"_provision",return_value=("10.8.0.1",1025,None,None,None)), \
                 patch.object(p,"_ca_fingerprint",return_value="a"*64):
                with open_state(root/"state") as ledger:
                    epoch = ledger.epoch
                    with self.assertRaises(RuntimeError):
                        p.export_profile(root,parent/"unused",target)
                    self.assertFalse(target.exists())
                p.export_profile(root,parent/"unused",target)
                self.assertEqual(p._read(target),{"schema":1,"mode":p.PROFILE_MODE,"address":"10.8.0.1",
                    "port":1025,"server_name":p.NAME,"lineage":epoch,"ca_sha256":"a"*64})
                with self.assertRaises(FileExistsError):
                    p.export_profile(root,parent/"unused",target)

    def test_explicit_operator_flag_before_open(self):
        with patch.object(p,"_workspace") as inspect, patch("builtins.print"):
            self.assertEqual(p.main(["serve","--workspace","unused"]),3)
        inspect.assert_not_called()
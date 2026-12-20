from hashlib import sha256
import json
import unittest
from unittest.mock import Mock, patch

from amadeus import p9_named_trial as trial


class NamedTrialTest(unittest.TestCase):
    profile = {"schema":1,"mode":trial.PROFILE_MODE,"server_name":trial.NAME,"port":49191,
               "lineage":"a"*32,"ca_sha256":sha256(b"fixture DER").hexdigest()}

    def test_profile_and_strict_rejects(self):
        self.assertEqual(trial.parse(json.dumps(self.profile).encode()),self.profile)
        for change in ({"schema":True},{"port":False},{"port":443},{"server_name":"*.test"},
                       {"server_name":"amadeus-editor.test."},{"server_name":"different.test"},
                       {"server_name":"https://amadeus-editor.test"},{"other":"fixture"},{"lineage":"A"*32}):
            with self.subTest(change=change),self.assertRaises(ValueError):
                trial.parse(json.dumps({**self.profile,**change}).encode())
        with self.assertRaises(ValueError):
            trial.parse(b'{"schema":1,'+json.dumps(self.profile).encode()[1:])

    def test_fixed_sni_and_numeric_dial(self):
        context=Mock()
        context.wrap_socket.return_value.getpeercert.return_value={"subjectAltName":(("DNS",trial.NAME),)}
        with patch.object(trial.socket,"socket") as new:
            connection=trial.LoopbackConnection(49191,context)
            connection.connect()
            new.assert_called_once_with(trial.socket.AF_INET,trial.socket.SOCK_STREAM)
            new.return_value.connect.assert_called_once_with(("127.0.0.1",49191))
            context.wrap_socket.assert_called_once_with(new.return_value,server_hostname=trial.NAME)

    def test_exact_san_is_required_even_after_successful_tls(self):
        context=Mock()
        secured=context.wrap_socket.return_value
        secured.getpeercert.return_value={"subjectAltName":(("DNS","*.test"),)}
        with patch.object(trial.socket,"socket"):
            connection=trial.LoopbackConnection(49191,context)
            with self.assertRaises(trial.Refused):
                connection.connect()
            self.assertIsNone(connection.sock)
            secured.close.assert_called_once_with()

    def test_ca_health_and_scope_fences(self):
        context=Mock()
        context.get_ca_certs.return_value=[b"fixture DER"]
        lineage=self.profile["lineage"]
        replies=[{"mode":trial.MODE,"epoch":lineage},
                 {"scope":trial.SCOPE,"lineage":lineage,"device":"mobile-fixture"}]
        with (patch.object(trial,"preferred_directory"), patch.object(trial,"tls_context",return_value=context),
              patch.object(trial,"_request",side_effect=replies) as request):
            trial.probe(self.profile,"ignored")
            self.assertFalse(context.hostname_checks_common_name)
            self.assertEqual(request.call_count,2)
            self.assertEqual(request.call_args.kwargs,{"epoch":lineage})
        context.get_ca_certs.return_value=[b"fixture DER",b"another"]
        with (patch.object(trial,"preferred_directory"), patch.object(trial,"tls_context",return_value=context),
              patch.object(trial,"_request") as request,self.assertRaises(trial.Refused)):
            trial.probe(self.profile,"ignored")
        request.assert_not_called()

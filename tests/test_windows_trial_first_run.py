"""Offline tests for the fixed installed-preview registration preflight."""
from contextlib import redirect_stdout
import io
import json
import sys
import unittest
from unittest.mock import patch

from research.clients import windows_trial_first_run as first


class FirstRunTest(unittest.TestCase):
    def check(self, version, catalogue=None):
        calls=[]
        def fetch(path):
            calls.append(path)
            answer={"/api/version":version,"/api/tags":catalogue}[path]
            if isinstance(answer,Exception):
                raise answer
            return answer
        result=first.installed_endpoint_state(fetch)
        return result,calls

    def test_no_service_is_not_missing_model(self):
        self.assertEqual(self.check(ConnectionRefusedError()),("service_unreachable",["/api/version"]))

    def test_unexpected_service_never_requests_catalogue(self):
        for version in ({"version":[]}, {"error":"unknown"}, ValueError("unsupported")):
            self.assertEqual(self.check(version),("service_unverified",["/api/version"]))

    def test_empty_and_malformed_catalogues_are_distinct(self):
        version={"version":"fixture"}
        calls=["/api/version","/api/tags"]
        self.assertEqual(self.check(version,{"models":[]}),("catalogue_empty",calls))
        for catalogue in ({"models":None},{"models":[{"size":1}]}, TimeoutError()):
            self.assertEqual(self.check(version,catalogue),("catalogue_unverified",calls))

    def test_only_exact_label_matches(self):
        version={"version":"fixture"}
        self.assertEqual(self.check(version,{"models":[{"name":"gemma4:12b"}]})[0],"target_not_listed")
        self.assertEqual(self.check(version,{"models":[{"model":first.GEMMA.upper()}]})[0],"target_listed")

    def test_transport_cannot_follow_redirect_or_poll_residency(self):
        version=b'{"version":"synthetic"}'
        catalog=json.dumps({"models":[{"name":first.GEMMA},{"name":"OTHER_SYNTHETIC_TAG"}]}).encode()
        with patch("amadeus.local_readiness.http.client.HTTPConnection") as connection, \
             patch.object(sys,"argv",["preflight"]), redirect_stdout(io.StringIO()) as captured:
            response=connection.return_value.getresponse.return_value
            response.status=200
            response.getheader.return_value=None
            response.read1.side_effect=(version,b"",catalog,b"")
            self.assertEqual(first.main(),0)
        self.assertEqual([c.args for c in connection.call_args_list],[("127.0.0.1",11434)]*2)
        self.assertEqual([c.args for c in connection.return_value.request.call_args_list],
                         [("GET","/api/version"),("GET","/api/tags")])
        self.assertNotIn("OTHER_SYNTHETIC_TAG",captured.getvalue())
        self.assertFalse(json.loads(captured.getvalue())["inference_attempted"])
        self.assertRaises(ValueError,first.loopback_get,"/api/ps")

    def test_exit_codes_are_distinct(self):
        for state,want in (("target_listed",0),("catalogue_empty",2),("target_not_listed",2),
                           ("service_unreachable",3),("service_unverified",3),("catalogue_unverified",3)):
            with patch.object(first,"installed_endpoint_state",return_value=state), \
                 patch.object(sys,"argv",["preflight"]), redirect_stdout(io.StringIO()) as capture:
                self.assertEqual(first.main(),want)
            self.assertEqual(json.loads(capture.getvalue())["state"],state)

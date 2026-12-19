import json
from threading import Event
import unittest
from unittest.mock import patch

from amadeus.local import GEMMA
from amadeus.local_readiness import (
    MAX_RESPONSE, LocalReadiness, ReadinessJobs, _get, inspect, model_lines,
)
from amadeus.playback import Speaker


class ReadinessTest(unittest.TestCase):
    def check(self, version, tags, running):
        def fetch(path):
            requests.append(path)
            value=answers[path]
            if isinstance(value,Exception):
                raise value
            return value
        requests=[]
        answers={"/api/version":version,"/api/tags":tags,"/api/ps":running}
        return inspect(GEMMA,fetch),requests

    def test_only_target_valid_model_and_instant_residency(self):
        tag={"models":[{"name":GEMMA.upper()},{"name":"sensitive-other-label"}]}
        value,requests=self.check({"version":"0.1.2"},tag,{"models":[]})
        self.assertEqual(value,LocalReadiness("responsive",True,False))
        self.assertEqual(requests,["/api/version","/api/tags","/api/ps"])
        self.assertNotIn("sensitive-other-label"," ".join(model_lines(value)))
        self.assertIn("首次请求可能需要加载"," ".join(model_lines(value)))

    def test_unreachable_and_incorrect_server_do_not_read_catalogue(self):
        for payload, expected in ((ConnectionRefusedError(),"unreachable"), ({}, "unverified")):
            value,requests=self.check(payload,{}, {})
            self.assertEqual(value,LocalReadiness(expected))
            self.assertEqual(requests,["/api/version"])

    def test_empty_not_equal_to_unknown_schema_or_conflicting_snapshot(self):
        value,_=self.check({"version":"test"},{"models":[{}]},{"models":[{"model":GEMMA}]})
        self.assertEqual(value,LocalReadiness("responsive",None,True))
        value,_=self.check({"version":"test"},{"models":[]},TimeoutError())
        self.assertEqual(value,LocalReadiness("responsive",False,None))
        self.assertIn("未在登记清单", " ".join(model_lines(value)))
        self.assertNotIn("首次请求可能需要加载", " ".join(model_lines(value)))
        value,_=self.check({"version":"test"},{"models":[]},{"models":[{"model":GEMMA}]})
        self.assertIn("不一致"," ".join(model_lines(value)))

    def test_transport_uses_fixed_get_and_rejects_redirect_and_oversize(self):
        with patch("amadeus.local_readiness.http.client.HTTPConnection") as connected:
            link=connected.return_value
            reply=link.getresponse.return_value
            reply.status=200
            reply.getheader.return_value=None
            reply.read1.side_effect=[json.dumps({"version":"test"}).encode(),b""]
            self.assertEqual(_get("/api/version"),{"version":"test"})
            self.assertEqual(connected.call_args.args,("127.0.0.1",11434))
            link.request.assert_called_once_with("GET","/api/version",headers={"Accept":"application/json"})
            self.assertTrue(link.close.called)
            reply.status=302
            with self.assertRaises(ValueError):
                _get("/api/version")
            reply.status=200
            reply.getheader.return_value=str(MAX_RESPONSE+1)
            with self.assertRaises(ValueError):
                _get("/api/tags")
            with self.assertRaises(ValueError):
                _get("https://example.test/model")
            self.assertEqual(link.request.call_count,3)

    def test_without_content_length_still_bounds_response(self):
        with patch("amadeus.local_readiness.http.client.HTTPConnection") as connected:
            reply=connected.return_value.getresponse.return_value
            reply.status=200
            reply.getheader.return_value=None
            reply.read1.side_effect=lambda count: b" "*count
            with self.assertRaises(ValueError):
                _get("/api/ps")
            self.assertLess(reply.read1.call_count,20)

    def test_invalidate_discards_late_result_no_overlapping_checks(self):
        gate, entered=Event(),Event()
        def controlled(_model):
            entered.set()
            gate.wait(1)
            return LocalReadiness("responsive",True,True)
        jobs=ReadinessJobs(controlled)
        try:
            self.assertTrue(jobs.start(GEMMA))
            self.assertTrue(entered.wait(1))
            jobs.invalidate()
            self.assertFalse(jobs.start(GEMMA))
        finally:
            gate.set()
            jobs.worker.join(1)
        self.assertIsNone(jobs.take())
        self.assertTrue(jobs.start(GEMMA))
        jobs.worker.join(1)
        self.assertEqual(jobs.take(),LocalReadiness("responsive",True,True))

    def test_new_speaker_status_does_not_touch_output_until_approved_text(self):
        synth_done, received, steady=Event(),Event(),Event()
        def sink(*_):
            received.set()
            steady.wait(1)
        class Voice:
            rate=44100
            def prime(self,_):
                synth_done.set()
            def generate(self,text):
                return text
        receipts=Event()
        speaker=Speaker(lambda *_:receipts.set(),Voice,sink,warmup=True)
        try:
            self.assertTrue(synth_done.wait(1))
            self.assertFalse(received.is_set())
            self.assertEqual(speaker.readiness()[1],"untested")
            self.assertTrue(speaker.submit(speaker.ticket,1,"合成日語。"))
            self.assertTrue(received.wait(1))
            self.assertEqual(speaker.readiness(),("loaded","untested"))
            steady.set()
            self.assertTrue(receipts.wait(1))
            self.assertEqual(speaker.readiness(),("loaded","drained"))
        finally:
            steady.set()
            speaker.close()


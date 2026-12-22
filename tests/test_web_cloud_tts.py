"""Cloud TTS contract. No provider, network, device, paid action or real credential."""
import base64
import io
import json
import ssl
import threading
import time
import unittest
from unittest.mock import patch

from amadeus.web_cloud_tts import CloudTTSBackend
from amadeus.web_voice import MAX_WAV_BYTES, VoiceTicket, _wav, prepare


WAV = _wav(16000, b"\x09\x00" * 80)
ENV = {"AMADEUS_TTS_ENABLED": "1", "AMADEUS_TTS_MAX_REQUESTS": "2",
       "AMADEUS_TTS_ENDPOINT": "https://speech.example.invalid:443/v1/audio/speech",
       "AMADEUS_TTS_MODEL": "test-tts", "AMADEUS_TTS_VOICE": "test-voice",
       "AMADEUS_TTS_API_KEY": "fake-test-only"}
INPUT = "こんにちは。"


class Response(io.BytesIO):
    def __init__(self, body=WAV, *, status=200, **headers):
        super().__init__(body)
        self.status = status
        self.headers = {"Content-Type": "audio/wav", **headers}
        self.reads = 0

    def getheader(self, key, default=None):
        return self.headers.get(key, default)

    def read1(self, size):
        self.reads += 1
        return super().read1(size)


class Connection:
    """Observe outbound fields in memory, returning only synthetic WAV."""
    def __init__(self, response):
        self.response = response
        self.sock = self
        self.posts = []
        self.closed = False
        self.stopped = threading.Event()

    def set_debuglevel(self, level):
        assert level == 0

    def connect(self):
        pass

    def request(self, method, path, body, headers):
        self.posts.append((method, path, json.loads(body.decode("utf-8")), dict(headers)))

    def getresponse(self):
        return self.response

    def close(self):
        self.closed = True

    def shutdown(self, how):
        self.stopped.set()


class CloudTTSTest(unittest.TestCase):
    def backend(self, **kw):
        args = dict(enabled=True, max_requests=2, endpoint=ENV["AMADEUS_TTS_ENDPOINT"],
                    model="test-tts", voice="test-voice", api_key="fake-test-only", timeout=3.)
        args.update(kw)
        return CloudTTSBackend(**args)

    def test_explicit_budget_and_configuration_no_auto_probe(self):
        with patch("amadeus.web_cloud_tts.http.client.HTTPSConnection") as conn:
            for missing in ENV:
                with self.subTest(missing=missing), self.assertRaisesRegex(ValueError, "^invalid_voice_config$"):
                    CloudTTSBackend.from_env({k: v for k, v in ENV.items() if k != missing})
            for key, value in (("AMADEUS_TTS_ENABLED", "true"), ("AMADEUS_TTS_MAX_REQUESTS", "101"),
                               ("AMADEUS_TTS_MAX_REQUESTS", "０"), ("AMADEUS_TTS_MAX_REQUESTS", "0")):
                with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, "^invalid_voice_config$"):
                    CloudTTSBackend.from_env({**ENV, key: value})
            with self.assertRaisesRegex(ValueError, "^invalid_voice_config$"):
                CloudTTSBackend(endpoint=ENV["AMADEUS_TTS_ENDPOINT"], model="m", voice="v", api_key="k")
            obj = CloudTTSBackend.from_env(ENV)
            self.assertTrue(obj.available())
            self.assertNotIn("fake-test-only", repr(obj))
            conn.assert_not_called()

    def test_bad_server_config_is_rejected_locally(self):
        for kw in ({"endpoint": "http://host/voice"}, {"endpoint": "https://u:p@host/voice"},
                   {"endpoint": "https://host/voice?token=abc"}, {"endpoint": "https://host/voice#foo"},
                   {"endpoint": "https://host"}, {"endpoint": "https://127.0.0.1/v1/audio/speech"},
                   {"endpoint": "https://audio.local/v1/audio/speech"},
                   {"endpoint": "https://voice.example.invalid:8443/v1/audio/speech"},
                   {"endpoint": "https://voice.example.invalid/v1/chat/completions"}, {"endpoint": "https://host:0/voice"},
                   {"model": ""}, {"voice": "a\tb"}, {"api_key": "no spaces"}, {"timeout": float("nan")},
                   {"enabled": 1}, {"max_requests": True}, {"max_requests": -1}):
            with self.subTest(kw=kw), self.assertRaisesRegex(ValueError, "^invalid_voice_config$"):
                self.backend(**kw)

    def test_ticket_only_sends_japanese_and_returns_canonical_wave(self):
        conn = Connection(Response(**{"Content-Length": str(len(WAV))}))
        obj = self.backend(max_requests=1)
        with patch("amadeus.web_cloud_tts.http.client.HTTPSConnection", return_value=conn) as factory:
            ticket = VoiceTicket(obj, prepare(INPUT + "｜你好。")).start()
            try:
                until = time.monotonic() + 4
                while time.monotonic() < until:
                    state = ticket.next(0)
                    if state["status"] != "waiting":
                        break
                    time.sleep(.01)
                self.assertEqual(state, {"status": "ready", "ja": INPUT, "zh": "你好。",
                                         "wav": base64.b64encode(WAV).decode("ascii")})
                ticket.ack(0)
                self.assertEqual(ticket.next(1), {"status": "done"})
            finally:
                ticket.stop()
        self.assertFalse(obj.available())
        self.assertTrue(conn.closed)
        self.assertEqual(factory.call_args.args, ("speech.example.invalid", 443))
        context = factory.call_args.kwargs["context"]
        self.assertTrue(context.check_hostname)
        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
        self.assertEqual(conn.posts, [("POST", "/v1/audio/speech",
                                      {"input": INPUT, "model": "test-tts", "voice": "test-voice",
                                       "response_format": "wav"},
                                      {"Content-Type": "application/json", "Accept": "audio/wav",
                                       "Authorization": "Bearer fake-test-only"})])

    def test_last_budgeted_clip_is_readable_but_a_second_segment_cannot_go_out(self):
        conn = Connection(Response())
        obj = self.backend(max_requests=1)
        with patch("amadeus.web_cloud_tts.http.client.HTTPSConnection", return_value=conn) as factory:
            ticket = VoiceTicket(obj, prepare("おはよう。ではまた。｜早上好。再见。")).start()
            try:
                until = time.monotonic() + 3
                while ticket.next(0)["status"] == "waiting" and time.monotonic() < until:
                    time.sleep(.01)
                self.assertEqual(ticket.next(0)["status"], "ready")
                ticket.ack(0)
                with self.assertRaisesRegex(ValueError, "^voice_unavailable$"):
                    while ticket.next(1)["status"] == "waiting" and time.monotonic() < until:
                        time.sleep(.01)
                self.assertEqual([p[2]["input"] for p in conn.posts], ["おはよう。"])
                self.assertEqual(factory.call_count, 1)
            finally:
                ticket.stop()

    def test_ticket_interruption_does_not_deliver_a_late_clip(self):
        reading = threading.Event()
        class Slow(Response):
            def read1(self, size):
                reading.set()
                conn.stopped.wait(2)
                return super().read1(size)
        conn = Connection(Slow())
        with patch("amadeus.web_cloud_tts.http.client.HTTPSConnection", return_value=conn):
            ticket = VoiceTicket(self.backend(), prepare(INPUT + "｜你好。")).start()
            try:
                self.assertTrue(reading.wait(2))
                ticket.stop()
                self.assertTrue(conn.stopped.wait(2))
                with self.assertRaisesRegex(ValueError, "^voice_cancelled$"):
                    ticket.next(0)
            finally:
                conn.stopped.set()
                ticket.stop()

    def test_bad_response_or_redirect_never_retried_or_returned(self):
        for res in (Response(b"fake-provider-secret", status=401), Response(status=429),
                    Response(status=302, Location="https://other.invalid"),
                    Response(**{"Content-Type": "application/json"}),
                    Response(**{"Content-Encoding": "gzip"}), Response(**{"Content-Length": "12000000"}),
                    Response(**{"Content-Length": "400"}), Response(**{"Transfer-Encoding": "chunked",
                                                                        "Content-Length": "100"}),
                    Response(b"x" * (MAX_WAV_BYTES + 1)),
                    Response(WAV[:22] + b"\x02" + WAV[23:]), Response(b"mp3!"), Response(b"")):
            obj, conn = self.backend(max_requests=1), Connection(res)
            with self.subTest(headers=res.headers, status=res.status), patch(
                    "amadeus.web_cloud_tts.http.client.HTTPSConnection", return_value=conn) as f:
                with self.assertRaisesRegex(ValueError, "^voice_failed$"):
                    obj.synthesize(INPUT, threading.Event())
                self.assertFalse(obj.available())
                with self.assertRaisesRegex(ValueError, "^voice_unavailable$"):
                    obj.synthesize(INPUT, threading.Event())
                self.assertEqual(f.call_count, 1)
                self.assertEqual(len(conn.posts), 1)
                self.assertTrue(conn.closed)
                if res.status != 200:
                    self.assertEqual(res.reads, 0)

    def test_invalid_input_and_pre_cancel_never_billed(self):
        obj = self.backend(max_requests=1)
        ev = threading.Event()
        with patch("amadeus.web_cloud_tts.http.client.HTTPSConnection") as f:
            for val in ("", "a" * 121, "日本語｜中文", "a\nb"):
                with self.subTest(val=val), self.assertRaisesRegex(ValueError, "^voice_failed$"):
                    obj.synthesize(val, ev)
            ev.set()
            with self.assertRaisesRegex(ValueError, "^voice_cancelled$"):
                obj.synthesize(INPUT, ev)
            self.assertTrue(obj.available())
            f.assert_not_called()

    def test_cancel_in_flight_shuts_down_only_its_request_no_busy_charge(self):
        reading = threading.Event()

        class Slow(Response):
            def read1(self, size):
                reading.set()
                conn.stopped.wait(3)
                return super().read1(size)

        obj, conn, ev = self.backend(), Connection(Slow()), threading.Event()
        seen = []
        def run():
            try:
                seen.append(obj.synthesize(INPUT, ev))
            except ValueError as exc:
                seen.append(str(exc))
        with patch("amadeus.web_cloud_tts.http.client.HTTPSConnection", return_value=conn):
            th = threading.Thread(target=run)
            th.start()
            try:
                self.assertTrue(reading.wait(2))
                with self.assertRaisesRegex(ValueError, "^voice_busy$"):
                    obj.synthesize(INPUT, threading.Event())
                ev.set()
                th.join(2)
                self.assertFalse(th.is_alive())
                self.assertEqual(seen, ["voice_cancelled"])
                self.assertTrue(conn.stopped.is_set())
            finally:
                ev.set()
                conn.stopped.set()
                th.join(3)
        until = time.monotonic() + 1
        while not conn.closed and time.monotonic() < until:
            time.sleep(.005)
        self.assertTrue(conn.closed)
        with patch("amadeus.web_cloud_tts.http.client.HTTPSConnection", return_value=Connection(Response())):
            self.assertEqual(obj.synthesize(INPUT, threading.Event()), WAV)
        self.assertFalse(obj.available())

    def _assert_timeout_boundary(self, stall_phase):
        # The deadline starts at admission, not when the OS trust store or TLS returns.
        # Advance the backend clock only after this worker reaches the intended boundary.
        entered, expire, release = threading.Event(), threading.Event(), threading.Event()
        connected, caller_done, worker_done = threading.Event(), threading.Event(), threading.Event()
        outcomes = []
        timeout = .3

        def stall():
            entered.set()
            if not release.wait(15):  # watchdog, not a simulated deadline
                raise RuntimeError("test did not release worker")

        class Trust:
            def load_default_certs(self):
                if stall_phase == "trust":
                    stall()

        class DelayedConnect(Connection):
            def connect(self):
                connected.set()
                if stall_phase == "connect":
                    stall()

        conn = DelayedConnect(Response())
        obj = self.backend(timeout=timeout)
        original_run = obj._run

        def worker(*args):
            try:
                return original_run(*args)
            finally:
                worker_done.set()

        def caller():
            try:
                outcomes.append(obj.synthesize(INPUT, threading.Event()))
            except ValueError as exc:
                outcomes.append(str(exc))
            finally:
                caller_done.set()

        # The wall-clock waits are test watchdogs only. An overloaded host does not change
        # which phase the simulated .3s deadline expires in. No real certificate store or I/O.
        with patch("amadeus.web_cloud_tts.monotonic", side_effect=lambda: timeout if expire.is_set() else 0.), patch(
                "amadeus.web_cloud_tts.ssl.SSLContext", return_value=Trust()), patch(
                "amadeus.web_cloud_tts.http.client.HTTPSConnection", return_value=conn) as factory, patch.object(
                obj, "_run", worker):
            th = threading.Thread(target=caller, daemon=True)
            th.start()
            try:
                self.assertTrue(entered.wait(5), f"did not reach {stall_phase}")
                self.assertFalse(caller_done.is_set())
                self.assertEqual(connected.is_set(), stall_phase == "connect")
                expire.set()  # exactly at the cutoff while trust loading / connect is blocked
                self.assertTrue(caller_done.wait(5))
                self.assertEqual(outcomes, ["voice_failed"])
                self.assertFalse(worker_done.is_set())
                self.assertTrue(obj._slot.locked())
                with self.assertRaisesRegex(ValueError, "^voice_busy$"):
                    obj.synthesize(INPUT, threading.Event())
                self.assertFalse(conn.posts)
            finally:
                expire.set()
                release.set()
                th.join(5)
                self.assertTrue(worker_done.wait(5), "worker did not finish cleanup")
            self.assertEqual(connected.is_set(), stall_phase == "connect")
            if factory.called:
                self.assertTrue(conn.closed)
            self.assertEqual(conn.posts, [])
            # The busy attempt was not charged, and the slot was freed only after cleanup.
            next_conn = Connection(Response())
            factory.return_value = next_conn
            self.assertEqual(obj.synthesize(INPUT, threading.Event()), WAV)
            self.assertEqual(len(next_conn.posts), 1)
            self.assertFalse(obj.available())

    def test_timeout_during_connect_does_not_send_late_or_unlock_until_cleanup(self):
        self._assert_timeout_boundary("connect")

    def test_timeout_during_trust_loading_never_connects_or_sends(self):
        self._assert_timeout_boundary("trust")

    def test_provider_transport_errors_sanitized_and_no_implicit_next_provider(self):
        class Failing(Connection):
            def request(self, *args, **kw):
                raise OSError("provider detail fake-test-only " + INPUT)
        conn = Failing(Response())
        with patch("amadeus.web_cloud_tts.http.client.HTTPSConnection", return_value=conn) as f:
            with self.assertRaisesRegex(ValueError, "^voice_failed$") as caught:
                self.backend().synthesize(INPUT, threading.Event())
            self.assertIsNone(caught.exception.__context__)
            self.assertEqual(f.call_count, 1)
            self.assertTrue(conn.closed)


if __name__ == "__main__":
    unittest.main()

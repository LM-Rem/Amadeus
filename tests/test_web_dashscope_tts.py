"""DashScope provider rehearsal with synthetic SSE only; no credentials or services."""
import base64
import contextlib
import io
import json
import ssl
import threading
import time
import unittest
from unittest.mock import patch

from amadeus.web_dashscope_tts import DashScopeTTSBackend, MODEL, _MAX_PCM, main
from amadeus.web_voice import VoiceTicket, _wav, prepare

JA = "よく見えます。"
PCM = b"\x09\x00" * 80
ENV = {"AMADEUS_TTS_ENABLED": "1", "AMADEUS_TTS_WORKSPACE": "ws-local-fixture",
       "AMADEUS_TTS_MAX_REQUESTS": "1", "AMADEUS_TTS_MODEL": MODEL, "AMADEUS_TTS_VOICE": "Maia",
       "AMADEUS_TTS_API_KEY": "synthetic-never-valid"}
PATCH = "amadeus.web_cloud_tts.http.client.HTTPSConnection"


def frame(data, *, reason=None, url=""):
    obj = {"output": {"finish_reason": reason, "audio": {"data": data, "url": url}}}
    return b"event:result\r\ndata:" + json.dumps(obj).encode() + b"\r\n\r\n"


def audio(data):
    return frame(base64.b64encode(data).decode())


# Even an unusable final URL must not cause a second request. Only in-band PCM.
END = frame("", reason="stop", url="http://must-not-fetch.invalid/audio.wav?fixture=private")
VALID = b": connected\r\n\r\n" + audio(PCM[:31]) + audio(PCM[31:]) + END


def sdk_sentence_stream(pcm=PCM, *, event=b"result"):
    """Durable replay of SDK 81f0f8d test_http_stream_yields_chunks...; synthetic PCM only."""
    def pack(obj):
        return b"event: " + event + b"\nstatus: 200 \t\ndata: " + json.dumps(obj).encode() + b"\n\n"
    return (pack({"output": {"type": "sentence-begin", "sentence": {"id": 1}}})
            + pack({"output": {"type": "sentence-synthesis", "audio": {"data": base64.b64encode(pcm).decode()}}})
            + pack({"output": {"finish_reason": "stop", "audio": {"url": "https://no-fetch.invalid/private"}},
                    "usage": {"characters": 2}}))


class Reply(io.BytesIO):
    def __init__(self, body=VALID, *, status=200, mime="text/event-stream; charset=UTF-8"):
        super().__init__(body)
        self.status = status
        self.headers = {"Content-Type": mime, "Content-Length": str(len(body))}

    def getheader(self, name, default=None):
        return self.headers.get(name, default)


class Conn:
    def __init__(self, res=None):
        self.res = res or Reply()
        self.sock = self
        self.posts = []
        self.shutdown_called = threading.Event()

    def set_debuglevel(self, level):
        assert level == 0

    def connect(self):
        pass

    def request(self, method, path, body, headers):
        self.posts.append((method, path, json.loads(body), headers))

    def getresponse(self):
        return self.res

    def close(self):
        pass

    def shutdown(self, how):
        self.shutdown_called.set()


class DashScopeTTSTest(unittest.TestCase):
    def test_config_fails_closed_without_network(self):
        with patch(PATCH) as dial:
            for key in ENV:
                with self.subTest(key=key), self.assertRaisesRegex(ValueError, "^invalid_voice_config$"):
                    DashScopeTTSBackend.from_env({k: v for k, v in ENV.items() if k != key})
            for key, value in (("AMADEUS_TTS_WORKSPACE", "x.other"), ("AMADEUS_TTS_WORKSPACE", "x/y"),
                               ("AMADEUS_TTS_WORKSPACE", "-leading"), ("AMADEUS_TTS_WORKSPACE", "友"),
                               ("AMADEUS_TTS_ENDPOINT", "https://example.invalid/audio/speech"),
                               ("AMADEUS_TTS_MODEL", "/some/private/weights"), ("AMADEUS_TTS_VOICE", "vc-local"),
                               ("AMADEUS_TTS_ENABLED", "0"), ("AMADEUS_TTS_MAX_REQUESTS", "0"),
                               ("AMADEUS_TTS_MAX_REQUESTS", "101")):
                with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, "^invalid_voice_config$"):
                    DashScopeTTSBackend.from_env({**ENV, key: value})
            self.assertTrue(DashScopeTTSBackend.from_env(ENV).available())
            dial.assert_not_called()

    def test_request_and_playback_ticket(self):
        conn = Conn()
        obj = DashScopeTTSBackend.from_env(ENV)
        with patch(PATCH, return_value=conn) as dial:
            ticket = VoiceTicket(obj, prepare(JA + "｜看得清楚。")).start()
            try:
                until = time.monotonic() + 3
                while ticket.next(0)["status"] == "waiting" and time.monotonic() < until:
                    time.sleep(.01)
                ready = ticket.next(0)
                self.assertEqual(ready["status"], "ready")
                self.assertNotIn("must-not-fetch", str(ready))
                self.assertIn(base64.b64encode(_wav(24000, PCM)).decode(), str(ready))
                ticket.ack(0)
                with self.assertRaisesRegex(ValueError, "^voice_unavailable$"):
                    obj.synthesize(JA, threading.Event())
            finally:
                ticket.stop()
            self.assertEqual(dial.call_count, 1)
            self.assertEqual(dial.call_args.args, ("ws-local-fixture.cn-beijing.maas.aliyuncs.com", 443))
            self.assertEqual(dial.call_args.kwargs["context"].verify_mode, ssl.CERT_REQUIRED)
            self.assertTrue(dial.call_args.kwargs["context"].check_hostname)
            self.assertEqual(len(conn.posts), 1)
            method, path, body, headers = conn.posts[0]
            self.assertEqual((method, path), ("POST", "/api/v1/services/aigc/multimodal-generation/generation"))
            self.assertEqual(body, {"model": MODEL, "input": {"text": JA, "voice": "Maia", "language_type": "Japanese"}})
            self.assertEqual(headers["Accept"], "text/event-stream")
            self.assertEqual(headers["X-DashScope-SSE"], "enable")

    def test_without_complete_in_band_audio_fails_and_does_not_fetch_or_retry(self):
        for ix, res in enumerate((Reply(END), Reply(audio(PCM)), Reply(audio(b"x") + END),
                                  Reply(frame("not/base64!") + END), Reply(audio(PCM) + END + audio(PCM)),
                                  Reply(audio(PCM) + END[:-7]), Reply(audio(PCM) + frame("", reason="length")),
                                  Reply(b"event:error\ndata: {}\n\n"), Reply(audio(b"x"*(_MAX_PCM+2)) + END),
                                  Reply(b"\n" * 9000 + VALID), Reply(VALID, mime="application/json"),
                                  Reply(status=302), Reply(status=429))):
            conn = Conn(res)
            with self.subTest(case=ix), patch(PATCH, return_value=conn) as dial:
                obj = DashScopeTTSBackend.from_env(ENV)
                with self.assertRaisesRegex(ValueError, "^voice_failed$"):
                    obj.synthesize(JA, threading.Event())
                self.assertFalse(obj.available())
                self.assertEqual(dial.call_count, 1)
                self.assertEqual(len(conn.posts), 1)

    def test_official_sdk_wire_forms_and_complete_eof(self):
        # Phase-one evidence: the frozen runtime rejected each of status, omitted reason
        # and complete terminal JSON at EOF. Never require retrieving an OSS URL.
        payload = json.dumps({"output": {"audio": {"data": base64.b64encode(PCM).decode()}}}).encode()
        first = b"event:result\nstatus:200\n:HTTP_STATUS/200\ndata:" + payload + b"\n\n"
        end = b'event:result\nstatus:200\ndata:{"output":{"finish_reason":"stop","audio":{}}}'
        for sep in (b"\n", b"\r\n", b"\r"):
            wire = b"\xef\xbb\xbf" + (first + end).replace(b"\n", sep)
            with self.subTest(sep=sep), patch(PATCH, return_value=Conn(Reply(wire))) as dial:
                obj = DashScopeTTSBackend.from_env(ENV)
                self.assertEqual(obj.synthesize(JA, threading.Event()), _wav(24000, PCM))
                self.assertEqual(dial.call_count, 1)

    def test_diagnostics_are_explicit_per_request_known_scalars_only(self):
        from amadeus.web_dashscope_tts import DIAGNOSTIC_CODES

        marker = "private-audio-url-user-message-and-credential-must-not-escape"
        def asjson(**values):
            return json.dumps({"message": marker, "request_id": marker, "url": marker, **values}).encode()
        errors = [
            (Reply(asjson(code="Arrearage"), mime="application/json", status=400), 400, "Arrearage"),
            (Reply(asjson(error={"code": "access_denied"}), mime="application/json", status=403), 403, "access_denied"),
            (Reply(asjson(code=marker), mime="application/json", status=401), 401, "LOCAL_HTTP_ERROR"),
            (Reply(asjson(code="Arrearage", pad="A"*5000), mime="application/json", status=403), 403, "LOCAL_HTTP_ERROR"),
            (Reply(asjson(code=marker), mime="application/json"), 200, "LOCAL_MEDIA_TYPE"),
            (Reply(asjson(code="Arrearage"), mime="application/json", status=302), 302, "LOCAL_HTTP_ERROR"),
            (Reply(b"event:error\nstatus:429\ndata:" + asjson(code="Throttling") + b"\n\n"), 200, "Throttling"),
            (Reply(b"event:error\nstatus:429\ndata:" + asjson(code=marker) + b"\n\n"), 200, "LOCAL_PROVIDER_ERROR"),
            (Reply(b"status:403\n" + VALID.partition(b"\r\n\r\n")[2]), 200, "LOCAL_PROVIDER_ERROR"),
            (Reply(b"status:200\nstatus:403\n"+audio(PCM)+END), 200, "LOCAL_SSE_STATUS"),
            (Reply(audio(PCM)+END[:-7]), 200, "LOCAL_SSE_JSON"),
            (Reply(audio(PCM)+END+b"da"), 200, "LOCAL_SSE_AFTER_STOP"),
            (Reply(audio(PCM)), 200, "LOCAL_SSE_INCOMPLETE"),
            (Reply(END), 200, "LOCAL_AUDIO"),
            (Reply(status=599), None, "LOCAL_HTTP_ERROR"),
        ]
        for ix, (res, status, code) in enumerate(errors):
            with self.subTest(ix=ix), patch(PATCH, return_value=Conn(res)) as dial:
                obj = DashScopeTTSBackend(workspace="llm-synthetic", model=MODEL, voice="Maia",
                                          api_key="synthetic-only", enabled=True, max_requests=1, diagnostics=True)
                with self.assertRaisesRegex(ValueError, "^voice_failed$") as c:
                    obj.synthesize(JA, threading.Event())
                exc = c.exception
                self.assertEqual(vars(exc), {"http_status": status, "code": code})
                self.assertIn(code, DIAGNOSTIC_CODES)
                self.assertIsNone(exc.__context__)
                self.assertNotIn(marker, repr((exc, vars(exc))))
                self.assertFalse(obj.available())
                self.assertEqual(dial.call_count, 1)

        with patch(PATCH, return_value=Conn(Reply(b"event:error\ndata:"+asjson(code="Arrearage")+b"\n\n"))):
            with self.assertRaisesRegex(ValueError, "^voice_failed$") as c:
                DashScopeTTSBackend.from_env(ENV).synthesize(JA, threading.Event())
            self.assertEqual(vars(c.exception), {})

    def test_official_sentence_metadata_ticket_and_sdk_orthogonal_final(self):
        from amadeus.web_dashscope_tts import _sse_wav
        for tag in (b"message", b"result", b"task-generated", b"untrusted-fixture-value"):
            # Official SDK does not infer a success payload from the event name.
            self.assertEqual(_sse_wav(sdk_sentence_stream(event=tag)), _wav(24000, PCM))
        final_audio = (b'data: {"usage":{}}\n\n'
                       b'data: {"output":{"audio":{"data":"AQACAA=="},"finish_reason":"stop"}}')
        self.assertEqual(_sse_wav(final_audio), _wav(24000, b"\x01\x00\x02\x00"))
        self.assertEqual(_sse_wav(final_audio[:final_audio.index(b"data:", 5)] + audio(PCM)
                                  + b'data:{"output":{"finish_reason":"stop"}}\n\n'), _wav(24000, PCM))
        for bad in (b'event:error\ndata: {"output":{"type":"sentence-begin"}}\n\n',
                    b'event:task-failed\ndata: {"output":{"type":"sentence-begin"}}\n\n'):
            with self.assertRaisesRegex(ValueError, "^voice_failed$"):
                _sse_wav(bad + audio(PCM) + END)

    def test_fixed_shape_categories_do_not_echo_untrusted_fields_or_values(self):
        from amadeus.web_dashscope_tts import DashScopeTTSBackend, SHAPE_CODES
        taint = "sensitive-opaque-synthetic-marker"
        def packet(value):
            return b"event:" + taint.encode() + b"\ndata:" + json.dumps(value).encode() + b"\n\n"
        matrix = {
            "LOCAL_SSE_ENVELOPE": packet({taint: taint}),
            "LOCAL_SSE_OUTPUT_TYPE": packet({"output": taint}),
            "LOCAL_SSE_AUDIO_TYPE": packet({"output": {"audio": taint}}),
            "LOCAL_SSE_DATA_TYPE": packet({"output": {"audio": {"data": {taint: taint}}}}),
            "LOCAL_SSE_EMPTY_CHUNK": packet({"output": {"type": "sentence-synthesis", "audio": {"data": ""}}}),
            "LOCAL_SSE_FINISH_REASON": packet({"output": {"finish_reason": taint}}),
            "LOCAL_SSE_JSON": b"data:" + taint.encode() + b"\n\n",
            "LOCAL_SSE_DONE_MARKER": b"data: [DONE]\n\n",
            "LOCAL_SSE_STATUS": b"status:" + taint.encode() + b"\n\n",
            "LOCAL_SSE_EVENT_CONFLICT": b"event:" + taint.encode() + b"\nevent:result\n\n",
            "LOCAL_SSE_AFTER_STOP": audio(PCM) + END + packet({taint: taint}),
            "LOCAL_SSE_LIMIT": b"\n" * 8193,
        }
        self.assertEqual(set(matrix), SHAPE_CODES)
        for expected, wire in matrix.items():
            conn = Conn(Reply(wire))
            with self.subTest(category=expected), patch(PATCH, return_value=conn) as dial:
                obj = DashScopeTTSBackend(workspace="llm-synthetic", model=MODEL, voice="Maia",
                                          api_key="synthetic-only", enabled=True, max_requests=1, diagnostics=True)
                with self.assertRaisesRegex(ValueError, "^voice_failed$") as c:
                    obj.synthesize(JA, threading.Event())
                self.assertEqual(vars(c.exception), {"http_status": 200, "code": expected})
                self.assertNotIn(taint, repr((vars(c.exception), c.exception)))
                self.assertEqual((dial.call_count, len(conn.posts)), (1, 1))

    def test_prestop_is_free_and_inflight_interruption_discards_audio(self):
        class Slow(Reply):
            def read1(self, n):
                entered.set()
                conn.shutdown_called.wait(2)
                return super().read1(n)
        entered = threading.Event()
        conn = Conn(Slow())
        obj = DashScopeTTSBackend.from_env(ENV)
        with patch(PATCH, return_value=conn) as dial:
            stopped = threading.Event()
            stopped.set()
            with self.assertRaisesRegex(ValueError, "^voice_cancelled$"):
                obj.synthesize(JA, stopped)
            dial.assert_not_called()
            ticket = VoiceTicket(obj, prepare(JA + "｜看得清楚。")).start()
            try:
                self.assertTrue(entered.wait(2))
                ticket.stop()
                self.assertTrue(conn.shutdown_called.wait(2))
                with self.assertRaisesRegex(ValueError, "^voice_cancelled$"):
                    ticket.next(0)
                self.assertFalse(obj.available())
            finally:
                conn.shutdown_called.set()
                ticket.stop()


    def test_actual_loopback_https_and_sse_to_wav(self):
        import http.client
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from tests.test_web_private_tls import make_test_pair, _openssl_bin

        try:
            exe = _openssl_bin()
        except FileNotFoundError:
            self.skipTest("existing OpenSSL required for disposable TLS fixture")
        with TemporaryDirectory(prefix="amadeus-tts52-") as tmp:
            server, _ = make_test_pair(Path(tmp), exe)
            trusted = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            trusted.load_verify_locations(cafile=server["ca"])
            untrusted = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            tls.load_cert_chain(server["cert"], server["key"])
            posted = []
            class Handler(BaseHTTPRequestHandler):
                def log_message(self, *args):
                    pass

                def do_POST(self):
                    posted.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Transfer-Encoding", "chunked")
                    self.end_headers()
                    wire = sdk_sentence_stream()
                    for chunk in (wire[:25], wire[25:49], wire[49:]):
                        self.wfile.write(("%x\r\n" % len(chunk)).encode() + chunk + b"\r\n")
                    self.wfile.write(b"0\r\n\r\n")

            with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as site:
                site.socket = tls.wrap_socket(site.socket, server_side=True)
                worker = threading.Thread(target=site.serve_forever, daemon=True)
                worker.start()
                real_conn = http.client.HTTPSConnection

                def local(trust):
                    def factory(host, port, *, timeout, context):
                        self.assertEqual(host, "ws-local-fixture.cn-beijing.maas.aliyuncs.com")
                        self.assertEqual(port, 443)
                        self.assertEqual(context.verify_mode, ssl.CERT_REQUIRED)
                        self.assertTrue(context.check_hostname)
                        self.assertIsNone(context.keylog_filename)
                        return real_conn("127.0.0.1", site.server_port, timeout=timeout, context=trust)
                    # Patch only the module reference, not http.client globals used by super().
                    from types import SimpleNamespace
                    return patch("amadeus.web_cloud_tts.http", SimpleNamespace(
                        client=SimpleNamespace(HTTPSConnection=factory)))
                try:
                    with local(untrusted), self.assertRaisesRegex(ValueError, "^voice_failed$"):
                        DashScopeTTSBackend.from_env(ENV).synthesize(JA, threading.Event())
                    self.assertEqual(posted, [])
                    with local(trusted):
                        wav = DashScopeTTSBackend.from_env(ENV).synthesize(JA, threading.Event())
                    self.assertEqual(wav, _wav(24000, PCM))
                    self.assertEqual([x["input"]["text"] for x in posted], [JA])
                finally:
                    site.shutdown()
                    worker.join(2)

    def test_preflight_entry_never_reads_keys_or_uses_network(self):
        with patch("amadeus.web_dashscope_tts.os.environ", {}), patch(PATCH) as dial:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                main(["--workspace", "ws-fixture", "--voice", "Vivian", "--billable-characters", "50000"])
            profile = json.loads(out.getvalue())
            self.assertEqual(float(profile["estimatedListPriceCNY"]), 4)
            self.assertFalse(profile["liveVerified"])
            self.assertEqual(profile["requestsSent"], 0)
            dial.assert_not_called()

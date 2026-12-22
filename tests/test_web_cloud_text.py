"""Opt-in cloud text protocol. No DNS, public service, user data or paid calls."""
from contextlib import contextmanager
from io import BytesIO
import ssl
import json
from threading import Event, Thread
import time
import unittest
from unittest.mock import Mock, patch

from amadeus.web_cloud_text import CloudTextBackend
from amadeus.web_compute import ComputeHub, ComputeWorker


MODEL = "synthetic/text"
TOKEN = "SYNTHETIC-KEY-not-real"
HOST = "fixture.example.invalid"
PATH = "/compatible-mode/v1/chat/completions"
CFG = dict(endpoint="https://" + HOST + PATH, model=MODEL, api_key=TOKEN,
           enabled=True, max_requests=1)


def packet(content="我收到了合成测试消息。", **fields):
    doc = {"model": MODEL, "choices": [{"finish_reason": "stop",
                                       "message": {"role": "assistant", "content": content}}]}
    return json.dumps({**doc, **fields}, ensure_ascii=False).encode()


class Reply(BytesIO):
    def __init__(self, data, status=200, **headers):
        super().__init__(data)
        self.status = status
        self.headers = {"Content-Type": "application/json; charset=utf-8", **headers}
        self.reads = 0

    def getheader(self, key):
        return self.headers.get(key)

    def read1(self, n):
        self.reads += 1
        return super().read(n)


@contextmanager
def wire(response):
    with patch("amadeus.web_cloud_text.HTTPSConnection") as factory, patch(
            "amadeus.web_cloud_text._open_response", return_value=response):
        conn = factory.return_value
        yield conn, factory


def until(test, limit=2):
    end = time.monotonic() + limit
    while time.monotonic() < end:
        result = test()
        if result:
            return result
        time.sleep(.005)
    raise AssertionError("test deadline")


class TestCloudText(unittest.TestCase):
    def setUp(self):
        # All tests patch the TLS connection or inject a local callable.
        self.dns = patch("socket.getaddrinfo", side_effect=AssertionError("unexpected DNS")).start()
        self.addCleanup(patch.stopall)
        self.addCleanup(self.dns.assert_not_called)

    def test_missing_opt_in_and_finite_budget(self):
        for args in ({k: v for k, v in CFG.items() if k != "enabled"},
                     {k: v for k, v in CFG.items() if k != "max_requests"}):
            with self.assertRaises(ValueError):
                CloudTextBackend(**args)
        for name, value in (("enabled", 1), ("max_requests", True), ("max_requests", 1001),
                            ("timeout", float("inf")), ("timeout", 90), ("max_tokens", 513),
                            ("api_key", ""), ("api_key", TOKEN + "\n"),
                            ("model", "bad model"), ("voice", 1)):
            with self.subTest(name=name), self.assertRaises(ValueError):
                CloudTextBackend(**{**CFG, name: value})

    def test_rejects_ambiguous_endpoints(self):
        for endpoint in ("http://fixture.example" + PATH, "https://1.2.3.4" + PATH,
                         "https://x.localhost" + PATH, "https://x.internal" + PATH,
                         "https://me:pass@fixture.example" + PATH, "https://fixture.example:8443" + PATH,
                         "https://fixture.example" + PATH + "?", "https://fixture.example" + PATH + "#",
                         "https://fixture.example//chat/completions", "https://fixture.example/\nchat/completions",
                         "https://fixture.example/%2e/chat/completions", "https://fixture.example/../chat/completions",
                         "https://fixture.example/v1/models"):
            with self.subTest(endpoint=endpoint), self.assertRaisesRegex(ValueError, "^invalid_cloud_text_config$"):
                CloudTextBackend(**{**CFG, "endpoint": endpoint})

    def test_operator_route_no_probe_and_single_capped_call(self):
        with wire(Reply(packet())) as (conn, factory):
            engine = CloudTextBackend(**CFG, max_tokens=64)
            self.assertNotIn(TOKEN, repr(engine))
            self.assertEqual(engine.models(), [MODEL])
            factory.assert_not_called()
            self.assertEqual(engine.generate(MODEL, "合成问题。", Event()), "我收到了合成测试消息。")
            self.assertEqual(factory.call_args.args, (HOST, 443))
            ctx = factory.call_args.kwargs["context"]
            self.assertTrue(ctx.check_hostname)
            self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
            self.assertIsNone(ctx.keylog_filename)
            method, route, data, headers = conn.request.call_args.args
            self.assertEqual((method, route, headers["Authorization"]), ("POST", PATH, "Bearer " + TOKEN))
            payload = json.loads(data)
            self.assertEqual(set(payload), {"model", "messages", "stream", "max_tokens", "n"})
            self.assertEqual((payload["model"], payload["stream"], payload["max_tokens"], payload["n"]),
                             (MODEL, False, 64, 1))
            self.assertEqual([m["role"] for m in payload["messages"]], ["system", "user"])
            self.assertEqual(payload["messages"][1]["content"], "合成问题。")
            self.assertNotIn(TOKEN.encode(), data)
            with self.assertRaisesRegex(ValueError, "^generation_failed$"):
                engine.generate(MODEL, "不应再发。", Event())
            self.assertEqual(conn.request.call_count, 1)
            conn.close.assert_called_once()

    def test_bad_inputs_never_make_attempt(self):
        send = Mock(return_value=packet())
        engine = CloudTextBackend(**CFG, transport=send)
        for model, prompt in (("not-selected", "题"), (MODEL, "  "), (MODEL, "题" * 2001),
                              (MODEL, "bad\x00")):
            with self.assertRaises(ValueError):
                engine.generate(model, prompt, Event())
        cancel = Event()
        cancel.set()
        with self.assertRaisesRegex(ValueError, "^cancelled$"):
            engine.generate(MODEL, "题", cancel)
        send.assert_not_called()
        self.assertTrue(engine.generate(MODEL, "合法问题", Event()))
        send.assert_called_once()

    def test_http_rejects_no_retry_or_error_body(self):
        for resp in (Reply(TOKEN.encode(), 302, Location="https://other.example"),
                     Reply(TOKEN.encode(), 401), Reply(TOKEN.encode(), 429),
                     Reply(packet(), **{"Content-Encoding": "gzip"}),
                     Reply(packet(), **{"Content-Type": "text/html"}),
                     Reply(packet(), **{"Transfer-Encoding": "chunked", "Content-Length": "120"}),
                     Reply(b"", **{"Content-Length": "66000"})):
            with wire(resp) as (conn, _):
                engine = CloudTextBackend(**CFG)
                with self.assertRaisesRegex(ValueError, "^generation_failed$"):
                    engine.generate(MODEL, "合成问题", Event())
                self.assertEqual((resp.reads, conn.request.call_count), (0, 1))
                conn.close.assert_called_once()

    def test_body_limits_malformed_or_incomplete_dropped(self):
        for resp in (Reply(b"x" * 65537), Reply(packet(), **{"Content-Length": str(len(packet()) + 1)}),
                     Reply(b"\xff"), Reply(b"{"), Reply(packet("字" * 2001))):
            with wire(resp) as (conn, _):
                engine = CloudTextBackend(**CFG)
                with self.assertRaisesRegex(ValueError, "^generation_failed$"):
                    engine.generate(MODEL, "合成问题", Event())
                self.assertEqual(conn.request.call_count, 1)

    def test_bad_reply_or_secrets_never_returned(self):
        good_choice = {"finish_reason": "stop", "message": {"role": "assistant", "content": "合成结果"}}
        bad = (packet(TOKEN), packet(" "), packet(error={"message": TOKEN}), packet(model="other"),
               packet(choices=[]), packet(choices=[good_choice] * 2),
               packet(choices=[{**good_choice, "finish_reason": "length"}]))
        for name, val in (("role", "system"), ("tool_calls", ["x"]), ("function_call", {"name": "x"}),
                          ("refusal", TOKEN), ("content", [{"type": "text"}])):
            bad += (packet(choices=[{**good_choice, "message": {**good_choice["message"], name: val}}]),)
        for raw in bad:
            with self.assertRaisesRegex(ValueError, "^generation_failed$"):
                CloudTextBackend(**CFG, transport=lambda *a: raw).generate(MODEL, "合成问题", Event())
        engine = CloudTextBackend(**CFG, transport=Mock(side_effect=OSError(TOKEN)))
        with self.assertRaisesRegex(ValueError, "^generation_failed$") as result:
            engine.generate(MODEL, "合成问题", Event())
        self.assertIsNone(result.exception.__context__)

    def test_voice_contract_and_no_automatic_second_request(self):
        ja, zh = "紙の舟を作りました。", "我做了一只纸船。"
        send = Mock(return_value=packet(json.dumps({"ja": ja, "zh": zh})))
        e = CloudTextBackend(**CFG, voice=True, transport=send)
        self.assertEqual(e.generate(MODEL, "合成问题", Event()), ja + "｜" + zh)
        self.assertEqual(json.loads(send.call_args.args[2])["response_format"], {"type": "json_object"})
        send = Mock(return_value=packet("没有双语。"))
        with self.assertRaisesRegex(ValueError, "^generation_failed$"):
            CloudTextBackend(**CFG, voice=True, transport=send).generate(MODEL, "合成问题", Event())
        send.assert_called_once()

    def test_late_dns_cannot_send_or_spawn_unbounded_attempts(self):
        for mode in ("cancel", "timeout"):
            with self.subTest(mode=mode):
                started, allow, cancel, expire = Event(), Event(), Event(), Event()
                # Scope the clock to the adapter. threading.Event and the outer
                # deadlock watchdog retain real time. The deadline starts before
                # OS trust-store setup, which can take longer than 150ms on Windows.
                clock = Mock()
                clock.monotonic.side_effect = lambda: 101. if expire.is_set() else 100.
                with patch("amadeus.web_cloud_text.time", clock), wire(Reply(packet())) as (conn, _):
                    def resolve():
                        started.set()
                        allow.wait()  # Released unconditionally by finally, never by elapsed time.
                    conn.connect.side_effect = resolve
                    e = CloudTextBackend(**{**CFG, "max_requests": 2}, timeout=.15)
                    errors = []
                    def run():
                        try:
                            e.generate(MODEL, "合成问题", cancel)
                        except ValueError as exc:
                            errors.append(str(exc))
                    t = Thread(target=run)
                    t.start()
                    try:
                        self.assertTrue(started.wait(10), "never reached blocked synthetic connect")
                        (cancel if mode == "cancel" else expire).set()
                        t.join(10)
                        self.assertFalse(t.is_alive())
                        self.assertEqual(errors, ["timeout" if mode == "timeout" else "cancelled"])
                        with self.assertRaisesRegex(ValueError, "^worker_busy$"):
                            e.generate(MODEL, "不应并发", Event())
                    finally:
                        cancel.set()
                        allow.set()
                        t.join(10)
                    until(lambda: conn.close.called, limit=10)
                    conn.request.assert_not_called()

    def test_deadline_before_connect_never_enters_synthetic_transport(self):
        # A cold OS trust store or a delayed worker can legitimately use the
        # deadline before connect. This is a different, valid outcome: do not
        # expect the connect barrier in that branch or create any second worker.
        setup, resume, expire, worker_done = Event(), Event(), Event(), Event()
        clock = Mock()
        clock.monotonic.side_effect = lambda: 101. if expire.is_set() else 100.
        errors = []
        class ObservedWorker(Thread):
            def run(self):
                try:
                    super().run()
                finally:
                    worker_done.set()
        def load(*unused):
            setup.set()
            resume.wait()
        with patch("amadeus.web_cloud_text.time", clock), patch("amadeus.web_cloud_text.Thread", ObservedWorker), patch.object(
                ssl.SSLContext, "load_default_certs", load), wire(Reply(packet())) as (conn, factory):
            e = CloudTextBackend(**{**CFG, "max_requests": 2}, timeout=.15)
            def call():
                try:
                    e.generate(MODEL, "仅本机测试", Event())
                except ValueError as exc:
                    errors.append(str(exc))
            caller = Thread(target=call)
            caller.start()
            try:
                self.assertTrue(setup.wait(10))
                expire.set()
                caller.join(10)
                self.assertFalse(caller.is_alive())
                self.assertEqual(errors, ["timeout"])
                with self.assertRaisesRegex(ValueError, "^worker_busy$"):
                    e.generate(MODEL, "不应新起线程", Event())
            finally:
                expire.set()
                resume.set()
                caller.join(10)
                self.assertTrue(worker_done.wait(10))
            factory.assert_not_called()
            conn.connect.assert_not_called()
            conn.request.assert_not_called()

    def test_hub_worker_last_budget_finishes_and_new_request_never_sent(self):
        send = Mock(return_value=packet())
        e = CloudTextBackend(**CFG, transport=send)
        hub = ComputeHub([MODEL])
        worker = ComputeWorker(e, hub.exchange, [MODEL], interval=.01).start()
        try:
            until(lambda: hub.catalog() == [MODEL])
            hit = hub.submit(MODEL, "合成问题")
            until(lambda: hub.status(hit)["status"] == "done")
            self.assertEqual(hub.status(hit)["result"], "我收到了合成测试消息。")
            second = hub.submit(MODEL, "预算不足")
            until(lambda: hub.status(second)["status"] == "failed")
            self.assertEqual(hub.status(second)["error"], "generation_failed")
            self.assertEqual(send.call_count, 1)
        finally:
            worker.stop()



class TestCloudTextLoopback(unittest.TestCase):
    def test_real_tls_fixture_trust_and_local_cancellation(self):
        import http.client
        from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from tests.test_web_private_tls import make_test_pair, _openssl_bin

        try:
            exe = _openssl_bin()
        except FileNotFoundError:
            self.skipTest("existing OpenSSL required for disposable TLS fixture")
        with TemporaryDirectory(prefix="amadeus-cloud-text-fixture-") as tmp:
            server, _ = make_test_pair(Path(tmp), exe)
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            ctx.load_verify_locations(cafile=server["ca"])
            untrusted = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            srv = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            srv.load_cert_chain(server["cert"], server["key"])
            waiting, release, seen = Event(), Event(), []
            class Handler(BaseHTTPRequestHandler):
                def log_message(self, *a):
                    pass

                def do_POST(self):
                    seen.append(self.path)
                    body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                    if body["messages"][1]["content"] == "合成慢回复":
                        waiting.set()
                        release.wait(2)
                        return  # No late output; caller has cancelled.
                    out = packet("合成正文。")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(out)))
                    self.end_headers()
                    self.wfile.write(out)
            with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as app:
                app.socket = srv.wrap_socket(app.socket, server_side=True)
                server_thread = Thread(target=app.serve_forever, daemon=True)
                server_thread.start()
                def fixture(trust):
                    # Replace only dial destination and test CA; real HTTPSConnection,
                    # socket, http parsing, shutdown and hostname verification remain.
                    def connect(host, port, *, timeout, context):
                        self.assertEqual((host, port), (HOST, 443))
                        self.assertTrue(context.check_hostname)
                        return http.client.HTTPSConnection("127.0.0.1", app.server_port,
                                                           timeout=timeout, context=trust)
                    return patch("amadeus.web_cloud_text.HTTPSConnection", side_effect=connect)
                try:
                    with fixture(untrusted), self.assertRaisesRegex(ValueError, "^generation_failed$"):
                        CloudTextBackend(**CFG).generate(MODEL, "不信任证书", Event())
                    self.assertEqual(seen, [])
                    with fixture(ctx):
                        backend = CloudTextBackend(**{**CFG, "max_requests": 2}, timeout=4.)
                        self.assertEqual(backend.generate(MODEL, "合成简短问题", Event()), "合成正文。")
                        errors, stop = [], Event()
                        def async_generate():
                            try:
                                backend.generate(MODEL, "合成慢回复", stop)
                            except ValueError as exc:
                                errors.append(str(exc))
                        task = Thread(target=async_generate, daemon=True)
                        task.start()
                        self.assertTrue(waiting.wait(2))
                        stop.set()
                        task.join(1)
                        self.assertEqual(errors, ["cancelled"])
                        # The actual socket is interrupted, not just the caller.
                        until(lambda: not backend._slot.locked(), limit=1)
                        self.assertEqual(seen, [PATH, PATH])
                finally:
                    release.set()
                    app.shutdown()
                    server_thread.join(2)


if __name__ == "__main__":
    unittest.main()

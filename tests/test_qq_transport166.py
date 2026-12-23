"""QQ C2C wire-shape tests: only synthetic frames and in-process HTTP/socket fakes."""
import unittest
from unittest.mock import patch

from amadeus.qq_transport import QQGateway, QQTransport, _Closed


def incoming(mid="m1", *, owner="owner", text="hi", seq=2):
    return {"op": 0, "t": "C2C_MESSAGE_CREATE", "s": seq, "d": {
        "author": {"user_openid": owner}, "id": mid, "content": text,
        "timestamp": "2026-12-23T17:00:00+08:00"}}


def ready():
    return {"op": 0, "t": "READY", "s": 1, "d": {"session_id": "session-77"}}


HELLO = {"op": 10, "d": {"heartbeat_interval": 2000}}


class Clock:
    def __init__(self):
        self.n = 1.0

    def __call__(self):
        return self.n


class Stop:
    def __init__(self, clock):
        self.set = False
        self.delays = []
        self.clock = clock

    def is_set(self):
        return self.set

    def wait(self, delay):
        self.delays.append(delay)
        self.clock.n += delay
        return self.set


class Wire:
    def __init__(self):
        self.calls = []
        self.replies = {}
        self.urls = []
        self.queue = []

    def request(self, method, path, headers, body):
        self.calls.append((method, path, headers, body))
        if path in self.replies:
            response = self.replies[path]
            if isinstance(response, Exception):
                raise response
            return response
        if path == "/app/getAppAccessToken":
            return 200, {}, {"access_token": "fake-token", "expires_in": "100"}
        if path == "/gateway":
            return 200, {}, {"url": "wss://api.sgroup.qq.com/websocket"}
        if path.endswith("/files"):
            return 200, {}, {"file_info": "fake-info", "ttl": 100}
        return 200, {}, {"id": "out-id"}

    def connect(self, url):
        self.urls.append(url)
        return self.queue.pop(0)


class Frames:
    def __init__(self, clock, stop, frames):
        self.clock = clock
        self.stop = stop
        self.frames = list(frames)
        self.written = []
        self.closed = False

    def read(self, timeout):
        if self.frames:
            f = self.frames.pop(0)
            if isinstance(f, Exception):
                raise f
            if f is None:
                self.clock.n += timeout
            return f
        self.stop.set = True
        return None

    def write(self, payload):
        self.written.append(payload)

    def close(self):
        self.closed = True


class QQProtocol(unittest.TestCase):
    def setUp(self):
        self.w = Wire()
        self.clock = Clock()
        self.s = Stop(self.clock)
        self.t = QQTransport(owner_openid="owner", app_id="app", secret_source=lambda: "fake-secret",
                             request=self.w.request, clock=self.clock)
        self.g = QQGateway(self.t, connect=self.w.connect)

    def socket(self, *frames):
        s = Frames(self.clock, self.s, frames)
        self.w.queue.append(s)
        return s

    def test_disabled_no_secrets_no_network_even_on_gateway(self):
        t = QQTransport(owner_openid="owner", app_id="app", secret_source=lambda: self.fail("secret accessed"))
        with patch("http.client.HTTPSConnection", side_effect=AssertionError("network")):
            self.assertEqual(t.send("owner", reply_to="e", content="x").status, "disabled")
            self.assertEqual(t.upload("owner", kind="voice", data=b"x").status, "disabled")
            self.assertEqual(QQGateway(t).run(self.fail, self.s), "disabled")
            self.assertEqual(QQGateway(self.t).run(self.fail, self.s), "disabled")

    def test_closed_owner_and_scope_checks_before_access(self):
        for bad in ["group/name", "", ".", "x?a", "x%2fy"]:
            with self.assertRaises(ValueError):
                QQTransport(owner_openid=bad, app_id="a", secret_source=str)
        for t in ["GROUP_AT_MESSAGE_CREATE", "DIRECT_MESSAGE_CREATE", "INTERACTION_CREATE", "unknown"]:
            self.assertIsNone(self.t.accept(dict(incoming(), t=t)))
        self.assertIsNone(self.t.accept(incoming(owner="stranger")))
        f = incoming()
        f["d"].update(group_openid="group")
        self.assertIsNone(self.t.accept(f))
        for key, val in [("author", {"id": "owner"}), ("author", {"bot": True, "user_openid": "owner"}),
                         ("timestamp", "yesterday"), ("content", "x"*8200), ("id", " x")]:
            f = incoming()
            f["d"][key] = val
            self.assertIsNone(self.t.accept(f))
        self.assertEqual(self.t.accept(incoming()).text, "hi")
        self.assertIsNone(self.t.accept(incoming()))
        self.assertEqual(self.t.send("other", reply_to="m1", content="x").status, "target_denied")
        self.assertEqual(self.t.upload("other", kind="voice", data=b"x").status, "target_denied")
        self.assertEqual(self.t.send("owner", content="x").status, "proactive_disabled")
        self.assertEqual(self.w.calls, [])

    def test_attachments_only_release_mime(self):
        f = incoming(text="")
        f["d"]["attachments"] = [{"url": "http://localhost/private", "filename": "secret", "content_type": "audio/silk"}]
        msg = self.t.accept(f)
        self.assertEqual(msg.attachments, ("audio/silk",))
        self.assertNotIn("localhost", str(msg))
        self.assertFalse(self.w.calls)

    def test_api_routes_token_refresh_media_and_reply_id(self):
        for kind, ft in (("image", 1), ("voice", 3)):
            self.assertEqual(self.t.upload("owner", kind=kind, data=b"ab").file_info, "fake-info")
            self.assertEqual(self.w.calls[-1][1:], ("/v2/users/owner/files", self.w.calls[-1][2],
                             {"file_type": ft, "file_data": "YWI=", "srv_send_msg": False}))
            r = self.t.send("owner", reply_to="m1", kind=kind, content="fake-info", msg_seq=2)
            self.assertEqual((r.ok, r.message_id), (True, "out-id"))
            self.assertEqual(self.w.calls[-1][3], {"msg_type": 7, "content": " ", "media": {"file_info": "fake-info"},
                                                    "msg_id": "m1", "msg_seq": 2})
        self.assertEqual(self.w.calls[0], ("POST", "/app/getAppAccessToken", self.w.calls[0][2],
                                          {"appId": "app", "clientSecret": "fake-secret"}))
        self.assertNotIn("Authorization", self.w.calls[0][2])
        self.assertEqual(self.w.calls[-1][2]["Authorization"], "QQBot fake-token")
        self.assertEqual(sum(p.endswith("Token") for _, p, _, _ in self.w.calls), 1)
        self.clock.n += 80
        self.assertTrue(self.t.send("owner", reply_to="m1", content="hello").ok)
        self.assertEqual(sum(p.endswith("Token") for _, p, _, _ in self.w.calls), 2)

    def test_proactive_is_explicit_and_not_a_reply(self):
        t = QQTransport(owner_openid="owner", app_id="app", secret_source=lambda: "s",
                        request=self.w.request, allow_proactive=True)
        self.assertTrue(t.send("owner", content="hello").ok)
        self.assertEqual(self.w.calls[-1][3], {"msg_type": 0, "content": "hello", "msg_seq": 1})

    def test_rate_limit_and_unknown_never_retry(self):
        path = "/v2/users/owner/messages"
        self.w.replies[path] = (429, {"Retry-After": "8"}, {"message": "secret provider detail"})
        r = self.t.send("owner", reply_to="m1", content="hi")
        self.assertEqual((r.status, r.retry_after), ("rate_limited", 8))
        n = len(self.w.calls)
        self.assertEqual(self.t.send("owner", reply_to="m1", content="hi").status, "rate_limited")
        self.assertEqual(len(self.w.calls), n)
        self.clock.n += 8
        for outcome in [TimeoutError("provider secrets"), (503, {}, None), (200, {}, {}), (202, {}, {"id":"audit"})]:
            self.w.replies[path] = outcome
            before = len(self.w.calls)
            result = self.t.send("owner", reply_to="m1", content="hi")
            self.assertEqual(result.status, "unknown")
            self.assertEqual(len(self.w.calls), before + 1)
            self.assertNotIn("secret", repr(result))
        for code, state in [(302,"rejected"), (400,"rejected"), (403,"auth_denied")]:
            self.w.replies[path] = (code, {}, {"message": "secret"})
            self.assertEqual(self.t.send("owner", reply_to="m1", content="hi").status, state)

    def test_bad_gateway_urls_never_dial(self):
        for url in ["ws://api.bot.qq.com", "wss://api.bot.qq.com.evil.net", "wss://a@api.bot.qq.com",
                    "wss://api.bot.qq.com:444", "wss://127.0.0.1:443", "wss://[bad"]:
            self.w.replies["/gateway"] = (200, {}, {"url": url})
            self.assertEqual(self.g.run(self.fail, self.s), "invalid_gateway")
        self.assertFalse(self.w.urls)

    def test_gateway_to_fake_rest_real_callback_and_replayed_dispatch(self):
        first = self.socket(HELLO, ready(), incoming(), None, None, {"op":11}, {"op":7})
        second = self.socket(HELLO, {"op":0, "s":3, "t":"RESUMED", "d":{}},
                             incoming(seq=4), incoming("new", owner="other", seq=5),
                             incoming("new2", seq=6))
        receipts = []
        def consume(msg):
            receipts.append(self.t.send(msg.sender_id, reply_to=msg.message_id, content=msg.text))
        self.assertEqual(self.g.run(consume, self.s), "stopped")
        self.assertEqual([r.ok for r in receipts], [True, True])
        self.assertEqual(first.written[0], {"op":2, "d":{"token":"QQBot fake-token","intents":1<<25,"shard":[0,1]}})
        self.assertEqual(first.written[1], {"op":1, "d":2})
        self.assertEqual(second.written[0], {"op":6, "d":{"token":"QQBot fake-token","session_id":"session-77","seq":2}})
        self.assertEqual(self.s.delays, [1])
        self.assertTrue(first.closed and second.closed)

    def test_callback_failure_replays_uncommitted_event(self):
        self.socket(HELLO, ready(), incoming())
        second = self.socket(HELLO, incoming())
        seen = []
        def save(msg):
            seen.append(msg.message_id)
            if len(seen) == 1:
                raise RuntimeError("fake disk full")
        self.assertEqual(self.g.run(save, self.s), "stopped")
        self.assertEqual(seen, ["m1", "m1"])
        self.assertEqual(second.written[0]["d"]["seq"], 1)

    def test_missing_ack_reconnects_invalidation_reidentifies(self):
        a = self.socket(HELLO, ready(), *([None]*5))
        b = self.socket(HELLO, {"op":9,"d":False})
        c = self.socket(HELLO, ready(), _Closed(4915))
        self.assertEqual(self.g.run(self.fail, self.s), "gateway_forbidden")
        self.assertEqual([x["op"] for x in a.written], [2, 1])
        self.assertEqual(b.written[0]["op"], 6)
        self.assertEqual(c.written[0]["op"], 2)
        self.assertEqual(self.s.delays, [1,2])
        self.assertTrue(all(x.closed for x in [a,b,c]))

    def test_rate_close_and_budget(self):
        self.socket(HELLO, _Closed(4008))
        self.socket({"op":10,"d":{"heartbeat_interval":0}})
        self.assertEqual(self.g.run(self.fail, self.s, max_reconnects=1), "reconnect_exhausted")
        self.assertEqual(self.s.delays, [60])

    def test_fixed_https_origin_ignores_redirect_body_and_closes(self):
        from amadeus.qq_transport import _request
        with patch("http.client.HTTPSConnection") as make:
            conn = make.return_value
            response = conn.getresponse.return_value
            response.status = 302
            response.getheaders.return_value = [("Location", "https://other.invalid")]
            response.read.return_value = b"{}"
            self.assertEqual(_request("POST", "/gateway", {}, {}), (302, {"Location":"https://other.invalid"}, {}))
            make.assert_called_once_with("api.bot.qq.com", timeout=12)
            self.assertEqual(conn.request.call_count, 1)
            response.read.assert_called_once_with(262145)
            conn.close.assert_called_once()

    def test_optional_ws_forbids_debug_and_redirects(self):
        import sys
        from unittest.mock import MagicMock
        from amadeus.qq_transport import _WebSocket, _Halt
        lib = MagicMock()
        with patch.dict(sys.modules, {"websocket": lib}):
            lib.isEnabledForTrace.return_value = True
            with self.assertRaisesRegex(_Halt, "trace_enabled"):
                _WebSocket("wss://api.sgroup.qq.com/websocket")
            lib.create_connection.assert_not_called()
            lib.isEnabledForTrace.return_value = False
            sock = lib.create_connection.return_value
            sock.getstatus.return_value = 302
            with self.assertRaisesRegex(_Halt, "handshake_rejected"):
                _WebSocket("wss://api.sgroup.qq.com/websocket")
            self.assertEqual(lib.create_connection.call_args.kwargs["redirect_limit"], 0)
            sock.close.assert_called_once()

    def test_invalid_content_rejected_before_token(self):
        for k, c in [("url","https://test"),("text",""),("voice",{}),("voice","x\ny")]:
            self.assertEqual(self.t.send("owner", reply_to="m", kind=k, content=c).status,"invalid_content")
        self.assertFalse(self.t.send("owner", reply_to="m", msg_seq=True, content="x").ok)
        self.assertFalse(self.t.upload("owner", kind="voice", data=b"x"*(4*1024*1024+1)).ok)
        self.assertFalse(self.w.calls)


if __name__ == "__main__":
    unittest.main()

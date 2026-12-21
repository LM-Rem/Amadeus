from threading import Event
import unittest
from unittest.mock import Mock, patch

from amadeus.local import GEMMA, Ollama, Refused


class TimeoutRecoveryTest(unittest.TestCase):
    request = b'{"messages":[{"role":"user","content":"synthetic"}],"format":{}}'

    def setUp(self):
        self.ollama = Ollama(GEMMA)
        self.emit = Mock()
        self.stop = Event()
        connect = patch("amadeus.local.http.client.HTTPConnection")
        self.connection = connect.start().return_value
        self.addCleanup(connect.stop)
        self.response = self.connection.getresponse.return_value
        self.response.status = 200

    def stream(self):
        self.ollama.stream_with_preview(self.request, self.emit, None, self.stop)

    def assert_one_post(self):
        self.connection.request.assert_called_once_with(
            "POST", "/api/chat", self.request, {"Content-Type": "application/json"},
        )
        self.emit.assert_not_called()
        self.connection.close.assert_called_once()

    def test_timeout_before_headers_is_actionable_and_not_replayed(self):
        self.connection.getresponse.side_effect = TimeoutError("synthetic diagnostic")
        with self.assertRaisesRegex(Refused, "本机 Ollama 答复超时.*手动重试") as result:
            self.stream()
        self.assertNotIn("synthetic diagnostic", str(result.exception))
        self.assert_one_post()

    def test_timeout_during_body_does_not_emit_partial_answer(self):
        def stalled():
            yield b'{"message":{"content":"partial"},"done":false}'
            raise TimeoutError()
        self.response.__iter__.side_effect = stalled
        with self.assertRaisesRegex(Refused, "答复超时"):
            self.stream()
        self.response.close.assert_called_once()
        self.assert_one_post()

    def test_user_cancel_has_priority_over_read_timeout(self):
        def interrupted():
            self.stop.set()
            raise TimeoutError()
        self.connection.getresponse.side_effect = interrupted
        with self.assertRaises(KeyboardInterrupt):
            self.stream()
        self.assert_one_post()

    def test_http_and_malformed_payload_are_not_called_timeouts(self):
        self.response.status = 404
        with self.assertRaisesRegex(Refused, "Ollama HTTP 404"):
            self.stream()
        self.response.status = 500
        with self.assertRaisesRegex(Refused, "Ollama HTTP 500"):
            self.stream()
        self.response.status = 200
        self.response.__iter__.return_value = iter((b"not NDJSON",))
        with self.assertRaisesRegex(Refused, "无法读取本机 Ollama 响应"):
            self.stream()
        self.assertEqual(self.connection.request.call_count, 3)
        self.emit.assert_not_called()

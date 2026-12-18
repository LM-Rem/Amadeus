from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from amadeus.core import Chat, Store, Refused, HOLD, TEXT_LIMIT
from amadeus.providers import DeepSeek, Mock, parse_stream


class LocalChat(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"demo.sqlite3"
        self.open()

    def open(self):
        self.db = Store(self.path)
        self.addCleanup(self.db.db.close)
        self.chat = Chat(self.db, Mock(0))

    def ask(self, q):
        out = []
        self.chat.send(q, out.append)
        return "".join(out)

    @patch("http.client.HTTPSConnection", side_effect=AssertionError)
    def test_restart_and_erase_offline(self, net):
        self.ask("周五有面试")
        self.db.db.close()
        self.open()
        self.assertIn("面试", self.ask("上一句"))
        self.db.clear("mock")
        self.assertNotIn("面试", self.ask("上一句"))
        self.assertFalse(net.called)

    def test_interrupt(self):
        seen = []
        def output(s):
            if len(seen) == 3:
                raise KeyboardInterrupt
            seen.append(s)
        self.assertEqual(self.chat.send("discard", output), "stopped")
        self.assertEqual(self.chat.history()[0], ("discard", "".join(seen), "stopped"))
        self.assertNotIn("discard", self.ask("上一句"))

    def test_private_isolation(self):
        self.ask("normal")
        self.chat.toggle_private()
        self.assertNotIn("normal", self.ask("上一句"))
        self.ask("secret-57")
        self.assertIn("secret-57", self.ask("上一句"))
        self.chat.toggle_private()
        self.assertEqual(len(self.chat.history()), 1)
        self.assertNotIn(b"secret-57", self.path.read_bytes())

    def test_sse(self):
        lines = [b": keepalive", b'data: {"choices":[{"delta":{"content":"hi"}}]}',
                 b'data: {"choices":[{"finish_reason":"stop"}]}',
                 b'data: {"choices":[],"usage":{"prompt_tokens":4,"completion_tokens":2}}',
                 b'data: [DONE]']
        out = []
        self.assertEqual(parse_stream(lines, out.append), 24)
        self.assertEqual(out, ["hi"])
        with self.assertRaises(Refused):
            parse_stream(lines[:-1], out.append)

    @patch("http.client.HTTPSConnection")
    def test_budget_fails_closed(self, net):
        with self.assertRaises(Refused):
            DeepSeek("dummy")
        self.chat.provider = DeepSeek("dummy", enabled=True)
        with self.assertRaises(Refused):
            self.ask('"' * 11000)
        self.assertEqual(self.db.usage(), (0, 0))
        self.db.db.execute("INSERT INTO ledger VALUES('old','2000-01',?,1)", (TEXT_LIMIT-HOLD+1,))
        self.db.db.commit()
        with self.assertRaises(Refused):
            self.ask("blocked")
        self.assertFalse(net.called)
        self.assertEqual(self.chat.history(), [])

    @patch("http.client.HTTPSConnection")
    def test_adapter_and_uncertain_cost(self, net):
        self.chat.provider = DeepSeek("dummy", enabled=True)
        conn = net.return_value
        response = conn.getresponse.return_value
        response.status = 200
        response.__iter__.return_value = [
            b'data: {"choices":[{"delta":{"content":"ok"},"finish_reason":"stop"}],"usage":{"prompt_tokens":40,"completion_tokens":1}}',
            b'data: [DONE]']
        self.assertEqual(self.ask("ok?"), "ok")
        self.assertEqual(self.db.usage(), (88, 0))
        conn.request.side_effect = TimeoutError
        with self.assertRaises(TimeoutError):
            self.ask("unknown")
        self.assertEqual(self.db.usage(), (88+HOLD, 1))
        self.db.clear("deepseek")
        self.assertEqual(self.db.usage(), (88+HOLD, 1))
        self.assertEqual(conn.close.call_count, 2)

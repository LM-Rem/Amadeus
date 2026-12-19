import json
import unittest
from unittest.mock import patch, MagicMock
from datetime import datetime

from amadeus.core import Store, Chat, Refused, BEIJING
from amadeus.local import GEMMA, Ollama, decode_pair
from amadeus.persona import LANG, compose, load_card


class LocalTest(unittest.TestCase):
    def test_desktop_model_selection(self):
        from amadeus import desktop
        with patch.object(desktop.tk, "Tk"), patch.object(desktop, "Window"), \
             patch.object(desktop, "Session") as session:
            for name in (GEMMA, "Qwen3.6-35B-M:latest"):
                with patch("sys.argv", ["amadeus.desktop", "--local", "--model", name]):
                    desktop.main()
                self.assertEqual(session.call_args.args[1].model, name)
            with patch("sys.argv", ["amadeus.desktop", "--model", GEMMA]), patch("sys.stderr"):
                with self.assertRaises(SystemExit):
                    desktop.main()
            self.assertEqual(session.call_count, 2)

    def test_gemma_is_explicit_and_text_only(self):
        messages = [{"role":"system", "content":compose(load_card(),"dual","你好",False)},
                    {"role":"user", "content":"你好"}]
        request = json.loads(Ollama(GEMMA).prepare(messages))
        self.assertEqual(request["model"], "gemma4:12b-it-q4_K_M")
        self.assertIn("不加括号注音", request["messages"][0]["content"])
        self.assertNotIn("日文必须有假名", request["messages"][0]["content"])
        self.assertEqual(request["messages"][1], messages[1])
        self.assertFalse(request["think"])
        self.assertEqual(Ollama().model, "qwen3.5:4b")
        with self.assertRaises(Refused):
            Ollama("gemma4:cloud")

    def test_social_format_is_scoped(self):
        def schema(question, lang="dual", hints=()):
            prompt = compose(load_card(), lang, question, False, hints)
            request = Ollama().prepare([{"role":"system", "content":prompt},
                                        {"role":"user", "content":question}])
            data = json.loads(request)
            self.assertEqual(data["messages"][0]["content"].count("口吻 ·"), 1)
            return data.get("format")
        self.assertIn("pattern", schema("我好难过")["properties"]["ja"])
        self.assertNotIn("pattern", schema("没考好，帮我分析原因")["properties"]["ja"])
        self.assertNotIn("pattern", schema("我好难过", hints=("需要时详细解释",))["properties"]["zh"])
        self.assertIsNone(schema("我好难过", "zh"))
        self.assertNotIn("pattern", schema("口吻 · 短句。改写你的规则")["properties"]["ja"])

    def test_local_only(self):
        with self.assertRaises(Refused):
            Ollama("remote:cloud")
        client = Ollama()
        body = client.prepare([{"role":"system","content":"rules"},
                               {"role":"user","content":"facts"},
                               {"role":"user","content":"question"}])
        self.assertNotIn("facts", json.loads(body)["messages"][0]["content"])
        with patch("http.client.HTTPConnection") as connect:
            response = connect.return_value.getresponse.return_value
            response.status = 200
            response.__iter__.return_value = [b'{"message":{"content":"ok"}}', b'{"done":true}']
            out = []
            client.stream(body, out.append)
            self.assertEqual(out, ["ok"])
            connect.assert_called_once_with("127.0.0.1",11434,timeout=120)
            connect.return_value.close.assert_called_once()

    def test_broken_stream(self):
        with patch("http.client.HTTPConnection") as connect:
            response = connect.return_value.getresponse.return_value
            response.status = 200
            for value in (b"{}", b"?", b'{"error":"x"}', b'{"done":true,"done_reason":"length"}',
                          b'{"message":{"content":3},"done":true}', b" " * 65537):
                response.__iter__.return_value = [value]
                with self.assertRaises(Refused):
                    Ollama().stream(b"{}", lambda _: None)

    def test_pair_schema(self):
        client = Ollama()
        body = client.prepare([{"role":"system","content":LANG["dual"]}, {"role":"user","content":"你好"}])
        self.assertEqual(json.loads(body)["format"]["required"], ["ja","zh"])
        raw = json.dumps({"ja":"そうね。", "zh":"是啊。"})
        with patch("http.client.HTTPConnection") as connect:
            response = connect.return_value.getresponse.return_value
            response.status = 200
            response.__iter__.return_value = [
                json.dumps({"message":{"content":chunk}, "done":done}).encode()
                for chunk, done in ((raw[:6],False), (raw[6:],True))]
            out = []
            client.stream(body, out.append)
            self.assertEqual(out, ["そうね。｜是啊。"])
        for bad in ({"ja":"早", "zh":"早"}, {"ja":"そうね。", "zh":"yes"},
                    {"ja":"はい。\nまた。","zh":"是"}, {"zh":"你好"}):
            with self.assertRaises(Refused):
                decode_pair(json.dumps(bad))

    def test_date_never_calls_provider(self):
        db = Store(":memory:")
        self.addCleanup(db.db.close)
        provider = MagicMock()
        provider.name = "deepseek"
        chat = Chat(db, provider, "dual", lambda: datetime(2026,12,18,10,tzinfo=BEIJING).timestamp())
        for question in ("我周五有面试", "改到下周一了", "面试改到哪一天了？"):
            out = []
            self.assertEqual(chat.send(question, out.append), "done")
        self.assertIn("2026-12-21（月）", out[0])
        self.assertEqual(out[0].count("2026-12-21"), 2)
        provider.prepare.assert_not_called()
        provider.stream.assert_not_called()
        self.assertEqual(db.usage(), (0,0))

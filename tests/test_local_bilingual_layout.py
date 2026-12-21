"""Ordinary local bilingual layout after model JSON, never a live model."""
import json
from threading import Event
import unittest
from unittest.mock import Mock, patch

from amadeus.core import Chat, Refused, Store
from amadeus.local import BilingualReplyRejected, GEMMA, Ollama, PAIR_SCHEMA, SHORT_PAIR, decode_pair
from amadeus.persona import LANG


JAPANESE = ("雨がやんだよ。", "傘を乾かしてね。", "鍵も確認しよう。")
CHINESE = ("雨停了。", "先把伞晾干。", "还得检查门锁。")
WARNING = "双语内容未通过基础语言检查。"
QUESTION = "合成验收：能解释番茄为什么会变红吗？"


def model_pair(ja, zh):
    return json.dumps({"ja":ja,"zh":zh}, ensure_ascii=False)


def packet(content, done=True):
    return json.dumps({"message":{"content":content},"done":done},ensure_ascii=False).encode()


class BilingualLayoutTest(unittest.TestCase):
    def setUp(self):
        self.provider = Ollama(GEMMA,port=49011)
        request = self.provider.prepare([{"role":"system","content":LANG["dual"]},
                                         {"role":"user","content":QUESTION}])
        self.template = json.loads(request)
        self.assertEqual(self.template["format"],PAIR_SCHEMA)
        fake = patch("amadeus.local.http.client.HTTPConnection")
        self.http = fake.start()
        self.addCleanup(fake.stop)
        self.response = self.http.return_value.getresponse.return_value
        self.response.status = 200

    def run_reply(self, raw, *, shape=None, stop=None, preview=None):
        self.http.reset_mock()
        # Exercise newline escapes split across multiple NDJSON packets.
        cut = raw.find("\\n") + 1 if "\\n" in raw else len(raw)//2
        self.response.__iter__.return_value = [packet(raw[:cut],False),packet(raw[cut:])]
        self.emitted = Mock()
        body = json.dumps(self.template if shape is None else shape,ensure_ascii=False).encode()
        try:
            self.provider.stream_with_preview(body,self.emitted,preview,stop)
        finally:
            self.http.assert_called_once_with("127.0.0.1",49011,timeout=120)
            self.http.return_value.request.assert_called_once_with(
                "POST","/api/chat",body,{"Content-Type":"application/json"})
            self.response.close.assert_called_once()
            self.http.return_value.close.assert_called_once()

    def test_safe_parallel_lines_remain_one_pair(self):
        for separator in ("\n", "\r\n"):
            for count in (2,3):
                with self.subTest(separator=repr(separator),count=count):
                    ja, zh = JAPANESE[:count], CHINESE[:count]
                    self.run_reply(model_pair(separator.join(ja),separator.join(zh)))
                    self.emitted.assert_called_once_with("".join(ja)+"｜"+"".join(zh))
        self.run_reply(model_pair("".join(JAPANESE),"".join(CHINESE)))
        self.emitted.assert_called_once_with("".join(JAPANESE)+"｜"+"".join(CHINESE))

    def test_unsafe_or_ambiguous_fields_never_emit_raw_or_partial_text(self):
        data = (
            ("one side","".join(JAPANESE),"\n".join(CHINESE)),
            ("different counts","\n".join(JAPANESE),"\n".join(CHINESE[:2])),
            ("blank line","\n\n".join(JAPANESE[:2]),"\n".join(CHINESE[:2])),
            ("leading/trailing blank",JAPANESE[0]+"\n"+JAPANESE[1]+"\n","\n".join(CHINESE[:2])),
            ("too many lines","\n".join(JAPANESE+(JAPANESE[0],)),"\n".join(CHINESE+(CHINESE[0],))),
            ("bare carriage return","\r".join(JAPANESE[:2]),"\n".join(CHINESE[:2])),
            ("ASCII tab",JAPANESE[0]+"\n傘を\t乾かしてね。","\n".join(CHINESE[:2])),
            ("Bidi",JAPANESE[0]+"\n\u202e傘を乾かしてね。","\n".join(CHINESE[:2])),
            ("extra delimiter","\n".join(JAPANESE[:2]),CHINESE[0]+"\n先把｜伞晾干。"),
            ("unfinished","雨がやんだけど\n傘を乾かしてね。","\n".join(CHINESE[:2])),
            ("ambiguous quotation","「雨がやんだよ。\n傘を乾かしてね。」","\n".join(CHINESE[:2])),
            ("ambiguous multiple boundaries",JAPANESE[0]+JAPANESE[1]+"\n"+JAPANESE[2],"\n".join(CHINESE[:2])),
            ("split numeric mismatch","2つだよ。\n3つもあるよ。","3个。\n2个。"),
            ("JA line without syllabary","了解。\n傘を乾かしてね。","\n".join(CHINESE[:2])),
            ("ZH line without ideographs","\n".join(JAPANESE[:2]),"OK。\n"+CHINESE[1]),
            ("Japanese entirely without kana","了解。",CHINESE[0]),
            ("Chinese entirely without Han",JAPANESE[0],"OK."),
            ("empty",JAPANESE[0],""),
            ("non-string",JAPANESE[0],None),
        )
        for label,ja,zh in data:
            with self.subTest(label=label), self.assertRaises(BilingualReplyRejected) as captured:
                try:
                    self.run_reply(model_pair(ja,zh))
                except BilingualReplyRejected as error:
                    self.assertEqual(error.args,(WARNING,))
                    self.emitted.assert_not_called()
                    raise
            self.assertIsInstance(captured.exception,ValueError)

    def test_wrong_envelope_and_bad_json_keep_existing_errors(self):
        for raw, message in (
            ('{"ja":"雨がやんだよ。"}',"双语字段不完整"),
            ('{"ja":"雨がやんだよ。","zh":"雨停了。","extra":"fixture"}',"双语字段不完整"),
            ('{"ja":"雨がやんだよ。","ja":"まただよ。","zh":"雨停了。"}',"双语字段重复"),
            ('{"ja":"literal LF\nstring","zh":"雨停了。"}',"无法读取本机 Ollama 响应"),
        ):
            with self.subTest(raw=raw),self.assertRaisesRegex(Refused,message):
                self.run_reply(raw)
            self.emitted.assert_not_called()

    def test_scope_does_not_change_picture_short_preview_or_direct_decode(self):
        raw = model_pair("\n".join(JAPANESE[:2]),"\n".join(CHINESE[:2]))
        picture = json.loads(json.dumps(self.template))
        picture["messages"][-1]["images"]=["synthetic-image-placeholder"]
        for body,preview in (
            (picture,None),({**self.template,"format":SHORT_PAIR},None),
            ({**self.template,"tools":[{}]},None),(self.template,Mock()),
        ):
            with self.assertRaisesRegex(Refused,WARNING):
                self.run_reply(raw,shape=body,preview=preview)
            self.emitted.assert_not_called()
        self.run_reply(model_pair("17","17"),shape=picture)
        self.emitted.assert_called_once_with("17｜17")
        with self.assertRaisesRegex(Refused,WARNING):
            decode_pair(raw)
        self.run_reply("単言語のまま。\nまだそのまま。",shape={k:v for k,v in self.template.items() if k!="format"})
        self.assertEqual("".join(call.args[0] for call in self.emitted.call_args_list),
                         "単言語のまま。\nまだそのまま。")

    def test_cancel_still_wins_if_final_check_finishes_after_stop(self):
        stop = Event()
        def late(*_, **__):
            stop.set()
            raise BilingualReplyRejected()
        with patch("amadeus.local.decode_pair",side_effect=late):
            with self.assertRaises(KeyboardInterrupt):
                self.run_reply(model_pair("wrong",CHINESE[0]),stop=stop)
        self.emitted.assert_not_called()

    def test_local_chat_failed_response_never_stores_rejected_body(self):
        db = Store(":memory:")
        self.addCleanup(db.db.close)
        chat = Chat(db,self.provider,"dual")
        marker = "SYNTHETIC_TEXT_MUST_NOT_ENTER_PERSISTED_REPLY"
        self.response.__iter__.return_value = [packet(model_pair(JAPANESE[0],marker))]
        publish = Mock()
        with self.assertRaisesRegex(BilingualReplyRejected,WARNING):
            chat.send(QUESTION,publish,cancelled=Event())
        publish.assert_not_called()
        self.assertEqual(db.db.execute("SELECT question,answer,status FROM turns").fetchall(),
                         [(QUESTION,"","failed")])
        self.http.return_value.request.assert_called_once()

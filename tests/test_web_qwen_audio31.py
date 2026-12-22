"""Synthetic shape/charge tests for the offline 3.1 Japanese TTS codec (no credentials)."""
import base64
from copy import deepcopy
import io
import json
from threading import Event
import unittest
from unittest import mock
import wave

from amadeus import web_qwen_audio31 as api


def usage(a=11, b=30, characters=21):
    return {"input_tokens": a, "output_tokens": b, "total_tokens": a+b, "characters": characters}


def sentence(index=0, ticks=(11, 30)):
    frames = []
    for kind, chunk in (("sentence-begin", b""), ("sentence-synthesis", b"\x01"),
                        ("sentence-synthesis", b"\x00\xfe\xff"), ("sentence-end", b"")):
        out = {"type": kind, "finish_reason": "null", "sentence": {"index": index, "words": []},
               "audio": {"data": base64.b64encode(chunk).decode(), "id": "synthetic-audio",
                         "expires_at": 1800001111}}
        if kind in {"sentence-begin", "sentence-end"}:
            out["original_text"] = "合成です。"
            out["normalized_text"] = "合成です。"
        m = {"output": out, "request_id": "fixture-same-response"}
        if kind == "sentence-end":
            m["usage"] = usage(*ticks)
        frames.append(m)
    return frames


def final(**kw):
    return {"output": {"audio": {"data": "", "url": "https://example.invalid/never-fetch",
                                 "id": "synthetic-audio"}, "finish_reason": "stop"},
            "usage": usage(**kw), "request_id": "fixture-same-response"}


def encode(rows):
    return b"".join(b"event:result\n" + b"data:" +
                    json.dumps(row, ensure_ascii=False).encode() + b"\n\n" for row in rows)


def parse(rows):
    return api.decode_response(200, "text/event-stream; charset=UTF-8", encode(rows))


class CodecTest(unittest.TestCase):
    def test_request_is_offline_frozen_and_does_not_log_text(self):
        with mock.patch("socket.socket", side_effect=AssertionError("no net")):
            r = api.build_request("fixture-only", "確認します。")
            self.assertEqual(r.host, "fixture-only.cn-beijing.maas.aliyuncs.com")
            self.assertEqual(r.path, "/api/v1/services/audio/tts/SpeechSynthesizer")
            self.assertEqual(json.loads(r.body), {"model": "qwen-audio-3.1-tts-flash", "input": {
                "text": "確認します。", "voice": "longanhuan_v3.1", "format": "pcm",
                "sample_rate": 24000, "language_hints": ["ja"]}})
            self.assertEqual(dict(r.headers)["X-DashScope-SSE"], "enable")
            self.assertNotIn("Authorization", dict(r.headers))
            self.assertNotIn("確認します", repr(r))
            self.assertNotIn("fixture-only", repr(r))
            self.assertEqual(api.self_check()["requestsSent"], 0)
            self.assertFalse(api.self_check()["liveVerified"])

    def test_local_gates(self):
        for tag in ("https://x", "x.invalid", "a/2", "a-", "Ａ", None, "x"*64):
            with self.subTest(tag=tag), self.assertRaisesRegex(api.ProtocolError, "workspace"):
                api.build_request(tag, "そうです。")
        for ja in ("a"*5, " " + "え", "そうです。｜是的。", "え\n", "あ"*121, None):
            with self.subTest(s=ja), self.assertRaisesRegex(api.ProtocolError, "segment"):
                api.build_request("fixture", ja)

    def test_same_response_final_price_not_character_sum(self):
        data = encode(sentence()+[final()]).replace(b"\n", b"\r\n").rstrip()
        with mock.patch("socket.socket", side_effect=AssertionError("no URL fetch")):
            result = api.decode_response(200, "text/event-stream", data)
        self.assertEqual(result.receipt, api.Receipt(11, 30))
        self.assertEqual(result.receipt.list_price_nano_cny, 376500)
        self.assertNotIn("RIFF", repr(result))
        with wave.open(io.BytesIO(result.wav)) as wav:
            self.assertEqual((wav.getframerate(), wav.getnchannels(), wav.getsampwidth(), wav.getnframes()),
                             (24000, 1, 2, 2))
            self.assertEqual(wav.readframes(2), b"\x01\x00\xfe\xff")

    def test_multiple_sentences_are_cumulative_not_summed(self):
        rows = sentence(ticks=(2, 5))+sentence(1, ticks=(5, 14))+[final(a=5, b=14, characters=9)]
        self.assertEqual(parse(rows).receipt, api.Receipt(5,14))
        self.assertEqual(parse(rows).receipt.list_price_nano_cny, 175500)

    def test_original_text_urls_and_provider_messages_never_escape(self):
        rows = sentence()+[final()]
        rows[0]["output"]["original_text"] = "PRIVATE-TEXT"
        rows[-1]["output"]["audio"]["url"] = "https://x.invalid/PRIVATE-URL"
        self.assertNotIn("PRIVATE", repr(parse(rows)))
        rows[1]["message"] = "PRIVATE-PROVIDER-DETAIL"
        with self.assertRaisesRegex(api.ProtocolError, "^provider$") as raised:
            parse(rows)
        self.assertNotIn("PRIVATE", str(raised.exception))

    def test_atomic_rejection_of_invalid_usage(self):
        base = sentence()+[final()]
        for detail in ({"characters":21}, None, [], usage(-1,30), usage(11,0), usage(True,30),
                       usage(11,3.1), dict(usage(), total_tokens=42), dict(usage(), extra_key=0),
                       usage(10,31), usage(12,29), dict(usage(), characters="21"),
                       usage(0,31), usage(11,2**31)):
            rows = deepcopy(base)
            rows[-1]["usage"] = detail
            with self.subTest(detail=detail), self.assertRaisesRegex(api.ProtocolError, "^usage$"):
                parse(rows)
        rows = deepcopy(base)
        del rows[-1]["usage"]
        with self.assertRaisesRegex(api.ProtocolError, "usage"):
            parse(rows)
        rows = deepcopy(base)
        for m in rows:
            if "usage" in m: del m["usage"]["characters"]
        self.assertEqual(parse(rows).receipt, api.Receipt(11,30))

    def test_truncation_wrong_stop_or_old_character_sse_never_plays(self):
        s = sentence()
        for rows in (s, [final()], s[:-1]+[final()], [s[0],s[-1],final()],
                     s+[final(),final()], [s[0],s[2],s[0],s[-1],final()],
                     [{"output":{"audio":{"data":"AQACAA=="}}, "request_id":"fixture-same-response"},
                      {"output":{"finish_reason":"stop"}, "usage":{"characters":5},
                       "request_id":"fixture-same-response"}]):
            with self.subTest(n=len(rows)), self.assertRaises(api.ProtocolError):
                parse(rows)
        for key, value in (("finish_reason","length"), ("type","unknown"), ("sentence",{"index":True})):
            rows = sentence()+[final()]
            rows[1]["output"][key] = value
            with self.assertRaises(api.ProtocolError):
                parse(rows)

    def test_mismatched_response_identity(self):
        rows = sentence()+[final()]
        for value in (None, "another", "", True):
            rows[-1]["request_id"] = value
            with self.assertRaisesRegex(api.ProtocolError, "identity"):
                parse(rows)

    def test_wrong_audio_including_container(self):
        for value in ("*", None, 12, {}, "", base64.b64encode(b"RIFF").decode(), "f39/"):
            rows = sentence()+[final()]
            rows[1]["output"]["audio"]["data"] = value
            if value in ("UklGRg==", "f39/"):
                del rows[2]  # single disguised container or odd final PCM
            with self.subTest(value=value), self.assertRaises(api.ProtocolError):
                parse(rows)
        rows = sentence()+[final()]
        rows[0]["output"]["audio"]["data"] = "AWQ="
        with self.assertRaises(api.ProtocolError): parse(rows)

    def test_limits_cancel_media_and_errors(self):
        good = encode(sentence()+[final()])
        event = Event(); event.set()
        with self.assertRaisesRegex(api.ProtocolError,"cancelled"): api.decode_response(200,"text/event-stream",good,cancelled=event)
        for code, media, data in ((403,"text/event-stream",good),(200,"application/json",good),
                                  (200,"text/event-stream",good.replace(b"event:result",b"event:error",1)),
                                  (200,"text/event-stream",good.replace(b"event:result",b"event:result\nstatus:503",1)),
                                  (200,"text/event-stream",good+b"data:[DONE]"),
                                  (200,"text/event-stream",b"x"*(api.MAX_BODY+1)),
                                  (200,"text/event-stream",b":ok\n"*8193 + good),
                                  (200,"text/event-stream",good.replace(b'"input_tokens": 11',b'"input_tokens": 9, "input_tokens": 11')),
                                  (200,"text/event-stream",good.replace(b'"input_tokens": 11',b'"input_tokens": NaN'))):
            with self.subTest(code=code,media=media), self.assertRaises(api.ProtocolError):
                api.decode_response(code,media,data)

    def test_aggregate_pcm_may_not_exceed_product_limit(self):
        rows = sentence()+[final()]
        rows[1]["output"]["audio"]["data"] = base64.b64encode(b"\x00"*api.MAX_PCM).decode()
        with self.assertRaisesRegex(api.ProtocolError, "audio"):
            parse(rows)

    def test_cumulative_tokens_must_not_decrease_before_final(self):
        rows = sentence(ticks=(2, 5)) + sentence(1, ticks=(1, 7)) + [final()]
        with self.assertRaisesRegex(api.ProtocolError, "usage"):
            parse(rows)

    def test_while_decoding_cancel_no_partial_wav_or_usage(self):
        class Flip:
            calls = 0
            def is_set(self):
                self.calls += 1
                return self.calls >= 4
        with self.assertRaisesRegex(api.ProtocolError, "cancelled"):
            api.decode_response(200,"text/event-stream",encode(sentence()+[final()]),cancelled=Flip())


if __name__ == "__main__":
    unittest.main()


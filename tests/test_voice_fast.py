import json
from queue import Empty, Queue
from threading import Event
from time import monotonic, sleep
import unittest
from unittest.mock import patch

from amadeus.core import Chat, Refused, Store
from amadeus.local import GEMMA, Ollama, decode_pair
from amadeus.persona import LANG
from amadeus.playback import Speaker
from amadeus.speech import JapaneseVoice
from amadeus.speech_resume import Resume
from amadeus.voice_fast import closed_first_japanese, first_sound_blocks

JA = "水たまりが残るのは、くぼみに雨が集まるからよ。"
SECOND = "公園の砂場の端に残った水を想像してみて。"
ZH = "水坑留下来是因为雨积在凹陷里。"


def event(text="", done=False, **kw):
    return json.dumps({"message":{"content":text},"done":done,**kw},ensure_ascii=False).encode()


def request():
    return Ollama(GEMMA).prepare([{"role":"system","content":LANG["dual"]},
                                 {"role":"user","content":"请解释一个简单现象。"}])


class ParserTest(unittest.TestCase):
    def test_progressive_prefix_only_on_closed_first_value(self):
        value = 'それは「引用」ではなく、"内側"の話よ。'
        prefix = json.dumps({"ja":value,"zh":ZH},ensure_ascii=False)
        n = prefix.index(",") + 1
        for cut in range(n):
            self.assertIsNone(closed_first_japanese(prefix[:cut]))
        self.assertEqual(closed_first_japanese(prefix[:n]),value)

    def test_ignores_misplaced_empty_and_hostile_candidates(self):
        for text in (
                '{"zh": "假的 \\"ja\\" 字段", "ja": "かな。",',
                '{"other":{"ja":"かな。","zh":"例"},', '{"ja":"かな。"', '{"ja":3,',
                '{"ja":"かな。\\n余計",', '{"ja":"かな。\\uD800",', '{"ja":"かな。｜訳",',
                '{"ja":"'+JA*12+'",', " "*1024+'{"ja":"かな。",'):
            self.assertIsNone(closed_first_japanese(text),text)

    def test_strict_final_fields_and_quoted_boundary(self):
        with self.assertRaises(Refused):
            decode_pair('{"ja":"初めのかな。","ja":"次のかな。","zh":"中文"}')
        self.assertEqual(first_sound_blocks(JA+SECOND),(JA,SECOND))
        long = JA + SECOND*4
        self.assertEqual(closed_first_japanese('{"ja":'+json.dumps(long)+','),long)
        self.assertEqual(first_sound_blocks(long),(JA,SECOND*4))
        quoted = "「これは答えなの？」と聞いたら、その理由を説明して。"
        self.assertEqual(first_sound_blocks(quoted+SECOND),(quoted,SECOND))
        short = "うん。" + JA
        self.assertEqual(first_sound_blocks(short),(short,))

    def test_picker_never_speculates_for_picture_or_other_model(self):
        with patch("http.client.HTTPConnection") as http:
            response = http.return_value.getresponse.return_value
            response.status = 200
            raw = json.loads(request())
            raw["messages"][-1]["images"] = ["fixture"]
            response.__iter__.return_value = [event('{"ja":'+json.dumps(JA)+', '), event('"zh":'+json.dumps(ZH)+'}',True)]
            heard, previews = [], []
            Ollama(GEMMA).stream_with_preview(json.dumps(raw).encode(),heard.append,previews.append,Event())
            self.assertEqual(len(heard),1)
            self.assertFalse(previews)
            heard.clear()
            Ollama().stream_with_preview(request(),heard.append,previews.append,Event())
            self.assertEqual(len(heard),1)
            self.assertFalse(previews)

    def test_optional_preparation_cannot_publish_bad_or_veto_good_final(self):
        with patch("http.client.HTTPConnection") as http:
            response = http.return_value.getresponse.return_value
            response.status = 200
            lead = '{"ja":'+json.dumps(JA)+', '
            for tail, done, reason in [(' "zh":2}',True,"stop"),
                                       (' "zh":'+json.dumps(ZH)+'}',True,"length"),
                                       (' "zh":'+json.dumps(ZH)+'}',False,"stop")]:
                published, hints = [], []
                response.__iter__.return_value = [event(lead),event(tail,done,done_reason=reason)]
                with self.assertRaises(Refused):
                    Ollama(GEMMA).stream_with_preview(request(),published.append,hints.append,Event())
                self.assertEqual(hints,[JA])
                self.assertFalse(published)
            response.__iter__.return_value = [event(lead),event('"zh":'+json.dumps(ZH)+'}',True)]
            def preparation_fails(_value):
                raise RuntimeError("optional scratch")
            out=[]
            Ollama(GEMMA).stream_with_preview(request(),out.append,preparation_fails,Event())
            self.assertEqual(out,[JA+"｜"+ZH])

    def test_stop_rejects_late_tokens_and_core_repair_controls_approved_text(self):
        with patch("http.client.HTTPConnection") as http:
            response = http.return_value.getresponse.return_value
            response.status = 200
            stopped = Event()
            def rows():
                yield event('{"ja":'+json.dumps(JA)+', ')
                stopped.set()
                yield event('"zh":'+json.dumps(ZH)+'}',True)
            response.__iter__.side_effect = rows
            out, hints = [], []
            with self.assertRaises(KeyboardInterrupt):
                Ollama(GEMMA).stream_with_preview(request(),out.append,hints.append,stopped)
            self.assertEqual(hints,[JA])
            self.assertFalse(out)
            response.__iter__.side_effect = lambda: iter([
                event('{"ja":'+json.dumps(JA)+', '), event('"zh":'+json.dumps(ZH)+'}',True)])
            out.clear(); hints.clear()
            db=Store(":memory:")
            self.addCleanup(db.db.close)
            corrected = JA.replace("よ。","の。")
            with patch("amadeus.core.repair_dialogue_japanese", return_value=corrected):
                state=Chat(db,Ollama(GEMMA),"dual").send("雨が止んだあとも水たまりはなぜ残るの？",
                                                         out.append,prepare_voice=hints.append)
            self.assertEqual(state,"done")
            self.assertEqual(hints,[JA])
            self.assertEqual(out,[corrected+"｜"+ZH])


class SilentPlayerTest(unittest.TestCase):
    def setUp(self):
        self.audio, self.receipts, self.generated = Queue(), Queue(), Queue()
        self.ready, self.can_release, self.old_cancelled = Event(), Event(), Event()
        test = self
        class Voice:
            rate = 44100
            supports_fenced_preview = True
            def prime(self, stop):
                test.ready.set()
            def generate_interruptible(self, text, stop):
                test.generated.put(text)
                if text.startswith("WAIT"):
                    end=monotonic()+2
                    while not test.can_release.wait(.006):
                        if stop.is_set():
                            test.old_cancelled.set()
                            raise ValueError("cancelled")
                        if monotonic() > end:
                            raise TimeoutError("fixture was not cancelled")
                if text == "FAIL":
                    raise ValueError("preview fixture error")
                return text
        self.player=Speaker(lambda i,s:self.receipts.put((i,s)),Voice,
                            lambda samples,rate,stop:self.audio.put((samples,rate,stop)),warmup=True)
        self.addCleanup(self.player.close)
        self.addCleanup(self.can_release.set)
        self.assertTrue(self.ready.wait(1))

    def test_matching_same_ticket_needs_approved_submit_and_plays_once(self):
        ticket=self.player.ticket
        self.player.prepare_phrase(ticket,JA)
        self.assertEqual(self.generated.get(timeout=1),JA)
        self.assertTrue(self.audio.empty())
        self.assertTrue(self.receipts.empty())
        self.assertTrue(self.player.submit(ticket,1,JA))
        self.assertEqual(self.audio.get(timeout=1),(JA,44100,ticket))
        self.assertEqual(self.receipts.get(timeout=1),(1,"drained"))
        self.assertTrue(self.generated.empty())
        self.assertIsNone(self.player.preview)

    def test_mismatch_cancels_active_preview_and_speaks_only_approved_text(self):
        ticket=self.player.ticket
        self.player.prepare_phrase(ticket,"WAIT")
        self.assertEqual(self.generated.get(timeout=1),"WAIT")
        self.assertTrue(self.player.submit(ticket,1,JA))
        self.assertTrue(self.old_cancelled.wait(1))
        self.assertEqual(self.audio.get(timeout=1),(JA,44100,ticket))
        self.assertEqual(self.receipts.get(timeout=1),(1,"drained"))
        self.assertTrue(self.audio.empty())
        self.assertEqual(self.generated.get(timeout=1),JA)

    def test_new_ticket_never_reuses_cancelled_preview_even_for_same_text(self):
        old=self.player.ticket
        self.player.prepare_phrase(old,"WAIT")
        self.assertEqual(self.generated.get(timeout=1),"WAIT")
        ticket=self.player.cancel()
        self.assertTrue(self.old_cancelled.wait(1))
        self.can_release.set()
        self.player.prepare_phrase(old,"WAIT")
        self.assertFalse(self.player.submit(old,1,"WAIT"))
        self.assertTrue(self.player.submit(ticket,1,"WAIT"))
        self.assertEqual(self.generated.get(timeout=1),"WAIT")
        self.assertEqual(self.audio.get(timeout=1),("WAIT",44100,ticket))
        self.assertEqual(self.receipts.get(timeout=1),(1,"drained"))

    def test_failed_preview_has_no_receipt_and_final_still_runs(self):
        ticket=self.player.ticket
        self.player.prepare_phrase(ticket,"FAIL")
        self.assertEqual(self.generated.get(timeout=1),"FAIL")
        self.assertTrue(self.player.submit(ticket,1,JA))
        self.assertEqual(self.audio.get(timeout=1),(JA,44100,ticket))
        self.assertEqual(self.receipts.get(timeout=1),(1,"drained"))

    def test_complete_subsentences_keep_distinct_resume_receipts(self):
        resume=Resume()
        resume.reset(True)
        for index, block in enumerate(first_sound_blocks(JA+SECOND),1):
            resume.add(index,block)
        resume.finish()
        resume.pause({1})
        self.assertEqual(resume.take(),((2,SECOND),))


class NativeFenceTest(unittest.TestCase):
    def test_ticket_sets_the_native_run_option_and_is_cleared_between_requests(self):
        voice=JapaneseVoice.__new__(JapaneseVoice)
        voice.supports_fenced_preview=True
        stop=Event()
        active=Event()
        class Options:
            terminate=False
        voice._run_options_factory=Options
        def synth(_text):
            active.set()
            until=monotonic()+1
            while not voice._run_options.terminate and monotonic()<until:
                sleep(.002)
            return voice._run_options.terminate
        voice.generate=synth
        from threading import Thread
        worker=Thread(target=lambda:(active.wait(1),stop.set()),daemon=True)
        worker.start()
        self.assertTrue(voice.generate_interruptible(JA,stop))
        worker.join(1)
        self.assertIsNone(voice._run_options)
        with self.assertRaises(ValueError):
            voice.generate_interruptible(JA,stop)


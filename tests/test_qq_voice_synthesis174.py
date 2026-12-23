import unittest
from threading import Event
from unittest.mock import Mock
from amadeus import web_voice
from amadeus.qq_voice_synthesis import short_parts,synthesize_bounded_voice,MAX_CHARS

class ShortQQSpeech(unittest.TestCase):
    def test_bounded_join_and_explicit_local(self):
        text="こんにちは。今日も一緒に研究を続けようね。"*4
        parts=short_parts(text);self.assertGreater(len(parts),1)
        self.assertTrue(all(len(p)<=MAX_CHARS for p in parts));self.assertEqual("".join(parts),text)
        tts=Mock(return_value=web_voice._wav(24000,b"\x01\x00"*240));cancel=Event()
        wav=synthesize_bounded_voice(tts,text,cancel)
        self.assertEqual(wav[44:],b"\x01\x00"*240*len(parts))
        self.assertEqual([x.args[0] for x in tts.call_args_list],list(parts))
        self.assertTrue(all(x.kwargs=={"pc_only":True} for x in tts.call_args_list))
    def test_timeout_no_retry_no_partial(self):
        text="あ"*70;tts=Mock(side_effect=[web_voice._wav(24000,b"\x01\x00"*240),TimeoutError("synthetic")])
        with self.assertRaises(TimeoutError):synthesize_bounded_voice(tts,text,Event())
        self.assertEqual(tts.call_count,2)
    def test_withdrawal_rejects_next(self):
        visible=[True]
        def say(*args,**kwargs):visible[0]=False;return web_voice._wav(24000,b"\x01\x00"*240)
        tts=Mock(side_effect=say)
        with self.assertRaisesRegex(ValueError,"qq_voice_cancelled"):synthesize_bounded_voice(tts,"あ"*70,Event(),current=lambda:visible[0])
        self.assertEqual(tts.call_count,1)
    def test_very_long_fails_before_synthesis_and_rate_change_rejected(self):
        tts=Mock()
        with self.assertRaisesRegex(ValueError,"qq_voice_too_long"):synthesize_bounded_voice(tts,"あ"*300,Event())
        tts.assert_not_called();tts.side_effect=[web_voice._wav(24000,b"\x01\x00"*240),web_voice._wav(16000,b"\x01\x00"*160)]
        with self.assertRaisesRegex(ValueError,"qq_voice_rate_changed"):synthesize_bounded_voice(tts,"あ"*70,Event())
        self.assertEqual(tts.call_count,2)

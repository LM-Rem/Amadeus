"""No account, keys, network transport, charges or production stores."""
from datetime import date
import json
from pathlib import Path
import subprocess
import sys
import unittest

from amadeus import web_successor_pricing as p


class SuccessorPriceTests(unittest.TestCase):
    def test_official_tts_terminal_usage_is_tokens_not_characters(self):
        u={"input_tokens":11,"output_tokens":30,"total_tokens":41,"characters":21}
        self.assertEqual(p.meter(p.TTS_MODEL,u),p.MeterReceipt(p.TTS_MODEL,11,30,376500))
        for chars in (0,10,21,100000):
            r=p.meter(p.TTS_MODEL,u|{"characters":chars})
            self.assertEqual(r.gross_nano,376500); self.assertTrue(p.within_trial_shape(r))
        self.assertEqual(p.meter(p.TTS_MODEL,{k:v for k,v in u.items() if k!="characters"}).gross_nano,376500)
        for wrong in ({"characters":21},{"input_tokens":0,"output_tokens":0,"total_tokens":0,"characters":21},
                      u|{"input_tokens":False},u|{"output_tokens":30.0},u|{"total_tokens":40},u|{"characters":True},
                      u|{"new_billable_unit":99}):
            with self.assertRaises(ValueError): p.meter(p.TTS_MODEL,wrong)
        with self.assertRaises(ValueError): p.meter("qwen3-tts-flash",u)

    def test_text_plain_non_thinking_nominal_no_discount(self):
        u={"prompt_tokens":1000,"completion_tokens":96,"total_tokens":1096,
           "prompt_tokens_details":{"cached_tokens":900,"audio_tokens":None},"completion_tokens_details":None}
        r=p.meter(p.TEXT_MODEL,u)
        self.assertEqual(r.gross_nano,1059200)
        for wrong in (u|{"prompt_tokens_details":{"cache_creation_input_tokens":20}},
                      u|{"prompt_tokens_details":{"cached_tokens":1001}},
                      u|{"completion_tokens_details":{"reasoning_tokens":2}},u|{"x_tools":{"search":{"count":1}}},
                      u|{"prompt_tokens_details":{"image_tokens":1}},u|{"total_tokens":True}):
            with self.assertRaises(ValueError): p.meter(p.TEXT_MODEL,wrong)
        for wrong_model in ("qwen-flash","qwen-audio-3.1-tts-plus","","future",[]):
            with self.assertRaises(ValueError): p.meter(wrong_model,u)

    def test_soft_overrun_preserves_real_receipt_not_hard_limit(self):
        for i,o,within in ((4096,128,True),(4096,138,True),(4096,139,False),(4097,128,False),(991808,138,False)):
            r=p.meter(p.TEXT_MODEL,{"prompt_tokens":i,"completion_tokens":o,"total_tokens":i+o})
            self.assertIs(p.within_trial_shape(r),within)
            self.assertEqual(r.gross_nano,800*i+2700*o)
        self.assertEqual(r.gross_nano,793819000)
        for i,o,within in ((256,600,True),(257,600,False),(256,601,False)):
            r=p.meter(p.TTS_MODEL,{"input_tokens":i,"output_tokens":o,"total_tokens":i+o})
            self.assertIs(p.within_trial_shape(r),within)
            self.assertEqual(r.gross_nano,1500*i+12000*o)
        self.assertFalse(p.within_trial_shape(p.MeterReceipt(p.TEXT_MODEL,1,1,0)))

    def test_month_plans_integer_arithmetic(self):
        for y in (1,5,10):
            s=p.scenarios(y)
            self.assertEqual((s["shortScenarioNano"],s["highScenarioNano"]),(223120000*y,797455000*y))
            self.assertLess(s["highScenarioNano"],s["softThresholdNano"])
            self.assertEqual((s["suggestedTextMonth"],s["suggestedTtsMonth"]),(125*y,45*y))
        for y in (False,0,-1,2,"1",5.0):
            with self.assertRaises(ValueError): p.scenarios(y)

    def test_cutover_carries_shared_money_counts_and_never_authorizes(self):
        a=dict(review_day=date(2026,12,22),old_quiesced=True,receipts_closed=True,provider_reconciled=True,
               retained_month_nano=100000000,supplier_month_nano=90000000,known_unbilled_nano=30000000,
               previous_month_text=100,previous_month_tts=44,previous_day_text=3,previous_day_tts=1)
        b=p.migration_preview(1,**a)
        self.assertEqual((b["canSend"],b["carriedNano"],b["remainingEstimatedNano"]),(False,120000000,680000000))
        self.assertEqual((b["remainingTextMonth"],b["remainingTtsMonth"],b["remainingTextDay"],b["remainingTtsDay"]),
                         (25,1,2,1))
        b=p.migration_preview(1,**(a|{"retained_month_nano":900000000,"previous_month_tts":100}))
        self.assertEqual((b["remainingEstimatedNano"],b["remainingTtsMonth"]),(0,0))
        for k,v in (("known_unbilled_nano",None),("old_quiesced",False),("previous_day_text",101),
                    ("receipts_closed",False),("provider_reconciled",False),("review_day",date(2027,1,22))):
            with self.subTest(key=k),self.assertRaises(ValueError): p.migration_preview(1,**(a|{k:v}))

    def test_offline_entry_point(self):
        r=subprocess.run([sys.executable,"-B","-m","amadeus.web_successor_pricing"],capture_output=True,
                         text=True,cwd=Path(__file__).resolve().parents[1],timeout=10,check=True)
        s=json.loads(r.stdout)
        self.assertEqual((s["requestsSent"],s["liveAccessVerified"],s["officialShapeExample"]["gross_nano"]),
                         (0,False,376500))
        self.assertEqual(len(s["plans"]),3)

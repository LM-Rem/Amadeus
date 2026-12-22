"""Isolated fixtures only: no account access, credentials, provider, audio, or network."""
from datetime import date, timedelta
import json
import multiprocessing
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from amadeus import web_soft_budget as soft
from amadeus import web_cost_reservation as strict
from amadeus.web_dashscope_text import DashScopeTextBackend
from amadeus.web_dashscope_tts import DashScopeTTSBackend

D = date(2026,12,22)
BASE = "https://ws-fixture.cn-beijing.maas.aliyuncs.com"
CHAT, TTS = BASE+strict.TEXT_ROUTE, BASE+strict.TTS_ROUTE
TOKENS = {"prompt_tokens":1000,"completion_tokens":96,"total_tokens":1096}
CHARS = {"characters":11,"input_tokens":0,"output_tokens":0}

def wire(obj): return json.dumps(obj,ensure_ascii=False).encode()

def text():
    backend = DashScopeTextBackend(endpoint=CHAT,model="qwen-flash",api_key="synthetic-secret",
                                     enabled=True,max_tokens=128,max_requests=1)
    return backend._request("qwen-flash","合成例，不要存储。")

def voice(s="こんにちは。"):
    backend = DashScopeTTSBackend(workspace="ws-fixture",model="qwen3-tts-flash",voice="Maia",
                                  api_key="synthetic-secret",enabled=True,max_requests=1)
    return wire(backend._speech_request(s)[0])

def compete(path, gate, queue):
    with patch.object(soft,"_today",return_value=D):
        ledger=soft.SoftBudget(path)
        gate.wait(10)
        try: queue.put(("ok", ledger.admit(TTS,voice())))
        except ValueError as exc: queue.put(("denied",str(exc)))

class DailySoftBudget(unittest.TestCase):
    def setUp(self):
        self.tmp=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.path=self.tmp/"soft-budget87.sqlite3"
        self.clock=self.enterContext(patch.object(soft,"_today",return_value=D))
        dns=self.enterContext(patch("socket.getaddrinfo",side_effect=AssertionError("offline only")))
        self.addCleanup(dns.assert_not_called)
        self.kw=dict(yuan=1,origin=BASE,consent=soft.CONSENT,opening_nano=0,previous_text=0,previous_tts=0)

    def create(self, **kwargs): return soft.SoftBudget.create(self.path,**(self.kw|kwargs))

    def review(self,ledger,**kwargs):
        s=ledger.status()
        params=dict(period=s["period"],through_ticket=s["latestTicket"],total_nano=0,
                    text_count=s["textAttempts"]+s["priorTextCount"],tts_count=s["ttsAttempts"]+s["priorTtsCount"],
                    complete=True,window_input_tokens=s["meteredInputTokens"],
                    window_output_tokens=s["meteredOutputTokens"],window_tts_chars=s["meteredTtsChars"])
        ledger.review_bill(**(params|kwargs))

    def test_cli_and_irreducible_upper_bound_are_distinct(self):
        cp=subprocess.run([sys.executable,"-B","-m","amadeus.web_soft_budget"],cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True,check=True,timeout=10)
        j=json.loads(cp.stdout)
        self.assertEqual((j["requestsSent"],[p["fullCountEstimatedNano"] for p in j["plans"]]),
                         (0,[792960000,3964800000,7929600000]))
        self.assertEqual(j["plans"][0]["shortScenarioNano"],380100000)
        self.assertEqual(strict._price(CHAT,wire(text())).fen,120)
        for args in ({"consent":""},{"opening_nano":None},{"yuan":True},{"origin":BASE+"/"},
                     {"previous_text":-1},{"previous_tts":False}):
            with self.subTest(args=args),self.assertRaises(ValueError): self.create(**args)
            self.assertFalse(self.path.exists())
        l=self.create()
        l.check_policy(yuan=1,origin=BASE)
        with self.assertRaises(ValueError): l.check_policy(yuan=5,origin=BASE)
        with self.assertRaises(FileExistsError): self.create()
        with self.assertRaisesRegex(ValueError,"foreign"): strict.CostLedger(self.path)

    def test_actual_payload_committed_before_single_send_and_no_body_storage(self):
        l=self.create()
        body=wire(text())
        def send(target,payload):
            self.assertEqual(target,CHAT); self.assertIs(body,payload)
            reopened=soft.SoftBudget(self.path)
            self.assertEqual((reopened.status()["textAttempts"],reopened.status()["unresolved"]),(1,1))
            with self.assertRaisesRegex(ValueError,"unreconciled"): reopened.admit(TTS,voice())
            return "synthetic-answer-private",TOKENS
        self.assertEqual(l.guarded_call(CHAT,body,send=send),"synthetic-answer-private")
        l.settle(l.admit(TTS,voice()),CHARS)
        s=l.status()
        self.assertEqual((s["unresolved"],s["reportedUsageListPriceNano"],s["estimatedReserveNano"]),
                         (0,294000+880000,806400+960000))
        data=self.path.read_bytes()
        for private in (b"synthetic-answer-private","不要存储".encode(),b"synthetic-secret",BASE.encode()):
            self.assertNotIn(private,data)

    def test_limits_invalid_request_and_rejection_before_transport(self):
        l=self.create(); blob=text()
        bad=[
            (CHAT,wire(blob|{"max_tokens":129})),(CHAT,wire(blob|{"tools":[]})),
            (CHAT,wire(blob|{"enable_thinking":True})),(CHAT,wire(blob|{"model":"qwen-plus"})),
            (CHAT,wire(blob|{"messages":[blob["messages"][0],{"role":"user","content":"汉"*1400}]})),
            (CHAT.replace("ws-fixture","ws-other"),wire(blob)),(TTS,voice("漢"*121)),(TTS,bytearray(voice()))]
        send=Mock()
        for t,b in bad:
            with self.subTest(t=t),self.assertRaises(ValueError): l.guarded_call(t,b,send=send)
        send.assert_not_called()
        self.assertEqual(l.status()["textAttempts"]+l.status()["ttsAttempts"],0)
        for _ in range(6): l.settle(l.admit(CHAT,wire(blob)),TOKENS)
        with self.assertRaisesRegex(ValueError,"hard_request_limit"): l.admit(CHAT,wire(blob))
        for _ in range(2): l.settle(l.admit(TTS,voice()),CHARS)
        with self.assertRaisesRegex(ValueError,"hard_request_limit"): l.admit(TTS,voice())
        self.clock.return_value=D+timedelta(days=1)
        l.settle(l.admit(CHAT,wire(blob)),TOKENS)
        self.clock.return_value=D
        with self.assertRaisesRegex(ValueError,"review_period"): l.admit(CHAT,wire(blob))

    def test_consumed_after_timeout_across_restart_resolve_without_refund(self):
        l=self.create(); err=Mock(side_effect=TimeoutError("synthetic"))
        with self.assertRaises(TimeoutError): l.guarded_call(TTS,voice(),send=err)
        err.assert_called_once(); l=soft.SoftBudget(self.path); s=l.status()
        self.assertEqual((s["unresolved"],s["ttsAttempts"]),(1,1))
        with self.assertRaisesRegex(ValueError,"unreconciled"): l.admit(CHAT,wire(text()))
        with self.assertRaisesRegex(ValueError,"verified"): l.recover_no_charge(1,provider_counted=False,operator_verified=False)
        l.recover_no_charge(1,provider_counted=False,operator_verified=True)
        self.assertTrue(l.status()["auditHold"]); self.assertEqual(l.status()["estimatedReserveNano"],960000)
        with self.assertRaisesRegex(ValueError,"unreconciled"): l.admit(TTS,voice())
        self.review(l,tts_count=0)
        l.settle(l.admit(TTS,voice()),CHARS)
        with self.assertRaisesRegex(ValueError,"hard_request_limit"): l.admit(TTS,voice())

    def test_inconsistent_or_missing_usage_latches_no_automatic_release(self):
        l=self.create(); p=wire(text())
        for raw in (None, {"characters":2}, TOKENS|{"total_tokens":1},TOKENS|{"prompt_tokens":True},
                    {"prompt_tokens":4097,"completion_tokens":1,"total_tokens":4098},
                    {"prompt_tokens":10,"completion_tokens":129,"total_tokens":139},
                    TOKENS|{"completion_tokens_details":{"reasoning_tokens":1}}):
            with self.subTest(raw=raw): self.assertIsNone(soft._usage("text",raw,4096,128))
        for raw in (None,{},{"characters":0},{"characters":13},{"characters":11,"input_tokens":1}):
            with self.subTest(raw=raw): self.assertIsNone(soft._usage("tts",raw,12,0))
        with self.assertRaisesRegex(ValueError,"usage_mismatch"):
            l.guarded_call(CHAT,p,send=lambda *_:("private",{}))
        l.fail(1)  # same disputed ticket stays blocked
        with self.assertRaisesRegex(ValueError,"unreconciled"): l.admit(TTS,voice())
        l.recover_receipt(1,TOKENS,operator_verified=True)
        with self.assertRaisesRegex(ValueError,"bill_mismatch"): self.review(l,text_count=2)
        self.assertTrue(l.status()["auditHold"])
        with self.assertRaisesRegex(ValueError,"bill_mismatch"): self.review(l,window_output_tokens=95)
        self.review(l,total_nano=294000)
        l.settle(l.admit(TTS,voice()),CHARS)
        with self.assertRaisesRegex(ValueError,"not_open"): l.settle(1,TOKENS)
        with self.assertRaisesRegex(ValueError,"stale_review"): self.review(l,through_ticket=1)

    def test_opening_and_bill_disagreement_stop_even_below_local_counts(self):
        l=self.create(opening_nano=799500000,previous_text=3)
        send=Mock()
        with self.assertRaisesRegex(ValueError,"soft_threshold_stop"): l.guarded_call(CHAT,wire(text()),send=send)
        send.assert_not_called()
        with self.assertRaisesRegex(ValueError,"complete_statement"): self.review(l,complete=False)
        with self.assertRaisesRegex(ValueError,"bill_mismatch"): self.review(l,total_nano=810000000)
        self.assertTrue(l.status()["auditHold"])
        with self.assertRaisesRegex(ValueError,"unreconciled"): l.admit(TTS,voice())

    def test_review_every_25_and_seven_days_monthly_cap_and_no_automatic_rollover(self):
        first=date(2027,1,1); self.clock.return_value=first
        l=self.create()
        for i in range(35):
            self.clock.return_value=first+timedelta(days=i//2)
            if i in (12,24): self.review(l)
            l.settle(l.admit(TTS,voice()),CHARS)
        with self.assertRaisesRegex(ValueError,"hard_request_limit"): l.admit(TTS,voice())
        self.clock.return_value=date(2027,1,21)
        with self.assertRaisesRegex(ValueError,"bill_review_due"): l.admit(CHAT,wire(text()))
        self.clock.return_value=date(2027,1,22)
        with self.assertRaisesRegex(ValueError,"price_card_review_required"): l.admit(CHAT,wire(text()))

    def test_new_period_requires_confirmed_final_bill_and_fresh_consent(self):
        l=self.create(yuan=5)
        for _ in range(25): l.settle(l.admit(CHAT,wire(text())),TOKENS)
        with self.assertRaisesRegex(ValueError,"bill_review_due"): l.admit(TTS,voice())
        self.review(l,total_nano=25*294000)
        self.clock.return_value=date(2027,1,1)
        with self.assertRaisesRegex(ValueError,"review_period"): l.admit(TTS,voice())
        fresh=dict(consent=soft.CONSENT,opening_nano=0,previous_text=0,previous_tts=0,previous_closed=True)
        with self.assertRaisesRegex(ValueError,"not_closed"): l.begin_month(**fresh)
        self.review(l,total_nano=25*294000)
        with self.assertRaisesRegex(ValueError,"consent"): l.begin_month(**(fresh|{"consent":""}))
        l.begin_month(**fresh)
        self.assertEqual(l.status()["period"],"2027-01")
        self.assertGreater(l.admit(TTS,voice()),25)

    def test_backup_identity_and_monotonic_revision(self):
        l=self.create()
        identity=l.status()["ledgerId"]
        self.assertEqual((len(identity),l.status()["revision"]),(32,1))
        self.assertEqual(l.admit(TTS,voice()),1)
        self.assertEqual(l.status()["revision"],2)
        with self.assertRaisesRegex(ValueError,"unreconciled"): l.admit(TTS,voice())
        self.assertEqual(l.status()["revision"],2)
        l.fail(1); l.fail(1)
        self.assertEqual(l.status()["revision"],3)
        l.recover_receipt(1,CHARS,operator_verified=True)
        self.assertEqual(l.status()["revision"],4)
        self.review(l,total_nano=880000)
        self.assertEqual((l.status()["ledgerId"],l.status()["revision"]),(identity,5))

    def test_two_processes_only_one_in_flight_across_types(self):
        self.create()
        ctx=multiprocessing.get_context("spawn"); gate=ctx.Event(); q=ctx.Queue()
        ps=[ctx.Process(target=compete,args=(str(self.path),gate,q)) for _ in range(3)]
        try:
            for p in ps: p.start()
            gate.set()
            result=[q.get(timeout=20) for _ in ps]
            for p in ps: p.join(20); self.assertEqual(p.exitcode,0)
            self.assertEqual(sorted(result),[("denied","unreconciled")]*2+[("ok",1)])
        finally:
            for p in ps:
                if p.is_alive(): p.terminate(); p.join()
            q.close()

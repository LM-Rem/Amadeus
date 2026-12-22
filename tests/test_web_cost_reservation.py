"""No network, credentials, production DB or wall-clock-dependent rate assumptions."""
from contextlib import closing
from datetime import date
import json
import multiprocessing
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from amadeus import web_cost_reservation as r
from amadeus.web_cloud_budget import RequestBudget

D=date(2026,12,22)
HOST="https://ws-fixture.cn-beijing.maas.aliyuncs.com"
SPEECH=HOST+r.TTS_ROUTE
CHAT=HOST+r.TEXT_ROUTE
TEXT={"model":"qwen-flash","stream":False,"n":1,"max_tokens":128,"enable_thinking":False,
      "enable_search":False,"response_format":{"type":"json_object"},"messages":[
      {"role":"system","content":"合成系统文字。"},{"role":"user","content":"合成测试文字。"}]}


def blob(obj): return json.dumps(obj,ensure_ascii=False).encode()


def voice(s="こんにちは。"):
    return blob({"model":"qwen3-tts-flash","input":{"voice":"Maia","language_type":"Japanese","text":s}})


def compete(path,start,result):
    with patch.object(r,"_today",return_value=D):
        ledger=r.CostLedger(path)
        start.wait(5)
        accepted=0
        for _ in range(3):
            try:
                ledger.reserve(SPEECH,voice()); accepted+=1
            except ValueError as exc:
                if str(exc)!="cost_budget_exhausted": raise
        result.put(accepted)


class ConservativeCost(unittest.TestCase):
    def setUp(self):
        self.folder=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.path=self.folder/"cost.sqlite"
        self.clock=self.enterContext(patch.object(r,"_today",return_value=D))
        self.dns=self.enterContext(patch("socket.getaddrinfo",side_effect=AssertionError("no network")))
        self.addCleanup(self.dns.assert_not_called)

    def test_fixed_rate_upper_and_no_unsafe_text_discount(self):
        self.assertEqual(r.quote(CHAT,blob(TEXT)),r.Quote("text",997952,128,120))
        for n in (1,80,128):
            self.assertEqual(r.quote(CHAT,blob({**TEXT,"max_tokens":n})).output_upper,n)
        self.assertEqual(r.quote(SPEECH,voice()),r.Quote("tts",12,0,1))  # observed units 11, not assumed 6
        self.assertEqual(r.quote(SPEECH,voice("漢"*120)),r.Quote("tts",240,0,2))
        self.assertEqual(r.quote(SPEECH,voice("あ"*62)).fen,1)
        self.assertEqual(r.quote(SPEECH,voice("あ"*63)).fen,2)
        ledger=r.CostLedger.create(self.path,opening_fen=0); call=Mock()
        with self.assertRaisesRegex(ValueError,"exhausted"):
            ledger.guarded_call(CHAT,blob(TEXT),send=call)
        call.assert_not_called(); self.assertEqual(ledger.status()["textAttempts"],0)

    def test_deny_unpriced_or_mutable_payload(self):
        unsafe=[(CHAT,blob({**TEXT,k:v})) for k,v in (("tools",[]),("enable_search",True),
                ("model","qwen-plus"),("n",True),("stream",True),("max_tokens",129),
                ("response_format",{}),("messages",TEXT["messages"]+[{"role":"assistant","content":"hi"}]))]
        unsafe.extend((SPEECH,voice(v)) for v in (""," ","漢"*121,"😀","ｱ","か\u3099","<speak>声</speak>","x\n"))
        unsafe.extend(((SPEECH,voice().replace(b'"Maia"',b'"Clone"')),
                       (SPEECH.replace("cn-beijing","ap-southeast-1"),voice()),
                       (SPEECH+"?q",voice()),(CHAT,bytearray(blob(TEXT))),
                       (CHAT,b'{"model":"a","model":"b"}')))
        for target,body in unsafe:
            with self.subTest(target=target),self.assertRaises(ValueError): r.quote(target,body)
        self.clock.return_value=date(2027,1,22)
        with self.assertRaisesRegex(ValueError,"review_required"): r.quote(SPEECH,voice())

    def test_precommit_failure_retained_no_retry_no_content_logged(self):
        ledger=r.CostLedger.create(self.path,opening_fen=89)
        body=voice("未保存秘密"); attempts=[]
        def fail(target,payload):
            self.assertIs(body,payload); self.assertEqual(target,SPEECH)
            attempts.append(1)
            self.assertEqual(r.CostLedger(self.path).status()["reservedTtsFen"],1)
            raise TimeoutError("uncertain remote completion")
        with self.assertRaises(TimeoutError): ledger.guarded_call(SPEECH,body,send=fail)
        with self.assertRaisesRegex(ValueError,"exhausted"): ledger.guarded_call(SPEECH,body,send=fail)
        self.assertEqual(attempts,[1])
        self.assertNotIn("未保存秘密".encode(),self.path.read_bytes())
        self.assertEqual([p.name for p in self.folder.iterdir()],[self.path.name])
        with self.assertRaises(FileExistsError): r.CostLedger.create(self.path,opening_fen=0)

    def test_day_month_reconciliation_and_clock_rollback(self):
        ledger=r.CostLedger.create(self.path,opening_fen=87)
        ledger.reserve(SPEECH,voice())
        self.clock.return_value=date(2026,12,31)
        reopened=r.CostLedger(self.path); reopened.reserve(SPEECH,voice())
        self.assertEqual(reopened.status()["remainingFen"],1)
        self.clock.return_value=D
        with self.assertRaisesRegex(ValueError,"rollback"): reopened.reserve(SPEECH,voice())
        self.clock.return_value=date(2027,1,1)
        with self.assertRaisesRegex(ValueError,"reconciliation"): reopened.reserve(SPEECH,voice())
        reopened.begin_month(opening_fen=89)
        with self.assertRaisesRegex(ValueError,"cannot_reset_period"): reopened.begin_month(opening_fen=0)
        reopened.reserve(SPEECH,voice())
        self.clock.return_value=date(2027,1,22)
        with self.assertRaisesRegex(ValueError,"review_required"): reopened.reserve(SPEECH,voice())
        with closing(sqlite3.connect(self.path)) as db, db:
            rows=db.execute("SELECT m,opening,tts_fen FROM months ORDER BY m").fetchall()
            self.assertEqual(rows,[("2026-12",87,2),("2027-01",89,1)])

    def test_concurrent_processes_cannot_overspend(self):
        ledger=r.CostLedger.create(self.path,opening_fen=86)
        ctx=multiprocessing.get_context("spawn"); start=ctx.Event(); result=ctx.Queue()
        workers=[ctx.Process(target=compete,args=(str(self.path),start,result)) for _ in range(3)]
        try:
            for p in workers: p.start()
            start.set()
            self.assertEqual(sum(result.get(timeout=15) for _ in workers),4)
            for p in workers: p.join(15); self.assertEqual(p.exitcode,0)
            self.assertEqual((ledger.status()["reservedTtsFen"],ledger.status()["remainingFen"]),(4,0))
        finally:
            for p in workers:
                if p.is_alive(): p.terminate();p.join()
            result.close()

    def test_missing_foreign_bad_amount_and_corrupt_state_refused(self):
        with self.assertRaises(ValueError): r.CostLedger(self.path)
        for v in (None,True,100.0,101,-1):
            with self.assertRaises(ValueError): r.CostLedger.create(self.path,opening_fen=v)
        other=self.folder/"amb1.sqlite"
        legacy=RequestBudget.create(other,daily=2,monthly=5)
        with self.assertRaisesRegex(ValueError,"foreign_cost_ledger"): r.CostLedger(other)
        self.assertEqual(legacy.usage()["remaining"],2)
        ledger=r.CostLedger.create(self.path,opening_fen=100)
        with self.assertRaisesRegex(ValueError,"exhausted"): ledger.reserve(SPEECH,voice())
        with closing(sqlite3.connect(self.path)) as db, db: db.execute("UPDATE months SET tts_fen=-1")
        with self.assertRaisesRegex(ValueError,"invalid_cost_totals"): ledger.reserve(SPEECH,voice())

    def test_cli_is_offline_only(self):
        root=Path(__file__).resolve().parents[1]
        res=subprocess.run([sys.executable,"-B","-X","utf8","-m","amadeus.web_cost_reservation"],
                           cwd=root,capture_output=True,text=True,timeout=15)
        self.assertEqual((res.returncode,res.stderr),(0,"")); data=json.loads(res.stdout)
        self.assertEqual((data["card"],data["requestsSent"],data["safetyFen"]),(r.CARD,0,10))
        if "text" in data: self.assertEqual((data["text"]["fen"],data["tts"]["fen"]),(120,1))

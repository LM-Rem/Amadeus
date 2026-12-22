"""Isolated, synthetic AMS97 money/state migration, metering, retired donors and crash recovery."""
from contextlib import closing
from datetime import date,datetime
import hashlib
import json
import multiprocessing
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from amadeus import web_successor_budget as b, web_soft_budget as old, web_cost_reservation as strict
from amadeus import web_qwen38_text as text, web_qwen_audio31 as audio
from amadeus.web_cloud_budget import RequestBudget
from tests.successor_budget_fixture import make_ledger

D=date(2026,12,22); BASE="https://ws-fixture.cn-beijing.maas.aliyuncs.com"
U={"input_tokens":11,"output_tokens":30,"total_tokens":41}
T={"prompt_tokens":12,"completion_tokens":25,"total_tokens":37}
def req(voice):
    if voice:
        q=audio.build_request("ws-fixture","確認します。")
        return "https://"+q.host+q.path,q.body
    q=text.prepare(workspace="ws-fixture",region=text.REGION,model=text.MODEL,current_text="合成问题",consent=text.CONSENT)
    return q.target,q.body
def worker(path,gate,queue,v):
    with patch.object(b,"_today",return_value=D):
        l=b.SuccessorLedger(path); gate.wait(10)
        try: queue.put(("ok",l.admit(*req(v))))
        except ValueError as e: queue.put(("no",str(e)))

class SuccessorBudgetTests(unittest.TestCase):
    def setUp(self):
        self.tmp=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.d=self.tmp/"state";self.d.mkdir(mode=0o700)
        self.p=self.d/b.NAME;self.src=self.d/"cost-soft.sqlite3"
        self.clock=self.enterContext(patch.object(b,"_today",return_value=D))
        self.enterContext(patch.object(old,"_today",return_value=D))
        self.enterContext(patch.object(strict,"_today",return_value=D))
        self.enterContext(patch.object(RequestBudget,"_now",return_value=datetime(2026,12,22,12,tzinfo=b.ZONE)))
    def legacy(self,*,opening=0,mt=0,ms=0):
        return old.SoftBudget.create(self.src,origin=BASE,yuan=1,consent=old.CONSENT,opening_nano=opening,
                                     previous_text=mt,previous_tts=ms)
    def review_old(self,l):
        s=l.status()
        l.review_bill(period=s["period"],through_ticket=s["latestTicket"],total_nano=0,
                      text_count=s["textAttempts"]+s["priorTextCount"],tts_count=s["ttsAttempts"]+s["priorTtsCount"],
                      window_input_tokens=s["meteredInputTokens"],window_output_tokens=s["meteredOutputTokens"],
                      window_tts_chars=s["meteredTtsChars"],complete=True)
    def args(self):
        # Real ops must instead take these externally pinned digests from latest independent checkpoint.
        return dict(origin=BASE,yuan=1,consent=b.CONSENT,old_routes_disabled=True,provider_reconciled=True,
                    anchors={f:hashlib.sha256((self.d/f).read_bytes()).hexdigest()
                             for f,_ in b.DONORS.values() if (self.d/f).exists()},supplier_month_nano=0,
                    known_unbilled_nano=0,previous_month_text=0,previous_month_tts=0,previous_day_text=0,previous_day_tts=0)
    def migrate(self,**kw):return b.SuccessorLedger.migrate(self.p,**(self.args()|kw))
    def review(self,l,**kw):
        s=l.status()
        args=dict(period=s["period"],through_ticket=s["latestTicket"],complete=True,supplier_total_nano=0,
                  window_text_count=s["textAttempts"],window_tts_count=s["ttsAttempts"],
                  text_input_tokens=s["meteredTextInputTokens"],text_output_tokens=s["meteredTextOutputTokens"],
                  tts_input_tokens=s["meteredTtsInputTokens"],tts_output_tokens=s["meteredTtsOutputTokens"])
        l.review_bill(**(args|kw))
    def test_three_donors_retired_both_kinds_share_month_day_and_money(self):
        l=self.legacy(opening=30000000,mt=2)
        oldbody=json.dumps({"model":"qwen3-tts-flash","input":{"text":"こんにちは。","voice":"Maia","language_type":"Japanese"}}).encode()
        for _ in range(2):l.settle(l.admit(BASE+strict.TTS_ROUTE,oldbody),{"characters":11})
        self.review_old(l)
        sl=strict.CostLedger.create(self.d/"cost-strict.sqlite3",opening_fen=4);sl.reserve(BASE+strict.TTS_ROUTE,oldbody)
        pool=RequestBudget.create(self.d/"budget.sqlite3",daily=12,monthly=16)
        pool.reserve("text")
        ledger=self.migrate(supplier_month_nano=47000000,known_unbilled_nano=10000000,previous_month_tts=4,previous_day_tts=1)
        s=ledger.status();self.assertEqual((s["carriedNano"],s["carriedMonthText"],s["carriedMonthTts"],s["carriedDayTts"]),
                                           (57000000,2,4,3))
        self.assertEqual((s["textAttempts"],s["ttsAttempts"],s["meteredTtsInputTokens"]),(0,0,0))
        for call in (l.status,sl.status,pool.usage):
            with self.assertRaises(ValueError):call()
        with self.assertRaisesRegex(ValueError,"hard_request_limit"):ledger.admit(*req(True))
        self.assertTrue(ledger.settle(ledger.admit(*req(False)),T))
        with self.assertRaisesRegex(ValueError,"existing_or_foreign_destination"):self.migrate()

    def test_refuse_unresolved_unreviewed_stale_incomplete_digest_wrong_workspace(self):
        l=self.legacy()
        with self.assertRaisesRegex(ValueError,"explicit_cutover_required"):self.migrate(provider_reconciled=False)
        with self.assertRaisesRegex(ValueError,"legacy_policy_mismatch"):self.migrate(origin=BASE.replace("fixture","other"))
        with self.assertRaisesRegex(ValueError,"latest_exact"):self.migrate(anchors={})
        with self.assertRaisesRegex(ValueError,"stale_or_substituted"):self.migrate(anchors={self.src.name:"0"*64})
        bod=json.dumps({"model":"qwen3-tts-flash","input":{"text":"こんにちは。","voice":"Maia","language_type":"Japanese"}}).encode()
        tick=l.admit(BASE+strict.TTS_ROUTE,bod)
        with self.assertRaisesRegex(ValueError,"requires_final_review"):self.migrate()
        l.settle(tick,{"characters":11})
        with self.assertRaisesRegex(ValueError,"requires_final_review"):self.migrate()
        self.review_old(l)
        with closing(sqlite3.connect(self.src)) as db:self.assertEqual(db.execute("PRAGMA journal_mode=WAL").fetchone()[0],"wal")
        with self.assertRaisesRegex(ValueError,"journal"):self.migrate()

    def test_real_body_binding_bad_targets_and_cancel_stop_across_restart(self):
        l=make_ledger(self.d)
        target,body=req(False)
        for a,v in ((target,body.replace(b'qwen3.8-flash',b'qwen-flash')),(target,body+b' '),
                    (target.replace("fixture","other"),body),(target+"?x",body),(target,bytearray(body))):
            with self.assertRaises(ValueError):l.admit(a,v)
        tid=l.admit(target,body);l.fail(tid)
        l=b.SuccessorLedger(self.p)
        with self.assertRaisesRegex(ValueError,"unreconciled"):l.admit(*req(True))
        l.recover_no_charge(tid,operator_verified=True,provider_counted=False)
        with self.assertRaisesRegex(ValueError,"unreconciled"):l.admit(*req(True))
        self.review(l,window_text_count=0)
        self.assertTrue(l.settle(l.admit(*req(True)),U))
        s=l.status();self.assertEqual((s["textAttempts"],s["ttsAttempts"],s["meteredTtsInputTokens"],s["reportedUsageListPriceNano"]),
                                     (1,1,11,376500))
        for f in (self.src,self.p):
            self.assertNotIn("合成问题".encode(),f.read_bytes())

    def test_out_of_shape_receipt_retains_real_gross_and_mismatched_usage_holds(self):
        l=make_ledger(self.d)
        r=b.price.meter(b.price.TTS_MODEL,{"input_tokens":256,"output_tokens":601,"total_tokens":857})
        self.assertFalse(l.settle(l.admit(*req(True)),r))
        self.assertTrue(l.status()["auditHold"]);self.assertEqual(l.status()["retainedNano"],r.gross_nano)
        with self.assertRaisesRegex(ValueError,"supplier_statement_mismatch"):self.review(l,tts_output_tokens=600)
        self.review(l);tick=l.admit(*req(False))
        with self.assertRaisesRegex(ValueError,"receipt_unverified"):l.settle(tick,U)
        self.assertEqual(l.status()["unresolved"],1)
        l.recover_receipt(tick,T,operator_verified=True)
        self.assertTrue(l.status()["auditHold"])
        self.review(l)
        self.assertFalse(l.settle(l.admit(*req(False)),T,review=True))
        self.assertEqual(l.status()["meteredTextInputTokens"],24)

    def test_duplicate_branch_rollback_and_revived_donor_rejected(self):
        self.legacy();self.review_old(old.SoftBudget(self.src))
        backup=self.tmp/"legacy-before.sqlite3";shutil.copy2(self.src,backup)
        l=self.migrate(); start=l.checkpoint()
        other=self.tmp/"branch";shutil.copytree(self.d,other)
        branch=b.SuccessorLedger(other/b.NAME)
        s=l.admit(*req(True));l.settle(s,U); latest=l.checkpoint()
        branch.settle(branch.admit(*req(False)),T)
        self.assertTrue(branch.verify_floor(start))
        with self.assertRaisesRegex(ValueError,"divergent"):branch.verify_floor(latest)
        branch.settle(branch.admit(*req(True)),U)
        with self.assertRaisesRegex(ValueError,"divergent"):branch.verify_floor(latest)
        self.assertTrue(l.verify_floor(start))
        with closing(sqlite3.connect(other/b.NAME)) as db,db:db.execute("UPDATE attempts SET gross=0 WHERE id=1")
        with self.assertRaisesRegex(ValueError,"damaged"):branch.status()
        shutil.copy2(backup,self.src)
        with self.assertRaisesRegex(ValueError,"donor_missing_restored_or_active"):l.admit(*req(False))

    def test_new_month_never_resets_missing_statement_or_date_rollback(self):
        l=make_ledger(self.d);l.settle(l.admit(*req(False)),T);self.review(l)
        self.clock.return_value=date(2027,1,1)
        with self.assertRaisesRegex(ValueError,"reconcile_period"):l.admit(*req(False))
        args=dict(consent=b.CONSENT,previous_closed=True,opening_nano=7000000,previous_month_text=2,previous_month_tts=1,
                  previous_day_text=2,previous_day_tts=1)
        with self.assertRaisesRegex(ValueError,"previous_month_not_closed"):l.begin_month(**args)
        self.review(l)
        l.begin_month(**args)
        self.assertEqual((l.status()["carriedNano"],l.status()["carriedDayText"],l.status()["latestTicket"]),(7000000,2,1))
        l.settle(l.admit(*req(True)),U)
        with self.assertRaisesRegex(ValueError,"hard_request_limit"):l.admit(*req(True))
        self.clock.return_value=D
        with self.assertRaisesRegex(ValueError,"reconcile_period"):l.admit(*req(False))

    def test_carried_cost_and_pooled_budget_cannot_be_reissued(self):
        self.legacy()
        self.review_old(old.SoftBudget(self.src))
        RequestBudget.create(self.d/"budget.sqlite3",daily=2,monthly=2)
        l=self.migrate(supplier_month_nano=798_000_000)
        with self.assertRaisesRegex(ValueError,"soft_threshold_stop"):l.admit(*req(False))
        self.assertEqual(l.status()["textAttempts"],0)
        with self.assertRaisesRegex(ValueError,"soft_threshold_stop"):l.admit(*req(True))

    def test_known_pooled_limit_survives_and_new_donor_prevents_sending(self):
        self.legacy();self.review_old(old.SoftBudget(self.src))
        pool=RequestBudget.create(self.d/"budget.sqlite3",daily=2,monthly=2)
        pool.reserve("text")
        l=self.migrate()
        self.assertTrue(l.settle(l.admit(*req(True)),U))
        with self.assertRaisesRegex(ValueError,"hard_request_limit"):l.admit(*req(False))
        self.clock.return_value=date(2026,12,23)
        with self.assertRaisesRegex(ValueError,"hard_request_limit"):l.admit(*req(False))
        floor=l.checkpoint()
        self.assertIsInstance(b.SuccessorLedger.open_checked(self.p,floor=floor,origin=BASE,yuan=1),b.SuccessorLedger)
        with self.assertRaisesRegex(ValueError,"foreign_or_missing_floor"):
            b.SuccessorLedger.open_checked(self.p,floor={},origin=BASE,yuan=1)
        strict.CostLedger.create(self.d/"cost-strict.sqlite3",opening_fen=0)
        with self.assertRaisesRegex(ValueError,"donor_set_changed"):l.admit(*req(False))

    def test_completed_day_month_counts_are_carried_without_supplier_success_refunds(self):
        self.legacy();self.review_old(old.SoftBudget(self.src))
        l=self.migrate(previous_month_text=125,previous_month_tts=45,previous_day_text=0,previous_day_tts=0)
        with self.assertRaisesRegex(ValueError,"hard_request_limit"):l.admit(*req(False))
        with self.assertRaisesRegex(ValueError,"hard_request_limit"):l.admit(*req(True))
        self.clock.return_value=date(2026,12,23)
        with self.assertRaisesRegex(ValueError,"hard_request_limit"):l.admit(*req(False))

    def test_inspection_only_is_readable_not_active_or_migratable(self):
        self.legacy();self.review_old(old.SoftBudget(self.src))
        marker=self.d/"INSPECTION_ONLY";marker.touch()
        with self.assertRaisesRegex(ValueError,"inspection_copy_cannot_be_migrated"):self.migrate()
        self.assertFalse(self.p.exists());marker.unlink()
        l=self.migrate();f=l.checkpoint();marker.touch()
        before=self.p.read_bytes(),self.src.read_bytes()
        self.assertEqual(b.inspect_checkpoint(self.p,floor=f),f)
        self.assertEqual((self.p.read_bytes(),self.src.read_bytes()),before)
        with self.assertRaisesRegex(ValueError,"inspection_copy_cannot_be_active"):l.admit(*req(True))
        with self.assertRaisesRegex(ValueError,"inspection_copy_cannot_be_active"):
            b.SuccessorLedger.open_checked(self.p,floor=f,yuan=1,origin=BASE)

    def test_process_competition_single_open_claim(self):
        l=make_ledger(self.d)
        ctx=multiprocessing.get_context("spawn");gate=ctx.Event();q=ctx.Queue()
        ps=[ctx.Process(target=worker,args=(str(self.p),gate,q,i%2==0)) for i in range(3)]
        try:
            for p in ps:p.start()
            gate.set()
            res=[q.get(timeout=25) for p in ps]
            for p in ps:p.join(25);self.assertEqual(p.exitcode,0)
            self.assertEqual(sorted(res),[("no","unreconciled")]*2+[("ok",1)])
            self.assertEqual(l.status()["unresolved"],1)
        finally:
            for p in ps:
                if p.is_alive():p.terminate();p.join()
            q.close()

    def crash(self,point):
        self.legacy();self.review_old(old.SoftBudget(self.src))
        strict.CostLedger.create(self.d/"cost-strict.sqlite3",opening_fen=2)
        RequestBudget.create(self.d/"budget.sqlite3",daily=3,monthly=5)
        args=self.args()
        code=("import json,os,sys; from datetime import date,datetime;from amadeus import web_successor_budget as b;"
              "b._today=lambda:date(2026,12,22);b._fault=lambda p: os._exit(77) if p==sys.argv[2] else None;"
              "b.SuccessorLedger.migrate(sys.argv[1],**json.loads(sys.argv[3]))")
        p=subprocess.run([sys.executable,"-B","-c",code,str(self.p),point,json.dumps(args)],cwd=Path(__file__).resolve().parents[1],
                         timeout=20,capture_output=True)
        self.assertEqual(p.returncode,77,p.stderr)
        return args
    def test_process_death_before_commit_donors_stay_active(self):
        args=self.crash("donors_retired_before_commit")
        self.assertEqual(old.SoftBudget(self.src).status()["textAttempts"],0)
        self.assertEqual(strict.CostLedger(self.d/"cost-strict.sqlite3").status()["openingFen"],2)
        self.assertEqual(RequestBudget(self.d/"budget.sqlite3").usage()["remaining"],3)
        with self.assertRaises((ValueError,sqlite3.Error)):b.SuccessorLedger(self.p)
        # Never recalculate the original checkpoint to make a failed migration pass.
        l=b.SuccessorLedger.migrate(self.p,**args);self.assertEqual(l.status()["revision"],1)
    def test_process_death_after_commit_donors_reject_even_without_ack(self):
        self.crash("committed")
        with self.assertRaises(ValueError):old.SoftBudget(self.src)
        with self.assertRaises(ValueError):strict.CostLedger(self.d/"cost-strict.sqlite3")
        with self.assertRaises(ValueError):RequestBudget(self.d/"budget.sqlite3")
        l=b.SuccessorLedger(self.p)
        self.assertEqual(l.status()["revision"],1)
        self.assertTrue(l.settle(l.admit(*req(False)),T))

"""#180 synthetic AMF1 records and an isolated QQ outbox. No network/model/account."""
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from uuid import uuid4

from amadeus.qq_proactive import PCProactiveDecision, QQProactiveOutbox
from amadeus.qq_proactive_daily import QQDailySources
from amadeus.web_live_proactive import LiveProactive
from amadeus.web_provider_service import _Pair


TZ = timezone(timedelta(hours=8))


class DailySourceTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = int(datetime(2026,12,23,11,0,tzinfo=TZ).timestamp())
        self.pair = _Pair(self.root/"synthetic.db","cloud")
        self.addCleanup(self.pair.stop)
        self.pair.store._clock = lambda:self.now*1000
        self.pair.store._anchor = None
        self.live = LiveProactive(self.pair,self.root,now_fn=lambda:datetime.fromtimestamp(self.now,TZ))
        self.sources = QQDailySources(self.live, memory_enabled=True,clock=lambda:self.now)
        self.box = QQProactiveOutbox(self.root/"outbox.sqlite","test-owner",clock=lambda:self.now)
        self.box.set_enabled("test-owner",True)
        self.sent = []

    def chat(self, prompt, answer="そうだね。｜答复中的合成秘密不应被转发。", refs=()):
        op = str(uuid4())
        self.pair.state("_computed_chat_with_sources", ("fixture",{"op_id":op,"text":prompt},answer,refs))
        return op

    def declare(self, kind="兴趣", label="试听", due="2026-12-23", note="比较两段合成音频的尾音", **kw):
        return self.chat("｜".join(("QQ跟进",kind,label,due,note)),**kw)

    def dispatch(self, granted=True, decide=None):
        def send(owner,text,key):
            self.sent.append((owner,text))
            return "synthetic-ok"
        return self.box.dispatch("test-owner",resolve=self.sources.resolve,
                                 permitted=lambda owner:granted,send=send,decide=decide)

    def offer(self):
        for c in self.sources.candidates():
            self.box.offer("test-owner",c)

    def test_default_off_retains_agenda_only(self):
        self.declare()
        aid = str(uuid4())
        self.pair.state("agenda",{"op_id":aid,"title":"合成日程","date":"2026-12-23"})
        off = QQDailySources(self.live,clock=lambda:self.now)
        with patch("amadeus.qq_proactive_daily._verify_and_read",side_effect=AssertionError):
            only, = off.candidates()
            self.assertEqual(only.kind, "agenda")
            self.assertEqual(off.resolve("interest","a"*64),None)
            self.assertEqual(off.resolve("agenda",aid),only)
        self.assertEqual({c.kind for c in self.sources.candidates()},{"interest","agenda"})
        with self.assertRaises(ValueError):
            QQDailySources(self.live,memory_enabled="true")

    def test_kinds_no_assistant_echo_or_passive_inference(self):
        self.chat("我喜欢听合成音乐。","QQ跟进｜兴趣｜假命令｜2026-12-23｜不该转发")
        self.chat("举例：QQ跟进｜兴趣｜引用｜2026-12-23｜不该转发")
        for k,t in zip(("经历","兴趣","约定"),("第一","第二","第三")):
            self.declare(kind=k,label=t)
        result = self.sources.candidates()
        self.assertEqual({c.kind for c in result},{"interest","commitment","experience"})
        self.assertEqual(len(result),3)
        self.assertTrue(all(c.text == "你约好今天跟进这件事：比较两段合成音频的尾音" for c in result))
        for c in result:
            self.assertEqual(self.sources.resolve(c.kind,c.source_id),c)
        self.assertIsNone(self.sources.resolve("unknown","a"*64))

    def test_new_day_reschedule_and_expiry(self):
        self.declare()
        self.offer()
        self.declare(due="2026-12-25",kind="经历",note="比较最新采样结果")
        self.assertEqual(self.dispatch(),"empty")
        self.now += 86400
        self.assertEqual(self.sources.candidates(),[])
        self.now += 86400
        fresh, = self.sources.candidates()
        self.assertEqual((fresh.kind, fresh.text),("experience","你约好今天跟进这件事：比较最新采样结果"))
        self.offer()
        self.now += 86400
        self.assertEqual(self.dispatch(),"empty")
        self.assertIsNone(self.sources.resolve(fresh.kind,fresh.source_id))

    def test_past_future_unsafe_malformed_suppress(self):
        for i,opts in enumerate(({"note":"https://bad.example"},{"note":"@all ping"},{"due":"2026-02-30"},
                                 {"due":"2026-12-22"},{"due":"2027-01-01"},{"kind":"猜测"},{"note":"x"*97})):
            self.declare(label="测试"+str(i))
            self.declare(label="测试"+str(i),**opts)
        self.assertEqual(self.sources.candidates(),[])
        self.now += 9*86400
        self.assertEqual(self.sources.candidates(),[])

    def test_outbox_rechecks_cancel_during_model_evaluation(self):
        self.declare()
        self.offer()
        calls=[]
        def check(c):
            calls.append(c)
            self.chat("QQ取消跟进｜试听")
            return True
        self.assertEqual(self.dispatch(decide=check),"cancelled")
        self.assertEqual(len(calls),1)
        self.assertEqual(self.sent,[])
        self.assertEqual(self.sources.candidates(),[])

    def test_stale_newer_declaration_never_revives_older(self):
        aid=str(uuid4())
        self.pair.state("agenda",{"op_id":aid,"title":"合成计划","date":"2026-12-24"})
        self.declare(kind="经历")
        self.declare(kind="兴趣",refs=((aid,"cloud",aid),))
        self.offer()
        self.pair.state("agenda",{"op_id":str(uuid4()),"id":aid,"title":"合成计划","date":"2026-12-26"})
        self.assertEqual(self.dispatch(),"empty")
        self.assertEqual(self.sources.candidates(),[])
        self.pair.state("delete",{"op_id":str(uuid4()),"id":aid})
        self.assertEqual(self.sources.candidates(),[])

    def test_duplicate_after_restart_and_private_gate(self):
        self.declare()
        c, = self.sources.candidates()
        self.offer()
        self.assertEqual(self.dispatch(granted=False),"unconfirmed_permission")
        self.box.note_activity("test-owner")
        self.assertEqual(self.dispatch(),"recent_activity")
        self.now += 1801
        self.assertEqual(self.dispatch(),"sent")
        self.box = QQProactiveOutbox(self.root/"outbox.sqlite","test-owner",clock=lambda:self.now)
        self.assertEqual(self.box.offer("test-owner",c),"duplicate")
        self.assertEqual(self.dispatch(),"daily_limit")
        self.assertEqual(self.sent,[("test-owner",c.text)])
        self.assertNotIn(c.text.encode(),self.box.path.read_bytes())

    def test_rollback_refuses_verified_source(self):
        self.declare()
        self.offer()
        self.pair.ledger.current=replace(self.pair.ledger.current,head_floor=self.pair.store.head()+2)
        self.assertEqual(self.dispatch(),"source_unavailable")
        self.assertEqual(self.sent,[])

    def test_pc_silence_no_fabricated_text_or_repeated_call(self):
        self.declare(kind="约定")
        msgs = []
        def fake(model, messages, stop, timeout):
            msgs.extend(messages)
            return "今は黙っておく。｜沉默：SILENCE。", "neutral"
        server=SimpleNamespace(live_settings=SimpleNamespace(get=lambda:{"llm":{"provider":"pc_local","model":"fixture"}}),
                pc_bridge=SimpleNamespace(catalog=lambda:{"online":True,"llm_models":["fixture"]},run_llm=fake))
        decision=PCProactiveDecision(server,enabled=True,granted=lambda:True)
        self.offer()
        self.assertEqual(self.dispatch(decide=decision),"silent")
        self.offer()
        self.assertEqual(self.dispatch(decide=decision),"empty")
        self.assertEqual(len(msgs),2)
        self.assertNotIn("合成秘密",str(msgs))
        self.assertNotIn("test-owner",str(msgs))
        self.assertEqual(self.sent,[])

    def test_explicit_commitment_wins_over_generic_at_same_expiry(self):
        aid = str(uuid4())
        self.pair.state("agenda",{"op_id":aid,"title":"合成普通安排","date":"2026-12-23"})
        self.offer()  # generic queued first
        self.declare(kind="兴趣",label="样品甲")
        self.declare(kind="约定",label="样品乙",note="补上已说好的合成比较")
        self.offer()
        self.assertEqual(self.dispatch(),"sent")
        self.assertEqual(self.sent,[("test-owner","你约好今天跟进这件事：补上已说好的合成比较")])
        self.assertEqual(self.dispatch(),"daily_limit")

    def test_bounded_scan_does_not_reach_an_old_grant(self):
        self.declare()
        for i in range(3):
            self.chat("这是无关的合成普通消息"+str(i))
        with patch("amadeus.qq_proactive_daily._LIMIT",3):
            self.assertEqual(self.sources.candidates(),[])
            self.declare(note="更新合成试听结果")
            self.assertEqual(len(self.sources.candidates()),1)


if __name__=="__main__":
    unittest.main()

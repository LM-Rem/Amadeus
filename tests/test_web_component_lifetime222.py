"""Real dual-node s5 store, synthetic clock, no network/provider."""
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from unittest.mock import patch
import unittest

from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_cognition_projection import ComponentCognition
from amadeus.web_component_lifetime import ComponentLifetime
from amadeus.web_memory_window import TokenBudget
from amadeus.web_lifetime_cognition import _DAY

def uid():return str(uuid4())
class TestLifetime222(unittest.TestCase):
    def setUp(self):
        d=Path(self.enterContext(TemporaryDirectory()));pair=uid()
        self.a=ComponentStore.initialize(d/"a.db",d/"a.floor",pair=pair,node="cloud")
        self.b=ComponentStore.initialize(d/"b.db",d/"b.floor",pair=pair,node="pc")
        self.addCleanup(self.a.close);self.addCleanup(self.b.close)
        self.now=1_800_000_000_000
        self.enterContext(patch("amadeus.web_memory_component_store._clock",side_effect=lambda:self.now))
        self.life=ComponentLifetime(self.a,clock_ms=lambda:self.now);self.remote=ComponentLifetime(self.b,clock_ms=lambda:self.now)
        self.cog=self.life.cognition
    def turn(self,text,ans="はい。｜明白。",parents=(),store=None):
        self.now+=10
        s=store or self.a
        return s.append_turn(uid(),text,ans,context=s.freeze(parents,mode="normal"),mode="normal")
    def approve(self,text,ans="はい。｜明白。"):
        refs=self.turn(text,ans)
        p=self.cog.after_commit(*refs,stream="web",allowed=True)[0]["proposal"]
        return refs,self.cog.review(p,decision="approve",allowed=True)
    def select(self,q="",purpose="explicit",facade=None,**opts):
        return (facade or self.life).select(q,purpose=purpose,budget=TokenBudget(),available_tokens=opts.pop("available_tokens",600),allowed=True,**opts)
    def sync(self):
        for a,b in ((self.a,self.b),(self.b,self.a)):
            after=b.stats(mode="normal")["received"]
            while batch:=a.export(after,mode="normal"):
                b.ingest(batch,authenticated_peer=a.node,mode="normal");after+=len(batch)
    def observe(self,refs,selected,facade=None):
        return (facade or self.life).observe_window(selected,committed_user=refs[0],committed_answer=refs[1],stream="web",allowed=True)

    def test_year_old_explicit_proactive_separate_policy_and_same_source(self):
        refs,g=self.approve("我的记录本是蓝色。")
        p=self.life.set_policy(g,importance="important",proactive=True,allowed=True)
        self.now+=900*_DAY
        direct=self.select("你还记得记录本吗？")
        self.assertFalse(direct["abstain"]);self.assertLess(direct["groups"][0]["strength"],.2)
        self.assertIn(p,direct["refs"]);self.assertIn(g,direct["refs"]);self.assertIn(refs[0],direct["refs"])
        self.assertTrue(self.select("记录本","proactive",proactive_allowed=True)["abstain"])
        self.assertTrue(self.select("早安","proactive",proactive_allowed=True)["abstain"])
        self.assertTrue(self.select("备用钥匙")["abstain"])
        self.sync()
        self.assertEqual(direct["groups"],self.select("你还记得记录本吗？",facade=self.remote)["groups"])

    def test_reconfirmation_exact_user_only_and_dependency_retraction(self):
        refs,g=self.approve("我一直喜欢拼图。");self.now+=400*_DAY
        old=self.select("拼图")["groups"][0]["strength"]
        echo=self.turn("你好","はい。｜我一直喜欢拼图。")
        with self.assertRaisesRegex(ValueError,"invalid_lifetime_confirmation"):self.life.confirm(g,echo[1],allowed=True)
        repeat=self.turn("我一直喜欢拼图。")
        with self.assertRaisesRegex(ValueError,"invalid_lifetime_confirmation"):self.life.confirm(g,repeat[0],allowed=True)
        self.assertEqual(self.select("拼图")["groups"][0]["strength"],old)
        yes=self.turn("我确认：我一直喜欢拼图。")
        marker=self.life.confirm(g,yes[0],allowed=True)
        self.assertEqual(self.life.confirm(g,yes[0],allowed=True),marker)
        upgraded=self.select("拼图")
        self.assertGreater(upgraded["groups"][0]["strength"],old)
        self.assertEqual(set(upgraded["refs"]),{refs[0],g,yes[0],marker})
        self.sync()
        self.assertEqual(upgraded["groups"],self.select("拼图",facade=self.remote)["groups"])
        dependent=self.turn("拼图呢？","そう。｜喜欢拼图。",parents=upgraded["refs"],store=self.b)
        self.a.withdraw(uid(),"turn",yes[0].operation,mode="normal");self.sync()
        self.assertEqual(self.b.status(dependent[1],mode="normal"),"invalid")
        self.assertEqual(self.select("拼图")["groups"][0]["strength"],old)

    def test_policy_change_active_and_closed_role_commitment(self):
        r,g=self.approve("请整理试音清单。","はい。｜我答应整理试音清单。")
        p=self.life.set_policy(g,importance="important",proactive=True,allowed=True)
        self.now+=700*_DAY
        active=self.select("试音清单","proactive",proactive_allowed=True)
        self.assertGreaterEqual(active["groups"][0]["strength"],.62)
        self.assertIn('"role":"assistant"',active["content"]);self.assertIn('"completion":"unproven"',active["content"])
        self.assertTrue(self.select("试音清单","proactive")["abstain"])
        completed=self.turn("我确认已完成：我答应整理试音清单。")[0]
        completion=self.cog.confirm_completed(g,completed,allowed=True)
        self.assertTrue(self.select("试音清单","proactive",proactive_allowed=True)["abstain"])
        direct=self.select("试音清单");self.assertIn(completion,direct["refs"])
        self.a.withdraw(uid(),"turn",completed.operation,mode="normal")
        self.assertFalse(self.select("试音清单","proactive",proactive_allowed=True)["abstain"])
        d=self.turn("测试复核","はい。｜待处理。",active["refs"])
        self.life.set_policy(g,importance="normal",proactive=False,allowed=True)
        self.assertEqual(self.a.status(p,mode="normal"),"invalid")
        self.assertEqual(self.a.status(d[1],mode="normal"),"invalid")
        self.assertTrue(self.select("试音清单","proactive",proactive_allowed=True)["abstain"])

    def test_budget_whole_source_freeze_and_stale_revision(self):
        r,g=self.approve("我的笔记本是绿色。")
        self.assertTrue(self.select("笔记本",available_tokens=16)["abstain"])
        self.assertTrue(self.select("笔记本",max_refs=1)["abstain"])
        options=dict(purpose="explicit",budget=TokenBudget(),available_tokens=600,allowed=True)
        report,ticket=self.life.freeze("笔记本",**options)
        self.assertFalse(report["abstain"]);self.assertIn(g,report["refs"])
        self.cog.revoke_grant(g,allowed=True)
        with self.assertRaises(ValueError):self.a.append_turn(uid(),"复核","はい。｜明白。",context=ticket,mode="normal")
        self.assertTrue(self.select("笔记本")["abstain"])
        self.assertTrue(self.select("笔记本",facade=self.remote)["abstain"])
        with self.assertRaisesRegex(ValueError,"disabled"):self.life.select("",purpose="core",budget=TokenBudget(),available_tokens=10,allowed=True,private=True)

    def test_work_incremental_live_receipts_same_source_reentry_and_rebuild(self):
        first=self.turn("下一步：先制作两组试音。")
        second=self.turn("继续。",parents=first)
        self.assertEqual(self.observe(second,[first]),())
        self.assertTrue(self.select("",purpose="work",stream="web")["abstain"])
        # Fresh wrapper proves persistence of actual previous window across restart.
        restarted=ComponentLifetime(self.a,clock_ms=lambda:self.now)
        third=self.turn("先不展开。")
        marker,=self.observe(third,[],restarted)
        self.assertEqual(self.observe(third,[],restarted),())
        bridge=restarted.recent_departures(stream="web",committed_answer=third[1],allowed=True)
        self.assertEqual(bridge["departed"],(first,))
        self.assertEqual(len(bridge["windows"]),2)
        self.assertEqual(restarted.recent_departures(stream="web",committed_answer=second[1],allowed=True)["departed"],())
        report=self.select("",purpose="work",stream="web")
        self.assertEqual(set(report["refs"]),{first[0],marker});self.assertIn("试音",report["content"])
        self.assertNotIn("试音",self.a.read(marker,mode="normal"))
        self.sync();self.assertEqual(report["groups"],self.select("",purpose="work",stream="web",facade=self.remote)["groups"])
        fourth=self.turn("回看旧记录。",parents=first);self.observe(fourth,[first])
        self.assertTrue(self.select("",purpose="work",stream="web")["abstain"])
        # Removing the validated original source invalidates the marker and downstream; no stale reconstruction.
        old=self.a.export(0,mode="normal")
        self.a.withdraw(uid(),"turn",first[0].operation,mode="normal");self.sync()
        self.b.ingest(old,authenticated_peer="cloud",mode="normal");self.b.rebuild(mode="normal")
        self.assertTrue(self.select("",purpose="work",stream="web",facade=self.remote)["abstain"])
        self.assertEqual(self.b.status(marker,mode="normal"),"invalid")

    def test_wrong_window_private_and_natural_work_expiry(self):
        first=self.turn("待办：清理测试环境。");second=self.turn("开始。")
        with self.assertRaisesRegex(ValueError,"invalid_lifetime_window"):self.observe(second,[first])
        third=self.turn("再试。",parents=first);self.observe(third,first[:1])
        fourth=self.turn("结束。");m,=self.observe(fourth,[])
        self.assertIn(m,self.select("",purpose="work",stream="web")["refs"])
        self.now+=15*_DAY
        self.assertTrue(self.select("",purpose="work",stream="web")["abstain"])
        self.assertTrue(self.select("",purpose="work",stream="qq")["abstain"])
        self.assertTrue(self.select("你好",purpose="work",stream="web")["abstain"])

    def test_policy_concurrency_conflict_does_not_grant_proactive(self):
        refs,g=self.approve("我的测试环境是蓝色的。")
        self.sync()
        first=self.life.set_policy(g,importance="important",proactive=True,allowed=True)
        second=self.remote.set_policy(g,importance="normal",proactive=False,allowed=True)
        self.sync()
        for facade in (self.life,self.remote):
            self.assertTrue(self.select("测试环境","proactive",facade=facade,proactive_allowed=True)["abstain"])
            self.assertTrue(self.select("",purpose="core",facade=facade)["abstain"])
            self.assertFalse(self.select("测试环境",facade=facade)["abstain"])
        final=self.life.set_policy(g,importance="important",proactive=True,allowed=True)
        self.sync()
        for store in (self.a,self.b):
            self.assertEqual(store.status(first,mode="normal"),"invalid")
            self.assertEqual(store.status(second,mode="normal"),"invalid")
        for facade in (self.life,self.remote):
            self.assertIn(final,self.select("测试环境","proactive",facade=facade,proactive_allowed=True)["refs"])

    def test_stale_or_invalid_latest_window_does_not_create_false_departure(self):
        first=self.turn("下一步：选择新测试设备。")
        second=self.turn("开始。",parents=first);self.observe(second,[first])
        third=self.turn("结束。");self.observe(third,[])
        self.assertFalse(self.select("",purpose="work",stream="web")["abstain"])
        # Losing the actual latest turn invalidates its receipt and derivative.
        self.a.withdraw(uid(),"turn",third[0].operation,mode="normal")
        self.assertTrue(self.select("",purpose="work",stream="web")["abstain"])
        fourth=self.turn("继续。")
        self.assertEqual(self.observe(fourth,[]),())
        self.assertTrue(self.select("",purpose="work",stream="web")["abstain"])

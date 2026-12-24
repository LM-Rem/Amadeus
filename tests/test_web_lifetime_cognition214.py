"""Real AMF2 journal + independent witness and entirely synthetic text. No transport or model."""
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time_ns
from uuid import uuid4
import json
import unittest

from amadeus.web_chat_withdrawal import init_candidate
from amadeus.web_lifetime_cognition import LifetimeCognition as Life, _DAY


def op():return str(uuid4())


class LifetimeTests(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.a=init_candidate(self.root/"a","cloud");self.addCleanup(self.a.stop)
        self.b=init_candidate(self.root/"b","pc");self.addCleanup(self.b.stop)
        folder=self.root/"side";folder.mkdir(0o700);self.path=folder/"cog.sqlite3"
        self.t=time_ns()//1_000_000
        Life.initialize(self.path,self.a)
        self.life=Life(self.path,self.a,clock_ms=lambda:self.t)

    def write(self,user,answer="ええ。｜知道了。",channel=None,agenda=0,history=0):
        oid=op()
        pending=self.a.prepare(user,max_turns=history,max_agenda=agenda)
        go=lambda:self.a.finish(pending,oid,answer)
        if channel:self.life.capture_commit(oid,channel,go,allowed=True)
        else:go()
        return oid

    def propose(self,opid,cat,quote,role="user",**kw):
        return self.life.propose(opid,{"category":cat,"quote":quote},role=role,allowed=True,**kw)

    def approve(self,var,**kw):return self.life.review(var["id"],expected_rev=var["rev"],decision="approve",allowed=True,**kw)

    def recall(self,words="",purpose="explicit",**kw):
        return self.life.recall(words,purpose=purpose,allowed=True,**kw)

    def sync(self):
        self.a.store.ingest(self.b.store.export(self.a.store.received()))
        self.b.store.ingest(self.a.store.export(self.b.store.received()))

    def test_year_old_direct_vs_unsolicited_and_no_evidence(self):
        text="备用探针放在二号抽屉。";oid=self.write(text,"いいよ。｜知道了。",channel="web")
        x=self.propose(oid,"fact",text)
        self.assertTrue(self.recall("备用探针")["abstain"])
        self.approve(x,importance="important",proactive=False)
        self.t+=366*_DAY
        direct=self.recall("你还记得备用探针吗？")
        v,=direct["hits"];self.assertEqual((v["quote"],v["origin_channel"],v["role"]),(text,"web","user"))
        self.assertLess(v["strength"],.8);self.assertGreater(v["strength"],0.)
        for topic in ("早安","备用探针",""):
            self.assertTrue(self.recall(topic,"proactive",proactive_allowed=True)["abstain"])
        self.assertTrue(self.recall("别处的硬盘")["abstain"])
        self.assertNotIn(text.encode(),self.path.read_bytes())
        self.assertNotIn(text.encode(),self.life.w.read_bytes())

    def test_temporary_context_held_review_default_and_narrow_auto(self):
        for q in ("今天帮我找一张拼图。","这次假设我喜欢拼图。","这次我喜欢拼图。","如果我喜欢拼图，怎么办？"):
            with self.assertRaisesRegex(ValueError,"unsupported"):
                self.propose(self.write(q),"preference",q,auto_enabled=True)
        q="我平时喜欢拼图。";sid=self.write(q)
        x=self.propose(sid,"interest",q)
        self.assertEqual(x["state"],"pending")
        self.assertEqual(self.propose(sid,"interest",q,auto_enabled=True)["state"],"pending")
        sid=self.write("我一直喜欢素描。")
        y=self.propose(sid,"interest","我一直喜欢素描。",auto_enabled=True)
        self.assertEqual((y["state"],y["method"]),("approved","narrow_rule"))
        self.assertTrue(self.recall("素描","proactive",proactive_allowed=True)["abstain"])
        q="我平时喜欢古生物学。";self.assertEqual(self.propose(self.write(q),"interest",q,auto_enabled=True)["state"],"pending")
        with self.assertRaisesRegex(ValueError,"invalid_cognition_proposal"):
            self.life.propose(sid,{"category":"interest","quote":"我一直喜欢素描。","proactive":True},allowed=True)

    def test_assistant_commitment_channel_capture_no_fake_role_or_backfill(self):
        q="我会整理明天的天文观测记录。";sid=self.write("你愿意帮我整理吗？","そうね。｜"+q,channel="web")
        x=self.propose(sid,"assistant_commitment",q,"assistant")
        self.approve(x,importance="important",proactive=True)
        self.t+=700*_DAY
        v,=self.recall("天文观测","proactive",proactive_allowed=True)["hits"]
        self.assertEqual((v["role"],v["origin_channel"],v["source"]["op_id"]),("assistant","web",sid))
        self.assertGreaterEqual(v["strength"],.62)
        self.assertTrue(self.recall("你好","proactive",proactive_allowed=True)["abstain"])
        self.assertTrue(self.recall("天文观测","proactive",proactive_allowed=False)["abstain"])
        self.assertEqual(self.recall("","core")["hits"][0]["id"],v["id"])
        with self.assertRaisesRegex(ValueError,"existing_op"):
            self.life.capture_commit(sid,"qq",lambda:self.fail("must not run"),allowed=True)
        other=self.write(q,"そう。｜你说：“我会整理明天的天文观测记录。”")
        with self.assertRaisesRegex(ValueError,"unsupported"):
            self.propose(other,"assistant_commitment",q,"assistant")
        with self.assertRaisesRegex(ValueError,"invalid"):
            self.propose(sid,"assistant_commitment",q,"user")
        self.life.review(x["id"],expected_rev=2,decision="close",allowed=True)
        self.assertTrue(self.recall("天文观测","proactive",proactive_allowed=True)["abstain"])
        self.assertEqual(self.recall("天文观测")["hits"][0]["closed"],True)

    def test_only_user_reconfirmation_raises_strength_not_assistant_echo(self):
        q="我喜欢无糖红茶。";sid=self.write(q);x=self.propose(sid,"preference",q);self.approve(x)
        # Age the synthetic evaluation clock; AMF2 event timestamps remain ledger-authored.
        self.t+=380*_DAY
        old=self.recall("红茶")["hits"][0]["strength"]
        echo=self.write("你好。","はい。｜"+q)
        with self.assertRaisesRegex(ValueError,"reconfirmation"):
            self.life.confirm_mention(x["id"],echo,expected_rev=2,allowed=True)
        self.assertEqual(self.recall("红茶")["hits"][0]["strength"],old)
        # New explicit user mention. Move source time forward in an isolated fixture via
        # its normal journal clock, not by editing persisted event rows or witness data.
        from unittest.mock import patch
        with patch("time.time",return_value=self.t/1000):
            yes=self.write("我确认："+q)
        hit=self.life.confirm_mention(x["id"],yes,expected_rev=2,allowed=True)
        self.assertEqual(self.life.confirm_mention(x["id"],yes,expected_rev=hit["rev"],allowed=True),hit)
        final=self.recall("红茶")["hits"][0]
        self.assertGreater(final["last_user_mention_ms"],0);self.assertIn(yes,final["mention_ops"])
        self.assertGreaterEqual(final["strength"],old)
        self.a.withdraw(op(),yes)
        self.assertEqual(self.recall("红茶")["hits"][0]["mention_ops"],[])

    def test_dates_source_withdraw_restore_and_rebuild_do_not_resurrect(self):
        aid=op();self.a.state("agenda",dict(op_id=aid,title="观测窗口",date="2030-01-03"))
        x=self.propose(aid,"agenda","观测窗口","agenda");self.approve(x)
        q="我们一起摆好了观测仪。";sid=self.write(q,agenda=1);y=self.propose(sid,"experience",q);self.approve(y)
        self.assertEqual(self.recall("观测窗口")["hits"][0]["date"],"2030-01-03");self.sync()
        old=self.a.store.export(0)
        newid=op();self.b.state("agenda",dict(op_id=newid,id=aid,title="观测窗口",date="2030-01-04"));self.sync()
        self.assertTrue(self.recall("观测窗口")["abstain"])
        self.assertTrue(self.recall("观测仪")["abstain"])
        new=self.propose(newid,"agenda","观测窗口","agenda")
        self.life.revise(x["id"],new["id"],old_rev=2,new_rev=1,allowed=True)
        self.assertEqual(self.recall("观测窗口")["hits"][0]["date"],"2030-01-04")
        self.b.withdraw(op(),sid);self.sync();self.b.store.ingest(old);self.a.rebuild_checked()
        self.assertGreaterEqual(self.life.rebuild(allowed=True)["invalidated"],1)
        self.assertTrue(Life(self.path,self.a).recall("观测仪",purpose="explicit",allowed=True)["abstain"])

    def test_owner_revision_rejects_stale_summary_and_old_decisions(self):
        q="我的记录本是蓝色。";r=self.propose(self.write(q),"fact",q);self.approve(r)
        old=self.recall("记录本")
        self.assertEqual(self.life.recheck("记录本",purpose="explicit",allowed=True,revision=old["revision"],cognition_revision=old["cognition_revision"])["hits"][0]["quote"],q)
        q2="我的记录本是绿色。";two=self.propose(self.write(q2),"fact",q2)
        self.life.revise(r["id"],two["id"],old_rev=2,new_rev=1,allowed=True)
        with self.assertRaisesRegex(ValueError,"stale_cognition_summary"):
            self.life.recheck("记录本",purpose="explicit",allowed=True,revision=old["revision"],cognition_revision=old["cognition_revision"])
        with self.assertRaisesRegex(ValueError,"stale_cognition_revision"):
            self.approve(r)
        self.assertEqual([h["quote"] for h in self.recall("记录本")["hits"]],[q2])
        self.life.review(two["id"],expected_rev=2,decision="reject",allowed=True)
        self.assertTrue(self.recall("记录本")["abstain"]) # no fallback to superseded claim

    def test_unknown_channel_local_only_and_private_gate(self):
        q="我认为判断需要证据。";sid=self.write("你怎么看？","そう。｜"+q)
        x=self.propose(sid,"assistant_view",q,"assistant");self.approve(x)
        self.assertEqual(self.recall("判断")["hits"][0]["origin_channel"],"unknown")
        self.sync()
        with self.assertRaisesRegex(ValueError,"wrong_cognition_node"):Life(self.path,self.b)
        for kw in ({"allowed":False},{"allowed":True,"private":True}):
            with self.assertRaisesRegex(ValueError,"disabled"):self.life.recall("判断",purpose="explicit",**kw)
        old=self.life.list("approved",allowed=True);self.assertEqual(len(old),1)
        self.a.withdraw(op(),sid);self.assertEqual(self.life.list("approved",allowed=True),[])

    def test_sidecar_restore_alone_cannot_revive_rejected_item(self):
        q="我是合成测试观察员。";sid=self.write(q);x=self.propose(sid,"fact",q);self.approve(x)
        old=self.path.read_bytes()
        self.life.review(x["id"],expected_rev=2,decision="reject",allowed=True)
        self.path.write_bytes(old)
        with self.assertRaisesRegex(ValueError,"cognition_witness_mismatch"):self.recall("观察员")

    def observe(self,*,history,stream="web",prompt="合成的输入",returns=False):
        prepared=self.a.prepare(prompt,max_turns=history,max_agenda=0)
        rev=prepared.context.revision;ops=prepared.context.input_turns
        oid=op()
        self.life.capture_commit(oid,stream,lambda:self.a.finish(prepared,oid,"はい。｜明白。"),allowed=True)
        options=dict(revision=rev,committed_op=oid,stream=stream,allowed=True)
        report=self.life.observe_window(ops,**options)
        return (ops,options,report) if returns else report

    def packet(self,**kw):
        from amadeus.web_memory_window import TokenBudget
        return self.life.work_summary(stream="web",allowed=True,budget=TokenBudget(),**kw)

    def test_incremental_actual_windows_budget_restart_and_gates(self):
        text="下一步：先做合成试音，暂缓改变其他设置。"
        first=self.write(text,"ええ。｜我答应整理试音清单。",channel="web")
        ops,opts,observed=self.observe(history=1,returns=True)
        self.assertIn(first,ops)
        self.assertEqual(observed["evicted"],0)
        self.assertEqual(self.packet()["lines"],())
        self.assertTrue(self.life.observe_window(ops,**opts)["replayed"])
        with self.assertRaisesRegex(ValueError,"already_observed"):
            self.life.observe_window([],**opts)
        ops,opts,obs2=self.observe(history=0,returns=True)
        self.assertEqual(obs2["evicted"],1)
        pkt=self.packet(available_tokens=500)
        self.assertEqual(pkt["input_turns"],(first,))
        self.assertEqual(pkt["closure"],(first,))
        self.assertIn(text,pkt["content"]);self.assertIn("我答应整理试音清单。",pkt["content"])
        self.assertEqual(self.packet(available_tokens=32)["content"],"")
        self.assertEqual(self.packet(available_tokens=pkt["tokens"]),pkt)
        self.assertLessEqual(self.packet(available_tokens=pkt["tokens"]-1)["tokens"],pkt["tokens"]-1)
        from amadeus.web_memory_window import TokenBudget
        self.assertEqual(Life(self.path,self.a).work_summary(stream="web",allowed=True,budget=TokenBudget(),available_tokens=500)["content"],pkt["content"])
        for side in (self.path,self.life.w):self.assertNotIn(text.encode(),side.read_bytes())
        self.assertEqual(self.life.work_summary(stream="qq",allowed=True,budget=TokenBudget())["content"],"")
        for kw in ({"allowed":False},{"allowed":True,"private":True}):
            with self.assertRaisesRegex(ValueError,"disabled"):
                self.life.work_summary(stream="web",budget=TokenBudget(),**kw)
        self.assertEqual(self.recall("试音")["hits"],[]) # a work note is not an approved long-term claim
        # Bringing the same source back into the real window removes redundant summary.
        self.observe(history=6)
        self.assertNotIn(text,self.packet()["content"])

    def test_working_closure_agenda_and_withdrawal(self):
        from amadeus.web_memory_window import TokenBudget
        aid=op();self.a.state("agenda",dict(op_id=aid,title="合成试音",date="2030-01-03"))
        parent=self.write("记录来源。",agenda=1)
        target=self.write("下一步：先做两组试听。",history=1)
        self.observe(history=1);self.observe(history=0)
        packet=self.packet();self.assertEqual(packet["input_turns"],(target,))
        self.assertEqual(set(packet["closure"]),{target,parent});self.assertIn((aid,"cloud",aid),packet["input_versions"])
        freeze=lambda:self.life.freeze_working(stream="web",budget=TokenBudget(),allowed=True)
        ticket=freeze()
        self.assertEqual(self.life.consume_evidence(ticket,lambda v:v["content"],allowed=True),packet["content"])
        self.a.state("agenda",dict(op_id=op(),id=aid,title="合成试音",date="2030-01-05"))
        with self.assertRaisesRegex(ValueError,"stale_cognition_summary"):
            self.life.consume_evidence(ticket,lambda _:self.fail("stale callback"),allowed=True,final=True)
        self.assertEqual(self.packet()["content"],"")
        self.sync();self.b.withdraw(op(),parent);self.sync();self.a.rebuild_checked()
        self.assertEqual(self.packet()["content"],"")

    def test_real_observation_only_and_no_postcommit_retry(self):
        q="需要预留校准时间。";sid=self.write(q)
        with self.assertRaisesRegex(ValueError,"channel_not_proven"):
            self.propose(sid,"fact",q,require_channel="qq")
        recent,opts,_=self.observe(history=1,returns=True)
        with self.assertRaisesRegex(ValueError,"working_commit_not_proven"):
            self.life.observe_window(recent,**{**opts,"stream":"qq"})
        with self.assertRaisesRegex(ValueError,"working_commit_not_proven"):
            self.life.observe_window([op()],**opts)
        with self.assertRaisesRegex(ValueError,"stale_working_observation"):
            self.life.observe_window(recent,**{**opts,"revision":opts["revision"]+1})
        # Simulate temporary loss of annotation permission immediately after native commit.
        calls=[];enabled=[True];p=self.a.prepare(q,max_turns=0,max_agenda=0);oid=op()
        def go():
            calls.append(oid);v=self.a.finish(p,oid,"はい。｜明白。");enabled[0]=False;return v
        self.assertIsNotNone(self.life.capture_commit(oid,"qq",go,allowed=lambda:enabled[0]))
        self.assertEqual(calls,[oid])
        with self.assertRaisesRegex(ValueError,"channel_not_proven"):
            self.propose(oid,"fact",q,require_channel="qq")
        proven=self.write(q,channel="pc")
        self.assertEqual(self.propose(proven,"fact",q,require_channel="pc")["state"],"pending")

    def test_frozen_mentions_are_dependencies_and_reject_replacement(self):
        q="我平时喜欢拼图。";aid=op();self.a.state("agenda",dict(op_id=aid,title="合成基准",date="2030-01-03"))
        parent=self.write("合成来源。",agenda=1)
        sid=self.write(q,channel="web");x=self.propose(sid,"preference",q);self.approve(x)
        mention=self.write("我确认："+q,history=2)
        self.life.confirm_mention(x["id"],mention,expected_rev=2,allowed=True)
        ticket=self.life.freeze_evidence("拼图",allowed=True)
        got=self.life.consume_evidence(ticket,lambda p:p,allowed=True)
        self.assertEqual(set(got["input_turns"]),{sid,mention})
        self.assertEqual(set(got["closure"]),{parent,sid,mention});self.assertIn((aid,"cloud",aid),got["input_versions"])
        self.life.review(x["id"],expected_rev=3,decision="reject",allowed=True)
        with self.assertRaisesRegex(ValueError,"stale_cognition_summary"):
            self.life.consume_evidence(ticket,lambda _:self.fail("stale callback"),allowed=True,final=True)
        with self.assertRaisesRegex(ValueError,"stale_cognition_ticket"):
            self.life.consume_evidence(ticket,lambda _:self.fail("replayed callback"),allowed=True)

    def test_substring_cannot_reverse_negation_and_working_rejection(self):
        q="我决定暂缓合成试验。";sid=self.write(q,channel="web")
        x=self.propose(sid,"fact",q);self.approve(x)
        self.observe(history=1);self.observe(history=0)
        self.assertIn(q,self.packet()["content"])
        self.life.review(x["id"],expected_rev=2,decision="reject",allowed=True)
        self.assertNotIn(q,self.packet()["content"])
        for full,claim in (("我不确定是不是我喜欢拼图。","我喜欢拼图。"),("这不是我喜欢围棋。","我喜欢围棋。")):
            with self.assertRaisesRegex(ValueError,"unsupported"):
                self.propose(self.write(full),"preference",claim)
        # No words from a different speaker can make an unqualified promise.
        q="我会考虑整理题库。"
        with self.assertRaisesRegex(ValueError,"unsupported"):
            self.propose(self.write("可以帮忙吗？","そう。｜"+q),"assistant_commitment",q,"assistant")

    def test_old_rolling_sidecar_and_changed_permission_do_not_restore(self):
        from amadeus.web_memory_window import TokenBudget
        q="下一步：选择第二个合成方案。";sid=self.write(q,channel="web")
        self.observe(history=1);self.observe(history=0)
        self.assertIn(q,self.packet()["content"])
        raw=self.path.read_bytes()
        allowed=[True]
        t=self.life.freeze_working(stream="web",budget=TokenBudget(),allowed=lambda:allowed[0])
        allowed[0]=False
        with self.assertRaisesRegex(ValueError,"disabled"):
            self.life.consume_evidence(t,lambda p:self.fail("revoked"),allowed=True,final=True)
        self.a.withdraw(op(),sid)
        self.assertNotIn(q,self.packet()["content"])
        self.observe(history=0)
        self.path.write_bytes(raw)
        with self.assertRaisesRegex(ValueError,"cognition_witness_mismatch"):
            self.packet()

    def test_independent_decision_witness_outside_whole_restored_directory(self):
        from shutil import copytree,copy2
        import os
        work=self.root/"independent-side";work.mkdir(0o700)
        contracts=self.root/"protected-floor";contracts.mkdir(0o700)
        w=contracts/"decisions";d=work/"cognition.sqlite3"
        with self.assertRaisesRegex(ValueError,"independent_cognition_witness_required"):
            Life.initialize(d,self.a,witness_path=work/"bad-floor")
        life=Life.initialize(d,self.a,witness_path=w)
        text="合成项目采用第二种方案。";oid=self.write(text)
        item=life.propose(oid,{"category":"fact","quote":text},allowed=True)
        life.review(item["id"],expected_rev=1,decision="approve",allowed=True)
        old=self.root/"old-side";copytree(work,old)
        life.review(item["id"],expected_rev=2,decision="reject",allowed=True)
        for f in old.iterdir():copy2(f,work/f.name)
        with self.assertRaisesRegex(ValueError,"cognition_witness_mismatch"):
            Life(d,self.a,witness_path=w)

"""Natural ordinary local recall: real s5 source roles, synthetic model only."""
from contextlib import ExitStack,nullcontext
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch
from uuid import uuid4

from amadeus.web_amf2_runtime import LocalAccess,LoopbackModel
from amadeus.web_amf2_planner import AMF2LocalPlanner
from amadeus.web_component_bridge_model import ComponentBridgeModel
from amadeus.web_component_evidence_reply import ComponentEvidenceReply
from amadeus.web_component_lifetime import ComponentLifetime
from amadeus.web_component_recall_strategy import natural_memory_hint
from amadeus.web_component_resident_planner import resident_memory_planner,resident_memory_planners
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_memory_component_index import ComponentMemoryIndex
from amadeus.web_memory_window import TokenBudget
from amadeus.web_pc_bridge import LocalPCExecutor,PCBridgeHub
from tests import test_pc_offline_dialogue as fakepc
from tests.test_web_component_daily232 import Contract as HttpFixture


def uid():return str(uuid4())


class RuleTests(unittest.TestCase):
    def test_linguistic_literal_anchors(self):
        cases={
            "你还记得一年前旧观测灯的识别码吗？":("旧观测灯",),
            "上次我说过的云纹扳手放在哪里？":("云纹扳手",),
            "你之前承诺过的观测草图是什么？":("观测草图",),
            "前に話した観測ランプの識別番号は覚えている？":("観測ランプ",),
            "紙の橋を覚えてる？":("紙の橋",),
            "前回の紙の橋はどこでしたっけ？":("紙の橋",),
            "回忆：旧校准卡片":("旧校准卡片",),
            "请回忆一下旧灯以及云纹探针。":("旧灯","云纹探针"),
        }
        for text,expected in cases.items():
            with self.subTest(text=text):
                hint=natural_memory_hint(text)
                self.assertEqual(hint.queries,expected)
                self.assertTrue(hint.intent)
                for term in expected:self.assertIn(term,text)
        self.assertEqual(natural_memory_hint("你之前承诺过的观测草图是什么？").roles,("assistant",))
        self.assertEqual(natural_memory_hint("你还记得旧灯吗？").roles,("user","agenda"))

    def test_no_generic_reminder_quoted_or_sensitive_false_matches(self):
        for text in ("你好！","早上好。","こんにちは。","ありがとう！","你在吗？","你还记得上次放哪儿吗？",
                     "你还记得我是怎么说的？","如果你还记得旧灯怎么办？","有人问你是否记得旧灯？",
                     "“你还记得旧灯吗？”","记得带钥匙吗？","我一直喜欢红茶。","这个模型怎么配置？","昨天的事是什么？",
                     "你记得我的密码吗？","回忆：C:\\Users\\fixture","不要回忆旧灯。"):
            with self.subTest(text=text):self.assertEqual(natural_memory_hint(text).queries,())
        for text in ("你好！","こんにちは","ありがとう","你在吗？","你记得我的密码吗？","有人问你记得旧灯吗？","不要回忆旧灯。"):
            self.assertFalse(natural_memory_hint(text).planner_allowed)


class MockModel:
    model="natural-local-fixture"
    def __init__(self):self.calls=[]
    def ready(self):return True
    def generate(self,ctx,prompt,cancel):
        self.calls.append(ctx)
        return "そうね。｜好的。"


class Planner(LocalPCExecutor):
    def __init__(self):self.calls=[];self.raw={"queries":[],"remember":None}
    def catalog(self):
        return {"online":True,"node_name":"synthetic-248","memory_plan_ready":True,
                "llm_models":[MockModel.model],"memory_plan_models":[MockModel.model]}
    def run_memory_plan(self,model,prompt,cancel):
        self.calls.append(prompt)
        return self.raw


class NativeRecall(unittest.TestCase):
    def setUp(self):
        stack=self.enterContext(ExitStack());root=Path(stack.enter_context(TemporaryDirectory(prefix="amadeus-recall248-"))).resolve()
        self.s=ComponentStore.initialize(root/"db",root/"floor",pair=uid(),node="pc");stack.callback(self.s.close)
        self.idx=ComponentMemoryIndex.initialize(root/"index",self.s);stack.callback(self.idx.close)
        self.m=MockModel();self.life=ComponentLifetime(self.s)
        self.r=ComponentEvidenceReply(self.s,self.m,index=self.idx,lifetime=self.life,enabled=True)
    def seed(self,text,answer="はい。｜知道了。"):
        return self.s.append_turn(uid(),text,answer,context=self.s.freeze([],mode="normal"),mode="normal")
    def ask(self,text,channel="pc",**kw):
        return self.r.generate(LocalAccess(channel,nullcontext),op_id=uid(),prompt=text,**kw)
    def fill(self):
        for i in range(23):self.seed(f"合成干扰记录 {i}。")
    def test_natural_without_special_prefix_all_channels_real_sources_and_revocation(self):
        lamp=self.seed("旧观测灯的识别码是 ZK-427。")
        bridge=self.seed("紙の橋の識別番号は PK-185。")
        promise=self.seed("你愿意帮我整理吗？","はい。｜我会整理观测草图。")
        self.fill()
        for text,src,channel,role in (
            ("你还记得旧观测灯的识别码吗？",lamp[0],"web","user"),
            ("紙の橋の識別番号は覚えてる？",bridge[0],"qq","user"),
            ("你之前承诺过的观测草图是什么？",promise[1],"pc","assistant")):
            with self.subTest(channel=channel):
                out=self.ask(text,channel)
                self.assertEqual(out["memoryQuerySource"],"natural")
                self.assertEqual(out["memoryQueryCount"],1)
                self.assertIn(role,out["memoryQueryRoles"])
                self.assertIn(src,self.s.describe(out["answer"],mode="normal").parents)
                self.assertIn('"role":"'+role+'"',self.m.calls[-1].system_prompt)
                if role=="assistant":
                    self.assertIn("不能视为用户陈述",self.m.calls[-1].system_prompt)
                    dep=out
        self.s.withdraw(uid(),"assistant",promise[1].operation,mode="normal")
        self.assertEqual(self.s.status(dep["answer"],mode="normal"),"invalid")
        self.assertEqual(self.s.status(dep["user"],mode="normal"),"eligible")

    def test_quiet_no_retrieval_or_planner_preserves_stable_core_and_recent(self):
        old=self.seed("我的旧记录本是绿色。")
        p,=self.r.cognition.after_commit(*old,stream="pc",allowed=True)
        grant=self.r.cognition.review(p["proposal"],decision="approve",allowed=True)
        self.life.set_policy(grant,importance="important",proactive=False,allowed=True)
        fav=self.seed("我一直喜欢拼图。")
        p,=self.r.cognition.after_commit(*fav,stream="pc",allowed=True)
        grant=self.r.cognition.review(p["proposal"],decision="approve",allowed=True)
        self.life.set_policy(grant,importance="important",proactive=False,allowed=True)
        self.fill()
        pl=Planner()
        self.r=ComponentEvidenceReply(self.s,self.m,index=self.idx,lifetime=self.life,enabled=True,
                                     planner=AMF2LocalPlanner(pl,MockModel.model,enabled=True))
        with patch.object(self.idx,"retrieve",side_effect=AssertionError("quiet greeting must not retrieve")):
            out=self.ask("こんにちは！")
        self.assertEqual(pl.calls,[])
        self.assertEqual(out["memoryQuerySource"],"quiet")
        self.assertEqual(out["ragScanned"],0)
        self.assertGreater(out["recent"],0)
        ctx=self.m.calls[-1]
        self.assertIn("我一直喜欢拼图",ctx.system_prompt)
        self.assertNotIn("旧记录本是绿色",ctx.system_prompt)
        self.assertNotIn("work",out["groups"])

    def test_planner_explicit_enable_ambiguous_recall_and_exact_fact_proposal(self):
        src=self.seed("备用探针在二号抽屉。")
        self.fill();pl=Planner()
        planner=AMF2LocalPlanner(pl,MockModel.model,enabled=False)
        self.r=ComponentEvidenceReply(self.s,self.m,index=self.idx,lifetime=self.life,enabled=True,planner=planner)
        out=self.ask("你记得上次放哪儿吗？",recent=[])
        self.assertEqual(pl.calls,[])
        self.assertEqual(out["memoryQueryCount"],0)
        self.assertIn("未能确定具体远期检索主题",self.m.calls[-1].system_prompt)
        planner.configure(True);pl.raw={"queries":["备用探针"],"remember":None}
        a=self.ask("你还记得最早的备用探针在哪儿吗？",recent=[])
        # Explicit literal hint wins; when wording is ambiguous the opt-in planner
        # may suggest another bounded query using only the current user text.
        self.assertLessEqual(len(pl.calls),1)
        a=self.ask("你记得上次放哪儿吗？",recent=[])
        self.assertIn("你记得上次放哪儿吗？",pl.calls)
        self.assertEqual(a["memoryQuerySource"],"planner")
        self.assertIn(src[0],self.s.describe(a["answer"],mode="normal").parents)
        raw="我的记录本是蓝色。"
        pl.raw={"queries":[],"remember":{"category":"fact","quote":raw}}
        b=self.ask(raw,recent=[])
        self.assertTrue(b["memoryPlanUsed"])
        self.assertEqual(b["annotations"],"review")
        self.assertEqual(self.r.cognition.approved_refs(allowed=True),())
        self.assertEqual(pl.calls[-1],raw)


    def test_per_model_trusted_daily_configuration_default_off(self):
        from amadeus.web_component_daily import Daily
        from amadeus.web_component_persistent_host import persistent_host
        a,b=LoopbackModel("model-a"),LoopbackModel("model-b")
        daily=Daily(self.s,self.idx,models=[a,b],memory_planner_models=("model-b",))
        self.addCleanup(daily.clear)
        self.assertIsNone(daily.runs["model-a"].planner)
        self.assertEqual(daily.runs["model-b"].planner.model,"model-b")
        with self.assertRaisesRegex(ValueError,"invalid_resident_planner_models"):
            Daily(self.s,self.idx,models=[a,b],memory_planner_models=("not-selected",))
        with self.assertRaisesRegex(ValueError,"explicit_component_start_required"):
            with persistent_host(None,"synthetic-long-password",allow_start=True,synthetic_fixture=True,
                                 memory_planner_models=("model-a",)):
                self.fail("fixture must not acquire live model planner")


class DailyHTTP(unittest.TestCase):
    setUpClass=classmethod(HttpFixture.setUpClass.__func__)
    setUp=HttpFixture.setUp
    new=HttpFixture.new
    post=HttpFixture.post
    get=HttpFixture.get

    def test_ordinary_http_asks_natural_current_agenda_without_special_command(self):
        op=uid()
        self.post("agenda",{"op_id":op,"date":"2031-04-12","title":"合成观测日程"})
        q="你还记得合成观测日程吗？"
        turn=self.new(q)
        reply=self.post("current76/show",{"turn":turn})
        self.assertIn("2031",str(reply))
        self.assertIn("2031-04-12",str(reply))
        self.assertTrue(any(x["text"]==q for x in self.get("/api/state")[1]["messages"]))


class Factory(unittest.TestCase):
    def test_presented_local_adapter_is_explicitly_trusted_not_arbitrary_subclass(self):
        from amadeus.web_component_speech import ComponentPresentedLoopbackModel,ComponentPresentedBridgeModel
        class Foreign(LoopbackModel):
            pass
        with fakepc.fake(weights=True) as (server,_,__):
            server.model_reply={"queries":["旧观测灯"],"remember":None}
            b=ComponentPresentedLoopbackModel(fakepc.MODEL)
            p=resident_memory_planner(b,enabled=True)
            stop=Event()
            self.assertEqual(p.plan("还记得吗？",stop,allowed=lambda:True,op_id=uid()),server.model_reply)
            self.assertEqual(len(server.calls),1)
            self.assertEqual(server.calls[-1]["messages"][-1]["content"],"还记得吗？")
        for b in (Foreign(fakepc.MODEL),ComponentPresentedBridgeModel(PCBridgeHub(),fakepc.MODEL)):
            with self.assertRaisesRegex(ValueError,"direct_resident_planner_only"):
                resident_memory_planner(b,enabled=True)


    def test_only_explicit_direct_resident_same_digest_loopback_planner(self):
        with fakepc.fake(weights=True) as (server,_,__):
            backend=LoopbackModel(fakepc.MODEL)
            server.model_reply={"queries":["旧观测灯"],"remember":None}
            self.assertEqual(resident_memory_planners([backend]),{})
            p=resident_memory_planners([backend],enabled_models=[fakepc.MODEL])[fakepc.MODEL]
            op=uid();prompt="你记得上次放在哪里吗？";stop=Event()
            self.assertEqual(p.plan(prompt,stop,allowed=lambda:True,op_id=op),server.model_reply)
            body=server.calls[-1]
            self.assertEqual(body["messages"][-1],{"role":"user","content":prompt})
            self.assertEqual(len(body["messages"]),2)
            self.assertTrue(p.valid_plan(op,allowed=lambda:True,cancel=stop))
            server.digest="b"*64
            self.assertFalse(p.valid_plan(op,allowed=lambda:True,cancel=stop))
            server.online=False
            before=len(server.calls)
            self.assertEqual(p.plan("旧灯呢？",stop,allowed=lambda:True,op_id=uid()),{"queries":[],"remember":None})
            self.assertEqual(before,len(server.calls))
        with self.assertRaisesRegex(ValueError,"direct_resident_planner_only"):
            resident_memory_planner(ComponentBridgeModel(PCBridgeHub(),fakepc.MODEL),enabled=True)


if __name__=="__main__":unittest.main()

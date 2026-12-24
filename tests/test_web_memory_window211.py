"""Synthetic whole-turn budgeting at the real ordinary/QQ/PC interfaces; never call a true model."""
from concurrent.futures import ThreadPoolExecutor
from datetime import date
import time
import json
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import Mock, patch
from uuid import uuid4

from amadeus import web_daily_live as daily, web_live_context as ctx, web_memory_window as win
from amadeus import web_pc_bridge as bridge, web_provider_service as gate
from tests import test_qq_core167 as qqtest, test_pc_offline_dialogue as pctest
from tests.test_web_transport import _serve


def oid():
    return str(uuid4())


def seed(pair,n=18):
    for i in range(n):
        pair.store.apply("_computed_chat",("fixture",{"op_id":oid(),"text":f"本地问{i}"},"そうね。｜对。"))


class Budgets(unittest.TestCase):
    def test_exact_when_available_fallback_honest_when_not(self):
        b=win.TokenBudget("fixture",count_tokens=lambda txt:max(1,len(txt)//3))
        self.assertEqual((b.count("abcdef"),b.mode),(2,"model_content_estimated_framing"))
        bad=win.TokenBudget(count_tokens=lambda _:False)
        self.assertEqual((bad.count("A猫あ🙂"),bad.mode),(9,"conservative_estimate"))
        for ret in (None,-1,True,0):
            self.assertEqual(win.TokenBudget(count_tokens=lambda _,v=ret:v).count("abc"),3)
        self.assertGreater(b.message_cost("user","hello"),b.count("hello"))
        with self.assertRaises(ValueError):win.TokenBudget(context_limit=64,output_reserve=64)

    def test_matching_native_counter_and_external_files_are_never_fetched(self):
        backend=Mock()
        backend.memory_token_counter.return_value=lambda text:len(text)
        with win.local_scope("fixture",backend=backend) as scoped:
            self.assertEqual(scoped[0].count("猫"),1)
        backend.memory_token_counter.assert_called_once_with("fixture")
        with patch.dict("os.environ",{"AMADEUS_MEMORY_TOKENIZER_MODEL":"fixture",
                        "AMADEUS_MEMORY_TOKENIZER_JSON":"https://invalid.invalid/tokenizer.json"}):
            self.assertIsNone(win.local_counter("fixture"))
        with win.local_scope("alias:cloud") as scoped:self.assertIsNone(scoped)
        self.assertIsNone(win.current())

    def test_budget_prefers_complete_contiguous_pairs_and_reply_language(self):
        b=win.TokenBudget(context_limit=320,output_reserve=64)
        items=[("当前","最初だ。","最新回复。"),("第二","日本語。","中文。"),("过长"*200,"中。","长"*400),("old","","旧")]
        history,cost=win.select(items,system="固定",prompt="どう？",budget=b)
        self.assertEqual([m["content"] for m in history[::2]],["第二","当前"])
        self.assertEqual(json.loads(history[1]["content"]),{"ja":"日本語。"})
        self.assertEqual(set(json.loads(history[3]["content"])),{"ja","zh"})
        self.assertLessEqual(cost,b.remaining([{"role":"system","content":"固定"},{"role":"user","content":"どう？"}]))
        h,_=win.select(items,system="固定",prompt="如何？",budget=b)
        self.assertEqual(json.loads(h[1]["content"]),{"zh":"中文。"})
        h,_=win.select(items,system="🙂"*400,prompt="问",budget=b);self.assertEqual(h,())

    def test_window_limits_count_and_no_private_db(self):
        with win.local_scope("fixture"):
            with patch.object(ctx,"_verify_and_read",side_effect=AssertionError("no private DB read")):
                v=ctx.build_private_context([("私"+str(i),"いいよ。｜好。") for i in range(15)],"私密")
        self.assertTrue(v.private);self.assertLessEqual(v.history_turns,4)
        self.assertFalse(v.input_versions);self.assertFalse(v.input_turns)
        self.assertIn("只返回严格 JSON",v.system_prompt)


class Route(unittest.TestCase):
    def setUp(self):
        self.qq=qqtest.Core167()
        self.qq.setUp()
        self.addCleanup(self.qq.doCleanups)
        self.s=self.qq.s
        self.qq.local.history_window_ticket=lambda model:("pc","a"*64)
        self.qq.local.run_llm_local_history=lambda m,msg,c,qq_options=None,history_ticket=None:self.qq.local.run_llm_motion(m,msg,c)
        seed(self.s.replica)
        self.model=self.s.live_policy.text_model

    def test_web_and_qq_local_messages_exceed_six_while_old_cloud_stateless_unchanged(self):
        self.s.live_text.generate(self.model,"现在",Event())
        msgs=self.qq.local.calls[-1][1]
        self.assertGreater((len(msgs)-2)//2,6)
        self.assertEqual(msgs[-1]["content"],"现在")
        self.assertEqual(set(json.loads(msgs[-2]["content"])),{"ja","zh"})
        self.assertEqual(set(json.loads(msgs[2]["content"])),{"zh"})
        qq_reply=self.qq.c.handle(*self.qq.e);self.assertEqual(qq_reply["status"],"reply")
        self.assertGreater((len(self.qq.local.calls[-1][1])-2)//2,6)
        fixed=Mock(return_value=("そうだね。｜好。","neutral","none"))
        with patch.object(self.s.live_text,"_call_default",fixed):
            self.s.live_text.generate(self.model,"本轮",Event(),qq_force_server_default=True,
                                      server_default_guard=lambda *_:None)
        self.assertEqual([m["role"] for m in fixed.call_args.args[0]["messages"]],["system","user"])
        # A custom endpoint never receives the expanded PC text window.
        with patch.object(self.s.live_text._settings_store,"get",return_value={"llm":{"provider":"custom","model":"x"}}):
            with patch.object(self.s.live_text,"_dispatch_override",return_value=("好。","neutral","none")) as send:
                self.s.live_text.generate(self.model,"自定义",Event())
        self.assertLessEqual((len(send.call_args.args[2])-2)//2,6)
        self.qq.forbidden.assert_not_called()

    def test_stale_or_unknown_weights_cannot_get_extended_history(self):
        self.qq.local.history_window_ticket=lambda model:None
        self.s.live_text.generate(self.model,"旧桥",Event())
        self.assertLessEqual((len(self.qq.local.calls[-1][1])-2)//2,6)
        calls=iter([("pc","a"*64),None])
        self.qq.local.history_window_ticket=lambda model:next(calls)
        with self.assertRaisesRegex(ValueError,"pc_model_offline"):
            self.s.live_text.generate(self.model,"断开",Event())
        self.assertEqual(len(self.qq.local.calls),1)

    def test_late_prompt_growth_and_long_new_message_trim_complete_turns(self):
        with win.local_scope("fixture") as scope:
            a=ctx.build_live_context(self.s.replica,"短问")
            b=ctx.build_live_context(self.s.replica,"很长"*450)
            from dataclasses import replace
            c=ctx.fit_local_history(replace(a,system_prompt=a.system_prompt+"证"*450),"短问",scope)
        self.assertGreater(a.history_turns,b.history_turns)
        self.assertGreater(a.history_turns,c.history_turns)
        for v in (a,b,c):
            self.assertEqual(len(v.history_messages),v.history_turns*2)
            self.assertEqual(len(v.input_turns),v.history_turns)
            self.assertLessEqual(len(v.input_versions),8)
            self.assertIn("只返回严格 JSON",v.system_prompt)

    def test_source_reschedule_or_delete_discards_even_old_local_window_turn(self):
        aid=oid();self.s.replica.state("agenda",{"op_id":aid,"title":"安排","date":"2037-05-01"})
        old=oid()
        self.s.replica.state("_computed_chat_with_sources",("fixture",{"op_id":old,"text":"标记"},
                    "そうね。｜安排。",((aid,"cloud",aid),)))
        with win.local_scope("fixture"):
            before=ctx.build_live_context(self.s.replica,"安排")
            self.assertIn(old,before.input_turns)
            self.s.replica.state("agenda",{"id":aid,"op_id":oid(),"title":"安排","date":"2037-05-02"})
            after=ctx.build_live_context(self.s.replica,"安排")
            self.assertNotIn(old,after.input_turns)
            self.assertNotIn((aid,"cloud",aid),after.input_versions)


class PinnedBridge(unittest.TestCase):
    model=pctest.MODEL
    messages=[{"role":"user","content":"普通合成测试"}]

    def packet(self):
        return {"version":1,"instance":"0"*32,"seq":1,"node_name":"fixture",
                "llm_models":[self.model],"tts_voices":[],"asr_models":[],
                "active":None,"finish":None,"pull":False,"memory_plan_models":[self.model],
                "history_window_models":[self.model],"history_window_weights":{self.model:"a"*64}}

    def ready(self,hub,pool,packet,cancel):
        hub.exchange(packet)
        ticket=hub.history_window_ticket(self.model)
        f=pool.submit(hub.run_llm_local_history,self.model,self.messages,cancel,history_ticket=ticket)
        until=time.monotonic()+2
        while time.monotonic()<until:
            with hub._lock:
                if hub._jobs:return f
            time.sleep(.002)
        cancel.set()
        self.fail("test dispatch not queued")

    def test_claim_fail_closed_on_old_worker_new_instance_or_new_digest_and_cancel(self):
        for case in ("old","new_instance","reweight","cancel"):
            with self.subTest(case=case),ThreadPoolExecutor(1) as pool:
                hub=bridge.PCBridgeHub()
                pkt=self.packet(); stop=Event(); f=self.ready(hub,pool,pkt,stop)
                try:
                    pull=dict(pkt,pull=True,seq=2)
                    if case=="old":pull.pop("history_window_weights")
                    if case=="new_instance":pull["instance"]="1"*32
                    if case=="reweight":pull["history_window_weights"]={self.model:"b"*64}
                    if case=="cancel":stop.set()
                    self.assertIsNone(hub.exchange(pull)["job"])
                    with self.assertRaisesRegex(ValueError,"pc_model_offline|cancelled"):f.result(2)
                finally:stop.set()

    def test_worker_and_receiver_recheck_identity_and_never_retry(self):
        with pctest.fake(weights=True) as (oll,_,__), ThreadPoolExecutor(1) as pool:
            worker=bridge.LocalPCExecutor(ollama_port=oll.server_port)
            self.assertIsNone(worker.history_window_ticket(self.model))
            worker.catalog()  # explicit normal worker heartbeat, not initiated by this dialogue
            local_ticket=worker.history_window_ticket(self.model)
            self.assertEqual(local_ticket,("local","a"*64))
            hub=bridge.PCBridgeHub();pkt=self.packet(); stop=Event()
            fut=self.ready(hub,pool,pkt,stop)
            try:
                job=hub.exchange(dict(pkt,pull=True,seq=2))["job"]
                self.assertEqual(job["payload"]["expected_weight"],"a"*64)
                # Changing the tag after claim but before worker refresh must not release the body.
                oll.digest="b"*64
                with self.assertRaisesRegex(ValueError,"pc_model_offline"):worker.execute_job(job,stop)
                self.assertEqual(oll.calls,[])
                oll.digest="a"*64
                res=worker.execute_job(job,stop)
                self.assertEqual(oll.calls[0]["messages"],self.messages)
                self.assertEqual(oll.calls[0]["options"]["num_ctx"],win.CONTEXT_LIMIT)
                finish={"active":{"id":job["id"],"claim":job["claim"]},"finish":{"result":res}}
                self.assertTrue(hub.exchange(dict(pkt,seq=3,**finish))["finished"])
                self.assertIn("你好",fut.result(2)[0])
                never=Event();never.set()
                with self.assertRaises(ValueError):worker.execute_job(job,never)
                self.assertEqual(len(oll.calls),1)
            finally:stop.set()

    def test_old_worker_without_digest_cannot_create_expanded_ticket(self):
        hub=bridge.PCBridgeHub();p=self.packet();del p["history_window_weights"]
        hub.exchange(p);self.assertIsNone(hub.history_window_ticket(self.model))
        self.assertEqual(hub.catalog()["llm_models"],[self.model])


class StandalonePC(unittest.TestCase):
    setUpClass=pctest.Dialogue.__dict__["setUpClass"]
    setUp=pctest.Dialogue.setUp
    open=pctest.Dialogue.open
    client=pctest.Dialogue.client
    ask=pctest.Dialogue.ask
    result=pctest.Dialogue.result

    def test_pc_never_posts_expanded_context_after_retag(self):
        with pctest.fake(weights=True) as (oll,_,__), self.open() as ps, _serve(ps):
            p=self.client(ps,self.pp)
            backend=ps.dialogue.backend;probe=backend.history_window_ticket; count=[]
            def checked(model):
                if count:oll.digest="b"*64
                count.append(1)
                return probe(model)
            with patch.object(backend,"history_window_ticket",checked):
                seed(ps.replica);req,_=self.ask(p,"合成")
                self.assertEqual(self.result(p,req)["status"],"failed")
                self.assertEqual(len(count),2)
                self.assertEqual(oll.calls,[])

    def test_pc_rejects_over_budget_current_input_without_truncating_or_posting(self):
        with pctest.fake(weights=True) as (oll,_,__), self.open() as ps, _serve(ps):
            p=self.client(ps,self.pp)
            req,_=self.ask(p,"长"*1999)
            result=self.result(p,req)
            self.assertEqual((result["status"],result["error"]),("failed","memory_input_over_budget"))
            self.assertEqual(oll.calls,[])

    def test_real_pc_https_and_ollama_wire_see_bounded_whole_local_history(self):
        with pctest.fake(weights=True) as (oll,_,__), self.open() as ps, _serve(ps):
            p=self.client(ps,self.pp)
            seed(ps.replica)
            req,_=self.ask(p,"现在")
            self.assertEqual(self.result(p,req)["status"],"done")
            messages=oll.calls[-1]["messages"]
            self.assertGreater((len(messages)-2)//2,6)
            self.assertEqual(messages[-1]["content"],"现在")
            self.assertEqual(set(json.loads(messages[2]["content"])),{"zh"})


if __name__=="__main__":unittest.main()

"""Independent #184 integrated contract: local-only synthetic transports, real AMF1 and QQ stores."""
from datetime import datetime, timezone
import json
from threading import Event
from types import SimpleNamespace
import unittest
from unittest import mock

from amadeus import qq_core, qq_runtime
from amadeus.qq_channel import QQChannel, QQInbox
from amadeus.qq_cloud_budget import DailyQQCloudBudget
from amadeus.qq_proactive import Candidate
from amadeus.qq_transport import QQInbound, QQReceipt
from tests import test_qq_core167 as fixture


OWNER=fixture.OWNER
MODEL="qwen-flash"
WORKSPACE="llm-preview00"
HOST=WORKSPACE+".cn-beijing.maas.aliyuncs.com"
PATH="/compatible-mode/v1/chat/completions"


class DailyQQIntegration(unittest.TestCase):
    open=fixture.Core167.open

    def setUp(self):
        fixture.Core167.setUp(self)
        self.heartbeat={"online":True,"llm_models":[fixture.MODEL]}
        self.s.live_settings=self.settings
        self.s.pc_bridge=SimpleNamespace(catalog=lambda:dict(self.heartbeat))
        file=self.tmp/"qq_daily.sqlite3"
        DailyQQCloudBudget.initialize(file,OWNER,MODEL,WORKSPACE)
        self.budget=DailyQQCloudBudget(file,OWNER,clock=lambda:self.now)
        self.authorization=True
        self.c=qq_core.QQConversation(self.s,self.path,owner_id=OWNER,enabled=True,
                                     daily_cloud_budget=self.budget,cloud_grant=lambda:self.authorization,
                                     clock=lambda:self.now)
        self.requests=[]
        self.before_response=None
        self.s.live_text._post=self.synthetic_post
        self.source=Candidate("agenda","never-send-source-id","token-rev",self.now+900,"合成：今天的日程")
        self.resolved=self.source
        self.choose=qq_runtime.AdaptiveProactiveDecision(
            self.s,budget=self.budget,cloud_granted=lambda:self.authorization,granted=lambda:True,
            cancel=Event(),resolve=lambda *args:self.resolved,clock=lambda:self.now)

    def synthetic_post(self,host,path,body,token,guard):
        self.assertEqual((host,path),(HOST,PATH))
        req=json.loads(body)
        self.requests.append(req)
        if self.before_response:
            self.before_response()
        content={"ja":"こんにちは。","zh":"你好。"}
        if "SILENCE" in req["messages"][0]["content"]:
            content={"ja":"今なら送っていい。","zh":"发送：SEND。"}
        return json.dumps({"model":MODEL,"choices":[{"finish_reason":"stop","message":{
            "role":"assistant","content":json.dumps(content,ensure_ascii=False)}}]},ensure_ascii=False).encode()

    def reply(self,key,**kw):
        return self.c.handle(key,OWNER,"本轮："+key,self.now,**kw)["status"]

    def offline(self):
        self.heartbeat={"online":False,"llm_models":[]}

    def test_local_online_no_charge_unknown_never_auto_cloud(self):
        self.assertEqual(self.reply("local"),"reply")
        self.assertEqual((len(self.local.calls),len(self.requests),self.budget.status()["used"]),(1,0,0))
        for provider in ("server_default","pc_local"):
            self.settings.update({"llm":{"provider":provider,"model":fixture.MODEL}})
            for health in ({"online":True},{"unrelated":False},{}):
                with self.subTest(provider=provider,health=health):
                    self.heartbeat=health
                    self.assertFalse(qq_core.qq_cloud_route_needed(self.s))
            self.offline()
            self.assertTrue(qq_core.qq_cloud_route_needed(self.s))
        self.s.pc_bridge.catalog=mock.Mock(side_effect=TimeoutError("synthetic unknown"))
        self.assertFalse(qq_core.qq_cloud_route_needed(self.s))

    def test_only_current_prompt_plus_fixed_instruction_leaves_on_offline_fallback(self):
        self.offline()
        self.s.replica.state("chat",fixture.op(text="previous-secret-marker"))
        self.s.replica.state("agenda",fixture.op(title="agenda-secret-marker",date="2034-01-25"))
        self.assertEqual(self.reply("isolated-turn"),"reply")
        req,=self.requests
        self.assertEqual([x["role"] for x in req["messages"]],["system","user"])
        self.assertEqual(req["messages"][-1]["content"],"本轮：isolated-turn")
        for s in ("previous-secret-marker","agenda-secret-marker",OWNER):
            self.assertNotIn(s,str(req))
        self.assertEqual(self.budget.status()["used"],1)
        self.assertEqual(self.reply("isolated-turn"),"duplicate")
        self.assertEqual(len(self.requests),1)
        self.assertFalse(self.local.calls)

    def test_real_slash_cloud_admission_and_no_duplicate(self):
        p=self.tmp/"inbox.sqlite"
        QQInbox.initialize(p,OWNER)
        inbox=QQInbox(p,OWNER,clock=lambda:self.now)
        send=mock.Mock(return_value=QQReceipt(True,"sent","confirmed"))
        ch=QQChannel(owner_id=OWNER,inbox=inbox,conversation=self.c,enabled=True,
                     transport=SimpleNamespace(send=send))
        stamp=datetime.fromtimestamp(self.now,timezone.utc).isoformat()
        event=QQInbound("explicit",OWNER,"/cloud 当次请求",stamp)
        self.assertEqual(ch.on_message(event),"accepted")
        self.assertEqual(ch.process_once(),"sent")
        self.assertEqual(self.requests[0]["messages"][-1]["content"],"当次请求")
        self.assertEqual(send.call_count,1)
        self.assertFalse(self.local.calls)
        self.assertEqual(self.budget.status()["used"],1)
        self.assertNotEqual(ch.on_message(event),"accepted")
        self.assertEqual(ch.process_once(),"empty")
        self.assertEqual(len(self.requests),1)

    def test_reply_and_proactive_share_16th_then_17th_is_refused(self):
        self.offline()
        # Even a pre-existing historical lifetime grant cannot pay for the 17th call.
        qq_core.QQConversation.authorize_cloud(self.path,owner_id=OWNER,workspace=WORKSPACE,
                                               model=MODEL,max_calls=3,allow_ordinary_context=True)
        for i in range(14):
            self.budget.debit("seed:"+str(i),MODEL,HOST,PATH)
        self.assertEqual(self.reply("slot15"),"reply")
        prior=self.s.replica.state()["messages"]
        self.assertTrue(self.choose(self.source))
        self.assertEqual(self.s.replica.state()["messages"],prior)
        req=self.requests[-1]
        self.assertEqual(json.loads(req["messages"][-1]["content"]),{"kind":"agenda","candidate":self.source.text})
        for s in (OWNER,"token-rev","never-send-source-id","slot15"):
            self.assertNotIn(s,str(req))
        self.assertEqual(self.budget.status()["used"],16)
        self.assertEqual(self.reply("slot17",cloud_requested=True),"cloud_quota_exhausted")
        self.assertFalse(self.choose(self.source))
        self.assertEqual(len(self.requests),2)
        self.budget.revoke()
        self.assertFalse(self.budget.status()["enabled"])
        self.assertEqual(self.budget.status()["used"],16)
        self.assertEqual(self.reply("disabled",cloud_requested=True),"cloud_not_authorized")
        self.assertEqual(len(self.requests),2)

    def test_no_automatic_retry_or_cloud_after_local_failure(self):
        self.local.run=mock.Mock(side_effect=TimeoutError("simulated local timeout"))
        self.assertNotEqual(self.reply("local-failure"),"reply")
        self.assertEqual((len(self.local.calls),len(self.requests),self.budget.status()["used"]),(1,0,0))
        self.offline()
        self.before_response=mock.Mock(side_effect=TimeoutError("simulated lost remote receipt"))
        self.assertNotEqual(self.reply("wire-unknown"),"reply")
        self.assertNotEqual(self.reply("wire-unknown"),"reply")
        self.assertEqual((len(self.local.calls),len(self.requests),self.budget.status()["used"]),(1,1,1))

    def test_authority_and_candidate_rechecked_at_egress(self):
        self.offline()
        # Change the authority *after* the first route choice and source selection, before the guard.
        real=self.s.live_text.qq_cloud_decision
        for what in ("deleted","revised","revoked","online"):
            with self.subTest(what=what):
                self.authorization=True
                self.offline()
                self.resolved=self.source
                def change(*args,**kw):
                    if what=="deleted": self.resolved=None
                    if what=="revised": self.resolved=Candidate("agenda",self.source.source_id,"rev-new",self.now+120,"已改期")
                    if what=="revoked": self.authorization=False
                    if what=="online": self.heartbeat={"online":True,"llm_models":[fixture.MODEL]}
                    return real(*args,**kw)
                with mock.patch.object(self.s.live_text,"qq_cloud_decision",side_effect=change):
                    self.assertFalse(self.choose(self.source))
        self.assertFalse(self.requests)
        self.assertEqual(self.budget.status()["used"],0)

    def test_reconnect_after_ordinary_route_selection_prevents_charge(self):
        self.offline()
        real=self.s.live_text.generate
        def change(*args,**kw):
            self.heartbeat={"online":True,"llm_models":[fixture.MODEL]}
            return real(*args,**kw)
        with mock.patch.object(self.s.live_text,"generate",side_effect=change):
            self.assertNotEqual(self.reply("reconnected"),"reply")
        self.assertEqual((len(self.requests),len(self.local.calls),self.budget.status()["used"]),(0,0,0))


if __name__=="__main__":
    unittest.main()

"""Real old QQ protocol shape/inbox/receipt and native s5 runtime with local fake."""
from contextlib import contextmanager,closing
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock
from unittest.mock import patch
from uuid import uuid4
import sqlite3
import unittest

from amadeus.qq_channel import QQInbox
from amadeus.qq_core import QQConversation,_event_op
from amadeus.qq_transport import QQTransport,QQReceipt
from amadeus.qq_proactive import QQProactiveOutbox,Policy
from amadeus.qq_cloud_budget import DailyQQCloudBudget
from amadeus.web_amf2_runtime import LocalAccess
from amadeus.web_component_evidence_reply import ComponentEvidenceReply
from amadeus.web_component_lifetime import ComponentLifetime
from amadeus.web_component_qq_proactive import ComponentQQSources
from amadeus.web_component_qq_dialogue import ComponentQQDialogue
from amadeus.web_memory_component_store import ComponentStore
from tests.test_qq_transport166 import incoming,Wire

class Local:
    model="local-fixture"
    def __init__(self):self.calls=[];self.online=True;self.hook=None
    def ready(self):return self.online
    def generate(self,ctx,prompt,cancel):
        self.calls.append((ctx,prompt))
        if self.hook:self.hook()
        return "はい。｜我记下了合成请求。"

class QQNative235(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory())).resolve();pair=str(uuid4())
        self.store=ComponentStore.initialize(self.root/"s5",self.root/"floor",pair=pair,node="cloud")
        self.peer=ComponentStore.initialize(self.root/"pc",self.root/"pcfloor",pair=pair,node="pc")
        self.addCleanup(self.store.close);self.addCleanup(self.peer.close)
        self.now=datetime.fromisoformat("2026-12-23T17:00:00+08:00").timestamp()
        self.clock=lambda:self.now
        self.enterContext(patch("amadeus.web_memory_component_store._clock",side_effect=lambda:int(self.now*1000)))
        self.owner="owner";self.gate=RLock();self.stamp=1;self.granted=True;self.private=False
        inbox_file=self.root/"inbox";QQInbox.initialize(inbox_file,self.owner)
        self.inbox=QQInbox(inbox_file,self.owner,clock=self.clock)
        self.receipt=self.root/"receipt";QQConversation.initialize(self.receipt,owner_id=self.owner)
        self.wire=Wire()
        self.transport=QQTransport(owner_openid=self.owner,app_id="synthetic",secret_source=lambda:"fake-secret",request=self.wire.request,clock=self.clock)
        self.backend=Local();self.life=ComponentLifetime(self.store,clock_ms=lambda:int(self.clock()*1000))
        self.runtime=ComponentEvidenceReply(self.store,self.backend,enabled=True,lifetime=self.life)
        self.policy=Policy(daily_cap=16,quiet_start=None,quiet_end=None,cooldown_seconds=0)
        self.outbox=QQProactiveOutbox(self.root/"outbox",self.owner,clock=self.clock,policy=self.policy)
        self.sources=ComponentQQSources(self.store,enabled=True,memory_enabled=True,allowed=lambda:self.granted,private=lambda:self.private,clock=self.clock,policy=self.policy)
        self.channel=self.open()
        self.web=LocalAccess("web",lambda:self.gate)
        self.enterContext(patch("http.client.HTTPSConnection",side_effect=AssertionError("network forbidden")))
    def fence(self,owner):
        return self.stamp if owner==self.owner and self.granted and not self.private else None
    def open(self,**kw):
        return ComponentQQDialogue(owner_id=self.owner,inbox=self.inbox,receipt_db=self.receipt,
            runtime=self.runtime,transport=self.transport,guard=lambda:self.gate,permission_stamp=self.fence,
            enabled=True,sources=self.sources,proactive=self.outbox,**kw)
    def event(self,mid="m1",text="QQ合成问题"):
        d=incoming(mid,owner=self.owner,text=text)
        d["d"]["timestamp"]=datetime.fromtimestamp(self.now).astimezone().isoformat()
        # Fresh parser represents a gateway reconnect; real transport itself
        # may suppress duplicate frames in RAM before the durable inbox sees them.
        parser=QQTransport(owner_openid=self.owner,app_id="synthetic",secret_source=lambda:"fake-secret",request=self.wire.request,clock=self.clock)
        return parser.accept(d)
    def posts(self):
        return [x for x in self.wire.calls if x[1].endswith("/messages")]
    def sync(self):
        for src,dst in ((self.store,self.peer),(self.peer,self.store)):
            after=dst.stats(mode="normal")["received"]
            while batch:=src.export(after,mode="normal"):
                dst.ingest(batch,authenticated_peer=src.node,mode="normal");after+=len(batch)
    def get(self,mid="m1"):
        op=_event_op(self.owner,mid)
        u,=tuple(r for r in self.store.references("user",mode="normal")[1] if r.operation==op)
        a,=tuple(r for r in self.store.references("assistant",mode="normal")[1] if r.operation==op)
        return u,a
    def test_real_wire_web_shared_history_receipt_and_retraction(self):
        seed=self.runtime.generate(self.web,op_id=str(uuid4()),prompt="Web最先写入的合成信息")
        self.assertEqual(self.channel.on_message(self.event()),"accepted")
        self.assertEqual(self.channel.process_once(),"sent")
        self.assertIn("Web最先写入的合成信息",repr(self.backend.calls[-1][0].history_messages))
        u,a=self.get()
        self.assertEqual(self.store.read(u,mode="normal"),"QQ合成问题")
        self.assertEqual(self.runtime.answer(self.web,a),"はい。｜我记下了合成请求。")
        self.assertIn(seed["answer"],self.store.describe(a,mode="normal").parents)
        self.assertEqual(self.posts()[0][3]["msg_id"],"m1");self.assertEqual(self.posts()[0][3]["content"],"我记下了合成请求。")
        status=self.sources.reply_status(a)
        self.assertEqual((status["transport"],status["heard"]),("platform_accepted","unproven"))
        self.assertEqual(self.inbox.counts(),{"done":1})
        self.assertEqual(self.channel.on_message(self.event("m1","尝试改写")),"duplicate")
        self.assertEqual(self.channel.process_once(),"empty")
        self.assertEqual(len(self.backend.calls),2);self.assertEqual(len(self.posts()),1)
        self.sync()
        self.assertEqual(self.peer.read(u,mode="normal"),"QQ合成问题")
        self.store.withdraw(str(uuid4()),"turn",u.operation,mode="normal");self.sync()
        with self.assertRaises(ValueError):self.runtime.answer(self.web,a)
        self.assertEqual(self.peer.status(a,mode="normal"),"invalid")
        self.assertEqual(self.channel.on_message(self.event()),"duplicate")
        self.assertEqual(len(self.posts()),1)
        with closing(sqlite3.connect(self.inbox.path)) as db:
            self.assertEqual(db.execute("SELECT text,message_id,sender,timestamp FROM inbox").fetchall(),[(None,None,None,None)])
    def test_unknown_transport_commit_retained_but_not_sent_twice_after_restart(self):
        self.wire.replies["/v2/users/owner/messages"]=TimeoutError()
        self.channel.on_message(self.event())
        self.assertEqual(self.channel.process_once(),"text_uncertain")
        u,a=self.get()
        self.assertEqual(self.sources.reply_status(a)["transport"],"unproven")
        self.assertEqual(self.inbox.counts(),{"uncertain":1})
        reopened=self.open()
        self.assertEqual(reopened.on_message(self.event()),"duplicate")
        self.assertEqual(reopened.process_once(),"empty")
        self.assertEqual(len(self.backend.calls),1);self.assertEqual(len(self.posts()),1)
        with closing(sqlite3.connect(self.receipt)) as db:
            self.assertEqual(db.execute("SELECT state FROM receipt").fetchall(),[("done",)])
    def test_preexisting_legacy_receipt_denies_new_model_even_when_inbox_absent(self):
        old=QQConversation(None,self.receipt,owner_id=self.owner)
        op=_event_op(self.owner,"historic")
        self.assertEqual(old._reserve(op),"new");old._mark(op,"done")
        self.channel.on_message(self.event("historic"))
        self.assertEqual(self.channel.process_once(),"duplicate")
        self.assertEqual(self.backend.calls,[]);self.assertEqual(self.posts(),[])
    def test_unclaimed_restart_and_claimed_crash(self):
        self.channel.on_message(self.event("pending"))
        reopened=self.open(resume_pending=lambda owner,version:owner==self.owner and version==1)
        self.assertEqual(reopened.process_once(),"sent")
        reopened.on_message(self.event("claimed"));self.assertIsNotNone(self.inbox.claim())
        restarted=self.open()
        self.assertEqual(restarted.on_message(self.event("claimed")),"duplicate")
        self.assertEqual(restarted.process_once(),"empty");self.assertEqual(len(self.backend.calls),1)
        reopened.on_message(self.event("ambiguous"))
        self.assertEqual(restarted.process_once(),"old_session_held")
        self.assertEqual(len(self.backend.calls),1)
    def test_pc_offline_and_cloud_voice_commands_notice_no_quota_or_model(self):
        self.backend.online=False
        self.channel.on_message(self.event("offline"))
        self.assertEqual(self.channel.process_once(),"not_replied")
        self.assertIn("没有调用云端",self.posts()[-1][3]["content"])
        self.channel.on_message(self.event("cloud","/cloud test"))
        self.assertEqual(self.channel.process_once(),"not_replied")
        self.assertIn("未调用云端 API",self.posts()[-1][3]["content"])
        self.channel.on_message(self.event("voice","/voice test"))
        self.assertEqual(self.channel.process_once(),"not_replied")
        self.assertIn("暂未接入语音",self.posts()[-1][3]["content"])
        self.assertEqual(self.backend.calls,[]);self.assertEqual(self.store.references("user",mode="normal")[1],())
        with closing(sqlite3.connect(self.receipt)) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM sqlite_master WHERE name='cloud_policy'").fetchone()[0],0)
    def test_private_or_grant_change_before_generate_or_commit_and_no_send(self):
        self.private=True;self.assertEqual(self.channel.on_message(self.event("private")),"disabled")
        self.private=False;self.channel.on_message(self.event("queued"));self.stamp+=1
        self.assertEqual(self.channel.process_once(),"old_session_held")
        self.channel.on_message(self.event("racing"))
        self.backend.hook=lambda:setattr(self,"stamp",self.stamp+1)
        self.assertEqual(self.channel.process_once(),"generation_held")
        self.assertEqual(self.posts(),[])
        self.assertEqual(self.store.references("user",mode="normal")[1],())
    def test_source_withdrawal_after_actual_commit_before_transport(self):
        orig=self.runtime.answer
        def race(access,a):
            raw=orig(access,a);self.store.withdraw(str(uuid4()),"assistant",a.operation,mode="normal");return raw
        self.runtime.answer=race
        self.channel.on_message(self.event("withdraw"))
        self.assertEqual(self.channel.process_once(),"source_changed")
        self.assertEqual(self.posts(),[]);self.assertEqual(len(self.backend.calls),1)
        self.assertEqual(self.channel.on_message(self.event("withdraw")),"duplicate")
    def test_followup_metadata_real_user_and_no_automatic_dispatch(self):
        self.channel.on_message(self.event("follow","QQ跟进｜兴趣｜试听｜2026-12-23｜比较合成尾音"))
        self.assertEqual(self.channel.process_once(),"sent")
        c,=self.sources.candidates();self.assertIn("比较合成尾音",c.text)
        self.assertEqual(len(self.posts()),1);self.assertEqual(self.outbox.status(self.owner)["counts"],{})
        self.channel.on_message(self.event("cancel","QQ取消跟进｜试听"))
        self.assertEqual(self.channel.process_once(),"sent")
        self.assertEqual(self.sources.candidates(),[])

    def test_existing_daily_cloud_budget_untouched_and_success_ack_annotation_failure(self):
        file=self.root/"existing-daily"
        DailyQQCloudBudget.initialize(file,self.owner,"qwen-flash","llm-fixture86",16)
        budget=DailyQQCloudBudget(file,self.owner,self.clock)
        budget.debit("reply:already-spent","qwen-flash","llm-fixture86.cn-beijing.maas.aliyuncs.com",
                     "/compatible-mode/v1/chat/completions")
        before=budget.status()
        self.assertEqual(before["used"],1)
        with patch.object(self.sources,"record_accepted_reply",side_effect=OSError("simulated metadata failure")):
            self.channel.on_message(self.event("ackerr"))
            self.assertEqual(self.channel.process_once(),"sent")
        self.assertEqual(self.inbox.counts(),{"done":1})
        self.assertEqual(self.channel.on_message(self.event("ackerr")),"duplicate")
        self.backend.online=False
        self.channel.on_message(self.event("offline-budget"));self.assertEqual(self.channel.process_once(),"not_replied")
        self.channel.on_message(self.event("cloud-budget","/cloud hello"));self.assertEqual(self.channel.process_once(),"not_replied")
        self.assertEqual(budget.status(),before)
        self.assertEqual(len(self.backend.calls),1)
        self.assertEqual(len(self.posts()),3)

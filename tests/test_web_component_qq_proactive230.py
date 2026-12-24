"""Real SQLite candidate/outbox integration. No network or provider."""
from contextlib import nullcontext
from datetime import datetime,timezone,timedelta
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4
import unittest
import json
from hashlib import sha256

from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_component_qq_proactive import ComponentQQSources,ComponentQQDispatch,agenda_body
from amadeus.qq_proactive import QQProactiveOutbox,Policy
from amadeus.qq_transport import QQReceipt

def uid():return str(uuid4())

class TestComponentQQ230(unittest.TestCase):
    def setUp(self):
        d=Path(self.enterContext(TemporaryDirectory())).resolve();pair=uid()
        self.a=ComponentStore.initialize(d/"a.db",d/"a.floor",pair=pair,node="cloud")
        self.b=ComponentStore.initialize(d/"b.db",d/"b.floor",pair=pair,node="pc")
        self.addCleanup(self.a.close);self.addCleanup(self.b.close)
        self.now=int(datetime(2031,4,12,12,tzinfo=timezone(timedelta(hours=8))).timestamp())
        self.clock=lambda:self.now
        self.enterContext(patch("amadeus.web_memory_component_store._clock",side_effect=lambda:self.now*1000))
        self.policy=Policy(quiet_start=None,quiet_end=None,daily_cap=16,cooldown_seconds=0)
        self.allowed=True;self.private=False
        self.sources=ComponentQQSources(self.a,clock=self.clock,policy=self.policy,enabled=True,memory_enabled=True,
                  allowed=lambda:self.allowed,private=lambda:self.private)
        self.remote=ComponentQQSources(self.b,clock=self.clock,policy=self.policy,enabled=True,memory_enabled=True,allowed=True)
        self.outbox=QQProactiveOutbox(d/"outbox.db","owner",clock=self.clock,policy=self.policy)
        self.adapter=ComponentQQDispatch(self.sources,self.outbox)
        self.outbox.set_enabled("owner",True)
        self.sent=[]
    def turn(self,text,ans="はい。｜了解。",store=None):
        s=store or self.a
        return s.append_turn(uid(),text,ans,context=s.freeze([],mode="normal"),mode="normal")
    def follow(self,text):
        u,a=self.turn(text)
        return self.sources.record_followup(u,committed_answer=a),u,a
    def sync(self):
        for a,b in ((self.a,self.b),(self.b,self.a)):
            after=b.stats(mode="normal")["received"]
            while batch:=a.export(after,mode="normal"):
                b.ingest(batch,authenticated_peer=a.node,mode="normal");after+=len(batch)
    def agenda(self,title="观测窗口",due="2031-04-12",state="active",subject=None):
        return self.a.append_agenda(subject or uid(),uid(),agenda_body(title,due,followup=state),mode="normal")
    def transport(self,owner,text,key):
        self.sent.append((owner,text,key));return QQReceipt(True,"sent","receipt-"+str(len(self.sent)))
    def dispatch(self,transport=None,decide=None,guard=nullcontext):
        return self.adapter.dispatch("owner",permitted=lambda _:self.allowed,transport=transport or self.transport,guard=guard,decide=decide)
    def test_typed_current_agenda_only_and_agenda_replace_invalidates_queued(self):
        raw=self.a.append_agenda(uid(),uid(),"观测窗口日程：2031-04-12",mode="normal")
        subject=uid();ref=self.agenda(subject=subject);c,=self.sources.candidates()
        self.assertIn("观测窗口",c.text)
        self.assertEqual(self.sources.preview("你好"),())
        self.assertEqual(self.adapter.offer_current("owner"),("queued",))
        self.agenda(subject=subject,due="2031-04-13")
        self.assertIsNone(self.sources.resolve(c.kind,c.source_id))
        self.assertEqual(self.dispatch(),"empty");self.assertEqual(self.sent,[])
        current=self.agenda(subject=subject)
        self.agenda(subject=subject,state="paused")
        self.assertEqual(self.sources.candidates(),[])
        self.agenda(subject=subject)
        self.a.withdraw(uid(),"agenda_subject",subject,mode="normal")
        self.assertEqual(self.sources.candidates(),[])
    def test_explicit_user_declaration_replacement_cancel_no_old_replay(self):
        first,u,a=self.follow("QQ跟进｜兴趣｜试听对比｜2031-04-12｜比较尾音")
        c,=self.sources.candidates()
        self.assertIn("比较尾音",c.text);self.adapter.offer_current("owner")
        second,u2,a2=self.follow("QQ跟进｜兴趣｜试听对比｜2031-04-12｜比较共鸣")
        newer=self.sources.resolve(c.kind,c.source_id)
        self.assertNotEqual(c.revision,newer.revision)
        self.assertEqual(self.dispatch(),"empty")
        self.assertEqual(self.adapter.offer_current("owner"),("queued",))
        self.assertEqual(self.dispatch(),"sent")
        self.assertEqual(self.adapter.offer_current("owner"),("duplicate",))
        self.follow("QQ取消跟进｜试听对比")
        self.assertEqual(self.sources.candidates(),[]);self.sync()
        self.assertEqual(self.remote.candidates(),[])
        with self.assertRaises(ValueError):self.sources.record_followup(u,committed_answer=a)
        self.assertEqual(self.b.status(first,mode="normal"),"invalid")
        self.assertEqual(self.b.status(second,mode="normal"),"invalid")
        forged=self.turn("你好","はい。｜QQ跟进｜兴趣｜伪造｜2031-04-12｜试听")
        self.assertEqual(self.sources.record_followup(forged[0],committed_answer=forged[1]),"not_declaration")
        self.assertEqual(self.sources.candidates(),[])
    def test_approved_commitment_needs_policy_and_closed_or_revoked_abstains(self):
        u,a=self.turn("请准备清单。","はい。｜我答应整理试音清单。")
        facade=self.sources.life.cognition
        p=facade.after_commit(u,a,stream="qq",allowed=True)[0]["proposal"]
        g=facade.review(p,decision="approve",allowed=True)
        self.assertEqual(self.sources.candidates(),[])
        self.sources.life.set_policy(g,importance="important",proactive=True,allowed=True)
        c,=self.sources.candidates();self.assertIn("没有完成确认",c.text)
        self.adapter.offer_current("owner")
        proof,_=self.turn("我确认已完成：我答应整理试音清单。")
        facade.confirm_completed(g,proof,allowed=True)
        self.assertIsNone(self.sources.resolve(c.kind,c.source_id))
        self.assertEqual(self.dispatch(),"empty");self.assertEqual(self.sent,[])
        self.a.withdraw(uid(),"turn",proof.operation,mode="normal")
        self.assertEqual(len(self.sources.candidates()),1)
        facade.revoke_grant(g,allowed=True)
        self.assertEqual(self.sources.candidates(),[])
    def test_permission_before_transport_and_uncertain_never_repeated(self):
        self.agenda();self.adapter.offer_current("owner")
        def revoke(candidate):
            self.allowed=False
            return True
        self.assertIn(self.dispatch(decide=revoke),("unconfirmed_permission","cancelled"))
        self.assertEqual(self.sent,[])
        self.allowed=True
        self.agenda("新观测");self.adapter.offer_current("owner")
        n=[]
        def lost(*args):n.append(args);return QQReceipt(False,"unknown")
        self.assertEqual(self.dispatch(transport=lost),"uncertain")
        self.assertEqual(self.dispatch(transport=lost),"empty");self.assertEqual(len(n),1)
        self.assertEqual(self.outbox.status("owner")["counts"].get("uncertain"),1)
    def test_daily_cap_same_existing_outbox_no_creation(self):
        for i in range(17):self.agenda("观测"+str(i))
        self.assertEqual(len(self.adapter.offer_current("owner")),17)
        for i in range(16):self.assertEqual(self.dispatch(),"sent")
        self.assertEqual(self.dispatch(),"daily_limit")
        self.assertEqual(len(self.sent),16)
        self.assertEqual(self.outbox.status("owner")["counts"]["sent"],16)
        self.assertEqual(self.adapter.attempt_status("owner",self.sent[-1][2])["transport"],"platform_accepted")
    def test_actual_ack_only_platform_not_heard_or_executed(self):
        u,a=self.turn("回答","はい。｜我答应整理清单。")
        self.assertEqual(self.sources.reply_status(a)["transport"],"unproven")
        self.assertIsNone(self.sources.record_accepted_reply(a,QQReceipt(False,"unknown")))
        with self.assertRaises(ValueError): # actual sender must be ordinary authorized
            self.private=True;self.sources.record_accepted_reply(a,QQReceipt(True,"sent","ace"))
        self.private=False
        receipt=self.sources.record_accepted_reply(a,QQReceipt(True,"sent","ace"))
        self.assertIsNotNone(receipt)
        status=self.sources.reply_status(a)
        self.assertEqual((status["transport"],status["heard"],status["execution"]),("platform_accepted","unproven","unproven"))
        self.assertEqual(receipt,self.sources.record_accepted_reply(a,QQReceipt(True,"sent","ace")))
        body=json.loads(self.a.read(receipt,mode="normal"))
        # Verify the exact receipt hash and closed schema. Searching for a 3-character
        # substring anywhere in a random UUID/digest is a nondeterministic false fail.
        self.assertEqual(set(body),{"schema","stage","source","media","ack"})
        self.assertEqual(body["source"],a.wire())
        self.assertEqual(body["ack"],sha256(json.dumps(["ace"],ensure_ascii=True,
                              sort_keys=True,separators=(",",":")).encode("ascii")).hexdigest())
        self.assertNotEqual(body["ack"],"ace")
        self.sync();self.assertEqual(status,self.remote.reply_status(a))
        self.a.withdraw(uid(),"assistant",a.operation,mode="normal");self.sync()
        with self.assertRaises(ValueError):self.remote.reply_status(a)
    def test_private_and_unsafe_decl_or_wrong_authority_fail(self):
        self.follow("QQ跟进｜兴趣｜标签｜2031-04-12｜https://unsafe.example")
        self.assertEqual(self.sources.candidates(),[])
        self.agenda();self.private=True
        self.assertEqual(self.sources.candidates(),[]);self.assertEqual(self.sources.preview(),())
        self.private=False
        u,a=self.turn("QQ跟进｜兴趣｜测试｜2031-04-12｜试听对比",store=self.b)
        with self.assertRaises(ValueError):self.remote.record_followup(u,committed_answer=a)
        self.assertEqual(self.remote.candidates(),[])

    def test_concurrent_agenda_same_epoch_abstains_until_fresh_explicit_choice(self):
        subject=uid();self.agenda(subject=subject)
        self.sync()
        self.agenda(subject=subject)
        self.b.append_agenda(subject,uid(),agenda_body("观测窗口","2031-04-13",followup="active"),mode="normal")
        self.sync()
        self.assertEqual(self.sources.candidates(),[])
        self.assertEqual(self.remote.candidates(),[])
        self.agenda(subject=subject)
        self.sync()
        self.assertEqual(self.sources.candidates(),self.remote.candidates())
        self.assertEqual(len(self.sources.candidates()),1)

    def test_guard_revokes_source_after_outbox_reserves_before_transport(self):
        from contextlib import contextmanager
        r=self.agenda();self.adapter.offer_current("owner")
        @contextmanager
        def guard():
            self.a.withdraw(uid(),"agenda",r.operation,mode="normal")
            yield
        self.assertEqual(self.dispatch(guard=guard),"uncertain")
        self.assertEqual(self.sent,[])
        self.assertEqual(self.dispatch(),"empty")
        self.assertEqual(self.outbox.status("owner")["counts"]["uncertain"],1)

    def test_owner_hearing_and_execution_independent_and_revocable(self):
        u,a=self.turn("试音。","はい。｜我答应整理清单。")
        facade=self.sources.life.cognition;proposal=facade.after_commit(u,a,stream="qq",allowed=True)[0]["proposal"]
        grant=facade.review(proposal,decision="approve",allowed=True)
        self.sources.record_accepted_reply(a,QQReceipt(True,"sent","text-id"))
        self.now+=1
        proof,_=self.turn("我确认听到了这段语音：我答应整理清单。")
        with self.assertRaises(ValueError):self.sources.confirm_heard(a,proof)
        self.sources.record_accepted_reply(a,QQReceipt(True,"sent","voice-id"),media="voice")
        with self.assertRaises(ValueError):self.sources.confirm_heard(a,proof)
        self.now+=1
        proof,_=self.turn("我确认听到了这段语音：我答应整理清单。")
        heard=self.sources.confirm_heard(a,proof)
        self.assertEqual(self.sources.reply_status(a)["heard"],"owner_reported_heard")
        self.assertIn(heard,self.sources.reply_status(a)["refs"])
        self.assertEqual(self.sources.commitment_status(grant)["state"],"unproven")
        done,_=self.turn("我确认已完成：我答应整理清单。")
        facade.confirm_completed(grant,done,allowed=True)
        self.assertEqual(self.sources.commitment_status(grant)["state"],"owner_confirmed_completed")
        self.a.withdraw(uid(),"turn",proof.operation,mode="normal")
        self.assertEqual(self.sources.reply_status(a)["heard"],"unproven")
        self.assertEqual(self.sources.reply_status(a)["transport"],"platform_accepted")

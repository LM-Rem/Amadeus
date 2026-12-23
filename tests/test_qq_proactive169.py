"""#169: real SQLite + AMF1, synthetic owner/clock; never contacts QQ."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from threading import Event
from types import SimpleNamespace
import json
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from uuid import uuid4

from amadeus.qq_proactive import Candidate, P8AgendaSources, PCProactiveDecision, Policy, QQProactiveOutbox
from amadeus.web_live_proactive import LiveProactive
from amadeus.web_provider_service import _Pair


TZ = timezone(timedelta(hours=8))


class QQProactiveTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.now = int(datetime(2026, 12, 23, 11, tzinfo=TZ).timestamp())
        self.owner = "alice-private-id"
        self.policy = Policy()
        self.current = {}
        self.sent = []
        self.allowed = True
        self.restart()

    def restart(self):
        self.box = QQProactiveOutbox(self.base/"channel.sqlite", self.owner,
                                     policy=self.policy, clock=lambda:self.now)

    def candidate(self, source="agenda-1", rev="v1", **changes):
        c = replace(Candidate("agenda", source, rev, self.now+86400, "合成日程标题"), **changes)
        self.current[c.kind, c.source_id] = c
        return c

    def enable(self):
        self.box.set_enabled(self.owner, True)

    def offer(self, c):
        return self.box.offer(self.owner, c)

    def run_once(self, **kw):
        def send(owner, text, key):
            self.sent.append((owner, text, key))
            return "fake-receipt"
        return self.box.dispatch(self.owner, **dict(dict(
            permitted=lambda _:self.allowed,resolve=lambda k,i:self.current.get((k,i)),send=send), **kw))

    def test_default_silent_and_single_owner(self):
        c = self.candidate()
        self.assertEqual(self.offer(c), "disabled")
        self.assertEqual(self.run_once(resolve=lambda *_: self.fail()), "disabled")
        for f in (lambda:self.box.set_enabled("bob", True), lambda:self.box.offer("bob", c),
                  lambda:self.box.note_activity("bob"), lambda:QQProactiveOutbox(self.box.path, "bob"),
                  lambda:self.box.dispatch("bob", resolve=None, permitted=None,send=None)):
            with self.assertRaises(ValueError):
                f()
        self.enable()
        self.assertEqual(self.run_once(), "empty")
        for obj in (replace(c, important=False), replace(c, private=True),
                    replace(c, expires_at=self.now), replace(c, source_id=""),
                    replace(c, revision=""), replace(c, text=""), replace(c, expires_at=self.now+30*86400)):
            self.assertEqual(self.offer(obj), "ineligible")

    def test_permission_is_rechecked_and_invalidated_source_is_not_read_aloud(self):
        self.enable()
        self.offer(self.candidate())
        self.allowed = False
        self.assertEqual(self.run_once(), "unconfirmed_permission")
        self.allowed = True
        def revoke(c):
            self.allowed = False
            return True
        self.assertEqual(self.run_once(decide=revoke), "unconfirmed_permission")
        self.allowed=True
        self.assertEqual(self.run_once(), "empty")
        c = self.candidate(rev="v2")
        self.offer(c)
        def erase(c):
            self.current.clear()
            return True
        self.assertEqual(self.run_once(decide=erase), "cancelled")
        self.assertEqual(self.sent, [])

    def test_user_activity_both_before_and_during_decision(self):
        self.enable(); self.offer(self.candidate())
        self.box.note_activity(self.owner)
        self.restart()
        self.assertEqual(self.run_once(), "recent_activity")
        self.now += 1800
        def active(_):
            self.box.note_activity(self.owner)
            return True
        self.assertEqual(self.run_once(decide=active), "recent_activity")
        self.assertEqual(len(self.sent),0)
        self.now += 1800
        self.assertEqual(self.run_once(), "sent")

    def test_old_revision_withdrawal_expiry_and_silence(self):
        self.enable()
        old=self.candidate()
        self.offer(old)
        new=self.candidate(rev="v2", text="新日期")
        self.assertEqual(self.run_once(), "empty")
        self.assertEqual(self.offer(new), "queued")
        self.assertEqual(self.run_once(decide=lambda c: False), "silent")
        self.assertEqual(self.offer(new), "duplicate")
        c=self.candidate("gone"); self.offer(c); self.current.pop((c.kind,c.source_id))
        self.assertEqual(self.run_once(),"empty")
        c=self.candidate("future",expires_at=self.now+1); self.offer(c); self.now+=2
        self.assertEqual(self.run_once(),"empty")
        self.assertEqual(self.sent,[])

    def test_quiet_daily_cooldown_restart_and_no_body_at_rest(self):
        self.policy = Policy(daily_cap=2,cooldown_seconds=900); self.restart(); self.enable()
        self.now += 11*3600  # 22:00 UTC+8
        a=self.candidate(); self.offer(a)
        self.assertEqual(self.run_once(),"quiet")
        self.now += 10*3600   # 08:00 UTC+8 next day
        self.assertEqual(self.run_once(),"sent")
        self.restart()
        self.assertEqual(self.offer(a),"duplicate")
        self.offer(self.candidate("b"))
        self.assertEqual(self.run_once(),"cooldown")
        self.now += 900
        self.assertEqual(self.run_once(),"sent")
        self.offer(self.candidate("c")); self.now+=900
        self.assertEqual(self.run_once(),"daily_limit")
        self.assertEqual([x[0] for x in self.sent], [self.owner,self.owner])
        self.now-=2000
        self.assertEqual(self.run_once(),"clock_rollback")
        raw=self.box.path.read_bytes()
        for text in ("合成日程标题",self.owner,"fake-receipt"):
            self.assertNotIn(text.encode(), raw)

    def test_body_free_status_and_lost_receipt_accounting(self):
        self.assertEqual(self.box.status(self.owner),{"enabled":False,"counts":{}})
        self.enable()
        self.offer(self.candidate())
        self.assertEqual(self.run_once(send=lambda *args:None),"uncertain")
        self.assertEqual(self.box.status(self.owner),{"enabled":True,"counts":{"uncertain":1}})
        with self.assertRaises(ValueError):
            self.box.status("bob")

    def test_uncertain_spends_budget_and_does_not_retry(self):
        self.enable()
        c=self.candidate(); self.offer(c)
        called=[]
        def lost(*args):
            called.append(args)
            raise TimeoutError("simulated lost receipt")
        self.assertEqual(self.run_once(send=lost),"uncertain")
        self.restart()
        self.assertEqual(self.offer(c),"duplicate")
        self.assertEqual(self.run_once(send=lost),"daily_limit")
        self.assertEqual(len(called),1)

    def test_crash_between_send_and_post_send_mark(self):
        self.enable()
        c=self.candidate(); self.offer(c)
        def crash(*_):
            raise SystemExit("simulated abrupt exit")
        with self.assertRaises(SystemExit):
            self.run_once(send=crash)
        self.restart()
        self.assertEqual(self.run_once(),"daily_limit")
        self.now+=86400
        self.assertEqual(self.run_once(),"empty")
        self.assertEqual(self.sent,[])

    def test_disable_while_deciding_then_reenable_does_not_revive(self):
        self.enable()
        c=self.candidate(); self.offer(c)
        def off(*_):
            self.box.set_enabled(self.owner,False)
            self.enable()
            return True
        self.assertEqual(self.run_once(decide=off),"cancelled")
        self.restart()
        self.assertEqual(self.offer(c),"duplicate")
        self.assertEqual(self.run_once(),"empty")
        self.assertFalse(self.sent)

    def test_two_simultaneous_workers_share_one_local_budget(self):
        self.enable()
        for i in ("a","b"):
            self.offer(self.candidate(i))
        barrier=Barrier(2)
        def run():
            return self.run_once(decide=lambda c: (barrier.wait(4) is not None))
        with ThreadPoolExecutor(2) as pool:
            outcomes=[f.result() for f in [pool.submit(run),pool.submit(run)]]
        self.assertCountEqual(outcomes,["sent","daily_limit"])
        self.assertEqual(len(self.sent),1)

    def test_local_hours_and_no_default_assumption_of_midnight_quiet(self):
        p=Policy(utc_offset_minutes=0,quiet_start=2,quiet_end=4)
        self.assertTrue(p.window(self.now)[0])   # 03:00 UTC
        self.assertFalse(p.window(self.now+3600)[0])
        with self.assertRaises(ValueError):
            Policy(daily_cap=3)

    def test_boundary_during_last_source_read_never_leaks(self):
        self.now+=11*3600-2  # 21:59:58
        self.enable()
        c=self.candidate()
        self.offer(c)
        reads=[]
        def delayed_read(*_):
            reads.append(1)
            if len(reads)==2:
                self.now+=3
            return c
        self.assertEqual(self.run_once(resolve=delayed_read), "quiet")
        self.assertFalse(self.sent)

    def make_decider(self, vote="send", during=None, enabled=True):
        from amadeus.web_daily_live import _normalize_bilingual
        calls=[]
        cfg={"llm":{"provider":"pc_local","model":"gemma-local", "api_key":"must-not-leak"}}
        catalog={"online":True,"llm_models":["gemma-local"]}
        stop=Event()
        def reader(model, messages, cancel, *, timeout):
            calls.append((model,messages,cancel,timeout))
            if during:
                during()
            result = {"send":("今なら送っていい。","发送：SEND。"), "silence":("今は黙っておく。","沉默：SILENCE。"),
                      "ambiguous":("今は黙っておく。","发送：SEND。"), "stray":("今なら送っていい。","发送：SEND。还有呢。")}
            return _normalize_bilingual(*result[vote]),"neutral"
        bridge=SimpleNamespace(catalog=lambda:catalog,run_llm=reader)
        server=SimpleNamespace(pc_bridge=bridge,live_settings=SimpleNamespace(get=lambda:cfg))
        decision=PCProactiveDecision(server,enabled=enabled,granted=lambda:self.allowed,cancel=stop)
        return decision,calls,cfg,catalog,stop

    def test_pc_model_vote_only_minimal_content_and_no_history_api(self):
        self.enable()
        c=self.candidate()
        self.offer(c)
        dec,calls,_,_,_=self.make_decider()
        self.assertEqual(self.run_once(decide=dec),"sent")
        self.assertEqual(len(calls),1)
        model,messages,_,timeout=calls[0]
        self.assertEqual(model,"gemma-local")
        self.assertLessEqual(timeout,20)
        self.assertEqual(json.loads(messages[1]["content"]),{"kind":"agenda","candidate":c.text})
        prompt=repr(messages)
        for secret in (self.owner,c.source_id,c.revision,"must-not-leak"):
            self.assertNotIn(secret,prompt)
        self.assertEqual(self.sent[0][1],c.text)

    def test_pc_model_silence_invalid_or_not_local_does_not_send(self):
        self.enable()
        for name in ("silence","ambiguous","stray","offline","invalid_model","cloud","cloud_alias",
                     "disabled","cancelled","no_permission"):
            with self.subTest(name=name):
                c=self.candidate(source=name)
                self.offer(c)
                dec,calls,cfg,cat,stop=self.make_decider(name if name in ("silence","ambiguous","stray") else "send",
                                                         enabled=(name!="disabled"))
                if name=="offline": cat["online"]=False
                if name=="invalid_model": cat["llm_models"]=[]
                if name=="cloud": cfg["llm"]["provider"]="server_default"
                if name=="cloud_alias":
                    cfg["llm"]["model"]="fixture:cloud"; cat["llm_models"]=["fixture:cloud"]
                if name=="cancelled": stop.set()
                if name=="no_permission": self.allowed=False
                self.assertEqual(self.run_once(decide=dec,permitted=lambda _:True),"silent")
                self.allowed=True
                self.assertEqual(len(calls),int(name in ("silence","ambiguous","stray")))
                self.assertEqual(self.offer(c),"duplicate")
        self.assertEqual(self.sent,[])

    def test_pc_grant_revoked_after_model_and_no_second_decision_after_interruption(self):
        self.enable()
        self.offer(self.candidate("revoked"))
        def revoke():
            self.allowed=False
        dec,called,*_=self.make_decider(during=revoke)
        self.assertEqual(self.run_once(decide=dec,permitted=lambda _:True),"silent")
        self.assertEqual(len(called),1)
        self.allowed=True
        self.offer(self.candidate("concurrent"))
        dec,called,*_=self.make_decider(during=lambda:self.box.note_activity(self.owner))
        self.assertEqual(self.run_once(decide=dec),"recent_activity")
        self.restart(); self.now+=1800
        self.assertEqual(self.run_once(decide=dec),"empty")
        self.assertEqual(len(called),1)
        self.assertEqual(self.sent,[])

    def test_cached_non_model_approval_is_not_recomputed(self):
        self.enable()
        self.offer(self.candidate())
        calls=[]
        def pick(c):
            calls.append(c); self.box.note_activity(self.owner); return True
        self.assertEqual(self.run_once(decide=pick),"recent_activity")
        self.now+=1800; self.restart()
        self.assertEqual(self.run_once(decide=pick),"sent")
        self.assertEqual(len(calls),1)

    def test_real_amf1_on_revision_deletion_pause_and_rollback(self):
        pair = _Pair(self.base/"normal.db", "cloud")
        self.addCleanup(pair.stop)
        pair.store._clock=lambda:self.now*1000
        pair.store._anchor=None
        today=datetime.fromtimestamp(self.now,TZ)
        live=LiveProactive(pair,self.base,now_fn=lambda:today)
        src=P8AgendaSources(live,clock=lambda:self.now)
        def put(day,title,id=None):
            op=str(uuid4()); d=dict(op_id=op,title=title,date=(today+timedelta(days=day)).date().isoformat())
            pair.state("agenda",dict(d,id=id) if id else d)
            return op
        self.enable()
        id=put(0,"合成：过桥")
        c=src.candidates()[0]
        self.assertEqual((c.source_id,c.revision),(id,id))
        self.assertEqual(self.offer(c),"queued")
        put(2,"合成：延期",id)
        self.assertEqual(self.run_once(resolve=src.resolve),"empty")
        self.now+=1
        op=put(0,"合成：新安排",id)
        c,=src.candidates()
        self.assertEqual(c.revision,op)
        self.assertEqual(self.offer(c),"queued")
        live.handle("local",dict(action="enable",mode="normal"))
        card=live.handle("local",dict(action="next",mode="normal"))["card"]
        live.handle("local",dict(action="pause",mode="normal",card=card["token"]))
        self.assertEqual(src.candidates(),[])
        self.assertEqual(self.run_once(resolve=src.resolve),"empty")
        self.now+=1
        id2=put(0,"合成：撤回")
        self.offer(src.resolve("agenda",id2))
        pair.state("delete",dict(op_id=str(uuid4()),id=id2))
        self.assertEqual(self.run_once(resolve=src.resolve),"empty")
        self.now+=1
        id3=put(0,"合成：正常投递")
        self.offer(src.resolve("agenda",id3))
        self.assertEqual(self.run_once(resolve=src.resolve),"sent")
        self.assertIn("合成：正常投递",self.sent[0][1])
        pair.ledger.current=replace(pair.ledger.current,head_floor=pair.store.head()+2)
        with self.assertRaises(ValueError):
            src.candidates()


if __name__ == "__main__":
    unittest.main()

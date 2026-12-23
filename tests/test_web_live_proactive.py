"""Synthetic real AMF1 agenda + rollback-checked P8 projection, no external calls."""
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier
import unittest
from uuid import uuid4

from amadeus.web_live_proactive import LiveProactive, STATE_NAME
from amadeus.web_provider_service import _Pair

TZ = timezone(timedelta(hours=8))


class TestLiveProactive(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory(prefix="amadeus-proactive117-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.path = self.base/STATE_NAME
        self.now = datetime.now(TZ).replace(hour=12, minute=3)
        self.t = 0
        self.pair = _Pair(self.base/"fixture.db", "cloud")
        self.addCleanup(self.pair.stop)
        self.pair.store._clock = lambda: int(self.now.timestamp() * 1000)
        self.pair.store._anchor = None
        self.new_service()

    def new_service(self):
        self.s = LiveProactive(self.pair, self.base, now_fn=lambda:self.now, clock=lambda:self.t)

    def put(self, *, id=None, day=0, title="合成纸桥实验"):
        op = str(uuid4())
        req = dict(op_id=op, title=title, date=(self.now.date()+timedelta(days=day)).isoformat())
        self.pair.state("agenda", dict(req, id=id) if id else req)
        return id or op,op

    def drop(self, id):
        self.pair.state("delete", {"op_id":str(uuid4()),"id":id})

    def run_action(self, action, owner="S1", mode="normal", **kwargs):
        return self.s.handle(owner, dict(action=action, mode=mode, **kwargs))

    def test_opt_in_private_and_cleanup_do_not_read(self):
        s = LiveProactive(None, self.base)
        self.assertFalse(s.handle("s", {"action":"next","mode":"normal"})["enabled"])
        self.assertTrue(s.handle("s", {"action":"enable","mode":"normal"})["enabled"])
        self.assertEqual("private", s.handle("s", {"action":"diary","mode":"private"})["reason"])
        self.assertFalse(s.handle("s", {"action":"status","mode":"normal"})["enabled"])
        self.assertFalse(self.path.exists())
        self.run_action("enable")
        self.run_action("enable","s")
        self.s.sweep(["s"])
        self.assertFalse(self.run_action("status")["enabled"])
        self.assertTrue(self.run_action("status","s")["enabled"])
        self.s.drop_session("s")
        self.assertFalse(self.run_action("status","s")["enabled"])

    def test_card_repeated_only_for_owner_and_durable_daily_claim(self):
        aid, op = self.put(day=1)
        self.run_action("enable")
        a = self.run_action("next")["card"]
        self.assertIsNotNone(a)
        self.assertEqual(aid, a["id"])
        self.assertEqual(op, a["op_id"])
        self.assertEqual(a["current_date"], (self.now.date()+timedelta(days=1)).isoformat())
        self.assertEqual(a["token"], self.run_action("next")["card"]["token"])
        self.run_action("enable","other")
        self.assertEqual("daily_limit",self.run_action("next","other")["reason"])
        with self.assertRaisesRegex(ValueError,"stale_card"):
            self.run_action("dismiss","other",card=a["token"])
        saved = self.path.read_text("utf-8")
        for secret in (a["token"],"合成纸桥实验", "other", "S1"):
            self.assertNotIn(secret, saved)
        self.new_service()
        self.assertFalse(self.run_action("next")["enabled"])
        self.run_action("enable")
        self.assertEqual("daily_limit",self.run_action("next")["reason"])

    def test_pause_survives_edit_restart_and_explicit_source_checked_resume(self):
        aid, _ = self.put(day=1)
        self.run_action("enable")
        card = self.run_action("next")["card"]
        self.run_action("pause",card=card["token"])
        self.now+=timedelta(days=1)
        self.new_service()
        self.run_action("enable")
        self.assertEqual("none",self.run_action("next")["reason"])
        old = self.run_action("paused")["entries"][0]
        _, op = self.put(id=aid,day=1)
        self.assertEqual("none",self.run_action("next")["reason"])
        new = self.run_action("paused")["entries"][0]
        self.assertEqual(op, new["op_id"])
        with self.assertRaisesRegex(ValueError,"stale_card"):
            self.run_action("resume", id=aid,op_id=old["op_id"])
        self.run_action("resume",id=aid,op_id=op)
        self.assertEqual(op,self.run_action("next")["card"]["op_id"])

    def test_dismiss_only_this_revision_and_deleted_state_pruned(self):
        aid, _ = self.put(day=1)
        self.run_action("enable")
        card=self.run_action("next")["card"]
        self.run_action("dismiss",card=card["token"])
        self.now+=timedelta(days=1)
        self.assertEqual("none",self.run_action("next")["reason"])
        _, op = self.put(id=aid,day=1)
        next_card = self.run_action("next")["card"]
        self.assertEqual(op,next_card["op_id"])
        self.run_action("pause",card=next_card["token"])
        self.drop(aid)
        self.assertEqual([], self.run_action("paused")["entries"])
        self.assertNotIn(aid,self.path.read_text("utf-8"))

    def test_changed_withdrawn_or_expired_card_cannot_be_acted_on(self):
        aid, _ = self.put()
        self.run_action("enable")
        stale=self.run_action("next")["card"]
        self.put(id=aid,day=10)
        with self.assertRaisesRegex(ValueError,"stale_card"):
            self.run_action("pause",card=stale["token"])
        self.assertIsNone(self.run_action("next")["card"])
        self.now+=timedelta(days=9)
        card=self.run_action("next")["card"]
        self.t+=901
        with self.assertRaisesRegex(ValueError,"stale_card"):
            self.run_action("pause",card=card["token"])
        self.now+=timedelta(days=1)
        again=self.run_action("next")["card"]
        self.drop(aid)
        self.assertIsNone(self.run_action("next")["card"])
        with self.assertRaisesRegex(ValueError,"stale_card"):
            self.run_action("dismiss",card=again["token"])

    def test_quiet_time_expiry_and_rollback_fail_closed(self):
        self.now=self.now.replace(hour=7,minute=59)
        self.put()
        self.run_action("enable")
        self.assertEqual("quiet",self.run_action("next")["reason"])
        self.assertFalse(self.path.exists())
        self.now=self.now.replace(hour=21,minute=59)
        card=self.run_action("next")["card"]
        self.assertEqual(int(self.now.replace(hour=22,minute=0,second=0,microsecond=0).timestamp()),card["expires"])
        self.now=self.now.replace(hour=22)
        self.assertIsNone(self.run_action("next")["card"])
        self.pair.ledger.current=replace(self.pair.ledger.current, head_floor=self.pair.store.head()+2)
        for action in ("next","diary","paused"):
            with self.assertRaisesRegex(ValueError,"stale_local_context"):
                self.run_action(action)

    def test_diary_explicit_current_facts_only_and_private_wipe(self):
        aid, _ = self.put(day=3,title="日记合成条目")
        self.now+=timedelta(hours=1)
        _, op = self.put(id=aid,day=4,title="改期后的合成条目")
        self.put(day=0,title="可见条目")
        self.pair.state("_computed_chat",("qwen-flash",{"op_id":str(uuid4()),"text":"未提取的普通秘密"},
                                          "はい。｜好的。"))
        r = self.run_action("diary")
        self.assertFalse(r["enabled"])
        self.assertEqual(2,len(r["entries"]))
        row=next(i for i in r["entries"] if i["id"]==aid)
        self.assertEqual(("revised",op), (row["kind"],row["op_id"]))
        self.assertNotEqual(row["original_date"],row["current_date"])
        self.assertNotIn("未提取",str(r))
        self.assertFalse(self.path.exists())
        self.drop(aid)
        self.assertNotIn(op,str(self.run_action("diary")))
        self.assertEqual([],self.run_action("diary",mode="private")["entries"])
        self.now+=timedelta(days=1)
        self.assertEqual([],self.run_action("diary")["entries"])

    def test_two_devices_concurrent_only_one_claim(self):
        self.put()
        self.run_action("enable","a")
        self.run_action("enable","b")
        go=Barrier(2)
        def claim(s):
            go.wait(timeout=4)
            return self.run_action("next",s)["reason"]
        with ThreadPoolExecutor(2) as pool:
            self.assertEqual(["card","daily_limit"],sorted(pool.map(claim,"ab")))

    def test_bad_state_never_resets_or_bypasses_limits(self):
        self.put()
        self.run_action("enable")
        self.path.write_text("broken",encoding="utf-8")
        self.path.chmod(0o600)
        with self.assertRaisesRegex(ValueError,"state_unavailable"):
            self.run_action("next")
        self.assertEqual("broken",self.path.read_text("utf-8"))
        self.assertEqual("private",self.run_action("next",mode="private")["reason"])

    def test_reject_extra_flag_bad_token_or_impersonation(self):
        for data in ({"action":"next","mode":"normal","owner":"other"},
                     {"action":"enable","mode":True},{"action":"dismiss","mode":"normal","card":"非ASCII"},
                     {"action":"resume","mode":"normal","id":"bad","op_id":"bad"}):
            with self.assertRaisesRegex(ValueError,"invalid_payload"):
                self.s.handle("s",data)

    def test_replaced_old_date_never_selected_among_large_history(self):
        # The most recent edit to this id is not due, so filtering before rank would be wrong.
        aid,_=self.put(day=0)
        for i in range(4):
            self.put(id=aid,day=0,title=f"版本{i}")
        self.put(id=aid,day=4)
        other,_=self.put(day=1,title="正确的候选")
        self.run_action("enable")
        self.assertEqual(other,self.run_action("next")["card"]["id"])

    @unittest.skipUnless(os.name=="posix","POSIX ownership/mode checks")
    def test_posix_mode_and_symlink(self):
        self.put()
        self.run_action("enable")
        self.run_action("next")
        self.assertEqual(self.path.stat().st_mode & 0o777,0o600)
        self.path.chmod(0o644)
        with self.assertRaisesRegex(ValueError,"state_unavailable"):
            self.run_action("next")
        moved = self.path.with_suffix(".old")
        self.path.rename(moved)
        self.path.symlink_to(moved)
        with self.assertRaisesRegex(ValueError,"state_unavailable"):
            self.run_action("next")

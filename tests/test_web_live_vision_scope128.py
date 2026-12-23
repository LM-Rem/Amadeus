"""Functional tests for ephemeral attachment identity, with no camera or model access."""
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
import unittest

from amadeus.web_live_vision_scope import VisionScopeStore


def synthetic(name):
    return b"\xff\xd8\xff"+name.encode()*160+b"\xff\xd9"


class ExactScope128(unittest.TestCase):
    def test_equal_prompt_dispatches_to_two_sessions_in_parallel(self):
        store=VisionScopeStore()
        # A user may ask exactly the same thing in two windows. The store does not accept the text.
        same_question="What changed?"
        submitted={owner:(same_question,"op-"+owner,"job-"+owner,synthetic(owner)) for owner in ("phone","desk")}
        start=Barrier(2)
        def render(owner):
            _,op,job,image=submitted[owner]
            store.stage(owner,op,image)
            self.assertTrue(store.bind_job(owner,op,job))
            start.wait(timeout=3)
            return store.take_job(job),store.take_job(job)
        with ThreadPoolExecutor(2) as pool:
            results=list(pool.map(render,("phone","desk")))
        self.assertEqual(results,[(synthetic("phone"),None),(synthetic("desk"),None)])
        self.assertEqual(store.pending_count(),0)

    def test_private_and_ordinary_subject_and_lane_are_independent(self):
        s=VisionScopeStore()
        for owner, lane in (("phone","private"),("desk","ordinary")):
            s.stage(owner,"same-op",synthetic(owner),lane=lane)
        self.assertFalse(s.bind_job("phone","same-op","a"))
        self.assertTrue(s.bind_private("phone","same-op","same-worker"))
        self.assertTrue(s.bind_job("desk","same-op","same-worker"))
        self.assertIsNone(s.take_private("desk","same-worker"))
        self.assertIsNone(s.take_private("phone","unknown"))
        self.assertEqual(s.take_job("same-worker"),synthetic("desk"))
        self.assertEqual(s.take_private("phone","same-worker"),synthetic("phone"))
        self.assertIsNone(s.take_private("phone","same-worker"))
        self.assertEqual(s.pending_count(),0)

    def test_normal_and_private_can_share_owner_and_op_without_crossing(self):
        s=VisionScopeStore()
        s.stage("owner","op",synthetic("ordinary"))
        s.stage("owner","op",synthetic("private"),lane="private")
        s.bind_private("owner","op","private-turn")
        s.bind_job("owner","op","normal-job")
        s.drop_lane("owner","private")
        self.assertIsNone(s.take_private("owner","private-turn"))
        self.assertEqual(s.take_job("normal-job"),synthetic("ordinary"))

    def test_unscoped_staging_defaults_only_to_ordinary(self):
        s=VisionScopeStore()
        s.stage("owner","op",synthetic("n"))
        self.assertFalse(s.bind_private("owner","op","p"))
        self.assertIsNone(s.take_private("owner","p"))
        self.assertTrue(s.bind_job("owner","op","n"))
        self.assertEqual(s.take_job("n"),synthetic("n"))
        self.assertFalse(hasattr(s,"take_for_prompt"))

    def test_bound_expiry_starts_at_staging_not_dispatch(self):
        now=[200.0]
        s=VisionScopeStore(ttl=3,clock=lambda:now[0])
        s.stage("owner","op",synthetic("expire"))
        now[0]=202.9
        self.assertTrue(s.bind_job("owner","op","j"))
        now[0]=203
        self.assertIsNone(s.take_job("j"))
        self.assertEqual(s.pending_count(),0)

    def test_cancellation_revocation_and_rejected_late_attachment(self):
        s=VisionScopeStore()
        s.stage("a","p",synthetic("before"),lane="private")
        s.cancel_op("a","p",lane="private")
        with self.assertRaisesRegex(ValueError,"frame_already_used"):
            s.stage("a","p",synthetic("late"),lane="private")
        s.stage("a","n",synthetic("before"))
        s.bind_job("a","n","j")
        s.cancel_job("j")
        self.assertIsNone(s.take_job("j"))
        s.stage("b","q",synthetic("revoked"))
        s.bind_job("b","q","k")
        s.stage("b","q2",synthetic("revoked2"),lane="private")
        s.sweep(["a"])
        self.assertEqual(s.pending_count(),0)
        s.stage("a","v",synthetic("logout"))
        s.drop_owner("a")
        self.assertEqual(s.pending_count(),0)

    def test_capacity_preserves_admitted_job_and_bad_input_refused(self):
        s=VisionScopeStore(max_frames=1)
        s.stage("a","x",synthetic("prior"))
        s.bind_job("a","x","j")
        with self.assertRaisesRegex(ValueError,"vision_stage_full"):
            s.stage("b","y",synthetic("later"))
        self.assertEqual(s.take_job("j"),synthetic("prior"))
        for lane,img in (("other",synthetic("n")),("private",b"not jpeg")):
            with self.assertRaises(ValueError): s.stage("b","y",img,lane=lane)
        self.assertEqual(s.pending_count(),0)

    def test_duplicate_scope_rejected_and_wrong_job_cannot_consume(self):
        s=VisionScopeStore()
        s.stage("a","op",synthetic("a"))
        with self.assertRaisesRegex(ValueError,"frame_already_used"):
            s.stage("a","op",synthetic("changed"))
        self.assertFalse(s.bind_job("b","op","unrelated"))
        self.assertIsNone(s.take_job("unrelated"))
        self.assertTrue(s.bind_job("a","op","real"))
        self.assertEqual(s.take_job("real"),synthetic("a"))
        with self.assertRaisesRegex(ValueError,"frame_already_used"):
            s.stage("a","op",synthetic("replay"))


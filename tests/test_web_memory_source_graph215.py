"""Body-free direct-source proof; no actual ledger migration, model or production."""
from unittest import TestCase
from uuid import UUID
from amadeus.web_memory_source_graph import ComponentGraph, Source


def ref(kind,n):
    return Source(kind,str(UUID(int=n)))


class SourceGraph(TestCase):
    def test_10000_consecutive_source_chains_and_deletion(self):
        g=ComponentGraph()
        prev=None
        for i in range(1,10001):
            user,reply=ref("user",i),ref("assistant",i)
            g.add(user)
            g.add(reply,(user,) if prev is None else (user,prev))
            prev=reply
        before=g.stats()
        self.assertEqual(before["eligible"],20000)
        self.assertEqual(before["edges"],19999) # linear, not a growing list per answer
        self.assertTrue(g.permits((prev,),revision=before["revision"]))
        g.withdraw_turn(ref("user",1).operation)
        after=g.stats()
        self.assertFalse(g.permits((prev,),revision=before["revision"]))
        self.assertEqual(after["eligible"],9999)
        self.assertEqual(after["invalid"],9999)
        self.assertEqual(g.status(prev),"dependent_invalid")
        self.assertEqual(g.status(ref("user",10000)),"eligible")
        independent=ref("assistant",10001);person=ref("user",10001)
        g.add(person);g.add(independent,(person,ref("user",10000)))
        self.assertEqual(g.status(independent),"eligible")
    def test_reversed_arrival_then_missing_parent(self):
        g=ComponentGraph();a=ref("user",1);b=ref("assistant",1);c=ref("user",2);d=ref("assistant",2)
        g.add(d,(b,c));g.add(c);g.add(b,(a,))
        self.assertEqual(g.stats()["eligible"],1)
        g.add(a)
        self.assertEqual(g.stats()["eligible"],4)
        self.assertTrue(g.permits((b,d),revision=g.stats()["revision"]))
    def test_old_redacted_replay_never_restores(self):
        g=ComponentGraph();a=ref("user",1);b=ref("assistant",1);c=ref("summary",2);d=ref("claim",3)
        g.withdraw(a);g.add(d,(c,));g.add(c,(b,));g.add(b,(a,));g.add(a)
        self.assertEqual(g.status(a),"revoked")
        self.assertEqual(g.status(d),"dependent_invalid")
        self.assertEqual(g.stats()["eligible"],0)
        g.add(a);g.add(b,(a,));self.assertEqual(g.stats()["eligible"],0)
    def test_cyclic_unverified_dependencies_remain_pending(self):
        g=ComponentGraph();a=ref("summary",1);b=ref("claim",2)
        g.add(a,(b,));g.add(b,(a,))
        self.assertEqual(g.stats()["pending"],2)
        self.assertFalse(g.permits((a,),revision=g.stats()["revision"]))
        g.withdraw(b)
        self.assertEqual(g.status(a),"dependent_invalid")
    def test_frozen_source_conflict_refuses_until_rebuild(self):
        g=ComponentGraph();a=ref("user",1);b=ref("user",2);c=ref("claim",3)
        g.add(a);g.add(b);g.add(c,(a,))
        with self.assertRaisesRegex(ValueError,"history_conflict"):g.add(c,(b,))
        with self.assertRaisesRegex(ValueError,"rebuild_required"):g.stats()
    def test_unknown_and_invalid_source_shape(self):
        g=ComponentGraph()
        self.assertFalse(g.permits((ref("user",9),),revision=0))
        with self.assertRaisesRegex(ValueError,"assistant_input_source_required"):
            g.add(ref("assistant",1),(ref("user",2),))
    def test_capacity_unknown_references_also_count(self):
        g=ComponentGraph(node_cap=2,edge_cap=2)
        g.add(ref("summary",3),(ref("user",1),))
        with self.assertRaisesRegex(ValueError,"component_capacity"):
            g.add(ref("user",2))
        with self.assertRaisesRegex(ValueError,"rebuild_required"):g.stats()
    def test_agenda_version_and_summary_invalidate(self):
        g=ComponentGraph();a=ref("agenda",1);b=ref("summary",2);c=ref("claim",3)
        g.add(a);g.add(b,(a,));g.add(c,(b,))
        g.withdraw(a);new=ref("agenda",4);g.add(new)
        self.assertEqual(g.status(c),"dependent_invalid")
        self.assertEqual(g.status(new),"eligible")

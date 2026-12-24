"""Only isolated synthetic nodes; no real service access or automatic repair."""
from contextlib import closing
from unittest import TestCase
from tests import test_web_component_persistent245 as f
from amadeus.web_component_external_witness import ComponentExternalWitness
from amadeus.web_component_persistent_host import _ServiceLease,WitnessBoundStore
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_component_witness_recovery import recover_local,recover_completed_ingress


class Recovery(TestCase):
    @classmethod
    def setUpClass(cls):
        f.HostTests.setUpClass.__func__(cls)
    def setUp(self): f.HostTests.setUp(self)
    def a(self):return ComponentStore(self.data,self.floor,pair=self.pair,node="pc")
    def b(self):return ComponentStore(self.bdata,self.bfloor,pair=self.pair,node="cloud")
    def w(self):return ComponentExternalWitness(self.witness,self.pair)
    def test_exact_local_intent_only_and_lease(self):
        event=f.uid();w=self.w()
        with closing(self.a()) as a:w.reserve_withdrawal(a,event,"turn",self.seed.operation)
        with self.assertRaisesRegex(ValueError,"explicit_recovery"):recover_local(self.spec,event,synthetic_fixture=True)
        with self.assertRaisesRegex(ValueError,"exact_existing_intent"):recover_local(self.spec,f.uid(),allow_recovery=True,synthetic_fixture=True)
        with _ServiceLease(self.state):
            with self.assertRaisesRegex(ValueError,"component_host_in_use"):recover_local(self.spec,event,allow_recovery=True,synthetic_fixture=True)
        r=recover_local(self.spec,event,allow_recovery=True,synthetic_fixture=True);self.assertTrue(r["ok"])
        with closing(self.a()) as a:
            self.assertEqual(a.status(self.seed,mode="normal"),"invalid");self.assertTrue(w.assess(a)["ok"])
        with self.assertRaisesRegex(ValueError,"exact_existing_intent"):recover_local(self.spec,event,allow_recovery=True,synthetic_fixture=True)
    def make_ingress(self,apply):
        w=self.w()
        with closing(self.b()) as b:
            u,a=b.append_turn(f.uid(),"remote synthetic user","はい。｜好。",context=b.freeze((),mode="normal"),mode="normal")
            b.withdraw(f.uid(),"turn",u.operation,mode="normal")
            batch=b.export(0,mode="normal")
        # Simulate durable witness ingress marker and process interruption before
        # or after the single native ingest transaction, never an actual network.
        with closing(WitnessBoundStore(self.data,self.floor,pair=self.pair,node="pc",witness=w)) as bound:
            self.assertIsNotNone(bound._ingress_intent(batch));marker=bound.ingress_pending
        if apply:
            with closing(self.a()) as native:native.ingest(batch,authenticated_peer="cloud",mode="normal")
        return marker,u
    def test_applied_remote_erasure_clears_exact_marker(self):
        marker,u=self.make_ingress(True)
        result=recover_completed_ingress(self.spec,allow_recovery=True,synthetic_fixture=True)
        self.assertGreaterEqual(result["targets"],1);self.assertFalse(marker.exists())
        with closing(self.a()) as a:self.assertEqual(a.status(u,mode="normal"),"invalid")
    def test_incomplete_remote_refuses_and_keeps_marker(self):
        marker,u=self.make_ingress(False);before=marker.read_bytes()
        with self.assertRaisesRegex(ValueError,"incomplete_ingress_intent"):
            recover_completed_ingress(self.spec,allow_recovery=True,synthetic_fixture=True)
        self.assertEqual(marker.read_bytes(),before)

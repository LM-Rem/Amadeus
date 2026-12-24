"""Sealed synthetic two-process legacy capture -> exact replay -> runnable layout, no real service."""
from contextlib import closing
from hashlib import sha256
import json,os,sqlite3
from pathlib import Path
from unittest import TestCase
from uuid import uuid4
from tests import test_web_component_cold_capture281 as support
from amadeus import web_component_candidate_provision as cp
from amadeus import web_component_operator_entry as entry
from amadeus import web_component_offline_migration as old
from amadeus import web_component_migration_runbook as book
from amadeus import web_component_persistent_host as host
from amadeus.web_component_external_witness import ComponentExternalWitness
from amadeus.web_component_transport import PeerReceipt

def uid():return str(uuid4())
class Candidate288(TestCase):
    def setUp(self):
        f=self.f=support.Capture281("test_actual_two_capture_processes_and_shadow_conversion")
        from unittest.mock import patch
        fixture=support.create_fixture;self.gone=uid()
        def arrange(path):
            legacy=fixture(path)
            legacy.cloud.state("agenda",{"op_id":self.gone,"date":"2031-01-14","title":"withdraw test"})
            legacy.cloud.state("delete",{"op_id":uid(),"id":self.gone})
            return legacy
        with patch.object(support,"create_fixture",arrange):f.setUp()
        self.addCleanup(f.doCleanups);f.full()
        self.cloud=f.dst["cloud"];self.pc=f.dst["pc"];self.selection=f.root/"selection.json"
        observed=book.classification(self.cloud,self.pc,f.a)
        policy=dict(format=book.POLICY,approval=f.a,decision=uid(),proof_digest=observed["proof_digest"],
                    strategy="all_eligible",included_user_ops=[],excluded_user_ops=[])
        book.make_selection(self.cloud,self.pc,policy,output=self.selection)
        self.target=f.root/"inspection";self.ff=f.root/"floors";self.man=self.target/"inspection-manifest.json"
        old.convert(self.cloud,self.pc,old.Selection.read(self.selection),target=self.target,floor=self.ff)
        self.review=entry.review_cold(self.cloud,self.pc,f.a,self.selection,self.man)
        self.epoch=uid();self.pair=self.review["pair"]
        self.cert=f.root/"browser.crt";self.key=f.root/"browser.key"
        for p in (self.cert,self.key):p.write_text("test-only, no network");p.chmod(0o600)
    def args(self,n):
        root=self.f.root
        spec=host.NodeSpec(root/("daily-"+n),root/("native-floor-"+n)/"floor",root/("witness-"+n)/"witness",
                           self.cert,self.key,self.pair,n,3701)
        return dict(spec=spec,receipt=root/("receipt-"+n)/"ack.db",cloud=self.cloud,pc=self.pc,selection_file=self.selection,
                    manifest_file=self.man,inspection_floor=self.ff,review=self.review,config_hash="7"*64,retirement="a"*64,
                    epoch=self.epoch,fence=lambda:None,confirmation=None)
    def tree(self):
        return {str(p):sha256(p.read_bytes()).hexdigest() for root in [self.cloud,self.pc,self.target,self.ff]
                for p in root.rglob("*") if p.is_file()}
    def test_both_independent_witnesses_accept_other_node_and_sources_stay_unchanged(self):
        original=self.tree();stores={};witnesses={}
        for n in old.NODES:
            a=self.args(n);spec=a["spec"];plan=cp._assemble(**a)
            self.assertFalse(spec.state.exists());self.assertFalse(plan["started"])
            result=cp._assemble(**{**a,"apply":True,"confirmation":plan["plan_sha256"]})
            self.assertTrue(result["prepared"]);self.assertFalse(result["started"])
            validated=host.validate_existing(spec);w=ComponentExternalWitness(validated.witness,self.pair)
            s=host.WitnessBoundStore(validated.data,validated.floor,pair=self.pair,node=n,witness=w);self.addCleanup(s.close)
            self.assertEqual(PeerReceipt(a["receipt"],s).get(),(0,0));entry.check_initial(s,self.review)
            self.assertEqual(cp.verify_prepared(spec.state,self.review,a["config_hash"],a["retirement"]),result["proof_sha256"])
            with closing(cp.ComponentMemoryIndex(validated.index,s)) as idx:
                self.assertTrue(idx.retrieve(["SYNTHETIC"],mode="normal"))
            with s._tx() as (db,meta):
                self.assertEqual(db.execute("select count(*) from dead where kind=? and op=?",("agenda_subject",self.gone)).fetchone()[0],1)
            self.assertEqual(s.references("assistant",mode="normal")[1],())
            stores[n]=s;witnesses[n]=w
            with self.assertRaisesRegex(ValueError,"destination_exists"):cp._assemble(**a)
        for w in witnesses.values():
            for s in stores.values():w.assess(s)
        self.assertEqual(original,self.tree())
        # Metadata drift after preparation must invalidate FIRST activation.
        a=self.args("pc");state=a["spec"].state
        with closing(sqlite3.connect(state/host.DATA)) as db:
            db.execute("CREATE TABLE different_fixture_schema(k INTEGER)");db.commit()
        with self.assertRaisesRegex(ValueError,"prepared_projection_changed"):
            cp.verify_prepared(state,self.review,a["config_hash"],a["retirement"])
    def test_denies_changed_self_reported_event_hash_and_substituted_projection(self):
        obj=old._small_json(self.man);obj["target_manifest"]="f"*64
        self.man.write_text(json.dumps(obj));self.man.chmod(0o600)
        with self.assertRaisesRegex(ValueError,"cold_replay_mismatch"):
            entry.review_cold(self.cloud,self.pc,self.f.a,self.selection,self.man)
        obj["target_manifest"]=self.review["target_manifest"]
        self.man.write_text(old._json(obj));self.man.chmod(0o600)
        with closing(sqlite3.connect(self.target/"pc"/"native.db")) as db:
            db.execute("CREATE TABLE arbitrary_shadow_rows(x)");db.commit()
        with self.assertRaisesRegex(ValueError,"replay_projection_mismatch"):
            cp._assemble(**self.args("cloud"))
    def test_wrong_confirmation_fence_and_overlap_do_not_create_target(self):
        a=self.args("pc");spec=a["spec"]
        with self.assertRaisesRegex(ValueError,"exact_owner_confirmation"):
            cp._assemble(**{**a,"apply":True,"confirmation":"3"*64})
        def stopped():raise ValueError("old_writer_not_retired")
        with self.assertRaisesRegex(ValueError,"old_writer_not_retired"):
            cp._assemble(**{**a,"fence":stopped})
        with self.assertRaisesRegex(ValueError,"reserved_path_overlap"):
            cp._assemble(**{**a,"others":[spec.state/"old"]})
        self.assertFalse(spec.state.exists())

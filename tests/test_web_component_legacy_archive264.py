"""#264 only synthetic #252 cold copies/native stores; no real archive or account."""
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from shutil import copyfile
from hashlib import sha256
from uuid import uuid4
from unittest import TestCase
from unittest.mock import patch
from dataclasses import replace
import json,os
from amadeus import web_component_legacy_archive as arc
from amadeus.web_component_offline_migration import Selection,MARKER,FORMAT,SELECTION,convert
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_memory_component_index import ComponentMemoryIndex
from amadeus.web_component_external_witness import ComponentExternalWitness
from research.clients.web_amf2_migration145 import create_fixture

def uid():return str(uuid4())
def h(p):return sha256(p.read_bytes()).hexdigest()
def copy(a,b):
    copyfile(a,b)
    if os.name=="posix":b.chmod(0o600)
def put(p,obj):
    p.write_text(json.dumps(obj,ensure_ascii=False),encoding="utf8")
    if os.name=="posix":p.chmod(0o600)
class Archive264(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory())).resolve()
        marker=self.root/arc.SYNTHETIC_MARKER;marker.write_bytes(b"isolated synthetic archive review only\n")
        if os.name=="posix":marker.chmod(0o600)
        f=self.f=create_fixture(self.root/"owned");self.addCleanup(f.stop)
        self.sel=uid();f.pc.state("chat",{"op_id":self.sel,"text":"SelectedFixture264"})
        self.other=uid();f.cloud.state("chat",{"op_id":self.other,"text":"UnselectedFixture264"})
        self.third=uid();f.pc.state("chat",{"op_id":self.third,"text":"AnotherArchiveFixture264"})
        self.agenda=uid();f.cloud.state("agenda",{"op_id":self.agenda,"title":"ArchiveAgenda264","date":"2031-01-01"})
        self.dep=uid();f.cloud.state("chat",{"op_id":self.dep,"text":"ArchiveAgenda264 是几日？"})
        if self._testMethodName=="test_old_tombstone_present_at_conversion_blocks_all_assistant_reviews":
            old=uid();f.cloud.state("agenda",{"op_id":old,"title":"Prior withdrawn archive fixture","date":"2031-02-01"})
            f.cloud.state("delete",{"op_id":uid(),"id":old})
        f.settle();f.stop();self.approval=uid();self.shadows={}
        for n in ("cloud","pc"):
            d=self.root/("cold-"+n);d.mkdir(mode=0o700);self.shadows[n]=d
            for name in (n+".db",n+".db.sync.sqlite3"):copy(f.root/"legacy"/n/name,d/name)
            put(d/MARKER,{"format":FORMAT,"purpose":"operator-approved-cold-backup","approval":self.approval,"node":n,
                          "identity":f.expected[n],"stopped":True,"files":{"business":h(d/(n+".db")),
                          "sync":h(d/(n+".db.sync.sqlite3"))}})
        self.selection_file=self.root/"selection.json";put(self.selection_file,{"format":SELECTION,"approval":self.approval,"readmitted_user_ops":[self.sel]})
        self.target=self.root/"target";self.floor=self.root/"floor"
        convert(self.shadows["cloud"],self.shadows["pc"],Selection.read(self.selection_file),target=self.target,floor=self.floor)
        self.manifest_file=self.target/"inspection-manifest.json";self.pair=json.loads(self.manifest_file.read_text())["pair"]
        self.stores=self.open_pair();self.addCleanup(lambda:[x.close() for x in self.stores.values()])
        wd=self.root/"external-witness";wd.mkdir(mode=0o700);self.w=ComponentExternalWitness.initialize(wd/"external.db",tuple(self.stores.values()))
        self.receipt=wd/"archive.receipt";self.review=uid();self.owner=uid();self.session=uid();self.allowed=True;self.assistant_allowed=True
        self.access=arc.ArchiveAccess(self.owner,self.session,"normal",nullcontext,lambda:self.allowed,lambda:self.assistant_allowed)
        self.accept=arc.accept_fixture_archive(self.shadows,selection_file=self.selection_file,manifest_file=self.manifest_file,
                  stores=self.stores,witness=self.w,receipt=self.receipt,review_approval=self.review,access=self.access,synthetic_root=self.root)
        self.archive=self.open_archive()
    def open_pair(self):
        return {n:ComponentStore(self.target/n/"native.db",self.floor/n/"native.floor",pair=self.pair,node=n) for n in ("cloud","pc")}
    def open_archive(self,**kw):
        args=dict(selection_file=self.selection_file,manifest_file=self.manifest_file,stores=self.stores,witness=self.w,
                  receipt=self.receipt,acceptance_sha=self.accept["acceptance_sha"],review_approval=self.review,synthetic_root=self.root)
        return arc.ArchiveReview(self.shadows,**{**args,**kw})
    def cold_hashes(self):
        return {str(p):h(p) for d in self.shadows.values() for p in d.iterdir() if p.is_file()}
    def sync(self):
        for src,dst in (("cloud","pc"),("pc","cloud")):
            s,t=self.stores[src],self.stores[dst]
            at=t.stats(mode="normal")["received"]
            while batch:=s.export(at,mode="normal"):
                t.ingest(batch,authenticated_peer=src,mode="normal");at=batch[-1]["seq"]
            self.w.assess(t,advance=True)
    def withdraw(self,n,kind,op):
        self.w.withdraw(self.stores[n],uid(),kind,op)
    def test_owner_archive_only_exact_selection_no_index_or_model_leak(self):
        old=self.cold_hashes();r=self.archive.page(self.access)
        rows={x["operation"]:x for x in r["items"]}
        self.assertTrue(rows[self.sel]["selected_native_user"]);self.assertFalse(rows[self.other]["selected_native_user"])
        self.assertEqual(rows[self.sel]["user_text"],"SelectedFixture264")
        self.assertTrue(all(x["assistant_text"] is None and not x["archive_model_eligible"] for x in rows.values()))
        source=self.archive.source(self.access,origin="cloud",operation=self.other,assistant=True)
        self.assertTrue(source["assistant_text"]);self.assertEqual(source["assistant_state"],"unknown_provenance_review_only")
        self.assertFalse(source["assistant_model_eligible"]);self.assertEqual(self.cold_hashes(),old)
        self.assertNotIn("SelectedFixture264",self.receipt.read_text());self.assertNotIn(source["assistant_text"],self.receipt.read_text())
        s=self.stores["cloud"];ref,=s.references("user",mode="normal")[1];self.assertEqual(ref.operation,self.sel)
        self.assertEqual(s.references("assistant",mode="normal")[1],())
        idx=ComponentMemoryIndex.initialize(self.root/"search.db",s);self.addCleanup(idx.close)
        idx.refresh(mode="normal")
        self.assertEqual(idx.retrieve(["UnselectedFixture264"],mode="normal").refs,())
        self.assertEqual(idx.retrieve(["SelectedFixture264"],mode="normal").refs,(ref,))
        self.assertTrue((self.target/"INSPECTION_ONLY").exists())
        self.assertFalse(any(self.target.rglob("COMPONENT_DAILY_READY.json")))
    def test_authority_private_wrong_owner_and_no_assistant_fail_before_cold_read(self):
        with patch.object(arc,"_verified",side_effect=AssertionError("must not read old plaintext")):
            for access in (replace(self.access,mode="private"),replace(self.access,owner_binding=uid()),replace(self.access,allowed=lambda:False)):
                with self.assertRaisesRegex(ValueError,"archive_owner_review_required"):self.archive.page(access)
            with self.assertRaisesRegex(ValueError,"explicit_old_assistant_review_required"):
                self.archive.page(replace(self.access,assistant_allowed=None),assistant=True)
        self.assistant_allowed=False
        self.assertTrue(self.archive.page(self.access)["items"])
        with self.assertRaisesRegex(ValueError,"explicit_old_assistant_review_required"):self.archive.page(self.access,assistant=True)
    def test_cursor_is_session_revision_permission_and_limit_bound_single_use(self):
        p=self.archive.page(self.access,limit=1);self.assertIsNotNone(p["next_cursor"])
        p2=self.archive.page(self.access,limit=1,cursor=p["next_cursor"]);self.assertNotEqual(p["items"],p2["items"])
        with self.assertRaisesRegex(ValueError,"stale_archive_cursor"):self.archive.page(self.access,limit=1,cursor=p["next_cursor"])
        p=self.archive.page(self.access,limit=1)
        with self.assertRaisesRegex(ValueError,"stale_archive_cursor"):self.archive.page(replace(self.access,session=uid()),limit=1,cursor=p["next_cursor"])
        p=self.archive.page(self.access,limit=1)
        with self.assertRaisesRegex(ValueError,"stale_archive_cursor"):self.archive.page(self.access,limit=1,cursor=p["next_cursor"],assistant=True)
        p=self.archive.page(self.access,limit=1)
        s=self.stores["cloud"];u,a=s.append_turn(uid(),"New native fixture","合成新回答",context=s.freeze([],mode="normal"),mode="normal");self.w.assess(s,advance=True)
        with self.assertRaisesRegex(ValueError,"archive_native_unsettled"):self.archive.page(self.access)
        self.sync()
        with self.assertRaisesRegex(ValueError,"stale_archive_cursor"):self.archive.page(self.access,limit=1,cursor=p["next_cursor"])
    def test_withdraw_selected_and_unselected_and_all_unknown_answers_never_restore_from_cold(self):
        old=self.cold_hashes();self.withdraw("pc","turn",self.sel)
        # No archive reads from the still-disconnected/stale peer.
        with self.assertRaisesRegex(ValueError,"archive_native_unsettled"):self.archive.page(self.access)
        self.sync()
        with self.assertRaisesRegex(ValueError,"archive_source_unavailable"):self.archive.source(self.access,origin="pc",operation=self.sel)
        r=self.archive.page(self.access,assistant=True)
        self.assertTrue(r["old_assistant_withdrawal_blocked"])
        self.assertTrue(all(v["assistant_text"] is None for v in r["items"]))
        self.assertNotIn(self.sel,{x["operation"] for x in r["items"]})
        # Unselected source has no native component, yet a source-specific
        # native tombstone with external witness propagates and hides it.
        self.withdraw("cloud","turn",self.other);self.sync()
        fresh=self.open_archive() # re-read same unchanged original cold backup
        with self.assertRaisesRegex(ValueError,"archive_source_unavailable"):fresh.source(self.access,origin="cloud",operation=self.other,assistant=True)
        self.assertEqual(old,self.cold_hashes());self.assertFalse(any(v["assistant_text"] for v in fresh.page(self.access,assistant=True)["items"]))
    def test_known_old_agenda_withdrawal_removes_dependent_turn_and_all_unknown_answers(self):
        self.assertIn(self.dep,{x["operation"] for x in self.archive.page(self.access)["items"]})
        self.withdraw("cloud","agenda_subject",self.agenda);self.sync()
        with self.assertRaisesRegex(ValueError,"archive_source_unavailable"):self.archive.source(self.access,origin="cloud",operation=self.dep)
        r=self.archive.page(self.access,assistant=True);self.assertTrue(r["items"])
        self.assertTrue(r["old_assistant_withdrawal_blocked"])
        self.assertTrue(all(x["assistant_text"] is None for x in r["items"]))
    def test_pending_and_unadvanced_witness_or_witness_replaced_never_read(self):
        s=self.stores["pc"];self.w.reserve_withdrawal(s,uid(),"turn",self.sel)
        with self.assertRaisesRegex(ValueError,"external_withdrawal_pending"):self.archive.page(self.access)
    def test_cold_marker_selection_and_acceptance_tampering_refused(self):
        # Even a revised selection that still belongs to the same cold approval
        # cannot change what was accepted by the actual conversion.
        raw=self.selection_file.read_bytes()
        put(self.selection_file,{"format":SELECTION,"approval":self.approval,"readmitted_user_ops":[]})
        with self.assertRaises(ValueError):self.archive.page(self.access)
        self.selection_file.write_bytes(raw)
        with self.assertRaisesRegex(ValueError,"archive_acceptance_binding"):self.open_archive(review_approval=uid())
        self.receipt.write_bytes(self.receipt.read_bytes()+b" ")
        with self.assertRaisesRegex(ValueError,"archive_acceptance_changed"):self.archive.page(self.access)
    def test_restore_both_business_and_floor_but_external_witness_rejects_old_archive(self):
        backups=self.root/"rollback";backups.mkdir(mode=0o700)
        for n in ("cloud","pc"):
            copy(self.stores[n].path,backups/(n+".db"));copy(self.stores[n].floor,backups/(n+".floor"))
        self.withdraw("cloud","turn",self.sel);self.sync()
        self.archive.page(self.access)
        for n,s in self.stores.items():
            path,floor=s.path,s.floor;s.close()
            copy(backups/(n+".db"),path);copy(backups/(n+".floor"),floor)
        self.stores=self.open_pair();fresh=self.open_archive()
        with self.assertRaisesRegex(ValueError,"external_witness_rollback"):fresh.page(self.access)
    def test_nonfixture_and_unknown_pair_denied_default(self):
        with self.assertRaisesRegex(ValueError,"synthetic_archive_only"):self.open_archive(synthetic_root=None)
        with self.assertRaisesRegex(ValueError,"synthetic_archive_only"):self.open_archive(synthetic_root=self.root/"owned")
        with self.assertRaisesRegex(ValueError,"archive_pair_witness_required"):self.open_archive(stores={"cloud":self.stores["pc"],"pc":self.stores["cloud"]})

    def test_exact_latest_witness_not_just_a_floor(self):
        s,t=self.stores["cloud"],self.stores["pc"]
        s.append_turn(uid(),"unacknowledged native fixture","合成新回答",context=s.freeze([],mode="normal"),mode="normal")
        t.ingest(s.export(t.stats(mode="normal")["received"],mode="normal"),authenticated_peer="cloud",mode="normal")
        with self.assertRaisesRegex(ValueError,"archive_exact_witness_required"):self.archive.page(self.access)
        self.w.assess(s,advance=True);self.w.assess(t,advance=True)
        self.assertTrue(self.archive.page(self.access)["items"])

    def test_old_tombstone_present_at_conversion_blocks_all_assistant_reviews(self):
        r=self.archive.page(self.access,assistant=True)
        self.assertTrue(r["old_assistant_withdrawal_blocked"]);self.assertTrue(r["items"])
        self.assertTrue(all(x["assistant_text"] is None for x in r["items"]))
        self.assertEqual(self.archive.source(self.access,origin="pc",operation=self.sel)["user_text"],"SelectedFixture264")

"""Only disposable native s5 stores and synthetic capacity forecasts."""
from contextlib import ExitStack
from dataclasses import replace
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from uuid import uuid4

from amadeus import web_memory_component_store as native
from amadeus.web_component_capacity import ComponentCapacityReport
from amadeus.web_component_segment_manifest import ComponentSegmentManifest
from amadeus.web_memory_component_index import ComponentMemoryIndex


def uid():return str(uuid4())
MODE="normal"


class Fixture(unittest.TestCase):
    def setUp(self):
        self.stack=self.enterContext(ExitStack())
        self.root=Path(self.stack.enter_context(TemporaryDirectory(prefix="amadeus-capacity234-"))).resolve()
        self.pair=uid()
    def node(self,label,node):
        a=native.ComponentStore.initialize(self.root/(label+".db"),self.root/(label+".floor"),pair=self.pair,node=node)
        self.stack.callback(a.close);return a
    def index(self,store):
        idx=ComponentMemoryIndex.initialize(self.root/"index.db",store);self.stack.callback(idx.close);return idx
    def append(self,store,n=0,parents=()):
        return store.append_turn(uid(),f"合成未公开文字标记 {n}。", "はい。｜好的。",
                                 context=store.freeze(list(parents),mode=MODE),mode=MODE)
    def sync(self,a,b):
        after=b.stats(mode=MODE)["received"]
        while batch:=a.export(after,mode=MODE):
            after=b.ingest(batch,authenticated_peer=a.node,mode=MODE)


class Capacity(Fixture):
    def test_real_aggregate_growth_index_staleness_and_no_private_content(self):
        s=self.node("one","pc");idx=self.index(s);idx.refresh(mode=MODE)
        clock=[1000];r=ComponentCapacityReport(s,idx,clock_ms=lambda:clock[0])
        before=r.capture(mode=MODE,allowed=True)
        parent=()
        for n in range(16):
            pair=self.append(s,n,parent);parent=(pair[1],)
        stale=r.capture(mode=MODE,allowed=True)
        self.assertFalse(stale.public()["index"]["current"])
        self.assertEqual(stale.public()["index"]["documents"],0)  # read-only: no refresh
        idx.refresh(mode=MODE);clock[0]+=1000
        final=r.capture(mode=MODE,allowed=True)
        self.assertEqual(dict(final.counters)["events"],32)
        self.assertEqual(dict(final.counters)["refs"],32)
        self.assertEqual(dict(final.counters)["edges"],31)
        self.assertEqual(final.public()["index"]["documents"],32)
        growth=r.growth(before,final,units=16)
        out=r.report(mode=MODE,allowed=True,observation=final,profile=growth,daily_units=[10,100])
        self.assertEqual(out["growthPerUnit"]["events"],2.0)
        self.assertEqual(out["growthPerUnit"]["edges"],31/16)
        self.assertEqual(out["projectionBasis"],"measured_delta_per_unit")
        self.assertGreater(out["forecast"][0]["nativeOrdinaryStopDays"],3652)
        self.assertEqual([x["years"] for x in out["forecast"][0]["horizons"]],[1,3,5,10])
        self.assertFalse(out["forecast"][1]["horizons"][-1]["nativeOrdinaryFits"])
        text=json.dumps(out,ensure_ascii=False)
        for secret in ("合成未公开文字标记",str(self.root),self.pair,"digest"):
            self.assertNotIn(secret,text)
        for mode,allowed in (("private",True),("normal",False)):
            with self.assertRaisesRegex(ValueError,"ordinary_capacity_owner_only"):r.capture(mode=mode,allowed=allowed)
        other=ComponentCapacityReport(s)
        with self.assertRaisesRegex(ValueError,"not_bound"):other.report(mode=MODE,allowed=True,observation=final)
        self.assertEqual(s.stats(mode=MODE)["events"],32)

    def test_near_boundary_real_reduced_native_cap_and_reserved_withdrawal(self):
        # Same native commit/rollback path with reduced caps; do not spin 125k
        # events solely to hit a constant. Ordinary preflight is separate from
        # the native hard stop and does not reserve peer writes globally. #243
        # adds native local reserve without changing authenticated peer ingest.
        with patch.object(native,"MAX_EVENTS",12),patch.object(native,"MAX_NODES",12):
            s=self.node("bounded","pc");r=ComponentCapacityReport(s)
            user=None
            for n in range(4):
                with r.ordinary_commit_guard(mode=MODE,allowed=True,events=2,refs=2,edges=1):
                    u,_=self.append(s,n)
                    if user is None:user=u
            self.assertEqual(r.report(mode=MODE,allowed=True)["withdrawalEventReserve"],3)
            with self.assertRaisesRegex(ValueError,"component_ordinary_capacity_reserved"):
                with r.ordinary_commit_guard(mode=MODE,allowed=True,events=2,refs=2,edges=1):
                    self.fail("ordinary write admitted into withdrawal reserve")
            s.withdraw(uid(),"turn",user.operation,mode=MODE)
            self.assertEqual(s.stats(mode=MODE)["events"],9)
            self.assertEqual(r.report(mode=MODE,allowed=True)["metrics"]["events"]["level"],"ordinary_stop")
            before=s.stats(mode=MODE)
            # #243 native local reserve now also covers direct legacy callers.
            with self.assertRaisesRegex(ValueError,"component_ordinary_capacity_reserved"):
                self.append(s,99)
            with self.assertRaisesRegex(ValueError,"component_ordinary_capacity_reserved"):
                s.append_agenda(uid(),uid(),"合成改期",mode=MODE)
            with self.assertRaisesRegex(ValueError,"component_ordinary_capacity_reserved"):
                s.append_derived("summary",uid(),"合成工作",context=s.freeze([s.recent_turns(mode=MODE)[1][0][0].ref],mode=MODE),mode=MODE)
            after=s.stats(mode=MODE)
            for k in ("events","refs","edges","revision"):self.assertEqual(after[k],before[k])
            # Authenticated independent peer writes are not a disjoint quota.
            peer=self.node("bounded-peer","cloud")
            self.append(peer,100);self.append(peer,101)
            with self.assertRaisesRegex(ValueError,"component_capacity"):
                s.ingest(peer.export(0,mode=MODE),authenticated_peer="cloud",mode=MODE)
            after=s.stats(mode=MODE)
            self.assertEqual(after["events"],9)  # oversized batch atomic
            s.ingest(peer.export(0,mode=MODE,limit=2),authenticated_peer="cloud",mode=MODE)
            self.assertEqual(s.stats(mode=MODE)["events"],11)
            s.withdraw(uid(),"turn",peer.recent_turns(mode=MODE)[1][-1][0].ref.operation,mode=MODE)
            self.assertEqual(s.stats(mode=MODE)["events"],12)

    def test_edge_guard_at_real_reduced_graph_limit(self):
        with patch.object(native,"MAX_EDGES",5):
            s=self.node("edges","pc");r=ComponentCapacityReport(s)
            u1,_=self.append(s,1);u2,_=self.append(s,2)
            with r.ordinary_commit_guard(mode=MODE,allowed=True,events=2,refs=2,edges=3):
                self.append(s,3,(u1,u2))
            self.assertEqual(r.report(mode=MODE,allowed=True)["metrics"]["edges"]["level"],"full")
            with self.assertRaisesRegex(ValueError,"component_ordinary_capacity_reserved"):
                with r.ordinary_commit_guard(mode=MODE,allowed=True,events=2,refs=2,edges=1):
                    self.fail("edge cap preflight failed")
            initial=s.stats(mode=MODE)
            with self.assertRaisesRegex(ValueError,"component_ordinary_capacity_reserved"):
                self.append(s,4)
            after=s.stats(mode=MODE)
            self.assertEqual((after["events"],after["edges"]),(initial["events"],initial["edges"]))

    def test_forecast_near_production_boundary_without_fabricated_db_rows(self):
        s=self.node("counts","pc");r=ComponentCapacityReport(s)
        sample=r.capture(mode=MODE,allowed=True)
        mk=dict(sample.counters)
        # Pure arithmetic fixture, never writes fake counters to source/floor.
        mk.update(events=123000,refs=120000,edges=956000,head=123000,received=0)
        high=replace(sample,counters=tuple(sorted(mk.items())))
        report=r.report(mode=MODE,allowed=True,observation=high,daily_units=[100])
        self.assertEqual(report["metrics"]["events"]["level"],"ordinary_stop")
        self.assertEqual(report["metrics"]["events"]["ordinaryRemaining"],0)
        self.assertEqual(report["forecast"][0]["nativeOrdinaryStopDays"],0)
        self.assertEqual(report["maintenance"]["nativeAction"],"plan_schema_expansion_before_stop")
        self.assertFalse(report["maintenance"]["destructiveActionAllowed"])
        self.assertEqual(s.stats(mode=MODE)["events"],0)


class Segments(Fixture):
    def test_verified_boundary_cross_segment_withdrawal_and_backup_floor(self):
        a=self.node("a","cloud");b=self.node("b","pc")
        user,answer=self.append(a,1)
        # Source and dependent answer are authored by separate writers and
        # independent segments. Anchor checkpoint is outside the old DB copy.
        for n in range(4):self.append(a,n+2)
        self.sync(a,b)
        newer_user,newer_answer=self.append(b,7,(answer,))
        anchor_path=self.root/"segment-anchor.db"
        manager=ComponentSegmentManifest.initialize(anchor_path,b,mode=MODE,allowed=True,segment_events=2)
        initial=manager.checkpoint(mode=MODE,allowed=True)
        self.assertEqual(initial,manager.verify(initial,mode=MODE,allowed=True))
        self.assertGreater(len(initial.segments),3)
        self.assertEqual(manager.source_status(initial,newer_answer,mode=MODE,allowed=True),"eligible")
        # Copy the synthetic main AND native floor while closed. Independently
        # preserve the segment anchor; no real database/path is involved.
        b.close()
        old_main=self.root/"backup.db";old_floor=self.root/"backup.floor"
        shutil.copy2(b.path,old_main);shutil.copy2(b.floor,old_floor)
        b=native.ComponentStore(b.path,b.floor,pair=self.pair,node="pc");self.stack.callback(b.close)
        manager=ComponentSegmentManifest(anchor_path,b)
        old_events=a.export(0,mode=MODE)
        a.withdraw(uid(),"turn",user.operation,mode=MODE)
        self.sync(a,b)
        with self.assertRaisesRegex(ValueError,"stale_segment_checkpoint"):
            manager.verify(initial,mode=MODE,allowed=True)
        current=manager.checkpoint(mode=MODE,allowed=True)
        self.assertEqual(manager.source_status(current,newer_answer,mode=MODE,allowed=True),"invalid")
        self.assertEqual(manager.source_status(current,newer_user,mode=MODE,allowed=True),"eligible")
        b.ingest(old_events,authenticated_peer="cloud",mode=MODE)
        b.rebuild(mode=MODE)
        current=manager.checkpoint(mode=MODE,allowed=True)
        self.assertEqual(manager.source_status(current,user,mode=MODE,allowed=True),"invalid")
        self.assertEqual(manager.source_status(current,newer_answer,mode=MODE,allowed=True),"invalid")
        with self.assertRaises(ValueError):b.read(newer_answer,mode=MODE)
        restored=native.ComponentStore(old_main,old_floor,pair=self.pair,node="pc")
        self.stack.callback(restored.close)
        old=ComponentSegmentManifest(anchor_path,restored)
        with self.assertRaisesRegex(ValueError,"older_than_anchor"):old.checkpoint(mode=MODE,allowed=True)
        with self.assertRaisesRegex(ValueError,"older_than_anchor"):
            old.source_status(initial,newer_answer,mode=MODE,allowed=True)
        with self.assertRaisesRegex(ValueError,"ordinary_capacity_owner_only"):
            manager.verify(current,mode="private",allowed=True)


if __name__=="__main__":unittest.main()

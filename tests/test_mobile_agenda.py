import json
import os
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from amadeus.core import BEIJING, Chat, cli_store
from amadeus.mobile_agenda import Proposal, apply, marker, parse
from amadeus.mobile_agenda import Probe, binding, check, parse_probe
from amadeus.providers import Mock
from amadeus.review import review
from amadeus import work_inbox

THU = int(datetime(2026,12,17,9,tzinfo=BEIJING).timestamp())
MON = int(datetime(2026,12,21,10,tzinfo=BEIJING).timestamp())
RID = "5"*32


def basis(store, fact):
    source, = store.db.execute("SELECT source FROM extraction WHERE revision=?",(fact.revision,)).fetchone()
    return marker(source)


def send(chat, text):
    messages=[]
    assert chat.send(text,messages.append) == "done"
    return "".join(messages)


class ProposalTests(TestCase):
    def test_probe_cannot_carry_draft_or_text(self):
        fields = dict(source="e"*64, binding="f"*64, revision=1, operation=RID)
        self.assertEqual(parse_probe(json.dumps(fields)), Probe(**fields))
        for change in ({"revision": True}, {"due":"2026-12-23"}, {"key":"面试"},
                       {"binding":""}, {"source":123}, {"operation":"not-a-reference"}):
            with self.assertRaises(ValueError):
                parse_probe(json.dumps({**fields, **change}))

    def test_exact_json_and_date(self):
        data = {"key":"面试","revision":1,"original":"2026-12-18","due":"2026-12-21","source":"a"*64}
        self.assertEqual(parse(json.dumps(data)),Proposal("面试",1,"2026-12-18","2026-12-21","a"*64))
        for bad in (dict(data,revision=True),dict(data,original="12-18"),dict(data,due="2026-02-30"),
                    dict(data,due=data["original"]),dict(data,key="面试\n提示"),dict(data,source="bad"),dict(data,text="自由指令")):
            with self.assertRaises(ValueError):
                parse(json.dumps(bad))
        with self.assertRaises(ValueError):
            parse(json.dumps(data)[:-1]+',"revision":2}')


@skipUnless(os.name=="nt","Windows current-user backup")
class MobileAgendaTests(TestCase):
    def test_friday_hold_invalidated_before_friday_by_phone_and_recovery(self):
        with TemporaryDirectory() as folder:
            path = Path(folder)/"story.sqlite"
            now = THU
            with cli_store(path) as store:
                chat = Chat(store,Mock(0),"dual",clock=lambda:now)
                store.archive.export()
                send(chat,"周五有面试")
                work_inbox.set_enabled(store,"mock",True)
                now += 3600
                old = work_inbox.inspect(store,"mock",now)
                self.assertTrue(work_inbox.defer(store,"mock",now,old.token,"day"))
                hold, = work_inbox.inspect(store,"mock",now).holds
                plan = old.agenda
                draft = Proposal(plan.key,plan.revision,plan.due,"2026-12-21",marker(plan.source))
                self.assertEqual(apply(chat,RID,draft),"applied")
                self.assertFalse(work_inbox.defer(store,"mock",now,hold.token,"undo"))
                self.assertEqual(store.db.execute("SELECT count(*) FROM work_inbox_holds").fetchone()[0],0)
                self.assertFalse(work_inbox.inspect(store,"mock",now).holds)
                store.archive.export()
            with cli_store(path) as store:
                friday = work_inbox.inspect(store,"mock",now+86400)
                self.assertFalse(friday.has_item or friday.holds)
                monday = work_inbox.inspect(store,"mock",MON)
                self.assertEqual(monday.agenda.due,"2026-12-21")
                self.assertNotEqual(monday.token,old.token)
                self.assertFalse(work_inbox.dismiss(store,"mock",MON,old.token))
                store.memory.forget("mock","面试")
                self.assertFalse(work_inbox.inspect(store,"mock",MON).has_item)
            path.rename(path.with_suffix(".old"))
            with cli_store(path,recover=True) as store:
                self.assertFalse(work_inbox.inspect(store,"mock",MON).enabled)
                work_inbox.set_enabled(store,"mock",True)
                self.assertFalse(work_inbox.inspect(store,"mock",MON).has_item)

    def test_read_only_reconcile_and_recovery(self):
        with TemporaryDirectory() as folder:
            path=Path(folder)/"test.sqlite"
            with cli_store(path) as store:
                chat=Chat(store,Mock(0),"dual",clock=lambda:THU)
                store.archive.export()
                send(chat,"周五有面试")
                start,=store.memory.agenda("mock",THU)
                source=basis(store,start)
                token=store.archive.head()[0]
                ref=binding(token,"mock",start.revision,source)
                probe=Probe(start.revision,source,ref,RID)
                draft=Proposal(start.key,start.revision,start.due,"2026-12-21",source)
                store.memory.mute("mock","面试",True)
                self.assertEqual(check(chat,probe),"paused")
                store.memory.mute("mock","面试",False)
                chat.toggle_private()
                self.assertEqual(check(chat,probe),"locked")
                chat.toggle_private()
            with cli_store(path) as store:
                chat=Chat(store,Mock(0),"dual",clock=lambda:MON)
                count=store.db.total_changes
                self.assertEqual(check(chat,probe),"current")
                self.assertEqual(store.db.total_changes,count)
                self.assertEqual(apply(chat,RID,draft),"applied")
            with cli_store(path) as store:
                chat=Chat(store,Mock(0),"dual",clock=lambda:MON)
                self.assertEqual(check(chat,probe),"confirmed")
                self.assertEqual(check(chat,Probe(start.revision,source,ref,"0"*32)),"changed")
                store.memory.forget("mock","面试")
                self.assertEqual(check(chat,probe),"retired")
            path.rename(path.with_suffix(".old"))
            with cli_store(path,recover=True) as store:
                chat=Chat(store,Mock(0),"dual",clock=lambda:MON)
                self.assertEqual(check(chat,probe),"retired")
                store.archive.export()
                self.assertEqual(check(chat,probe),"unverified")
            with cli_store(Path(folder)/"other.sqlite") as store:
                store.archive.export()
                self.assertEqual(check(Chat(store,Mock(0),"dual"),probe),"unverified")

    def test_offline_reschedule_preserves_original_and_never_revives(self):
        with TemporaryDirectory() as folder:
            path=Path(folder)/"test.sqlite"
            with cli_store(path) as store:
                chat=Chat(store,Mock(0),"dual",clock=lambda:THU)
                send(chat,"周五有面试")
                before,=store.memory.agenda("mock",THU)
                pending=Proposal(before.key,before.revision,before.due,"2026-12-21",basis(store,before))
                self.assertEqual(apply(chat,RID,pending),"backup")
                store.archive.export()
            # The PC did not run while the offline phone staged the proposal.
            with cli_store(path) as store:
                provider=Mock(0)
                chat=Chat(store,provider,"dual",clock=lambda:MON)
                self.assertEqual(store.memory.agenda("mock",MON),[])
                with patch.object(provider,"prepare",side_effect=AssertionError("must not use a model")):
                    wrong=Proposal(pending.topic,pending.revision,pending.original,pending.due,"f"*64)
                    self.assertEqual(apply(chat,RID,wrong),"conflict")
                    self.assertEqual(apply(chat,RID,pending),"applied")
                    self.assertEqual(apply(chat,RID,pending),"duplicate")
                    self.assertEqual(apply(chat,RID,Proposal(pending.topic,pending.revision,pending.original,"2026-12-23",pending.source)),"conflict")
                plans=store.memory.agenda("mock",MON)
                self.assertEqual([p.due for p in plans],["2026-12-21"])
                self.assertIn("手机离线改期",store.memory.source("mock",plans[0].revision))
                text=send(chat,"面试原定哪天，现在呢？")
                self.assertIn("2026-12-18",text)
                self.assertIn("2026-12-21",text)
                self.assertGreater(store.archive.verify(),0)
            with cli_store(path) as store:
                chat=Chat(store,Mock(0),"dual",clock=lambda:MON)
                self.assertEqual(apply(chat,RID,pending),"duplicate")
                store.memory.forget("mock","面试")
                self.assertEqual(apply(chat,RID,pending),"removed")
                self.assertGreater(store.archive.verify(),0)
            path.rename(path.with_suffix(".retained"))
            with cli_store(path,recover=True) as restored:
                chat=Chat(restored,Mock(0),"dual",clock=lambda:MON)
                self.assertEqual(apply(chat,RID,pending),"removed")
                self.assertFalse(restored.timeline.find("mock","面试"))
                self.assertFalse(restored.memory.agenda("mock",MON))
                self.assertFalse(review(restored.memory,"mock",MON).topics)
                self.assertFalse(restored.memory.recall("mock","面试",MON))

    def test_other_database_same_revision_name_and_day_cannot_accept(self):
        with TemporaryDirectory() as folder:
            a,b = (Path(folder)/name for name in ("a.sqlite","b.sqlite"))
            with cli_store(a) as store:
                chat=Chat(store,Mock(0),"dual",clock=lambda:THU)
                send(chat,"周五有面试")
                plan,=store.memory.agenda("mock",THU)
                draft=Proposal(plan.key,plan.revision,plan.due,"2026-12-21",basis(store,plan))
            with cli_store(b) as store:
                store.archive.export()
                chat=Chat(store,Mock(0),"dual",clock=lambda:THU)
                send(chat,"周五有面试")
                plan,=store.memory.agenda("mock",THU)
                self.assertEqual((plan.key,plan.revision,plan.due),(draft.topic,draft.revision,draft.original))
                self.assertNotEqual(basis(store,plan),draft.source)
                self.assertEqual(apply(chat,RID,draft),"conflict")
                self.assertEqual(store.memory.agenda("mock",THU)[0].due,"2026-12-18")

    def test_newer_change_pause_private_and_past_rejected(self):
        with TemporaryDirectory() as folder:
            with cli_store(Path(folder)/"db.sqlite") as store:
                store.archive.export()
                chat=Chat(store,Mock(0),"dual",clock=lambda:THU)
                send(chat,"周五有面试")
                start,=store.memory.agenda("mock",THU)
                draft=Proposal(start.key,start.revision,start.due,"2026-12-21",basis(store,start))
                chat.toggle_private()
                self.assertEqual(apply(chat,RID,draft),"locked")
                chat.toggle_private()
                store.memory.mute("mock","面试",True)
                self.assertEqual(apply(chat,RID,draft),"removed")
                store.memory.mute("mock","面试",False)
                send(chat,"面试改到2026-12-22")
                self.assertEqual(apply(chat,RID,draft),"conflict")
                newest,=store.memory.agenda("mock",THU)
                self.assertEqual(apply(chat,RID,Proposal(newest.key,newest.revision,newest.due,"2026-12-15",basis(store,newest))),"invalid")
                self.assertEqual(store.memory.agenda("mock",THU)[0].due,"2026-12-22")


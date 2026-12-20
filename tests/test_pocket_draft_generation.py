"""Regression for same-archive draft retirement and safe lost provenance."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from amadeus import mobile_agenda
from amadeus.core import Chat, cli_store
from amadeus.providers import Mock


@unittest.skipUnless(os.name == "nt", "Windows DPAPI")
class PocketDraftGenerationTest(unittest.TestCase):
    def test_checkpoint_position_controls_what_can_be_verified(self):
        with TemporaryDirectory() as folder, cli_store(Path(folder)/"draft.sqlite") as store:
            chat = Chat(store, Mock(0), "dual")
            store.archive.export()

            def add_and_probe(text):
                self.assertEqual(chat.send(text, lambda _piece: None), "done")
                plan = store.memory.agenda("mock",int(chat.clock()))[-1]
                generation, = store.db.execute("SELECT token FROM backup_anchor").fetchone()
                source, = store.db.execute("SELECT source FROM extraction WHERE revision=?", (plan.revision,)).fetchone()
                origin = mobile_agenda.marker(source)
                return plan.key, mobile_agenda.Probe(
                    plan.revision, origin, mobile_agenda.binding(generation, "mock", plan.revision, origin), "2"*32)

            # A fixture must acquire its draft after the checkpoint it restores.
            # The same rule protects real users before destructive auto-cleanup:
            # don't infer removal across unknown archive provenance.
            store.archive.export()
            victim, probe = add_and_probe("明天有面试")
            self.assertEqual(mobile_agenda.check(chat,probe),"current")
            store.memory.forget("mock",victim)
            self.assertEqual(mobile_agenda.check(chat,probe),"retired")
            other, unrelated = add_and_probe("后天有会议")
            self.assertEqual(mobile_agenda.check(chat,unrelated),"current")
            store.archive.export()
            store.memory.forget("mock",other)
            self.assertEqual(mobile_agenda.check(chat,unrelated),"unverified")

"""Only synthetic local model contexts; persona changes cannot commit stale replies."""
from contextlib import nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4
from amadeus.web_admin_persona import PersonaAdmin
from amadeus.web_amf2_runtime import LocalAccess
from amadeus.web_component_evidence_reply import ComponentEvidenceReply
from amadeus.web_memory_component_store import ComponentStore
from amadeus import web_live_context
from tests.test_web_component_evidence_reply218 import Fixture


class PersonaRuntime(TestCase):
    def setUp(self):
        root=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.store=ComponentStore.initialize(root/"state",root/"floor",pair=str(uuid4()),node="pc")
        self.addCleanup(self.store.close)
        self.model=Fixture()
        self.persona=PersonaAdmin(root/"persona.sqlite3")
        self.run=ComponentEvidenceReply(self.store,self.model,enabled=True,persona_provider=self.persona)
        self.access=LocalAccess("pc",nullcontext)

    def generate(self):
        return self.run.generate(self.access,op_id=str(uuid4()),prompt="Synthetic question")

    def test_note_is_actual_prompt_and_rollback(self):
        self.generate(); self.assertNotIn("MarkerPersonaNote",self.model.calls[-1].system_prompt)
        self.persona.save(0,web_live_context.DEFAULT_PERSONA,"MarkerPersonaNote")
        self.generate(); self.assertIn("MarkerPersonaNote",self.model.calls[-1].system_prompt)
        self.assertIn(web_live_context._JSON_SPEC,self.model.calls[-1].system_prompt)
        self.persona.rollback(1,0)
        self.generate(); self.assertNotIn("MarkerPersonaNote",self.model.calls[-1].system_prompt)

    def test_revision_during_generation_rejects_commit(self):
        self.model.hook=lambda:self.persona.save(0,web_live_context.DEFAULT_PERSONA,"NewRevision")
        before=self.store.stats(mode="normal")["head"]
        with self.assertRaisesRegex(ValueError,"stale_component_persona"): self.generate()
        self.assertEqual(self.store.stats(mode="normal")["head"],before)
        self.model.hook=None;self.generate()
        self.assertIn("NewRevision",self.model.calls[-1].system_prompt)

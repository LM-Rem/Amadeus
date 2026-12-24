"""Synthetic metadata-only preflight, no production paths or provider use."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from uuid import uuid4
import json
import sqlite3

from amadeus.web_memory_preflight import inspect_local, compare_observations
from research.clients.web_amf2_migration145 import create_fixture


class PreflightTests(TestCase):
    def setUp(self):
        self.temp=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.fixture=create_fixture(self.temp/"fixture")
        self.addCleanup(self.fixture.stop)
        self.cloud=self.fixture.root/"legacy"/"cloud"
        self.pc=self.fixture.root/"legacy"/"pc"

    def fingerprint(self):
        return {p.relative_to(self.temp):sha256(p.read_bytes()).hexdigest()
                for p in self.temp.rglob("*") if p.is_file()}

    def test_settled_metadata_no_contents_and_no_write(self):
        secret="Synthetic-secret-never-output"
        self.fixture.cloud.state("agenda",dict(op_id=str(uuid4()),title=secret,date="2030-01-01"))
        self.fixture.cloud.state("chat",dict(op_id=str(uuid4()),text=secret))
        self.fixture.settle()
        self.fixture.stop()
        before=self.fingerprint()
        a=inspect_local(self.cloud,"cloud")
        b=inspect_local(self.pc,"pc")
        self.assertTrue(a["pair"]["metadata_complete"],a)
        self.assertEqual(a["pair"]["blockers"],[],a)
        self.assertTrue(a["pair"]["binding_matches_local"])
        self.assertTrue(compare_observations(a,b)["numeric_cross_watermarks_match"])
        self.assertFalse(compare_observations(a,b)["identity_and_event_equality_verified"])
        self.assertFalse(a["production_cutover_allowed"])
        output=json.dumps(a,ensure_ascii=False)
        self.assertNotIn(secret,output)
        self.assertNotIn(str(self.cloud),output)
        for p in self.fixture.expected.values(): self.assertNotIn(p,output)
        self.assertEqual(self.fingerprint(),before)

    def test_unsynced_reports_not_settled(self):
        self.fixture.settle()
        self.fixture.cloud.state("agenda",dict(op_id=str(uuid4()),title="unsent",date="2030-01-01"))
        self.fixture.stop()
        a=inspect_local(self.cloud,"cloud")
        self.assertIn("watermarks_not_settled",a["pair"]["blockers"])
        self.assertFalse(compare_observations(a,inspect_local(self.pc,"pc"))["numeric_cross_watermarks_match"])

    def test_pending_journal_refused_without_touching_it(self):
        self.fixture.stop()
        side=self.cloud/"cloud.db-wal"
        side.write_bytes(b"synthetic-pending")
        before=self.fingerprint()
        report=inspect_local(self.cloud,"cloud")
        self.assertIn("journal_sidecar_present",report["pair"]["blockers"])
        self.assertEqual(before,self.fingerprint())

    def test_binding_wrong_detected_without_identity_leak(self):
        self.fixture.settle()
        self.fixture.stop()
        p=self.cloud/"cloud.db.sync.sqlite3"
        secret=str(uuid4())
        with closing(sqlite3.connect(p)) as db,db:
            db.execute("UPDATE sync_receipt SET identity=?",(secret,))
        a=inspect_local(self.cloud,"cloud")
        self.assertIn("local_binding_mismatch",a["pair"]["blockers"])
        self.assertNotIn(secret,json.dumps(a))

    def test_wrong_schema_report_fixed_code(self):
        self.fixture.stop()
        with closing(sqlite3.connect(self.cloud/"cloud.db")) as db,db:
            db.execute("PRAGMA user_version=999")
        report=inspect_local(self.cloud,"cloud")
        self.assertIn("wrong_schema",report["pair"]["blockers"])
        self.assertFalse(report["pair"]["metadata_complete"])

    def test_explicit_qq_metadata_only(self):
        self.fixture.stop()
        q=self.temp/"qq";q.mkdir()
        p=q/"qq_inbox.sqlite3"
        with closing(sqlite3.connect(p)) as db,db:
            db.execute("PRAGMA application_id="+str(0x41514931))
            db.execute("CREATE TABLE inbox(state TEXT, text TEXT)")
            db.execute("INSERT INTO inbox VALUES('claimed','SENSITIVE-SYNTHETIC')")
        before=self.fingerprint()
        a=inspect_local(self.cloud,"cloud",qq_root=q)
        self.assertEqual(a["qq"]["inbox"]["counts"]["claimed"],1)
        self.assertNotIn("SENSITIVE-SYNTHETIC",json.dumps(a))
        self.assertEqual(a["qq"]["daily_cloud"]["status"],"missing")
        self.assertEqual(before,self.fingerprint())

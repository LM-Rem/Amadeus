"""Stopped-source synthetic migration only. Never load deployment paths or a provider."""
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from unittest import TestCase,skipUnless
from uuid import uuid4
import json,sqlite3

from amadeus import web_chat_migration as migration,web_chat_withdrawal as v2, web_live_context as memory
from research.clients.web_amf2_migration145 import create_fixture, migrate_fixture, open_migrated
from tests.test_web_private_tls import make_test_pair
from tests.test_web_lan import _OPENSSL
from tests.test_web_transport import _serve


def op():return str(uuid4())
def raw(p):
    return sha256(p.read_bytes()).hexdigest()
def files(f,which="legacy"):
    return {p.relative_to(f.root):raw(p) for p in sorted((f.root/which).rglob("*")) if p.is_file()}


class Migration(TestCase):
    def setUp(self):
        self.temp=Path(self.enterContext(TemporaryDirectory(prefix="amadeus-migration145-")))
        self.f=create_fixture(self.temp/"fixture");self.addCleanup(self.f.stop)

    def add(self):
        f=self.f;gone,item,old,regular,q=op(),op(),op(),op(),op()
        f.cloud.state("agenda",dict(op_id=gone,title="已删合成",date="2030-01-01"))
        f.cloud.state("chat",dict(op_id=old,text="已删合成定在哪天？"))
        f.cloud.state("delete",dict(op_id=op(),id=gone))
        f.pc.state("agenda",dict(op_id=item,title="保留的日程",date="2030-02-02"))
        f.pc.state("chat",dict(op_id=q,text="未标注的合成旧问题"))
        f.pc.state("_computed_chat",("fixture",dict(op_id=regular,text="独立的用户问题"),"はい。｜单独的旧答复。"))
        f.settle();f.stop()
        return gone,item,old,regular,q

    def test_import_exact_retire_old_mode_and_new_traced_generation(self):
        gone,item,old,regular,q=self.add();f=self.f
        # An unrelated synthetic file is not requested or copied.
        (f.root/"legacy"/"cloud"/"ignore-extra.test").write_bytes(b"not-a-credential-test")
        before=files(f);migrate_fixture(f)
        self.assertEqual(files(f),before)
        want={"web-state.sqlite3","web-state.sqlite3.sync.sqlite3","chat-withdrawal-floor.sqlite3"}
        for n in migration.ROLES:
            self.assertEqual({p.name for p in (f.root/"candidate"/n).iterdir()},want)
            p=open_migrated(f,n);self.addCleanup(p.stop)
            self.assertEqual(p.state()["agenda"],[{"id":item,"title":"保留的日程","date":"2030-02-02"}])
            self.assertEqual(p.history(gone),[])
            self.assertIsNone(p.legacy_source(old)["answer"])
            self.assertEqual(p.legacy_source(regular)["answer"],"はい。｜单独的旧答复。")
            self.assertEqual(p.legacy_source(q)["history_provenance"],"unknown")
            self.assertEqual(p.state()["messages"],[]);self.assertEqual(memory.query_memory_evidence(p)["turns"],[])
            self.assertEqual(p.prepare("新聊天").context.history_turns,0)
            with self.assertRaisesRegex(ValueError,"ordinary_candidate_required"):p.legacy_source(q,mode="private")
            with self.assertRaisesRegex(ValueError,"unsupported_replica_schema"):v2.ChatPairV2(p.store.path,n)
        p=open_migrated(f,"cloud");self.addCleanup(p.stop)
        new=op();p.finish(p.prepare("新的独立问题"),new,"ええ。｜新的回答。")
        self.assertIn(new,p.prepare("可追溯").context.input_turns)
        with self.assertRaisesRegex(ValueError,"legacy_collateral_confirmation_required"):p.withdraw(op(),regular)
        self.assertEqual(p.legacy_source(regular)["answer"],"はい。｜单独的旧答复。")
        p.withdraw(op(),regular,accept_unknown_collateral=True)
        with self.assertRaises(KeyError):p.legacy_source(regular)
        self.assertEqual(p.legacy_source(q)["question"],"未标注的合成旧问题")
        self.assertEqual(p.legacy_source(q)["unavailable_reason"],"legacy_unknown_after_withdrawal")
        self.assertIsNone(p.legacy_source(q)["answer"]);self.assertIn(new,p.prepare("仍有效").context.input_turns)
        self.assertNotIn("单独的旧答复",json.dumps(p.store.export(0),ensure_ascii=False))
        p.rebuild_checked();self.assertIsNone(p.legacy_source(q)["answer"])
        with self.assertRaisesRegex(ValueError,"cutover_already_reserved"):migrate_fixture(f)
        self.assertEqual(before,files(f))

    def test_running_missing_ack_other_token_and_occupied_db_rejected_before_seed(self):
        f=self.f
        with self.assertRaisesRegex(ValueError,"both_sources_must_stop"):migrate_fixture(f)
        f.cloud.state("chat",dict(op_id=op(),text="未同步"));f.stop()
        with self.assertRaisesRegex(ValueError,"unconfirmed_source_watermark"):migrate_fixture(f)
        self.assertFalse((f.root/"candidate").exists())
        other=create_fixture(self.temp/"other");self.addCleanup(other.stop);other.settle();other.stop()
        with closing(sqlite3.connect(other.pc.store.path)) as locker:
            locker.execute("BEGIN IMMEDIATE")
            with self.assertRaisesRegex(ValueError,"source_writer_active"):migrate_fixture(other)
        self.assertFalse((other.root/"external").exists())
        other.expected["cloud"]=str(uuid4())
        with self.assertRaisesRegex(ValueError,"both_sources_must_stop"):migrate_fixture(other)

    def test_equal_seq_but_body_divergence_refused_with_no_result(self):
        self.add();f=self.f
        with closing(sqlite3.connect(f.pc.store.path)) as db,db:
            row=db.execute("SELECT node,seq,body FROM events WHERE action='chat' AND json_extract(body,'$.answer') IS NOT NULL LIMIT 1").fetchone()
            b=json.loads(row[2]);b["answer"]="はい。｜不同的合成内容。"
            db.execute("UPDATE events SET body=?,body_hash=? WHERE node=? AND seq=?",(json.dumps(b),migration.j._digest_json(b),row[0],row[1]))
        with self.assertRaisesRegex(ValueError,"same_watermark_different_events"):migrate_fixture(f)
        self.assertFalse((f.root/"candidate").exists())

    def test_failpoints_never_publish_half_a_pair_or_reinitialize_stage(self):
        for seam in ("cloud","pc","publish"):
            f=create_fixture(self.temp/seam);self.addCleanup(f.stop);f.settle();f.stop();before=files(f)
            with self.assertRaisesRegex(ValueError,"injected_interruption"):migrate_fixture(f,failpoint=seam)
            self.assertFalse((f.root/"candidate").exists());self.assertEqual(files(f),before)
            with self.assertRaisesRegex(ValueError,"unpublished_pair"):open_migrated(f,"cloud")
            with self.assertRaisesRegex(ValueError,"unpublished_pair"):
                migration.MigratedPair(f.root/".candidate-preparing"/"cloud"/v2._DB,"cloud",external=f.root/"external"/"checkpoint.sqlite3")
            with self.assertRaisesRegex(ValueError,"cutover_already_reserved"):migrate_fixture(f)

    def test_restoring_both_business_floors_from_before_withdrawal_still_denied(self):
        _,_,_,old,_=self.add();f=self.f;migrate_fixture(f)
        directory=f.root/"candidate"/"cloud";backup=self.temp/"stale";backup.mkdir()
        for file in directory.iterdir():copyfile(file,backup/file.name)
        p=open_migrated(f,"cloud");p.withdraw(op(),old,accept_unknown_collateral=True);p.stop()
        for file in backup.iterdir():copyfile(file,directory/file.name)
        with self.assertRaisesRegex(ValueError,"external_rollback"):open_migrated(f,"cloud")

    @skipUnless(_OPENSSL,"temporary loopback TLS")
    def test_actual_mtls_new_peer_and_archived_proofs_do_not_restore(self):
        _,_,_,old,other=self.add();f=self.f;migrate_fixture(f)
        certs=self.temp/"tls";certs.mkdir();sc,cl=make_test_pair(certs,_OPENSSL)
        c=open_migrated(f,"cloud");self.addCleanup(c.stop)
        with _serve(c.listener(port=0,tls=sc)) as srv:
            p=open_migrated(f,"pc",peer_port=srv.server_port,tls=cl);self.addCleanup(p.stop)
            original=p.store.export(0);p.withdraw(op(),old,accept_unknown_collateral=True)
            for _ in range(3):p.sync_once()
            for node in (p,c):
                with self.assertRaises(KeyError):node.legacy_source(old)
                self.assertIsNone(node.legacy_source(other)["answer"]);self.assertEqual(node.state()["sync"]["status"],"synced")
            c.store.ingest(original);c.rebuild_checked()
            self.assertIsNone(c.legacy_source(other)["answer"])

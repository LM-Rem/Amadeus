"""No Internet/provider calls. Only temporary synthetic state and ephemeral certificates."""
from contextlib import redirect_stdout
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import ssl
import sys
import tempfile
import unittest
from uuid import uuid4

from amadeus import web_live_recovery as rec, web_provider_service as gate
from research.clients.web_host_smoke import Client, make_certificate
from tests.test_web_lan import _OPENSSL


class CliBoundary(unittest.TestCase):
    def test_error_never_echoes_sensitive_state_path(self):
        out=io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(rec.main(["diagnose","--state","not-a-real-private-source-119"]),2)
        self.assertNotIn("private-source",out.getvalue())
        self.assertEqual(json.loads(out.getvalue())["status"],"refused")


@unittest.skipUnless(sys.platform.startswith("linux") and os.geteuid()!=0 and _OPENSSL,"non-root Linux/OpenSSL")
class Recovery119(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.keys=tempfile.TemporaryDirectory(prefix="amadeus-synthetic119-")
        cls.addClassCleanup(cls.keys.cleanup)
        cls.cert,cls.key=make_certificate(_OPENSSL, Path(cls.keys.name))
        cls.key.chmod(0o600)

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name)
        self.state=self.root/"service"
        self.state.mkdir(mode=0o700)
        gate.init(self.state)
        self.w=self.root/"witness"
        self.w.mkdir(mode=0o700)
        self.archive=self.root/"business-cms"
        self.dest=self.root/"fresh-restored"

    def act(self,action,body):
        pair=gate._Pair(self.state/gate.FILES[0],"cloud")
        try:
            return pair.store.apply(action,{"op_id":str(uuid4()),**body})
        finally:
            pair.stop()

    def seal(self):
        rec.checkpoint(self.state,self.w)
        rec.backup(self.state,self.archive, self.cert)

    def restore(self):
        return rec.restore(self.archive,self.dest,self.w,self.cert,self.key)

    def start_guard(self):
        with rec._lock(self.state):
            rec.guard_live_start(self.state)

    def test_live_lock_blocks_diagnose_and_enroll(self):
        with rec._lock(self.state):
            for action in (lambda:rec.diagnose(self.state),lambda:rec.checkpoint(self.state,self.w)):
                with self.assertRaisesRegex(rec.Refused,"live_or_busy"): action()
        self.assertFalse((self.state/rec.MARK).exists())

    def test_old_snapshot_cannot_republish_or_restore_after_withdrawal(self):
        obj=self.act("agenda",{"title":"synthetic to withdraw","date":"2027-01-02"})
        item=obj["agenda"][0]["id"]
        self.seal()
        self.start_guard()
        self.act("delete",{"id":item})
        with self.assertRaisesRegex(rec.Refused,"newer_uncheckpointed_run"): self.restore()
        self.assertFalse(self.dest.exists())
        rec.checkpoint(self.state)
        with self.assertRaisesRegex(rec.Refused,"not_latest_snapshot"): self.restore()
        self.assertFalse(self.dest.exists())
        new=self.root/"current-backup"
        rec.backup(self.state,new,self.cert)
        self.assertEqual(rec.restore(new,self.dest,self.w,self.cert,self.key)["generation"],2)
        with self.assertRaisesRegex(rec.Refused,"not_current_owner"):
            self.start_guard()
        with rec._connect(self.dest/rec.PAIR[0]) as db:
            self.assertEqual(db.execute("select count(*) from tombstones").fetchone(),(1,))
            self.assertIsNone(db.execute("select body from events where action='agenda'").fetchone()[0])

    def test_pair_or_witness_loss_does_not_create_replacements(self):
        self.seal()
        (self.w/rec.SEAL).unlink()
        with self.assertRaisesRegex(rec.Refused,"missing_binding_or_witness"):
            self.restore()
        with self.assertRaisesRegex(rec.Refused,"missing_binding_or_witness"):
            self.start_guard()
        side=self.state/rec.PAIR[1]
        side.unlink()
        with self.assertRaisesRegex(rec.Refused,"business_pair_missing"):
            self.start_guard()
        self.assertFalse(side.exists())

    def test_anchor_rejects_both_databases_rolled_back_together(self):
        original=[(self.state/n).read_bytes() for n in rec.PAIR]
        self.act("agenda",{"title":"synthetic later","date":"2027-01-03"})
        self.seal()
        self.start_guard()
        for n,raw in zip(rec.PAIR,original):
            (self.state/n).write_bytes(raw)
        with self.assertRaisesRegex(rec.Refused,"older_or_diverged_state"):
            rec.checkpoint(self.state)
        with self.assertRaisesRegex(rec.Refused,"older_or_diverged_state"):
            self.start_guard()

    def test_excludes_settings_sessions_rights_and_avatar_even_if_symlinks(self):
        sensitive=self.root/"fake-private"
        sensitive.write_bytes(b"FAKE-PRIVATE-SENTINEL")
        for n in ["live_settings.json","live_sessions.json","private_avatar","live_proactive117.json"]:
            (self.state/n).symlink_to(sensitive)
        self.seal()
        self.assertEqual({p.name for p in self.archive.iterdir()},{n+".cms" for n in rec.PAIR})
        self.restore()
        self.assertEqual({p.name for p in self.dest.iterdir()},{rec.MARK,*rec.PAIR})
        self.assertTrue(all(p.stat().st_mode & 0o077==0 for p in self.dest.iterdir()))

    def test_verify_decrypts_without_transfer_or_plaintext_leftover(self):
        self.seal()
        scratch=self.root/"verify"
        scratch.mkdir(mode=0o700)
        receipt=(self.w/rec.SEAL).read_bytes()
        self.assertEqual(rec.verify(self.archive,scratch,self.w,self.cert,self.key)["status"],"encrypted_snapshot_verified")
        self.assertEqual(list(scratch.iterdir()),[])
        self.assertEqual((self.w/rec.SEAL).read_bytes(),receipt)
        self.assertEqual(rec.diagnose(self.state)["witness"],"sealed")

    def test_damaged_ciphertext_refused_no_plaintext_destination(self):
        self.seal()
        file=self.archive/(rec.PAIR[0]+".cms")
        data=bytearray(file.read_bytes())
        data[-2]^=1
        file.write_bytes(data)
        with self.assertRaisesRegex(rec.Refused,"cms_operation_failed|not_latest_snapshot"):
            self.restore()
        self.assertFalse(self.dest.exists())
        self.assertFalse(list(self.root.glob(".build119-*")))
        self.assertEqual(rec.diagnose(self.state)["witness"],"sealed")

    def test_wrong_key_unexpected_file_and_existing_target_rejected(self):
        self.seal()
        with tempfile.TemporaryDirectory() as k:
            _,key=make_certificate(_OPENSSL,Path(k))
            key.chmod(0o600)
            with self.assertRaisesRegex(rec.Refused,"cms_operation_failed"):
                rec.restore(self.archive,self.dest,self.w,self.cert,key)
        self.assertFalse(self.dest.exists())
        hidden=self.archive/"live_sessions.json"
        hidden.touch(mode=0o600)
        with self.assertRaisesRegex(rec.Refused,"not_business_backup"): self.restore()
        hidden.unlink()
        self.dest.mkdir(mode=0o700)
        with self.assertRaisesRegex(rec.Refused,"new_destination_required"): self.restore()
        self.assertEqual(list(self.dest.iterdir()),[])

    def test_mixed_ledger_recovery_debris_and_format_refused(self):
        other=self.root/"other"
        other.mkdir(mode=0o700)
        gate.init(other)
        shutil.copyfile(other/rec.PAIR[1],self.state/rec.PAIR[1])
        with self.assertRaisesRegex(rec.Refused,"wrong_pair_identity"): rec.diagnose(self.state)
        (self.state/(rec.PAIR[0]+"-wal")).touch()
        with self.assertRaisesRegex(rec.Refused,"sqlite_recovery_required"): rec.diagnose(self.state)

    def test_full_live_entry_recovery_requires_fresh_login(self):
        from amadeus import web_daily_live as live
        from tests.test_web_transport import _serve
        creds=self.root/"credentials"
        creds.mkdir(mode=0o700)
        pw="synthetic-live-recovery119-op"
        (creds/"password").write_text(pw)
        (creds/"dashscope.key").write_text("sk-synthetic-offline-recovery119")
        (creds/"provider-policy.json").write_text(json.dumps({"workspace":"llm-fixture119","approvedIPv4":"47.94.20.201"}))
        shutil.copyfile(self.cert,creds/"cert.pem")
        shutil.copyfile(self.key,creds/"key.pem")
        for f in creds.iterdir(): f.chmod(0o600)
        rec.checkpoint(self.state,self.w)
        def prohibited(*a,**kw): raise AssertionError("No provider call")
        def opening(st,port=0):
            return live.open_live_service(st,creds,port=port,text_transport=prohibited,
                                          speech_transport=prohibited,verify_dns=False)
        trusted=ssl.create_default_context(cafile=str(self.cert))
        with opening(self.state) as srv,_serve(srv):
            port=srv.server_port
            c=Client(port,trusted)
            c.login(pw,"synthetic first device")
            c.api("agenda",{"op_id":str(uuid4()),"title":"survives recovery","date":"2027-01-04"})
            cookie=c.cookie
            with self.assertRaisesRegex(rec.Refused,"live_or_busy"): rec.diagnose(self.state)
            self.assertTrue((self.state/"live_sessions.json").exists())
        self.assertEqual(rec.diagnose(self.state)["witness"],"opened")
        rec.checkpoint(self.state)
        rec.backup(self.state,self.archive,self.cert)
        self.restore()
        self.assertFalse((self.dest/"live_sessions.json").exists())
        with self.assertRaisesRegex(rec.Refused,"not_current_owner"):
            with opening(self.state): self.fail("old state must not serve")
        with opening(self.dest,port) as srv,_serve(srv):
            c=Client(port,trusted)
            c.cookie=cookie
            self.assertEqual(c.call("/api/state")[0],401)
            c.cookie=""
            c.login(pw,"synthetic new device")
            self.assertEqual([r["title"] for r in c.api("state")["agenda"]],["survives recovery"])


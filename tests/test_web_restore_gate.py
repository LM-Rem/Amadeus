"""Recovery gate against stopped, isolated synthetic SQLite snapshots only."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase

from amadeus.web_host_candidate import _HostStore
from amadeus.web_replica import ReplicaStore
from amadeus.web_transport import ReplicaTransport
from tests.test_web_integration import Client, op
from tests.test_web_sync_integration import node_cli
from tests.test_web_voice_integration import _until
from tools import check_web_restore as restore


_ROOT = Path(__file__).resolve().parents[1]
_KEY = "synthetic-web-checkpoint-pair-token-33"
_PC_PASSWORD = "synthetic-restore-pc"
_CLOUD_PASSWORD = "synthetic-restore-cloud"


def _side(db):
    return db.with_name(db.name + ".sync.sqlite3")


def _copy(db, target):
    target.parent.mkdir(exist_ok=True)
    for source, dest in ((db, target), (_side(db), _side(target))):
        shutil.copyfile(source, dest)


class RestoreGateTest(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(prefix="amadeus-web-restore-fixture-")))
        self.trust = self.root / "independent-checkpoints"
        self.trust.mkdir()

    def _path(self, name):
        folder = self.root / name
        folder.mkdir(exist_ok=True)
        return folder / "fixture.sqlite3"

    def _node(self, db):
        return ReplicaTransport(ReplicaStore(db, "pc"), db, "pc", _KEY)

    def _record(self, db, name="trusted.json"):
        path = self.trust / name
        args = ["record", "--db", str(db), "--trusted-stopped-source"]
        status, data = self._tool(*args)
        self.assertEqual(status, 0, data)
        path.write_text(json.dumps(data), encoding="utf-8")
        return path, data

    def _tool(self, *args):
        run = subprocess.run(
            [sys.executable, "-B", "-X", "utf8", "tools/check_web_restore.py", *args],
            cwd=_ROOT, stdin=subprocess.DEVNULL, text=True, capture_output=True, encoding="utf-8",
            timeout=15, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertIn(run.returncode, (0, 2), run.stderr)
        return run.returncode, json.loads(run.stdout if run.returncode == 0 else run.stderr)

    def _check(self, db, anchor=None):
        args = ["--checkpoint", str(anchor)] if anchor is not None else []
        return self._tool("check", "--db", str(db), *args)

    def _refused(self, db, anchor, code):
        self.assertEqual(self._check(db, anchor), (2, {"status": "refused", "reason": code}))

    def _assert_clean(self, db, anchor):
        inputs = (db, _side(db), anchor)
        before = [(p.read_bytes(), p.stat().st_mtime_ns) for p in inputs]
        files_before = sorted(p.name for p in db.parent.iterdir())
        self.assertEqual(self._check(db, anchor),
                         (0, {"status": "verified_offline_candidate", "format": restore.FORMAT}))
        self.assertEqual([(p.read_bytes(), p.stat().st_mtime_ns) for p in inputs], before)
        self.assertEqual(sorted(p.name for p in db.parent.iterdir()), files_before)

    def test_both_old_pair_files_must_not_be_admitted_with_latest_independent_checkpoint(self):
        pc_path, cloud_path, stale = self._path("pc-source"), self._path("cloud-source"), self._path("stale")
        with node_cli(cloud_path, "cloud", _CLOUD_PASSWORD, _KEY) as cloud_url:
            cloud = Client(cloud_url)
            cloud.login(_CLOUD_PASSWORD, "合成恢复云端")
            original = cloud.api("agenda", op(title="恢复前将撤回的合成日程", date="2034-01-08"))["agenda"][0]
            with node_cli(pc_path, "pc", _PC_PASSWORD, _KEY, peer=cloud_url) as pc_url:
                pc = Client(pc_url)
                pc.login(_PC_PASSWORD, "合成恢复电脑")
                _until(lambda: pc.api("state"), lambda s: s["agenda"] == [original] and
                       s["sync"]["status"] == "synced")
            _copy(pc_path, stale)  # STOPPED state: both simultaneously old, no live DB swapped.
            self._refused(stale, None, "trusted_checkpoint_required")
            cloud.api("delete", op(id=original["id"]))
            with node_cli(pc_path, "pc", _PC_PASSWORD, _KEY, peer=cloud_url) as pc_url:
                pc = Client(pc_url)
                pc.login(_PC_PASSWORD, "核对最新回执")
                _until(lambda: pc.api("state"), lambda s: s["agenda"] == [])
                kept = pc.api("agenda", op(title="回收结束后的合成日程", date="2034-01-12"))["agenda"]
                live = _until(lambda: pc.api("state"), lambda s: s["agenda"] == kept and
                              s["sync"]["status"] == "synced" and s["sync"]["pending"] == 0)
                self.assertEqual(pc.api("history", {"id": original["id"]}), {"history": []})

        anchor, values = self._record(pc_path)
        self.assertEqual(values["withdrawal_count"], 1)
        self.assertEqual((values["head"], values["received"], values["confirmed"]), (1, 2, 1))
        self.assertEqual(values["revision"], live["revision"])
        self.assertIsNotNone(values["peer"])
        self._refused(stale, anchor, "candidate_older_than_checkpoint")
        clean = self._path("restored-copy")
        _copy(pc_path, clean)
        self._assert_clean(clean, anchor)
        # Only an accepted synthetic copy is opened by the test afterwards, never by the gate.
        approved = self._node(clean)
        self.assertEqual(approved.history(original["id"]), [])
        self.assertEqual(approved.state()["agenda"], kept)

    def test_unknown_checkpoint_never_reads_db_or_guesses_from_candidate(self):
        missing = self._path("no-candidate")
        self._refused(missing, None, "trusted_checkpoint_required")
        self._refused(missing, self.trust / "does-not-exist.json", "trusted_checkpoint_required")
        status, data = self._tool("record", "--db", str(missing))
        self.assertEqual((status, data), (2, {"status": "refused", "reason": "trusted_stopped_source_required"}))
        self.assertEqual(list(missing.parent.iterdir()), [])

    def test_anchor_must_live_outside_candidate_directory(self):
        db = self._path("checkpoint-alias")
        self._node(db)
        trusted, _ = self._record(db)
        co_located = db.parent / "bundled-checkpoint.json"
        shutil.copyfile(trusted, co_located)
        self._refused(db, co_located, "checkpoint_not_separate")
        self._assert_clean(db, trusted)

    def test_missing_or_wrong_sidecar_and_pending_journal_are_not_admitted(self):
        db, alien = self._path("side"), self._path("alien")
        self._node(db)
        self._node(alien)
        anchor, _ = self._record(db)
        _side(db).unlink()
        self._refused(db, anchor, "candidate_pair_required")
        shutil.copyfile(_side(alien), _side(db))
        self._refused(db, anchor, "identity_mismatch")
        _copy(alien, db)
        self._refused(db, anchor, "checkpoint_identity_mismatch")
        alien_anchor, _ = self._record(alien, "trusted-alien.json")
        pending = alien.with_name(alien.name + "-wal")
        pending.write_bytes(b"synthetic pending writer fixture")
        self._refused(alien, alien_anchor, "sqlite_auxiliary_present")
        self.assertEqual(pending.read_bytes(), b"synthetic pending writer fixture")

    def test_equal_cursors_and_withdrawal_count_do_not_mean_equal_withdrawals(self):
        base = self._path("branch-point")
        node = self._node(base)
        first = node.state("agenda", op(title="合成 A", date="2034-04-01"))["agenda"][0]
        second = next(row for row in node.state("agenda", op(title="合成 B", date="2034-04-03"))["agenda"]
                      if row["id"] != first["id"])
        copy = self._path("separate-branch")
        _copy(base, copy)
        node.state("delete", op(id=first["id"]))
        self._node(copy).state("delete", op(id=second["id"]))
        anchor, baseline = self._record(base)
        _, other = self._record(copy, "fixture-other-history.json")
        for name in ("head", "received", "revision", "withdrawal_count", "identity"):
            self.assertEqual(other[name], baseline[name])
        self.assertNotEqual(other["withdrawal_sha256"], baseline["withdrawal_sha256"])
        self._refused(copy, anchor, "known_withdrawal_state_mismatch")

    def test_uncheckpointed_newer_data_and_altered_metadata_are_not_exact_pair(self):
        db = self._path("newer-data")
        node = self._node(db)
        anchor, values = self._record(db)
        node.state("agenda", op(title="更新但未立检查点", date="2034-04-01"))
        self._refused(db, anchor, "candidate_not_checkpointed")
        latest, values = self._record(db, "known-newest.json")
        self._assert_clean(db, latest)
        repeated = self.trust / "duplicate.json"
        repeated.write_text('{"format":"other",' + json.dumps(values)[1:], encoding="utf-8")
        self._refused(db, repeated, "invalid_checkpoint_format")

    def test_standalone_host_checkpoint_binds_the_exact_app_id_and_role(self):
        host, w6, stale = self._path("amh1"), self._path("w6"), self._path("old-amh1")
        candidate = ReplicaTransport(_HostStore(host, "pc"), host, "pc", None)
        old = candidate.state("agenda", op(title="独立候选撤回夹具", date="2034-06-12"))["agenda"][0]
        _copy(host, stale)
        candidate.state("delete", op(id=old["id"]))
        anchor, meta = self._record(host)
        self.assertEqual((meta["main_application_id"], meta["main_user_version"], meta["node"]),
                         (0x414D4831, 2, "pc"))
        self.assertEqual(meta["withdrawal_count"], 1)
        self._assert_clean(host, anchor)
        self._refused(stale, anchor, "candidate_older_than_checkpoint")
        self._node(w6)
        self._refused(w6, anchor, "checkpoint_identity_mismatch")
        w6_anchor, _ = self._record(w6, "w6.json")
        self._refused(host, w6_anchor, "checkpoint_identity_mismatch")

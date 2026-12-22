"""Private-pair controller checks; no network, using throwaway candidate files only."""
from contextlib import closing
import multiprocessing
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from amadeus.web_private_pair import PrivatePair
from amadeus.web_replica import ReplicaStore
from amadeus.web_transport import TransportError


def op(**fields):
    return {"op_id": str(uuid4()), **fields}


def add(node, title):
    return node.state("agenda", op(title=title, date="2034-07-05"))["agenda"]


def backup(src, dest):
    with closing(sqlite3.connect(src)) as a, closing(sqlite3.connect(dest)) as b:
        a.backup(b)


# This unit suite substitutes the network boundary; no such certs ever get opened.
_TLS = dict(ca="unused-ca", cert="unused-leaf", key="unused-key", peer_sha256="0"*64)


def _process_cloud(pipe, path, tls):
    # Fixed steps; no management API over HTTP. The only exchange on the wire is W6.
    with pipe:
        cloud = PrivatePair(path, "cloud")
        add(cloud, "cloud process")
        with cloud.listener(port=0, tls=tls) as server:
            server.timeout = 12
            pipe.send(server.server_port)
            # Use serve_forever rather than handle_request: ThreadingHTTPServer authenticates
            # and completes each request on a worker. Shutdown only after parent has replies.
            run = Thread(target=server.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
            run.start()
            try:
                if not pipe.poll(15) or pipe.recv() != "finished":
                    raise RuntimeError("process_fixture_timed_out")
                pipe.send((cloud.store.head(), cloud.store.received(), cloud.state()["sync"]["status"],
                           [a["title"] for a in cloud.state()["agenda"]]))
            finally:
                server.shutdown()
                run.join(3)


class PrivatePairTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.pc_path = self.root / "pc.sqlite3"
        self.cloud_path = self.root / "cloud.sqlite3"

    def pc(self):
        return PrivatePair(self.pc_path, "pc", peer_port=4321, tls=_TLS)

    def cloud(self):
        return PrivatePair(self.cloud_path, "cloud")

    def test_offline_defaults_and_separate_database_namespace(self):
        with patch("socket.socket.connect", side_effect=AssertionError("unexpected dial")):
            node = PrivatePair(self.pc_path, "pc")
            self.assertEqual(node.state()["sync"]["status"], "offline")
            self.assertTrue(add(node, "synthetic local only"))
            with self.assertRaisesRegex(TransportError, "private_peer_not_configured"):
                node.sync_once()
            self.assertIsNone(node.worker)
            with self.assertRaisesRegex(ValueError, "explicit_sync_required"):
                node.start()
            with self.assertRaisesRegex(ValueError, "not_replica_database"):
                ReplicaStore(self.pc_path, "pc")
            ReplicaStore(self.cloud_path, "cloud")
            with self.assertRaisesRegex(ValueError, "not_replica_database"):
                self.cloud()
            self.assertFalse((self.root/"cloud.sqlite3.sync.sqlite3").exists())

    def test_invalid_pair_parameters_cannot_initialize_database(self):
        for node, kwargs in (("local", {}), ("cloud", dict(tls=_TLS, peer_port=4321)),
                             ("pc", dict(tls=_TLS, peer_port=0)), ("pc", dict(tls=_TLS, peer_port=True)),
                             ("pc", dict(tls={**_TLS, "password": "not-wire"}, peer_port=4321))):
            with self.subTest(node=node, params=sorted(kwargs)), self.assertRaises(ValueError):
                PrivatePair(self.pc_path, node, **kwargs)
            self.assertFalse(self.pc_path.exists())

    def test_lost_confirmation_restart_and_duplicate_commit(self):
        pc, cloud = self.pc(), self.cloud()
        pc.state("chat", op(text="Synthetic return-trip."))
        def interrupted(frame):
            cloud.exchange(frame)
            raise TransportError("peer_unreachable")
        with patch.object(pc, "_request", side_effect=interrupted), self.assertRaises(TransportError):
            pc.sync_once()
        self.assertEqual(pc.state()["sync"]["pending"], 1)
        self.assertEqual(pc.state()["sync"]["status"], "offline")
        self.assertEqual(len(cloud.state()["messages"]), 2)
        pc, cloud = self.pc(), self.cloud()
        add(cloud, "written while peer is offline")
        with patch.object(pc, "_request", side_effect=cloud.exchange):
            for _ in range(3):
                pc.sync_once()
        for node in (pc, cloud):
            self.assertEqual(len(node.state()["messages"]), 2)
            self.assertEqual(len(node.state()["agenda"]), 1)
            self.assertEqual(node.state()["sync"]["status"], "synced")
            self.assertEqual(node.state()["sync"]["pending"], 0)

    def test_late_offline_edit_cannot_revive_tombstone_after_restart(self):
        pc, cloud = self.pc(), self.cloud()
        subject = add(cloud, "synthetic private target")[0]["id"]
        with patch.object(pc, "_request", side_effect=cloud.exchange):
            pc.sync_once()
            pc.sync_once()
        snapshot = self.root/"old.sqlite3"
        backup(self.pc_path, snapshot)
        cloud.state("delete", op(id=subject))
        pc.state("agenda", op(id=subject, title="late synthetic edit", date="2034-07-08"))
        add(pc, "unrelated surviving row")
        pc, cloud = self.pc(), self.cloud()
        with patch.object(pc, "_request", side_effect=cloud.exchange):
            for _ in range(3):
                pc.sync_once()
        for node in (self.pc(), self.cloud()):
            self.assertEqual([a["title"] for a in node.state()["agenda"]], ["unrelated surviving row"])
            self.assertEqual(node.history(subject), [])
            self.assertNotIn("late synthetic edit", str(node.store.export(0)))
        backup(snapshot, self.pc_path)
        with self.assertRaisesRegex(TransportError, "snapshot_rollback"):
            self.pc()

    def test_slow_peer_does_not_hold_local_write_lock(self):
        pc, cloud = self.pc(), self.cloud()
        did_enter, release = Event(), Event()
        failures = []
        def slow(frame):
            did_enter.set()
            if not release.wait(4):
                raise AssertionError("local write blocked on peer")
            return cloud.exchange(frame)
        def run():
            try:
                pc.sync_once()
            except Exception as exc:
                failures.append(exc)
        with patch.object(pc, "_request", side_effect=slow):
            worker = Thread(target=run)
            worker.start()
            try:
                self.assertTrue(did_enter.wait(3))
                add(pc, "concurrent offline draft")
            finally:
                release.set()
                worker.join(4)
        self.assertFalse(worker.is_alive())
        self.assertEqual(failures, [])
        self.assertEqual(pc.state()["sync"]["pending"], 1)
        with patch.object(pc, "_request", side_effect=cloud.exchange):
            pc.sync_once()
            pc.sync_once()
        self.assertEqual(cloud.state()["agenda"][0]["title"], "concurrent offline draft")

    def test_two_independent_python_processes_exchange_on_loopback_then_exit(self):
        from tests.test_web_private_tls import make_test_pair, _openssl_bin
        try:
            openssl = _openssl_bin()
        except FileNotFoundError:
            self.skipTest("needs existing local OpenSSL to issue ephemeral test certs")
        keys = self.root/"ephemeral-keys"
        keys.mkdir()
        server_tls, pc_tls = make_test_pair(keys, openssl)
        ctx = multiprocessing.get_context("spawn")
        ours, theirs = ctx.Pipe()
        process = ctx.Process(target=_process_cloud, args=(theirs, self.cloud_path, server_tls))
        with ours, theirs:
            process.start()
            try:
                self.assertTrue(ours.poll(15), "child did not announce a bound port")
                port = ours.recv()
                pc = PrivatePair(self.pc_path, "pc", peer_port=port, tls=pc_tls)
                add(pc, "PC process")
                for _ in range(3):
                    pc.sync_once()
                self.assertEqual(pc.state()["sync"]["status"], "synced")
                self.assertCountEqual([a["title"] for a in pc.state()["agenda"]],
                                      ["cloud process", "PC process"])
                ours.send("finished")
                self.assertTrue(ours.poll(10), "no child receipt")
                head, received, state, titles = ours.recv()
                self.assertEqual((head, received, state), (1, 1, "synced"))
                self.assertCountEqual(titles, ["cloud process", "PC process"])
                process.join(6)
                self.assertEqual(process.exitcode, 0)
            finally:
                if process.is_alive():
                    process.terminate()
                    process.join(5)
                process.close()

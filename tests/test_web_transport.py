"""W5/W6 transport checks; all stores and HTTP endpoints are disposable loopback fixtures."""
from contextlib import closing, contextmanager
from http.client import HTTPConnection
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event, Thread
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from amadeus import web
from amadeus.web_replica import ReplicaStore
from amadeus import web_transport as wire


_TOKEN = "synthetic-pair-token-only-for-tests-09"
_OTHER = "synthetic-other-node-token-for-tests-862"
_PASSWORD = "synthetic-browser-password"


def _op(**values):
    return {"op_id": str(uuid4()), **values}


def _backup(source, target):
    with closing(sqlite3.connect(source)) as s, closing(sqlite3.connect(target)) as t:
        s.backup(t)


@contextmanager
def _serve(server):
    with server:
        thread = Thread(target=server.serve_forever, kwargs={"poll_interval": .02}, daemon=True)
        thread.start()
        try:
            yield server
        finally:
            server.shutdown()
            thread.join(3)


def _request(server, route, payload, headers=None):
    with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=3)) as connection:
        if payload is None:
            connection.request("GET", route, headers=headers or {})
        else:
            connection.request("POST", route, json.dumps(payload).encode(),
                               {"Content-Type": "application/json", **(headers or {})})
        response = connection.getresponse()
        return response.status, json.loads(response.read())


class WebTransportTests(TestCase):
    def setUp(self):
        self.temp = Path(self.enterContext(TemporaryDirectory()))
        self.cloud_path = self.temp / "cloud.sqlite3"
        self.pc_path = self.temp / "pc.sqlite3"

    def _node(self, node, path=None, key=_TOKEN, port=None):
        path = path or (self.cloud_path if node == "cloud" else self.pc_path)
        return wire.ReplicaTransport(ReplicaStore(path, node), path, node, key, port)

    def test_node_configuration_and_http_credentials_are_separate(self):
        for peer in ("http://192.0.2.1:1234", "http://localhost:1234", "https://127.0.0.1:1234",
                     "http://127.0.0.1:1234/path", "http://127.0.0.1:65536"):
            with self.subTest(peer=peer), self.assertRaisesRegex(ValueError, "invalid_peer"):
                web.make_server(self.pc_path, _PASSWORD, node="pc", peer=peer, sync_token=_TOKEN)
        with self.assertRaisesRegex(ValueError, "invalid_sync_token"):
            web.make_server(self.cloud_path, _PASSWORD, node="cloud", sync_token="short")
        with _serve(web.make_server(self.cloud_path, _PASSWORD, node="cloud", sync_token=_TOKEN)) as server:
            self.assertEqual(_request(server, wire.ROUTE, {}, {"Authorization": "Bearer " + _PASSWORD}),
                             (401, {"error": "unauthorized_node"}))
            self.assertEqual(_request(server, wire.ROUTE, {}, {"Authorization": "Bearer " + _TOKEN,
                                                                "Origin": server.origin}),
                             (403, {"error": "invalid_node_context"}))
            self.assertEqual(_request(server, "/api/state", None, {"Authorization": "Bearer " + _TOKEN}),
                             (401, {"error": "unauthorized"}))
            status, session = _request(server, "/api/login", {"password": _PASSWORD, "device_name": "fixture"})
            self.assertEqual(status, 200)
            self.assertEqual(session["node"], "cloud")
            self.assertEqual(server.replica.ledger.current.peer, None)
            self.assertEqual(server.store.received(), 0)

    def test_disconnected_both_write_then_confirm_two_paged_directions(self):
        pc, cloud = self._node("pc"), self._node("cloud")
        for n in range(51):
            for node in (pc, cloud):
                node.state("agenda", _op(title=f"{node.node} fixture {n}", date="2034-04-02"))
        self.assertEqual(pc.state()["sync"]["pending"], 51)
        self.assertEqual(cloud.state()["sync"]["pending"], 51)
        pages = []
        def round_trip(value):
            response = cloud.exchange(value)
            pages.append((len(value["events"]), len(response["events"])))
            return response
        with patch.object(pc, "_request", side_effect=round_trip):
            pc._round()
            self.assertEqual(pc.state()["sync"]["pending"], 1)
            self.assertNotEqual(pc.state()["sync"]["status"], "synced")
            pc._round()
            self.assertEqual(pc.state()["sync"]["pending"], 0)
            self.assertNotEqual(pc.state()["sync"]["status"], "synced")
            pc._round()
        self.assertEqual(pages, [(50, 50), (1, 1), (0, 0)])
        for node in (pc, cloud):
            state = node.state()
            self.assertEqual(len(state["agenda"]), 102)
            self.assertEqual(state["sync"]["status"], "synced")
            self.assertEqual(state["sync"]["pending"], 0)
            self.assertTrue(state["sync"]["last_sync"])
        pc = self._node("pc")
        self.assertEqual(pc.state()["sync"]["pending"], 0)
        self.assertEqual(pc.state()["sync"]["status"], "offline")

    def test_receipt_loss_restart_and_replay_leave_one_message_pair(self):
        pc, cloud = self._node("pc"), self._node("cloud")
        pc.state("chat", _op(text="An original synthetic test sentence."))
        def lost(value):
            cloud.exchange(value)
            raise wire.TransportError("peer_unreachable")
        with patch.object(pc, "_request", side_effect=lost):
            with self.assertRaisesRegex(wire.TransportError, "peer_unreachable"):
                pc._round()
        self.assertEqual(pc.state()["sync"]["pending"], 1)
        self.assertEqual(len(cloud.state()["messages"]), 2)
        pc, cloud = self._node("pc"), self._node("cloud")
        self.assertEqual(pc.state()["sync"]["pending"], 1)
        with patch.object(pc, "_request", side_effect=cloud.exchange):
            pc._round()
            pc._round()
        self.assertEqual(pc.state()["sync"]["pending"], 0)
        self.assertEqual(len(cloud.state()["messages"]), 2)

    def test_network_wait_does_not_lock_local_browser_and_pause_survives_restart(self):
        pc, cloud = self._node("pc"), self._node("cloud")
        network_started, release = Event(), Event()
        def held(value):
            network_started.set()
            if not release.wait(3):
                raise AssertionError("local write waited for network")
            return cloud.exchange(value)
        with patch.object(pc, "_request", side_effect=held):
            pc.start()
            try:
                self.assertTrue(network_started.wait(2))
                self.assertEqual(pc.control("pause")["status"], "paused")
                self.assertEqual(pc.state("agenda", _op(title="PC offline", date="2034-04-02"))["sync"]["pending"], 1)
                self.assertEqual(cloud.state("agenda", _op(title="Cloud independently", date="2034-04-03"))
                                 ["sync"]["pending"], 1)
            finally:
                release.set()
                pc.stop()
        pc = self._node("pc")
        with patch.object(pc, "_request", side_effect=cloud.exchange) as request:
            self.assertEqual(pc.control("now")["status"], "paused")
            pc._round()
            request.assert_not_called()
            pc.control("resume")
            pc._round()
            pc._round()
        self.assertEqual(pc.state()["sync"]["status"], "synced")
        self.assertEqual(cloud.state()["sync"]["status"], "synced")
        self.assertEqual(len(pc.state()["agenda"]), 2)

    def test_authenticated_wire_rotation_rejects_wrong_token_or_different_database(self):
        with _serve(web.make_server(self.cloud_path, _PASSWORD, node="cloud", sync_token=_TOKEN)) as server:
            pc = self._node("pc", port=server.server_port, key=_OTHER)
            pc.state("agenda", _op(title="not yet confirmed", date="2034-04-02"))
            with self.assertRaisesRegex(wire.TransportError, "peer_denied"):
                pc._round()
            self.assertEqual(pc.state()["sync"]["pending"], 1)
            pc = self._node("pc", port=server.server_port, key=_TOKEN)
            with patch.object(server.replica, "exchange", return_value={"version": 1, "node": "cloud"}):
                with self.assertRaisesRegex(wire.TransportError, "peer_invalid"):
                    pc._round()
            self.assertEqual(pc.state()["sync"]["pending"], 1)
            self.assertEqual(server.store.received(), 0)
            pc._round()
            self.assertEqual(pc.state()["sync"]["pending"], 0)
            foreign = self._node("pc", self.temp / "other.sqlite3", port=server.server_port)
            with self.assertRaisesRegex(wire.TransportError, "wrong_replica"):
                foreign._round()
            self.assertEqual(len(server.replica.state()["agenda"]), 1)

    def test_quarantine_on_one_replica_prevents_synced_on_both(self):
        tick = [2_000_000_000_000]
        future = tick[0] + 3600 * 1000
        pc_store = ReplicaStore(self.pc_path, "pc", clock_ms=lambda: future)
        cloud_store = ReplicaStore(self.cloud_path, "cloud", clock_ms=lambda: tick[0])
        pc = wire.ReplicaTransport(pc_store, self.pc_path, "pc", _TOKEN)
        cloud = wire.ReplicaTransport(cloud_store, self.cloud_path, "cloud", _TOKEN)
        pc.state("agenda", _op(title="Synthetic future-clock revision", date="2034-04-02"))
        with patch.object(pc, "_request", side_effect=cloud.exchange):
            for _ in range(5):
                pc._round()
            self.assertEqual(cloud.state()["agenda"], [])
            self.assertEqual(cloud_store.quarantined(), 1)
            self.assertEqual(pc_store.quarantined(), 0)
            for item in (pc, cloud):
                summary = item.state()["sync"]
                self.assertEqual(summary["pending"], 0)
                self.assertEqual((summary["status"], summary["error"], summary["last_sync"]),
                                 ("error", "clock_quarantine", None))
            # Synthetic trusted clock now agrees with the event time; the event
            # was from a peer with a bad boot clock, not a known unstable local jump.
            tick[0] = future
            pc._round()
            for item in (pc, cloud):
                state = item.state()
                self.assertEqual(state["sync"]["status"], "synced")
                self.assertTrue(state["sync"]["last_sync"])
                self.assertEqual(state["agenda"][0]["title"], "Synthetic future-clock revision")

    def test_cli_reports_reserved_loopback_without_releasing_existing_listener(self):
        with _serve(web.make_server(self.cloud_path, _PASSWORD, node="cloud", sync_token=_TOKEN)) as server:
            blocked_db = self.temp / "must-not-open.sqlite3"
            result = subprocess.run([sys.executable, "-B", "-X", "utf8", "-m", "amadeus.web", "--node", "cloud",
                                     "--db", str(blocked_db), "--port", str(server.server_port)],
                                    env={**os.environ, "AMADEUS_WEB_PASSWORD": _PASSWORD,
                                         "AMADEUS_SYNC_TOKEN": _TOKEN},
                                    capture_output=True, text=True, encoding="utf-8", timeout=5)
            self.assertEqual(result.returncode, 2)
            self.assertIn("无法绑定指定回环端口", result.stderr)
            self.assertNotIn(_TOKEN, result.stderr)
            self.assertNotIn(_PASSWORD, result.stderr)
            self.assertFalse(blocked_db.exists())
            self.assertEqual(_request(server, "/api/state", None), (401, {"error": "unauthorized"}))

    def test_old_store_file_cannot_show_deleted_data_with_its_newer_ledger(self):
        pc, cloud = self._node("pc"), self._node("cloud")
        item = cloud.state("agenda", _op(title="A synthetic withdrawn event", date="2034-04-02"))["agenda"][0]
        old = self.temp / "old.sqlite3"
        clean = self.temp / "latest.sqlite3"
        with patch.object(pc, "_request", side_effect=cloud.exchange):
            pc._round()
            pc._round()
            _backup(self.pc_path, old)
            cloud.state("delete", _op(id=item["id"]))
            pc._round()
            pc._round()
        self.assertEqual(pc.history(item["id"]), [])
        self.assertEqual(pc.state()["agenda"], [])
        _backup(self.pc_path, clean)
        _backup(old, self.pc_path)
        stale = self._node("pc")
        with self.assertRaisesRegex(wire.TransportError, "snapshot_rollback"):
            stale.state()
        with self.assertRaisesRegex(wire.TransportError, "snapshot_rollback"):
            stale.history(item["id"])
        with self.assertRaisesRegex(wire.TransportError, "snapshot_rollback"):
            stale.state("agenda", _op(title="Must not be written", date="2034-04-02"))
        _backup(clean, self.pc_path)
        self.assertEqual(self._node("pc").state()["agenda"], [])


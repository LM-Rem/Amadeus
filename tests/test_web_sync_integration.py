"""W5–W6 black-box acceptance: real Web CLI pairs and synthetic SQLite only."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import json
import os
from pathlib import Path
import queue
import re
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request

from tests.test_web_integration import Client, ROOT, op


@contextmanager
def node_cli(db, mode, password, token, *, port=0, peer=None):
    env = {**os.environ, "AMADEUS_WEB_PASSWORD": password, "AMADEUS_SYNC_TOKEN": token,
           "PYTHONDONTWRITEBYTECODE": "1"}
    args = [sys.executable, "-B", "-X", "utf8", "-m", "amadeus.web",
            "--db", str(db), "--port", str(port), "--node", mode]
    if peer:
        args.extend(("--peer", peer))
    with subprocess.Popen(args, env=env, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          stdin=subprocess.DEVNULL, encoding="utf-8", errors="replace",
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as child:
        ready = queue.Queue()

        def listen():
            for line in child.stdout:
                match = re.search(r"http://127\.0\.0\.1:([0-9]{1,5})/(?:\s|$)", line)
                if match:
                    ready.put(int(match[1]))
            ready.put(None)

        reader = threading.Thread(target=listen, daemon=True)
        reader.start()
        try:
            try:
                actual = ready.get(timeout=12)
            except queue.Empty as exc:
                raise AssertionError(f"{mode} CLI did not announce a bound address") from exc
            if not actual or not 1 <= actual <= 65535 or (port and actual != port):
                raise AssertionError(f"{mode} CLI failed to bind requested loopback address")
            yield f"http://127.0.0.1:{actual}"
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)
            reader.join(3)
            child.stdout.close()


class WebSyncIntegrationTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="amadeus-replica-qa-")))
        self.cloud_db, self.pc_db = root / "cloud.sqlite3", root / "pc.sqlite3"
        self.cloud_password, self.pc_password, self.node_token = (secrets.token_urlsafe(32) for _ in range(3))

    def login(self, origin, mode):
        client = Client(origin)
        session = client.login(self.pc_password if mode == "pc" else self.cloud_password, "合成验收")
        self.assertEqual(session["node"], mode)
        return client

    def wait_state(self, client, predicate, reason):
        deadline = time.monotonic() + 15
        while True:
            state = client.api("state")
            if predicate(state):
                return state
            if time.monotonic() >= deadline:
                self.fail(f"{reason}; last sync = {state.get('sync')!r}")
            time.sleep(.075)

    @staticmethod
    def synced(state):
        sync = state["sync"]
        return sync["status"] == "synced" and sync["pending"] == 0 and bool(sync["last_sync"])

    def caught_up(self, pc, cloud, condition):
        self.wait_state(pc, lambda x: self.synced(x) and condition(x), "PC did not confirm and converge")
        a = pc.api("state")
        b = self.wait_state(cloud, condition, "cloud did not converge")
        for field in ("agenda", "messages"):
            self.assertEqual(a[field], b[field])
        return a

    def pause(self, pc):
        pc.api("sync", {"action": "pause"})
        self.wait_state(pc, lambda x: x["sync"]["status"] == "paused", "PC did not pause transfer")

    def run_pair(self):
        cloud_url = self.enterContext(node_cli(self.cloud_db, "cloud", self.cloud_password, self.node_token))
        pc_url = self.enterContext(node_cli(self.pc_db, "pc", self.pc_password, self.node_token, peer=cloud_url))
        return self.login(pc_url, "pc"), self.login(cloud_url, "cloud")

    def test_pc_cold_start_with_unreachable_cloud_and_sends_after_restart(self):
        # Reserve a bound (not listening) IPv4 socket while PC writes and restarts.
        # No synthetic server runs until the pending data has survived a process stop.
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as unavailable:
            unavailable.bind(("127.0.0.1", 0))
            cloud_port = unavailable.getsockname()[1]
            peer = f"http://127.0.0.1:{cloud_port}"
            with node_cli(self.pc_db, "pc", self.pc_password, self.node_token, peer=peer) as pc_url:
                pc = self.login(pc_url, "pc")
                saved = pc.api("agenda", op(title="离线纸桥", date="2031-04-09"))["agenda"]
                self.wait_state(pc, lambda x: x["sync"]["status"] == "offline"
                                and x["sync"]["pending"] == 1 and not x["sync"]["last_sync"],
                                "offline save was incorrectly acknowledged")
            restarted_url = self.enterContext(node_cli(self.pc_db, "pc", self.pc_password, self.node_token, peer=peer))
            pc.origin = restarted_url
            pc.api("state", status=401)
            pc = self.login(restarted_url, "pc")
            self.wait_state(pc, lambda x: x["agenda"] == saved and x["sync"]["pending"] == 1
                            and x["sync"]["status"] == "offline", "restart did not retain offline upload")
        cloud_url = self.enterContext(node_cli(self.cloud_db, "cloud", self.cloud_password,
                                               self.node_token, port=cloud_port))
        cloud = self.login(cloud_url, "cloud")
        self.caught_up(pc, cloud, lambda x: x["agenda"] == saved)
        cloud_note = cloud.api("agenda", op(title="云端石桥", date="2031-04-10"))["agenda"]
        self.caught_up(pc, cloud, lambda x: x["agenda"] == cloud_note and len(x["agenda"]) == 2)

    def test_reversed_offline_edit_order_preserves_history_and_both_chats_once(self):
        pc, cloud = self.run_pair()
        initial = cloud.api("agenda", op(title="合成标本", date="2031-05-05"))["agenda"][0]
        object_id, label = initial["id"], initial["title"]
        self.caught_up(pc, cloud, lambda x: x["agenda"] == [initial])
        self.assertEqual(pc.api("history", {"id": object_id}, status=403, csrf=False), {"error": "invalid_csrf"})
        history_data = [("cloud", "2031-05-05")]

        for first, first_node, first_date, second, second_node, second_date in (
            (pc, "pc", "2031-05-06", cloud, "cloud", "2031-05-07"),
            (cloud, "cloud", "2031-05-08", pc, "pc", "2031-05-09"),
        ):
            with self.subTest(winner=second_node):
                self.pause(pc)
                self.assertEqual(first.api("agenda", op(id=object_id, title=label, date=first_date))["agenda"][0]["date"],
                                 first_date)
                # Separate actual saved times, independent of the dates written or the later upload order.
                time.sleep(.05)
                self.assertEqual(second.api("agenda", op(id=object_id, title=label, date=second_date))["agenda"][0]["date"],
                                 second_date)
                older = first.api("history", {"id": object_id})["history"][-1]["modified_ms"]
                newer = second.api("history", {"id": object_id})["history"][-1]["modified_ms"]
                self.assertLess(older, newer)
                history_data.extend(((first_node, first_date), (second_node, second_date)))
                self.assertGreater(pc.api("state")["sync"]["pending"], 0)
                pc.api("sync", {"action": "resume"})
                self.caught_up(pc, cloud, lambda x: x["agenda"] == [{**initial, "date": second_date}])
                for client in (pc, cloud):
                    history = client.api("history", {"id": object_id})["history"]
                    self.assertEqual([(e["node"], e["date"]) for e in history], history_data)
                    self.assertEqual([e["current"] for e in history], [False] * (len(history_data) - 1) + [True])

        self.pause(pc)
        both = [op(text="合成端口甲"), op(text="合成端口乙")]
        barrier = threading.Barrier(2, timeout=5)

        def simultaneous(client, entry):
            barrier.wait()
            return client.api("chat", entry)["messages"]

        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(simultaneous, client, entry) for client, entry in zip((pc, cloud), both)]
            each = [future.result(timeout=8) for future in futures]
        self.assertTrue(all(len(msg) == 2 for msg in each))
        self.assertEqual(pc.api("chat", both[0])["messages"], each[0])
        pc.api("sync", {"action": "resume"})
        result = self.caught_up(pc, cloud, lambda x: len(x["messages"]) == 4)
        self.assertEqual(len({m["id"] for m in result["messages"]}), 4)
        self.assertCountEqual([m["text"] for m in result["messages"] if m["role"] == "user"],
                              [event["text"] for event in both])
        self.assertEqual(cloud.api("chat", both[0])["messages"], result["messages"])

    def test_delete_on_either_node_hides_late_revisions_and_answer_sources(self):
        pc, cloud = self.run_pair()
        dates = ("2031-06-01", "2031-06-02")
        names = ("合成旧地图", "合成旧沙盘")
        creates = [op(title=name, date=date) for name, date in zip(names, dates)]
        cloud.api("agenda", creates[0])
        old_agenda = cloud.api("agenda", creates[1])["agenda"]
        entries = {entry["title"]: entry for entry in old_agenda}
        self.caught_up(pc, cloud, lambda x: len(x["agenda"]) == 2)
        chat = pc.api("chat", op(text="我的日程有哪些？"))
        self.assertTrue(all(n in chat["messages"][-1]["text"] for n in names))
        self.caught_up(pc, cloud, lambda x: len(x["messages"]) == 2)
        self.pause(pc)
        a, b = (entries[name]["id"] for name in names)
        cloud.api("delete", op(id=a))
        pc.api("delete", op(id=b))
        pc.api("agenda", op(id=a, title=names[0], date="2031-07-01"))
        cloud.api("agenda", op(id=b, title=names[1], date="2031-07-02"))
        pc.api("sync", {"action": "resume"})
        result = self.caught_up(pc, cloud, lambda x: x["agenda"] == [])
        answer = result["messages"][-1]["text"]
        self.assertNotEqual(answer, chat["messages"][-1]["text"])
        for stale in (*names, *dates, "2031-07-01", "2031-07-02"):
            self.assertNotIn(stale, answer)
        for client in (pc, cloud):
            for object_id in (a, b):
                self.assertEqual(client.api("history", {"id": object_id}), {"history": []})
            self.assertEqual(client.api("agenda", creates[0])["agenda"], [])

    @staticmethod
    def peer_call(client, path, *, token=None, payload=None, browser=False):
        headers = {}
        if token:
            headers["Authorization"] = "Bearer " + token
        if browser:
            headers["Origin"] = client.origin
        data = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(payload).encode()
        request = urllib.request.Request(client.origin + path, data=data, headers=headers)
        try:
            response = client.opener.open(request, timeout=5)
        except urllib.error.HTTPError as exc:
            response = exc
        with response:
            return response.status, json.load(response)

    def test_node_and_browser_credentials_are_separate_and_wrong_token_cannot_ack(self):
        cloud_url = self.enterContext(node_cli(self.cloud_db, "cloud", self.cloud_password, self.node_token))
        cloud = self.login(cloud_url, "cloud")
        with node_cli(self.pc_db, "pc", self.pc_password, secrets.token_urlsafe(32), peer=cloud_url) as url:
            pc = self.login(url, "pc")
            self.assertEqual(self.peer_call(cloud, "/_sync/exchange", token=self.cloud_password, payload={})[0], 401)
            anon = Client(cloud_url)
            anon.api("login", {"password": self.node_token, "device_name": "凭据边界"}, status=401)
            self.assertEqual(self.peer_call(anon, "/api/state", token=self.node_token)[0], 401)
            self.assertEqual(self.peer_call(cloud, "/_sync/exchange", token=self.node_token,
                                            payload={}, browser=True)[0], 403)
            self.assertEqual(self.peer_call(pc, "/_sync/exchange", token=self.node_token, payload={})[0], 404)
            cloud.api("sync", {"action": "pause"}, status=404)
            queued = pc.api("agenda", op(title="凭据故障演练", date="2031-08-09"))["agenda"]
            failed = self.wait_state(pc, lambda x: x["sync"]["status"] == "error"
                                     and x["sync"]["pending"] == 1, "wrong node token acknowledged an event")
            self.assertEqual(failed["sync"]["error"], "peer_denied")
            self.assertIsNone(failed["sync"]["last_sync"])
            self.assertEqual(cloud.api("state")["agenda"], [])
        recovered = self.enterContext(node_cli(self.pc_db, "pc", self.pc_password, self.node_token, peer=cloud_url))
        self.caught_up(self.login(recovered, "pc"), cloud, lambda x: x["agenda"] == queued)

    def test_stale_pc_snapshot_cannot_read_after_delete_and_trusted_snapshot_recovers(self):
        cloud_url = self.enterContext(node_cli(self.cloud_db, "cloud", self.cloud_password, self.node_token))
        cloud = self.login(cloud_url, "cloud")
        stale_copy = self.pc_db.with_name("stale-test-copy.sqlite3")
        latest_copy = self.pc_db.with_name("latest-test-copy.sqlite3")
        deleted_title = "将删除的合成旧试件"
        with node_cli(self.pc_db, "pc", self.pc_password, self.node_token, peer=cloud_url) as url:
            pc = self.login(url, "pc")
            old = cloud.api("agenda", op(title=deleted_title, date="2031-09-01"))["agenda"][0]
            self.caught_up(pc, cloud, lambda x: x["agenda"] == [old])
        # Snapshot only the stopped fixture's main DB; keep the durable guard.
        shutil.copyfile(self.pc_db, stale_copy)

        with node_cli(self.pc_db, "pc", self.pc_password, self.node_token, peer=cloud_url) as url:
            pc = self.login(url, "pc")
            cloud.api("delete", op(id=old["id"]))
            kept = cloud.api("agenda", op(title="保留的合成试件", date="2031-09-02"))["agenda"]
            self.caught_up(pc, cloud, lambda x: x["agenda"] == kept)
            self.assertEqual(pc.api("history", {"id": old["id"]}), {"history": []})
        shutil.copyfile(self.pc_db, latest_copy)
        guard = self.pc_db.with_name(self.pc_db.name + ".sync.sqlite3")
        self.assertTrue(guard.is_file())
        shutil.copyfile(stale_copy, self.pc_db)

        with node_cli(self.pc_db, "pc", self.pc_password, self.node_token, peer=cloud_url) as url:
            pc = self.login(url, "pc")
            for route, data in (
                ("state", None),
                ("history", {"id": old["id"]}),
                ("agenda", op(title="不应保存", date="2031-09-03")),
                ("sync", {"action": "now"}),
            ):
                with self.subTest(route=route):
                    self.assertEqual(pc.api(route, data, status=409), {"error": "snapshot_rollback"})
            self.assertEqual(cloud.api("state")["agenda"], kept)

        # The verified latest fixture matches the guard's identity and high water;
        # restarting it can resume normal operation without reopening deleted records.
        shutil.copyfile(latest_copy, self.pc_db)
        recovered = self.enterContext(node_cli(self.pc_db, "pc", self.pc_password, self.node_token, peer=cloud_url))
        pc = self.login(recovered, "pc")
        self.caught_up(pc, cloud, lambda x: x["agenda"] == kept)
        self.assertEqual(pc.api("history", {"id": old["id"]}), {"history": []})
        messages = pc.api("chat", op(text="我的日程有哪些？"))["messages"]
        self.assertIn(kept[0]["title"], messages[-1]["text"])
        self.assertNotIn(deleted_title, messages[-1]["text"])
        self.caught_up(pc, cloud, lambda x: x["messages"] == messages)

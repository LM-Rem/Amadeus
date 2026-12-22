"""Private peer acceptance: real loopback mTLS, real W6 stores, synthetic data only."""
from contextlib import closing, contextmanager
from http.client import RemoteDisconnected
from pathlib import Path
import socket
import ssl
from tempfile import TemporaryDirectory
import time
from unittest import TestCase, skipUnless

from amadeus import web_host_candidate, web_private_tls
from amadeus.web_private_pair import PrivatePair
from amadeus.web_transport import TransportError
from tests.test_web_integration import op
from tests.test_web_lan import _call, _OPENSSL
from tests.test_web_private_tls import make_test_pair
from tests.test_web_transport import _serve


IP = "127.0.0.1"
EXCHANGE = "/_private/replica/exchange"


@skipUnless(_OPENSSL, "requires local OpenSSL for disposable loopback roles")
class PrivatePairIntegrationTests(TestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        folder = Path(cls.enterClassContext(TemporaryDirectory(prefix="amadeus-private-pair-test-ca-")))
        cls.server_tls, cls.client_tls = make_test_pair(folder, _OPENSSL)
        # Separate browser-only fixture; the two listeners do not share identities or trust.
        browser = folder / "browser"
        browser.mkdir()
        cls.browser_tls, _ = make_test_pair(browser, _OPENSSL)

    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(prefix="amadeus-private-pair-data-")))
        self.cloud_db, self.pc_db = self.root / "cloud.sqlite3", self.root / "pc.sqlite3"

    def pc(self, port):
        return PrivatePair(self.pc_db, "pc", peer_port=port, tls=self.client_tls)

    @contextmanager
    def live_pair(self):
        cloud = PrivatePair(self.cloud_db, "cloud")
        with _serve(cloud.listener(port=0, tls=self.server_tls)) as endpoint:
            self.assertEqual(endpoint.server_address[0], IP)
            yield self.pc(endpoint.server_port), cloud, endpoint.server_port

    def settle(self, pc, cloud):
        for _ in range(8):  # A payload and the peer's durable receipt may take separate exchanges.
            pc.sync_once()
            a, b = pc.state(), cloud.state()
            if all(x["sync"]["status"] == "synced" and x["sync"]["pending"] == 0 for x in (a, b)):
                self.assertEqual((a["agenda"], a["messages"]), (b["agenda"], b["messages"]))
                return a
        self.fail(f"did not converge: pc={a['sync']!r}, cloud={b['sync']!r}")

    @staticmethod
    def cursors(pc, cloud):
        return [(n.store.head(), n.store.received()) for n in (pc, cloud)]

    def test_offline_both_write_restart_and_reconnect_without_duplicates(self):
        label = "双节点合成日程"
        with self.live_pair() as (pc, cloud, _):
            initial = cloud.state("agenda", op(title=label, date="2034-02-03"))["agenda"][0]
            self.assertEqual(self.settle(pc, cloud)["agenda"], [initial])
        item = initial["id"]
        chats = [op(text=text) for text in ("合成笔记甲", "合成笔记乙")]
        edits = [op(id=item, title=label, date=date) for date in ("2034-02-04", "2034-02-05")]
        # Endpoint explicitly absent: use a port reserved but not listening, with no race to a LAN address.
        cloud = PrivatePair(self.cloud_db, "cloud")
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as offline:
            offline.bind((IP, 0))
            pc = self.pc(offline.getsockname()[1])
            for node, edit, chat in zip((pc, cloud), edits, chats):
                node.state("agenda", edit)
                node.state("chat", chat)
                if node is pc:
                    time.sleep(.04)  # Order the actual save timestamps, not the transmission order.
            self.assertLess(pc.history(item)[-1]["modified_ms"], cloud.history(item)[-1]["modified_ms"])
            with self.assertRaises(TransportError):
                pc.sync_once()
            for node, edit in zip((pc, cloud), edits):
                self.assertEqual(node.state()["sync"]["pending"], 2)
                self.assertEqual(node.state()["agenda"][0]["date"], edit["date"])
        # Reopen both objects from disk, bind a fresh OS port, authenticate with the same pair.
        with self.live_pair() as (pc, cloud, _):
            merged = self.settle(pc, cloud)
            self.assertEqual(merged["agenda"], [{**initial, "date": edits[1]["date"]}])
            self.assertCountEqual([m["text"] for m in merged["messages"] if m["role"] == "user"],
                                  [chat["text"] for chat in chats])
            self.assertEqual(len(merged["messages"]), 4)
            self.assertEqual(len({m["id"] for m in merged["messages"]}), 4)
            self.assertEqual(pc.history(item), cloud.history(item))
            self.assertEqual([(e["node"], e["date"]) for e in pc.history(item)],
                             [("cloud", initial["date"]), ("pc", edits[0]["date"]), ("cloud", edits[1]["date"])])
            cursors = self.cursors(pc, cloud)
        with self.live_pair() as (pc, cloud, _):
            for node, chat in zip((pc, cloud), chats):
                node.state("chat", chat)  # Retry a previously accepted operation.
            for _ in range(2):
                self.assertEqual(self.settle(pc, cloud)["messages"], merged["messages"])
                self.assertEqual(self.cursors(pc, cloud), cursors)

    def test_delete_supersedes_offline_edits_from_either_direction_after_reopen(self):
        creates = [op(title=name, date="2034-03-01") for name in ("合成地图", "合成标本")]
        with self.live_pair() as (pc, cloud, _):
            for payload in creates:
                cloud.state("agenda", payload)
            rows = {row["title"]: row["id"] for row in self.settle(pc, cloud)["agenda"]}
        cloud = PrivatePair(self.cloud_db, "cloud")
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as offline:
            offline.bind((IP, 0))
            pc = self.pc(offline.getsockname()[1])
            for payload, deleting, editing in zip(creates, (pc, cloud), (cloud, pc)):
                item = rows[payload["title"]]
                deleting.state("delete", op(id=item))
                editing.state("agenda", op(id=item, title=payload["title"], date="2034-03-10"))
            self.assertEqual(len(pc.state()["agenda"]), 1)
            self.assertEqual(len(cloud.state()["agenda"]), 1)
        for _ in range(2):
            with self.live_pair() as (pc, cloud, _):
                self.assertEqual(self.settle(pc, cloud)["agenda"], [])
                for node in (pc, cloud):
                    for item in rows.values():
                        self.assertEqual(node.history(item), [])
                for payload in creates:
                    self.assertEqual(cloud.state("agenda", payload)["agenda"], [])

    def test_authenticated_browser_and_node_have_separate_listeners_and_rights(self):
        password = "fixture-private-pair-browser-only"
        s = self.browser_tls
        host = web_host_candidate.make_server(self.root / "browser.sqlite3", password, s["cert"], s["key"])
        browser_ctx = ssl.create_default_context(cafile=str(s["ca"]))
        with _serve(host), self.live_pair() as (pc, cloud, port):
            status, headers, data = _call(host.server_port, browser_ctx, "/api/login",
                                           {"password": password, "device_name": "合成浏览器"})
            self.assertEqual(status, 200)
            cookie = headers["Set-Cookie"].split(";", 1)[0]
            self.assertEqual(_call(host.server_port, browser_ctx, "/api/state", cookie=cookie)[0], 200)
            self.assertEqual(_call(host.server_port, browser_ctx, EXCHANGE, {}, cookie=cookie,
                                   csrf=data["csrf"])[0], 404)
            # Trust the node server correctly but offer no node cert: an ordinary browser cannot exchange.
            trust_node = ssl.create_default_context(cafile=str(self.server_tls["ca"]))
            with self.assertRaises((ssl.SSLError, RemoteDisconnected, ConnectionResetError, BrokenPipeError)):
                _call(port, trust_node, EXCHANGE, {}, cookie=cookie, csrf=data["csrf"])
            # A legitimate, mutually authenticated node still gets no interactive user login/state route.
            for method, route in (("GET", "/api/state"), ("POST", "/api/login")):
                with self.subTest(method=method, route=route), closing(
                        web_private_tls.connect(host=IP, port=port, **self.client_tls)) as conn:
                    conn.request(method, route, b"{}" if method == "POST" else None,
                                 {"Content-Type": "application/json"})
                    reply = conn.getresponse()
                    self.assertEqual(reply.status, 404)
                    reply.read()
            # On the browser port a certificate is not a user session either.
            browser_ctx.load_cert_chain(self.client_tls["cert"], self.client_tls["key"])
            self.assertEqual(_call(host.server_port, browser_ctx, "/api/state")[0], 401)
            self.assertEqual(self.settle(pc, cloud)["agenda"], [])

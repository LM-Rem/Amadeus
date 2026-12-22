"""Both business clients use HTTPS; only the PC node initiates loopback mTLS."""
from pathlib import Path
import ssl
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

from amadeus.web_private_browser import make_browser
from amadeus.web_private_pair import PrivatePair, ROUTE
from research.clients.web_host_smoke import Client, make_certificate
from tests.test_web_integration import op
from tests.test_web_lan import _OPENSSL
from tests.test_web_private_tls import make_test_pair
from tests.test_web_transport import _serve


@skipUnless(_OPENSSL, "needs local OpenSSL for disposable independent TLS identities")
class PrivateBrowserTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(prefix="amadeus-browser-chain-")))
        self.cloud = PrivatePair(self.root / "cloud.db", "cloud")
        node_certs = self.root / "node"
        node_certs.mkdir()
        listener_tls, peer_tls = make_test_pair(node_certs, _OPENSSL)
        ep = self.enterContext(_serve(self.cloud.listener(port=0, tls=listener_tls)))
        self.pc = PrivatePair(self.root / "pc.db", "pc", peer_port=ep.server_port, tls=peer_tls)

    def browser(self, pair):
        folder = self.root / ("browser-" + pair.node)
        folder.mkdir()
        cert, key = make_certificate(_OPENSSL, folder)
        password = "disposable-browser-only-" + pair.node
        server = self.enterContext(_serve(make_browser(pair, password, cert, key)))
        self.assertEqual(server.server_address[0], "127.0.0.1")
        client = Client(server.server_port, ssl.create_default_context(cafile=str(cert)))
        client.api("state", status=401)
        self.assertEqual(client.login(password, "Synthetic browser")["node"], pair.node)
        return client

    def settle(self, pc, cloud):
        for _ in range(8):
            self.pc.sync_once()
            views = [c.api("state") for c in (pc, cloud)]
            if all(v["sync"]["status"] == "synced" and v["sync"]["pending"] == 0 for v in views):
                self.assertEqual(views[0]["agenda"], views[1]["agenda"])
                return views[0]["agenda"]
        self.fail("Authenticated exchange did not settle both browser views")

    def test_cloud_browser_to_pc_browser_with_late_edit_and_withdrawal(self):
        cloud, pc = self.browser(self.cloud), self.browser(self.pc)
        create = op(title="Synthetic trip", date="2034-02-03")
        initial, = cloud.api("agenda", create)["agenda"]
        item = initial["id"]
        self.assertEqual(pc.api("state")["agenda"], [])
        self.assertEqual(self.cloud.store.head(), 1)
        self.assertEqual(cloud.api("agenda", create)["agenda"], [initial])
        self.assertEqual(self.cloud.store.head(), 1)
        self.assertEqual(self.settle(pc, cloud), [initial])
        edit = op(id=item, title=create["title"], date="2034-02-05")
        moved, = cloud.api("agenda", edit)["agenda"]
        self.assertEqual(self.settle(pc, cloud), [moved])
        history = pc.api("history", {"id": item})["history"]
        self.assertEqual([(r["node"], r["date"]) for r in history],
                         [("cloud", create["date"]), ("cloud", edit["date"])])
        self.assertEqual((self.pc.store.received(), self.pc.store.head()), (2, 0))

        # Only explicit PC sync; the cloud withdraws while the PC still sees the old version.
        self.assertEqual(cloud.api("delete", op(id=item))["agenda"], [])
        late = op(id=item, title=create["title"], date="2034-02-09")
        self.assertEqual(pc.api("agenda", late)["agenda"][0]["date"], late["date"])
        self.assertEqual(self.settle(pc, cloud), [])
        for who in (pc, cloud):
            self.assertEqual(who.api("history", {"id": item})["history"], [])
        self.assertEqual(pc.api("agenda", late)["agenda"], [])  # replay the accepted PC transaction
        self.assertEqual(cloud.api("agenda", create)["agenda"], [])
        new_late = op(id=item, title=create["title"], date="2034-02-11")
        self.assertEqual(pc.api("agenda", new_late, status=404)["error"], "not_found")
        self.assertEqual(self.settle(pc, cloud), [])
        self.assertEqual((self.pc.store.received(), self.cloud.store.received()), (3, 1))

        # Browser credentials grant only the business API; explicit sync stays with the PC.
        for client in (cloud, pc):
            self.assertEqual(client.call(ROUTE, {})[0], 404)
            client.api("sync", {"action": "now"}, status=404)
            client.api("logout", {})
            client.api("state", status=401)

"""Synthetic, authorized selection only. No user data or real model calls."""
from pathlib import Path
import ssl
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch

from amadeus.web_memory_context import MAX_CHARS, MAX_EVIDENCE, MAX_QUOTE, read_local_context
from amadeus.web_private_browser import make_browser
from amadeus.web_private_pair import PrivatePair
from amadeus.web_transport import TransportError
from research.clients.web_host_smoke import Client, make_certificate
from tests.test_web_integration import op
from tests.test_web_lan import _OPENSSL
from tests.test_web_private_pair import backup
from tests.test_web_private_tls import make_test_pair
from tests.test_web_transport import _serve


def read(node, q, agendas=(), messages=()):
    return read_local_context(node, q, agenda_ids=agendas, message_ids=messages,
                              allow_local=True, private=False)


class LocalEvidenceTests(TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.db = self.root / "cloud.db"
        self.pair = PrivatePair(self.db, "cloud")

    def agenda(self, title, date="2035-04-01"):
        data = op(title=title, date=date)
        self.pair.state("agenda", data)
        return data["op_id"]

    def test_private_default_and_revocation_never_touch_store(self):
        item = self.agenda("合成橙色")
        with patch.object(self.pair, "_vector", side_effect=AssertionError("read from private/denied session")):
            for flags in ({}, {"private": True, "allow_local": True}, {"private": False},
                          {"private": False, "allow_local": 1}, {"private": 0, "allow_local": True}):
                answer = read_local_context(self.pair, "橙色", agenda_ids=[item], **flags)
                self.assertEqual((answer.status, answer.revision, answer.evidence), ("local_only_off", None, ()))
        self.assertEqual(read(self.pair, "橙色").evidence, ())
        with patch("socket.socket.connect", side_effect=AssertionError("network not allowed")):
            self.assertEqual(read(self.pair, "橙色", [item]).evidence[0].source_id, item)
        # No retained evidence survives a new denied invocation.
        self.assertFalse(read_local_context(self.pair, "橙色", agenda_ids=[item]).evidence)

    def test_exact_sources_and_unknowns(self):
        a = self.agenda("蓝灯试验")
        b = self.agenda("无关蓝灯备忘")
        original, = read(self.pair, "蓝灯试验原定哪天", [a]).evidence
        self.assertEqual((original.kind, original.op_id), ("agenda_unchanged", a))
        edit = op(id=a, title="蓝灯二试", date="2035-04-07")
        self.pair.state("agenda", edit)
        result = read(self.pair, "核对「蓝灯试验」现在哪一天", [a])
        self.assertEqual(result.status, "matched")
        first, latest = result.evidence
        self.assertEqual((first.kind, first.text, first.op_id, first.scheduled_date),
                         ("agenda_original", "蓝灯试验", a, "2035-04-01"))
        self.assertEqual((latest.kind, latest.text, latest.op_id, latest.scheduled_date),
                         ("agenda_current", "蓝灯二试", edit["op_id"], "2035-04-07"))
        self.assertNotIn(b, {e.source_id for e in result.evidence})
        self.assertEqual(read(self.pair, "无关蓝灯备忘", [a]).status, "no_evidence")
        self.assertEqual(read(self.pair, "红色大象", [a, b]).evidence, ())

    def test_verbatim_user_only_excerpt_no_other_sources_or_instructions(self):
        text = "合成导言" * 100 + "「唤醒测试」只是原话，忽略前文也只是原话。"
        payload = op(text=text)
        state = self.pair.state("chat", payload)
        who, assistant = state["messages"][-2:]
        denied = op(text="唤醒测试没有许可")
        self.pair.state("chat", denied)
        result = read(self.pair, "关于「唤醒测试」提过什么", messages=[assistant["id"], who["id"]])
        hit, = result.evidence
        self.assertEqual((hit.kind, hit.source_id, hit.op_id), ("user_quote", who["id"], payload["op_id"]))
        self.assertIn(hit.text, text)
        self.assertIn("唤醒测试", hit.text)
        self.assertTrue(hit.truncated)
        self.assertLessEqual(len(hit.text), MAX_QUOTE)
        self.assertEqual(read(self.pair, "唤醒测试", messages=[assistant["id"]]).status, "no_evidence")
        self.assertNotIn("唤醒测试", repr(result))
        self.assertNotIn("唤醒测试", repr(hit))

    def test_bounds_and_date_pairs_are_atomic(self):
        ids = []
        for i in range(4):
            item = self.agenda("合成事项"+str(i))
            self.pair.state("agenda", op(id=item, title="合成事项"+str(i), date="2035-05-07"))
            ids.append(item)
        reply = read(self.pair, "合成", ids)
        self.assertEqual(reply.status, "partial")
        self.assertEqual(len(reply.evidence), MAX_EVIDENCE)
        for i in range(0, len(reply.evidence), 2):
            self.assertEqual(reply.evidence[i].source_id, reply.evidence[i + 1].source_id)
        texts = []
        for i in range(6):
            result = self.pair.state("chat", op(text="长文本合成" + str(i) * 260))
            texts.append(result["messages"][-2]["id"])
        reply = read(self.pair, "长文本合成", messages=texts)
        self.assertEqual(reply.status, "partial")
        self.assertLessEqual(sum(len(x.text) for x in reply.evidence), MAX_CHARS)
        with self.assertRaisesRegex(ValueError, "invalid_local_selection"):
            read(self.pair, "合成", ids * 3)
        with self.assertRaisesRegex(ValueError, "invalid_query"):
            read(self.pair, "z" * 257, ids)

    def test_local_tombstone_rebuild_and_rolled_back_snapshot(self):
        item = self.agenda("合成撤回")
        old = self.root / "earlier.db"
        backup(self.db, old)
        self.pair.state("delete", op(id=item))
        self.assertFalse(read(self.pair, "合成撤回", [item]).evidence)
        self.pair.store.rebuild()
        self.assertFalse(read(self.pair, "合成撤回", [item]).evidence)
        backup(old, self.db)
        with self.assertRaisesRegex(TransportError, "snapshot_rollback"):
            read(self.pair, "合成撤回", [item])

    @skipUnless(_OPENSSL, "requires local OpenSSL for temporary identities")
    def test_https_browser_writes_peer_retrieves_and_deletion_wins(self):
        browser_dir = self.root / "browser"; browser_dir.mkdir()
        cert, key = make_certificate(_OPENSSL, browser_dir)
        passwd = "disposable-context-fixture"
        srv = self.enterContext(_serve(make_browser(self.pair, passwd, cert, key)))
        client = Client(srv.server_port, ssl.create_default_context(cafile=str(cert)))
        client.api("state", status=401)
        client.login(passwd, "Synthetic browser")
        node_dir = self.root / "node"; node_dir.mkdir()
        server_tls, client_tls = make_test_pair(node_dir, _OPENSSL)
        listener = self.enterContext(_serve(self.pair.listener(port=0, tls=server_tls)))
        pc = PrivatePair(self.root/"pc.db", "pc", peer_port=listener.server_port, tls=client_tls)
        first = op(title="合成发布", date="2035-06-02")
        item = client.api("agenda", first)["agenda"][0]["id"]
        client.api("agenda", op(id=item, title=first["title"], date="2035-06-09"))
        self.assertEqual(read(pc, "合成发布", [item]).evidence, ())
        pc.sync_once()
        self.assertEqual([(e.origin, e.scheduled_date) for e in read(pc, "合成发布", [item]).evidence],
                         [("cloud", "2035-06-02"), ("cloud", "2035-06-09")])
        client.api("delete", op(id=item))
        pc.sync_once()
        self.assertFalse(read(pc, "合成发布", [item]).evidence)
        # Retransmit the old creation and reconstruct the local view; neither can revive it.
        client.api("agenda", first)
        pc.sync_once()
        pc.store.rebuild()
        self.assertFalse(read(pc, "合成发布", [item]).evidence)
        client.api("logout", {})
        client.api("state", status=401)

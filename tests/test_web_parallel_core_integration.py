"""#115 offline HTTPS integration for the actual Live Web handlers, not real user state."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import importlib.util
import ssl
import tempfile
import unittest
from uuid import uuid4

from amadeus import web_live_preview as preview
from research.clients.web_host_smoke import Client
from tests.test_web_transport import _serve


class ParallelCoreIntegration(unittest.TestCase):
    def test_motion_metadata_is_optional_and_strictly_allowlisted(self):
        import json
        from amadeus import web_daily_live as live
        from amadeus import web_live_context as context
        def raw(face, motion):
            return json.dumps({"model":"qwen-flash","choices":[{"finish_reason":"stop","message":{"role":"assistant","content":json.dumps({"ja":"はい。","zh":"是的。","face":face,"motion":motion})}}]}).encode()
        for face in context.VALID_FACES:
            self.assertEqual(live._decode_bilingual_payload(raw(face,"random3"), "qwen-flash", "fixture-secret", include_motion=True), ("はい。｜是的。", face, "random3"))
        for motion in context.VALID_MOTIONS:
            self.assertEqual(live._decode_bilingual_payload(raw("joy",motion),"qwen-flash","fixture-secret",include_motion=True)[2],motion)
        self.assertEqual(live._decode_bilingual_payload(raw("unknown", "shell_command"),"qwen-flash","fixture-secret",include_motion=True)[1:], ("neutral","none"))
        self.assertEqual(live._decode_bilingual_payload(raw("smile", "joy"),"qwen-flash","fixture-secret"), ("はい。｜是的。","smile"))

    def test_live_authenticated_proactive_and_memory(self):
        try:
            preview._find_openssl()
        except RuntimeError:
            self.skipTest("OpenSSL unavailable")
        with tempfile.TemporaryDirectory(prefix="amadeus-core115-") as tmp:
            root = Path(tmp)
            ca, cert, key = preview._make_ca_and_leaf(root)
            now = datetime.now(timezone(timedelta(hours=8))).replace(hour=12, minute=0, second=0, microsecond=0)
            day = (now.date() + timedelta(days=1)).isoformat()
            original = (now.date() + timedelta(days=2)).isoformat()
            password = "isolated-test-" + str(uuid4())
            with preview.open_preview(root / "state", password, cert, key,
                    proactive_now_fn=lambda: now, avatar_pack=root / "no-role.av86") as (srv, _):
                with _serve(srv):
                    trusted = ssl.create_default_context(cafile=str(ca))
                    c = Client(srv.server_port, trusted)
                    request = {"action": "next", "mode": "normal"}
                    c.api("live/proactive", request, status=401)
                    c.login(password, "Synthetic window A")
                    self.assertFalse(c.api("live/proactive", request)["enabled"])
                    csrf = c.csrf
                    c.csrf = "not-the-session-token"
                    c.api("live/proactive", {"action": "enable", "mode": "normal"}, status=403)
                    c.csrf = csrf
                    origin = c.origin
                    c.origin = "https://example.invalid"
                    c.api("live/proactive", {"action": "enable", "mode": "normal"}, status=403)
                    c.origin = origin
                    op = str(uuid4())
                    c.api("agenda", {"op_id": op, "title": "合成纸桥测试", "date": original})
                    item = c.api("state")["agenda"][0]
                    c.api("agenda", {"op_id": str(uuid4()), "id": item["id"], "title": "合成纸桥测试", "date": day})
                    memory = c.api("live/memory/query", {"query": "合成纸桥"})
                    self.assertEqual([v["date"] for v in memory["agenda"][0]["timeline"]], [original, day])
                    self.assertIn("next_cursor", memory)
                    self.assertTrue(c.api("live/proactive", {"action": "enable", "mode": "normal"})["enabled"])
                    card = c.api("live/proactive", request)["card"]
                    self.assertEqual(card["title"], "合成纸桥测试")
                    self.assertEqual(c.api("live/proactive", request)["card"]["token"], card["token"])
                    other = Client(srv.server_port, trusted)
                    other.login(password, "Synthetic window B")
                    other.api("live/proactive", {"action": "enable", "mode": "normal"})
                    self.assertIsNone(other.api("live/proactive", request)["card"])
                    c.api("live/proactive", {"action": "pause", "mode": "normal", "card": card["token"]})
                    entries = c.api("live/proactive", {"action": "paused", "mode": "normal"})["entries"]
                    self.assertEqual(len(entries), 1)
                    c.api("live/proactive", {"action": "resume", "mode": "normal", "id": entries[0]["id"], "op_id": entries[0]["op_id"]})
                    c.api("live/private/new", {"op_id": str(uuid4()), "text": "隔离测试私密输入", "confirm_current_text": True})
                    self.assertFalse(c.api("live/proactive", request)["enabled"])
                    private = c.api("live/proactive", {"action": "diary", "mode": "private"})
                    self.assertEqual((private["entries"], private["card"]), ([], None))
                    c.api("live/private/stop", {"clear": True})
                    c.api("delete", {"op_id": str(uuid4()), "id": item["id"]})
                    self.assertEqual(c.api("live/memory/query", {"query": "合成纸桥"})["agenda"], [])
                    other.api("revoke", {"id": c.device})
                    c.api("live/proactive", request, status=401)

    def test_ip_edge_exposes_only_authenticated_proactive_route_not_replication(self):
        path = Path(__file__).resolve().parents[1] / "deploy/https-edge/ip_edge.py"
        spec = importlib.util.spec_from_file_location("amadeus_edge115", path)
        edge = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(edge)
        self.assertIn("/api/live/proactive", edge.POST)
        self.assertNotIn("/api/live/proactive", edge.GET)
        for route in (*edge.GET, *edge.POST):
            self.assertFalse(route.startswith("/api/sync"))


if __name__ == "__main__":
    unittest.main()

"""W1 contract over real loopback HTTP and CLI processes; synthetic SQLite only."""
from contextlib import contextmanager
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import queue
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
import uuid


ROOT = Path(__file__).resolve().parents[1]


@contextmanager
def cli(db, password):
    """Wait for the owned process's published ephemeral port, not a reserved port."""
    env = {**os.environ, "AMADEUS_WEB_PASSWORD": password, "PYTHONDONTWRITEBYTECODE": "1"}
    with subprocess.Popen(
        [sys.executable, "-B", "-X", "utf8", "-m", "amadeus.web", "--db", str(db), "--port", "0"],
        cwd=ROOT, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
        encoding="utf-8", errors="replace", creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    ) as child:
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
                port = ready.get(timeout=12)
            except queue.Empty as err:
                raise AssertionError("W1 CLI did not announce its bound address in time") from err
            if not port or not 1 <= port <= 65535:
                raise AssertionError("W1 CLI exited before readiness")
            yield f"http://127.0.0.1:{port}"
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


class Client:
    """Independent cookie jar like a separate browser profile; no system proxy or network redirects."""
    class NoRedirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, *args):
            return None

    def __init__(self, origin):
        self.origin = origin
        self.csrf = None
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), self.NoRedirect(),
                                                  urllib.request.HTTPCookieProcessor(CookieJar()))

    def get_bytes(self, path, payload=None, *, csrf=True):
        headers = {}
        body = None
        if payload is not None:
            body = json.dumps(payload, ensure_ascii=False).encode()
            headers = {"Content-Type": "application/json", "Origin": self.origin}
            if csrf and self.csrf:
                headers["X-CSRF-Token"] = self.csrf
        req = urllib.request.Request(self.origin + path, data=body, headers=headers)
        try:
            response = self.opener.open(req, timeout=5)
        except urllib.error.HTTPError as err:
            response = err
        with response:
            return response.status, response.headers.get_content_type(), response.read()

    def api(self, action, payload=None, *, status=200, csrf=True):
        received, content_type, raw = self.get_bytes("/api/" + action, payload, csrf=csrf)
        if (received, content_type) != (status, "application/json"):
            raise AssertionError(f"/api/{action}: expected {status} JSON, got {received} {content_type}")
        data = json.loads(raw)
        if received != 200 and (set(data) != {"error"} or not re.fullmatch(r"[a-z][a-z0-9_]*", data["error"])):
            raise AssertionError(f"/api/{action}: expected an error code, not private state")
        return data

    def login(self, password, name):
        result = self.api("login", {"password": password, "device_name": name})
        self.csrf = result["csrf"]
        return result


def op(**payload):
    return {"op_id": str(uuid.uuid4()), **payload}


class WebIntegrationTests(unittest.TestCase):
    def test_cli_serves_the_browser_entry_and_its_assets(self):
        with tempfile.TemporaryDirectory() as tmp, cli(Path(tmp) / "synthetic.sqlite3", secrets.token_urlsafe()) as origin:
            visitor = Client(origin)
            for path, kinds in (("/", {"text/html"}), ("/app.js", {"application/javascript", "text/javascript"}),
                                ("/style.css", {"text/css"})):
                with self.subTest(path=path):
                    status, content_type, raw = visitor.get_bytes(path)
                    self.assertEqual(status, 200)
                    self.assertIn(content_type, kinds)
                    self.assertTrue(raw.strip())
                    if path == "/":
                        self.assertIn(b"/app.js", raw)
                        self.assertIn(b"/style.css", raw)

    def test_two_sessions_confirm_reschedule_refetch_then_revoke(self):
        password = secrets.token_urlsafe()
        with tempfile.TemporaryDirectory() as tmp, cli(Path(tmp) / "synthetic.sqlite3", password) as origin:
            a, b = Client(origin), Client(origin)
            for api in ("session", "state", "devices"):
                b.api(api, status=401)
            b.api("agenda", op(title="合成日程", date="2031-05-04"), status=401)
            aa = a.login(password, "合成桌面")
            bb = b.login(password, "合成平板")
            self.assertEqual(aa["node"], "local")
            self.assertNotEqual(aa["device_id"], bb["device_id"])
            self.assertNotEqual(aa["csrf"], bb["csrf"])
            self.assertEqual(a.api("session"), aa)
            devs = a.api("devices")["devices"]
            self.assertEqual({(d["id"], d["name"], d["current"]) for d in devs},
                             {(aa["device_id"], "合成桌面", True), (bb["device_id"], "合成平板", False)})

            empty = a.api("state")
            self.assertEqual((empty["agenda"], empty["messages"]), ([], []))
            entry = op(title="纸桥实验", date="2031-05-04")
            a.api("agenda", entry, status=403, csrf=False)
            self.assertEqual(b.api("state"), empty)
            created = a.api("agenda", entry)
            self.assertGreater(created["revision"], empty["revision"])
            self.assertEqual(len(created["agenda"]), 1)
            agenda_id = created["agenda"][0]["id"]
            self.assertEqual(created, b.api("state"))
            # A lost success receipt: same UUID replays across fresh HTTP connections.
            self.assertEqual(created, a.api("agenda", entry))
            a.api("agenda", {**entry, "date": "2031-06-01"}, status=409)
            self.assertEqual(created, b.api("state"))
            updated = b.api("agenda", op(id=agenda_id, title=entry["title"], date="2031-05-07"))
            self.assertGreater(updated["revision"], created["revision"])
            self.assertEqual(updated["agenda"], [{"id": agenda_id, "title": entry["title"], "date": "2031-05-07"}])
            self.assertEqual(a.api("state"), updated)
            with_chat = a.api("chat", op(text="我的日程有哪些？"))
            self.assertEqual([m["role"] for m in with_chat["messages"]], ["user", "assistant"])
            answer = with_chat["messages"][-1]["text"]
            self.assertTrue(answer.startswith("【离线模拟】"))
            self.assertIn(entry["title"], answer)
            self.assertIn("2031-05-07", answer)
            self.assertNotIn("2031-05-04", answer)
            self.assertEqual(b.api("state"), with_chat)
            deleted = b.api("delete", op(id=agenda_id))
            self.assertEqual(deleted["agenda"], [])
            self.assertEqual(deleted["messages"][-1]["id"], with_chat["messages"][-1]["id"])
            withdrawn = deleted["messages"][-1]["text"]
            self.assertNotIn(entry["title"], withdrawn)
            self.assertNotIn("2031-05-07", withdrawn)
            self.assertIn("撤回", withdrawn)
            self.assertEqual(a.api("state"), deleted)
            self.assertEqual(a.api("agenda", entry), deleted)  # An old retry must not recreate the item.
            a.api("revoke", {"id": bb["device_id"]})
            for action in ("session", "state", "devices"):
                b.api(action, status=401)
            b.api("chat", op(text="合成消息"), status=401)
            self.assertEqual(a.api("state"), deleted)
            self.assertEqual([d["id"] for d in a.api("devices")["devices"]], [aa["device_id"]])
            a.api("logout", {})
            a.api("state", status=401)

    def test_restart_persists_state_and_receipts_but_not_logins(self):
        password = secrets.token_urlsafe()
        with tempfile.TemporaryDirectory() as tmp:
            db = Path(tmp) / "synthetic.sqlite3"
            with cli(db, password) as first:
                old = Client(first)
                old_id = old.login(password, "合成客户端")["device_id"]
                entry = op(title="测量水温", date="2031-06-12")
                confirmed = old.api("agenda", entry)
                self.assertEqual(confirmed, old.api("state"))
            with cli(db, password) as second:
                old.origin = second  # Keep the earlier cookie jar; don't carry a live server object forward.
                old.api("state", status=401)
                old.api("delete", op(id=confirmed["agenda"][0]["id"]), status=401)
                new_id = old.login(password, "合成客户端")["device_id"]
                self.assertNotEqual(new_id, old_id)
                self.assertEqual([d["id"] for d in old.api("devices")["devices"]], [new_id])
                self.assertEqual(old.api("state"), confirmed)
                self.assertEqual(old.api("agenda", entry), confirmed)

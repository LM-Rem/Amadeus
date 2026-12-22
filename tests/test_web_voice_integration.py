"""Browser voice smoke against owned Windows/Linux loopback CLI processes; no audio I/O."""
import base64
from http.cookiejar import CookieJar
from contextlib import contextmanager
from io import BytesIO
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time
import unittest
from urllib.request import build_opener, HTTPSHandler, HTTPCookieProcessor, ProxyHandler
import wave

from tests.test_web_integration import Client, op
from tests.test_web_lan import _OPENSSL, _NO_WINDOW


_ROOT = Path(__file__).resolve().parents[1]
_KEY = "pair-secret-voice-only-fixture-73001"
_CLOUD_PASS = "cloud-voice-pass-solely-for-fixtures"
_PC_PASS = "independent-pc-voice-fixture-password"


@contextmanager
def _cli(db, *args, scheme="http", password=_CLOUD_PASS, fail_synthesis=False):
    env = {**os.environ, "AMADEUS_WEB_PASSWORD": _CLOUD_PASS, "AMADEUS_SYNC_TOKEN": _KEY,
           "AMADEUS_PC_PASSWORD": password, "PYTHONDONTWRITEBYTECODE": "1"}
    for name in ("SSLKEYLOGFILE", "SSL_CERT_FILE", "SSL_CERT_DIR", "OPENSSL_CONF"):
        env.pop(name, None)
    module = "amadeus.web_lan" if scheme == "https" else "amadeus.web"
    launch = ["-m", module]
    if fail_synthesis:
        # Replace just the synthetic audio renderer in this child; keep the real CLI,
        # HTTP server, auth, persistence and ticket error path in play.
        launch = ["-c", """
import runpy
from amadeus import web_voice

def fail_pcm(*args, **kwargs):
    raise RuntimeError("synthetic synthesis fault")

web_voice.MockVoiceBackend.synthesize = fail_pcm
runpy.run_module("amadeus.web", run_name="__main__")
"""]
    cmd = [sys.executable, "-B", "-X", "utf8", *launch, "--db", str(db), "--port", "0", *args]
    with subprocess.Popen(cmd, cwd=_ROOT, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.STDOUT, encoding="utf-8", errors="replace",
                          creationflags=_NO_WINDOW) as child:
        result = Queue(maxsize=1)
        reader = Thread(target=lambda: result.put(child.stdout.readline()), daemon=True)
        reader.start()
        try:
            try:
                line = result.get(timeout=12)
            except Empty:
                raise AssertionError(f"{module} did not announce a bound port") from None
            match = re.search(rf"{scheme}://127\.0\.0\.1:(\d{{1,5}})/(?=\s|$)", line)
            if not match:
                raise AssertionError(f"{module} failed startup: {line.strip()}")
            yield f"{scheme}://127.0.0.1:{match[1]}"
        finally:
            if child.poll() is None:
                child.terminate()
                try:
                    child.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    child.kill()
                    child.wait(timeout=5)
            reader.join(3)


def _until(call, predicate, *, timeout=10):
    deadline = time.monotonic() + timeout
    while True:
        value = call()
        if predicate(value):
            return value
        if time.monotonic() > deadline:
            raise AssertionError("fixture did not reach expected state: " + str(value)[:310])
        time.sleep(.025)


def _login(origin, label, password=_CLOUD_PASS, trusted_cert=None):
    client = Client(origin)
    if trusted_cert:
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.load_verify_locations(cafile=str(trusted_cert))
        client.opener = build_opener(ProxyHandler({}), client.NoRedirect(),
                                     HTTPCookieProcessor(CookieJar()), HTTPSHandler(context=context))
    client.login(password, label)
    return client


def _compute(client, prompt):
    _until(lambda: client.api("compute"), lambda state: "fixture-b" in state["models"])
    request = op(text=prompt, model="fixture-b")
    key = {"op_id": request["op_id"]}
    started = client.api("compute/start", request)
    if started["model"] != "fixture-b":
        raise AssertionError(started)
    result = _until(lambda: client.api("compute/status", key),
                    lambda job: job["status"] not in ("queued", "running"))
    if result["status"] != "done":
        raise AssertionError(result)
    snapshot = client.api("state")
    pair = snapshot["messages"][-2:]
    if len(pair) != 2 or pair[0]["text"] != prompt or pair[1]["role"] != "assistant":
        raise AssertionError(pair)
    return pair[1], snapshot


class WebVoiceIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory(prefix="amadeus-voice-cli-")))

    def _wav(self, part):
        self.assertEqual(part["status"], "ready")
        with wave.open(BytesIO(base64.b64decode(part["wav"], validate=True)), "rb") as audio:
            self.assertEqual(audio.getcomptype(), "NONE")
            self.assertEqual((audio.getnchannels(), audio.getsampwidth(), audio.getframerate()), (1, 2, 16000))
            self.assertGreater(audio.getnframes(), 0)
            self.assertTrue(any(audio.readframes(audio.getnframes())))

    def _bilingual(self, message):
        ja, zh = message["text"].split("｜")
        return [list(filter(None, s.split("。"))) for s in (ja, zh)]

    def _part(self, client, ticket, index):
        address = {"ticket": ticket, "index": index}
        return _until(lambda: client.api("voice/next", address), lambda part: part["status"] != "waiting")

    def test_cloud_voices_reply_from_pc_and_isolates_concurrent_playback(self):
        with _cli(self.root / "cloud.sqlite", "--node", "cloud", "--compute", "mock",
                  "--voice", "mock") as cloud_url:
            a, b = _login(cloud_url, "合成浏览器甲"), _login(cloud_url, "合成浏览器乙")
            self.assertEqual(a.api("compute")["models"], [])
            self.assertEqual(a.api("voice"), {"node": "cloud", "backend": "mock", "avatar": False, "handoff": True})
            with _cli(self.root / "pc.sqlite", "--node", "pc", "--peer", cloud_url, "--compute", "mock",
                      "--compute-bilingual") as pc_url:
                pc = _login(pc_url, "合成电脑浏览器")
                self.assertEqual(pc.api("voice"), {"node": "pc", "backend": "off", "avatar": False})
                reply, saved = _compute(a, "跨节点正文夹具")
                self.assertEqual(saved["messages"], b.api("state")["messages"])
                ja, zh = self._bilingual(reply)
                self.assertGreaterEqual(len(ja), 3)
                self.assertEqual(len(ja), len(zh))
                request = {"message_id": reply["id"]}
                turn = a.api("voice/start", request)
                ticket = turn["ticket"]
                self.assertEqual(turn["part_count"], len(ja))
                first = self._part(a, ticket, 0)
                a.api("voice/ack", {"ticket": ticket, "index": 0})
                # No full-answer pre-render: part 0 has already been fetched and confirmed
                # while the next independently synthesized mock segment is still pending.
                second = a.api("voice/next", {"ticket": ticket, "index": 1})
                self.assertEqual(second["status"], "waiting")
                self._wav(first)
                self.assertEqual((first["ja"], first["zh"]), (ja[0] + "。", zh[0] + "。"))
                self.assertEqual(b.api("voice/start", request, status=409), {"error": "voice_busy"})
                self.assertEqual(b.api("voice/next", {"ticket": ticket, "index": 1}, status=404),
                                 {"error": "voice_ticket_not_found"})
                fetched = self._part(a, ticket, 1)
                self._wav(fetched)
                self.assertEqual((fetched["ja"], fetched["zh"]), (ja[1] + "。", zh[1] + "。"))
                # Browser Esc uses precisely this endpoint. Actual key events are covered by Edge.
                self.assertEqual(a.api("voice/stop", {"ticket": ticket}), {"ok": True})
                other = b.api("voice/start", request)["ticket"]
                self.assertNotEqual(other, ticket)
                self._wav(self._part(b, other, 0))
                self.assertEqual(a.api("voice/next", {"ticket": ticket, "index": 2}, status=404),
                                 {"error": "voice_ticket_not_found"})
                b.api("voice/stop", {"ticket": other})
                self.assertEqual(a.api("state")["messages"], saved["messages"])

    def test_plain_text_voice_refusal_preserves_text_and_does_not_block_future_writes(self):
        with _cli(self.root / "local.sqlite", "--voice", "mock") as url:
            a, b = _login(url, "文本夹具甲"), _login(url, "文本夹具乙")
            a.api("chat", op(text="旧规则生成的普通文本，并非双语句组。"))
            saved = a.api("state")["messages"]
            self.assertEqual(len(saved), 2)
            self.assertNotIn("｜", saved[-1]["text"])
            problem = a.api("voice/start", {"message_id": saved[-1]["id"]}, status=400)
            self.assertEqual(problem, {"error": "invalid_voice_text"})
            self.assertEqual(b.api("state")["messages"], saved)
            new = b.api("agenda", op(title="语音不可用时仍可写", date="2038-04-06"))
            self.assertEqual(len(new["agenda"]), 1)
            self.assertEqual(new["messages"], saved)

    def test_valid_saved_reply_survives_synthesis_exception(self):
        with _cli(self.root / "failed-voice.sqlite", "--node", "pc", "--compute", "mock", "--voice", "mock",
                  fail_synthesis=True) as url:
            a, b = _login(url, "合成异常夹具甲"), _login(url, "合成异常夹具乙")
            reply, saved = _compute(a, "双语正文保存后模拟合成失败")
            ticket = a.api("voice/start", {"message_id": reply["id"]})["ticket"]
            deadline = time.monotonic() + 6
            while True:
                status, kind, raw = a.get_bytes("/api/voice/next", {"ticket": ticket, "index": 0})
                self.assertEqual(kind, "application/json")
                if status != 200:
                    self.assertEqual(status, 409)
                    self.assertEqual(json.loads(raw), {"error": "voice_failed"})
                    break
                self.assertEqual(json.loads(raw), {"status": "waiting"})
                self.assertLess(time.monotonic(), deadline)
                time.sleep(.025)
            self.assertEqual(b.api("state")["messages"], saved["messages"])
            new = b.api("agenda", op(title="异常后续写", date="2038-04-07"))
            self.assertEqual(len(new["agenda"]), 1)

    @unittest.skipUnless(_OPENSSL, "requires installed OpenSSL CLI for a disposable IP test certificate")
    def test_isolated_pc_https_voices_local_reply_without_cloud(self):
        cert, key = self.root / "fixture.pem", self.root / "fixture-key.pem"
        env = {k: v for k, v in os.environ.items()
               if k not in ("OPENSSL_CONF", "SSL_CERT_FILE", "SSL_CERT_DIR", "SSLKEYLOGFILE")}
        subprocess.run([_OPENSSL, "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=Amadeus loopback voice fixture", "-addext", "subjectAltName=IP:127.0.0.1",
                        "-out", str(cert), "-keyout", str(key)], env=env, check=True, timeout=15,
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                       creationflags=_NO_WINDOW)
        with _cli(self.root / "pc-https.sqlite", "--cert", str(cert), "--key", str(key), "--voice", "mock",
                  scheme="https", password=_PC_PASS) as url:
            a = _login(url, "HTTPS 电脑浏览器", password=_PC_PASS, trusted_cert=cert)
            self.assertEqual(a.api("voice"), {"node": "pc", "backend": "mock", "avatar": False})
            reply, snapshot = _compute(a, "电脑断云语音夹具")
            turn = a.api("voice/start", {"message_id": reply["id"]})
            self._wav(self._part(a, turn["ticket"], 0))
            a.api("voice/stop", {"ticket": turn["ticket"]})
            self.assertEqual(a.api("state")["messages"], snapshot["messages"])

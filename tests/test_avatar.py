import http.client
import json
from pathlib import Path
import unittest
from unittest.mock import MagicMock, patch
from hashlib import sha256
from types import SimpleNamespace
from threading import Event

from amadeus.playback import Speaker, split_utterance

from amadeus.avatar import AvatarHost, FIELDS, NEUTRAL, command, numeric_pose, verified
from amadeus.ollama_service import LocalOllama


class AvatarTests(unittest.TestCase):
    def setUp(self):
        self.host = AvatarHost({"index.html": b"local fixture"})
        self.addCleanup(self.host.close)
        self.prefix = "/" + self.host.token + "/"

    def request(self, suffix="index.html", *, prefix=None, headers=None, method="GET"):
        c = http.client.HTTPConnection("127.0.0.1", self.host.server.server_port, timeout=3)
        self.addCleanup(c.close)
        c.request(method, (self.prefix if prefix is None else prefix) + suffix, headers=headers or {})
        r = c.getresponse()
        return r.status, r.read(), dict(r.getheaders())

    def test_narrow_routes_and_browser_boundary(self):
        status, raw, headers = self.request()
        self.assertEqual((status, raw), (200,b"local fixture"))
        self.assertIn("connect-src 'self'", headers["Content-Security-Policy"])
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertIn("microphone=()", headers["Permissions-Policy"])
        for suffix, prefix, headers in (
            ("index.html", "/wrong/", {}), ("../index.html", None, {}),
            ("any-user-file.sqlite", None, {}), ("index.html", None, {"Host":"remote.invalid"}),
            ("pose.json", None, {"Origin":"https://example.test"}),
            ("pose.json", None, {"Sec-Fetch-Site":"same-site"}),
        ):
            self.assertEqual(self.request(suffix, prefix=prefix, headers=headers)[0], 404)
        self.assertEqual(self.request("pose.json", method="POST")[0], 501)

    def test_asset_verification_bounds_read_and_checks_exact_bytes(self):
        fixture=MagicMock()
        source=fixture.open.return_value.__enter__.return_value
        source.read.return_value=b"local role fixture"
        fixture.stat.return_value.st_size=17
        cap=15*1024*1024
        self.assertEqual(verified(fixture,sha256(source.read.return_value).hexdigest()),source.read.return_value)
        source.read.assert_called_once_with(cap+1)
        with self.assertRaises(ValueError):
            verified(fixture,"wrong local checksum")
        fixture.open.reset_mock()
        fixture.stat.return_value.st_size=cap+1
        with self.assertRaises(ValueError):
            verified(fixture,"not reached")
        fixture.open.assert_not_called()

    def test_pose_has_only_finite_numeric_fields(self):
        example = dict(zip(FIELDS, (2, .2, float("nan"), -5, .123456, 0)))
        pose = SimpleNamespace(**example, text="should not leave Tk")
        expected = [1, .2, 1, -1, .1235, 0]
        self.assertEqual(numeric_pose(pose), expected)
        self.assertEqual(json.loads(self.request("pose.json")[1]), list(NEUTRAL))
        self.host.update(pose)
        self.assertEqual(json.loads(self.request("pose.json")[1]), expected)
        self.host.reset()
        self.assertEqual(json.loads(self.request("pose.json")[1]), list(NEUTRAL))

    def test_launcher_and_private_profile(self):
        root = Path(__file__).resolve().parents[1]
        old = (root/"Amadeus-Gemma.cmd").read_text("ascii")
        new = (root/"Amadeus-Live2D.cmd").read_text("ascii")
        branch_header = 'if /i "%~1"=="/legacy" goto legacy\n'
        auto, legacy = new.split("\ngoto done\n:legacy\n")
        legacy, done = legacy.split("\n:done\n")
        baseline, old_done = old.split("\nif errorlevel 1 pause\n")
        prefix, command_template = baseline.split('cd /d "%~dp0" || exit /b 1\n')
        for chunk, selector in ((auto.split(branch_header)[1], "auto"), (legacy, "legacy")):
            self.assertEqual(chunk, command_template.replace("--model gemma4:12b-it-q4_K_M",
                             f"--model gemma4:12b-it-q4_K_M --live2d --voice F1 --avatar-model {selector}"))
        self.assertEqual(done, "if errorlevel 1 pause\n" + old_done)
        self.assertTrue(new.startswith(prefix + 'cd /d "%~dp0" || exit /b 1\n' + branch_header))
        args = command("browser.exe", "fixture/profile", self.host.url)
        self.assertIn("--user-data-dir=fixture/profile", args)
        self.assertIn("--disable-extensions", args)
        self.assertIn("--app="+self.host.url, args)

    def test_long_japanese_segments_preserve_order_and_stop_as_one_turn(self):
        text = ("ここは読み上げを試すための短い文です。" * 10 + "。") * 3
        parts = split_utterance(text)
        self.assertGreater(len(parts), 1)
        self.assertEqual("".join(parts), text)
        self.assertTrue(all(len(part) <= 240 for part in parts))
        self.assertFalse(split_utterance("あ" * 1201))
        started, release = Event(), Event()
        messages, receipts = [], []
        def generate(q):
            messages.append(q)
            return [0.1]
        def output(audio, rate, ticket):
            started.set()
            release.wait(2)
        voice = SimpleNamespace(generate=generate, rate=16000)
        old = Speaker(lambda *v:None, lambda:voice, output)
        try:
            self.assertFalse(old.submit(old.ticket,1,text))
        finally:
            old.close()
        speaker = Speaker(lambda *v:receipts.append(v), lambda:voice, output, segment=True)
        try:
            self.assertTrue(speaker.submit(speaker.ticket,1,text))
            self.assertTrue(started.wait(2))
            speaker.cancel()
            release.set()
        finally:
            speaker.close()
        self.assertEqual(messages,[parts[0]])
        self.assertFalse(receipts)

    def test_warmup_reuses_engine_without_accessing_audio(self):
        silent, drained = Event(), Event()
        output, messages = [], []
        def generate(text):
            messages.append(text)
            if len(messages) == 1:
                silent.set()
            return [0.1]
        factory = SimpleNamespace(generate=generate, rate=16000)
        speaker = Speaker(lambda i,s: drained.set(), lambda:factory,
                          lambda raw, rate, stop:output.append((raw, rate)), warmup=True)
        try:
            self.assertTrue(silent.wait(2))
            self.assertFalse(output)
            self.assertTrue(speaker.submit(speaker.ticket,1,"これは試しの発言です。"))
            self.assertTrue(drained.wait(2))
            self.assertEqual(len(messages),2)
            self.assertEqual(output,[([0.1],16000)])
        finally:
            speaker.close()

    def test_local_ollama_keeps_existing_instance_and_disables_cloud_for_owned_process(self):
        with patch("amadeus.ollama_service.available", return_value=True), patch(
                "amadeus.ollama_service.subprocess.Popen") as run:
            service = LocalOllama()
            self.assertTrue(service.start())
            service.close()
            run.assert_not_called()
        with patch("amadeus.ollama_service.available", side_effect=[False,True]), patch(
                "amadeus.ollama_service.shutil.which", return_value="ollama.exe"), patch(
                "amadeus.ollama_service.subprocess.Popen") as run:
            service = LocalOllama()
            self.assertTrue(service.start())
            self.assertEqual(run.call_args.args[0], ["ollama.exe","serve"])
            env = run.call_args.kwargs["env"]
            self.assertEqual(env["OLLAMA_NO_CLOUD"], "1")
            self.assertEqual(env["OLLAMA_HOST"], "127.0.0.1:11434")

"""Offline fixtures only: no credential read, provider transport or deployed service."""
import contextlib
import io
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from amadeus import web_cloud_budget as budget
from amadeus.web_dashscope_text import DashScopeTextBackend
from amadeus.web_dashscope_tts import DashScopeTTSBackend
from tests.test_web_dashscope_tts import Conn, Reply
from tools import dashscope_first_probe as p


KEY = "fixture-69-private"
REPLY = "初めまして。"
RUNTIME = (DashScopeTextBackend, DashScopeTTSBackend, budget)
ROOT = Path(__file__).resolve().parents[1]


class FirstProbe(unittest.TestCase):
    def setUp(self):
        self.dns = self.enterContext(patch("socket.getaddrinfo", side_effect=AssertionError("offline")))
        self.addCleanup(self.dns.assert_not_called)
        self.folder = Path(self.enterContext(TemporaryDirectory())).resolve()
        self.folder.chmod(0o700)
        if os.name != "posix":
            # Live mode is Linux only. Exercise its file-race guard (not POSIX mode/uid) on Windows.
            def state(folder):
                if os.path.lexists(folder / p.LEDGER):
                    raise FileExistsError
            self.enterContext(patch.object(p, "check_state", state))
        self.read = Mock(return_value=KEY)
        self.out = io.StringIO()

    def run_probe(self, text_ok=True, tts_ok=True, label="ws-synthetic"):
        content = json.dumps({"ja": REPLY, "zh": "初次见面。"})
        raw = json.dumps({"model":p.TEXT, "choices":[{"finish_reason":"stop", "message":{
            "role":"assistant", "content":content}}]}).encode()
        self.text = Mock(return_value=raw) if text_ok else Mock(side_effect=ValueError(KEY))
        self.conn = Conn(Reply() if tts_ok else Reply(b"remote error " + KEY.encode(), status=403))
        self.out = io.StringIO()
        with patch("amadeus.web_cloud_text._https_post", self.text), patch(
                "amadeus.web_cloud_tts.http.client.HTTPSConnection", return_value=self.conn) as self.dial:
            with contextlib.redirect_stdout(self.out):
                rc = p.run_once(RUNTIME, label, self.folder, self.read)
        s = self.out.getvalue()
        for secret in [KEY, REPLY, p.SAY, p.ASK, label]:
            self.assertNotIn(secret, s)
        return rc, [json.loads(line) for line in s.splitlines()]

    def test_exact_route_two_independent_singletons_no_files_except_ledger(self):
        rc, rows = self.run_probe()
        self.assertEqual(rc, 0)
        self.assertEqual([r["status"] for r in rows], ["text_ok","tts_ok"])
        self.assertEqual(set(rows[0]), {"status","elapsedMs"})
        self.assertEqual(set(rows[1]), {"status","elapsedMs","pcmFrames"})
        self.assertEqual(rows[1]["pcmFrames"], 80)
        args = self.text.call_args.args
        host = "ws-synthetic.cn-beijing.maas.aliyuncs.com"
        self.assertEqual(args[:2], (host,"/compatible-mode/v1/chat/completions"))
        body = json.loads(args[2])
        self.assertEqual((body["model"],body["max_tokens"],body["n"]),(p.TEXT,80,1))
        self.assertFalse(body["enable_thinking"] or body["enable_search"])
        self.assertEqual(len(body["messages"]),2)
        self.assertEqual(body["messages"][1],{"role":"user","content":p.ASK})
        self.assertEqual(self.dial.call_args.args[:2],(host,443))
        method, path, body, _headers = self.conn.posts[0]
        self.assertEqual((method,path),("POST","/api/v1/services/aigc/multimodal-generation/generation"))
        self.assertEqual(body,{"model":p.TTS,"input":{"voice":"Maia","text":p.SAY,
                                                     "language_type":"Japanese"}})
        self.assertNotIn(REPLY, str(body)); self.assertEqual(len(self.conn.posts),1)
        self.assertEqual(self.text.call_count,1)
        self.assertEqual([x.name for x in self.folder.iterdir()], [p.LEDGER])
        ledger = self.folder / p.LEDGER
        self.assertEqual(budget.RequestBudget(ledger).usage()["remaining"],0)
        for word in (KEY, REPLY, p.ASK, p.SAY):
            self.assertNotIn(word.encode(),ledger.read_bytes())
        self.assertEqual(self.run_probe(), (1,[{"status":"already_used"}]))
        self.assertEqual(self.read.call_count,1); self.text.assert_not_called(); self.dial.assert_not_called()

    def test_text_failure_stops_before_tts_and_no_refund_or_relaunch(self):
        rc, rows = self.run_probe(text_ok=False)
        self.assertEqual((rc,[r["status"] for r in rows]), (1,["text_failed"]))
        self.dial.assert_not_called(); self.assertEqual(self.text.call_count,1)
        counts = budget.RequestBudget(self.folder/p.LEDGER).usage()
        self.assertEqual((counts["day_text"],counts["day_tts"]),(1,0))
        self.assertEqual(self.run_probe(),(1,[{"status":"already_used"}]))

    def test_tts_failure_does_not_retry_or_get_audio_url(self):
        rc, rows = self.run_probe(tts_ok=False)
        self.assertEqual((rc,[r["status"] for r in rows]), (1,["text_ok","tts_failed"]))
        self.assertEqual((self.dial.call_count,len(self.conn.posts)),(1,1))
        self.assertEqual(budget.RequestBudget(self.folder/p.LEDGER).usage()["remaining"],0)
        self.assertEqual(self.run_probe(),(1,[{"status":"already_used"}]))

    def test_bad_workspace_credential_interruption_stale_ledger_no_contact(self):
        for bad in ("demo","ws-ok.evil","ws-ok/x","llm-z:443","-x","ws-"+"x"*62):
            self.assertEqual(self.run_probe(label=bad), (1,[{"status":"setup_refused"}]))
            self.read.assert_not_called()
        self.read.side_effect = EOFError()
        self.assertEqual(self.run_probe(),(1,[{"status":"stopped"}]))
        self.text.assert_not_called(); self.dial.assert_not_called()
        self.assertEqual(list(self.folder.iterdir()), [])
        (self.folder/p.LEDGER).touch()
        self.assertEqual(self.run_probe(),(1,[{"status":"already_used"}]))
        self.assertEqual(self.read.call_count,1)

    def test_cli_defaults_and_bad_args_do_not_disclose_values(self):
        script = str(ROOT/"tools"/"dashscope_first_probe.py")
        def cli(*args):
            return subprocess.run([sys.executable,"-I","-S","-B",script,*args],
                                  capture_output=True, text=True, timeout=15)
        dry = cli()
        self.assertEqual((dry.returncode,json.loads(dry.stdout),dry.stderr),
                         (0,{"status":"dry_run","requestsSent":0},""))
        for args in [("--api-key",KEY),("--run-once",),("--workspace","ws-ok"),
                     ("--run-once","--workspace","ws-a.invalid")]:
            r = cli(*args)
            self.assertEqual(r.returncode,2); self.assertNotIn(KEY,r.stderr+r.stdout)
            self.assertEqual(json.loads(r.stderr),{"status":"invalid_arguments"})

    @unittest.skipUnless(sys.platform.startswith("linux"),"real Linux permission and terminal rules")
    def test_unprotected_state_and_piped_key_never_admitted(self):
        self.folder.chmod(0o755)
        self.assertEqual(self.run_probe(),(1,[{"status":"setup_refused"}]))
        self.read.assert_not_called(); self.assertEqual(list(self.folder.iterdir()),[])
        with patch.object(sys.stdin,"isatty",return_value=False), patch("getpass.getpass") as read:
            with self.assertRaises(ValueError):
                p.private_tty()
            read.assert_not_called()

    def test_pinned_archive_import_and_digest_refusal_before_import(self):
        # Ignored production ZIP is optional in a clean checkout, not replaced with freshly built code.
        bundle = ROOT/"build"/"web-unified-candidate"/p.SHA[:16]/p.BUNDLE.name
        if not bundle.is_file():
            self.skipTest("the separately built pinned ECS60 zip is absent")
        source = """
import runpy, pathlib, sys, socket
def deny(*_args,**_kwargs): raise AssertionError('network is not an offline preflight')
socket.getaddrinfo=deny; socket.socket.connect=deny
g=runpy.run_path(sys.argv[1]); path=pathlib.Path(sys.argv[2])
try: g['frozen'](path.with_name('missing-69.zip'))
except ValueError: pass
else: raise AssertionError
m=g['frozen'](path); assert len(m)==3
for module in list(sys.modules):
    if module.startswith('amadeus.'): assert str(path) in sys.modules[module].__file__
print('frozen_ok')
"""
        res = subprocess.run([sys.executable,"-I","-S","-B","-c",source,str(ROOT/"tools"/
                              "dashscope_first_probe.py"),str(bundle)],capture_output=True,text=True,timeout=20)
        self.assertEqual((res.returncode,res.stdout.strip(),res.stderr),(0,"frozen_ok",""))

    @unittest.skipUnless(sys.platform.startswith("linux"), "Linux live entry with off-network wires")
    def test_complete_frozen_cli_on_linux_with_only_synthetic_transports(self):
        bundle = ROOT/"build"/"web-unified-candidate"/p.SHA[:16]/p.BUNDLE.name
        if not bundle.is_file():
            self.skipTest("the separately built pinned ECS60 zip is absent")
        source = """
import sys, pathlib, runpy, socket, io, json, os
from unittest.mock import patch
from contextlib import ExitStack
def deny(*args,**kwargs): raise AssertionError('network forbidden')
socket.getaddrinfo=deny; socket.socket.connect=deny
entry=runpy.run_path(sys.argv[1])['main']; g=entry.__globals__
g['BUNDLE']=pathlib.Path(sys.argv[2]); g['STATE']=pathlib.Path(sys.argv[3])
g['private_tty']=lambda: 'synthetic-only-not-valid'
old=g['frozen']; stack=ExitStack()
def fake_transport(*args):
    return json.dumps({'model':'qwen-flash','choices':[{'finish_reason':'stop',
        'message':{'role':'assistant','content':'{"ja":"こんにちは。","zh":"你好。"}'}}]}).encode()
class Response(io.BytesIO):
    status=200
    def __init__(self):
        super().__init__(b'data:{"output":{"finish_reason":null,"audio":{"data":"AQACAA=="}}}\\n\\n'
            b'data:{"output":{"finish_reason":"stop","audio":{"data":""}}}\\n\\n')
    def getheader(self,k,d=None): return 'text/event-stream' if k=='Content-Type' else d
class Conn:
    def __init__(self,*args,**kw): self.sock=self
    def set_debuglevel(self,*args): pass
    def connect(self): pass
    def request(self,*args,**kw): pass
    def getresponse(self): return Response()
    def close(self): pass
def frozen(path):
    result=old(path)
    stack.enter_context(patch('amadeus.web_cloud_text._https_post',side_effect=fake_transport))
    stack.enter_context(patch('amadeus.web_cloud_tts.http.client.HTTPSConnection',Conn))
    return result
g['frozen']=frozen
with stack: raise SystemExit(entry(['--run-once','--workspace','ws-synthetic']))
"""
        res=subprocess.run([sys.executable,"-I","-S","-B","-c",source,str(ROOT/"tools"/
                           "dashscope_first_probe.py"),str(bundle),str(self.folder)],
                           capture_output=True,text=True,timeout=20)
        self.assertEqual((res.returncode,res.stderr),(0,""))
        rows=[json.loads(line) for line in res.stdout.splitlines()]
        self.assertEqual([r["status"] for r in rows],["text_ok","tts_ok"])
        self.assertEqual(rows[1]["pcmFrames"],2)


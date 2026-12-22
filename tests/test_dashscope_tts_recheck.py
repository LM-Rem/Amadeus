"""Offline first-party test: exercise the operator entry with a sealed ZIP and fake SSE only."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import zipfile

from tools import build_dashscope_tts_recheck as build, dashscope_tts_recheck as probe

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT/"build"/"web-unified-candidate"/probe.BASE_SHA[:16]/probe.BASE.name
DRIVER = r"""
import io, json, pathlib, runpy, socket, sys
from contextlib import ExitStack
from unittest.mock import patch
from threading import Event
def deny(*args,**kw): raise AssertionError("no network")
socket.getaddrinfo=deny; socket.socket.connect=deny
file, base, state, case = sys.argv[1:]
old69 = pathlib.Path(state)/'untouched69'
old69.write_text('before')
sys.argv = [file]
main=runpy.run_path(file)['main']; g=main.__globals__
g['BASE']=pathlib.Path(base); g['STATE']=pathlib.Path(state)
g['secret']=lambda:'synthetic-secret-never-live'
calls=[]
class Response(io.BytesIO):
    status=200
    def __init__(self):
        raw=(b'status:200\nevent:result\ndata:{"output":{"audio":{"data":"AQACAA=="}}}\n\n'
             b':HTTP_STATUS/200\nevent:result\ndata:{"output":{"finish_reason":"stop","audio":{}}}')
        if case=='missing_stop': raw=raw.split(b':HTTP_STATUS')[0]
        if case in ('denied','tainted'):
            self.status=403
            code='AccessDenied' if case=='denied' else 'synthetic-secret-never-live'
            raw=json.dumps({'code':code,'message':'synthetic-secret-never-live',
                'request_id':'sensitive-id','url':'https://must-not-fetch.invalid/x'}).encode()
        super().__init__(raw); self.length=len(raw)
    def getheader(self,k,d=None):
        if k=='Content-Type': return 'application/json' if self.status!=200 else 'text/event-stream'
        if k=='Content-Length': return str(self.length)
        return d
class Conn:
    def __init__(self,host,port,**kw):
        assert (host,port)==('ws-synthetic.cn-beijing.maas.aliyuncs.com',443)
        self.sock=self
    def set_debuglevel(self,level): assert level==0
    def connect(self): pass
    def request(self,method,path,body,headers):
        assert method=='POST' and path=='/api/v1/services/aigc/multimodal-generation/generation'
        assert json.loads(body)=={'model':'qwen3-tts-flash','input':{
            'voice':'Maia','text':'こんにちは。','language_type':'Japanese'}}
        calls.append('tts')
    def getresponse(self): return Response()
    def close(self): pass
old=g['load_runtime']; cached=[]
with ExitStack() as stack:
    def loader(base,pyz):
        if cached: return cached[0]
        pair=old(base,pyz); cached.append(pair)
        assert all(sys.modules[k].__spec__.origin=='sealed-tts72' for k in g['PINS'])
        assert str(base) in sys.modules['amadeus.web_cloud_budget'].__file__
        stack.enter_context(patch('amadeus.web_cloud_tts.http.client.HTTPSConnection',Conn))
        stack.enter_context(patch('amadeus.web_cloud_text._https_post',side_effect=deny))
        return pair
    g['load_runtime']=loader
    if case=='check': raise SystemExit(main(['--check-runtime']))
    args=['--run-tts-once','--workspace','ws-synthetic']
    if not sys.platform.startswith('linux'):
        # Production entry is Linux-only; use verified pair to test Windows fixture transport.
        result=g['once'](loader(g['BASE'],pathlib.Path(file)),'ws-synthetic',g['STATE'],g['secret'])
    else: result=main(args)
    if case=='ok': assert result==0
    else: assert result==1
    assert calls==['tts']
    l=cached[0][1].RequestBudget(pathlib.Path(state)/g['LEDGER']).usage()
    assert l['day_tts']==1 and l['day_text']==0 and l['remaining']==0
    assert old69.read_text()=='before'
    if sys.platform.startswith('linux'): assert main(args)==1
    assert calls==['tts']
"""


class TTSOnlyRecheck(unittest.TestCase):
    def setUp(self):
        self.folder=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.folder.chmod(0o700)
        self.art=self.folder/build.NAME
        self.art.write_bytes(build.build_bytes())
        self.state=self.folder/"state"; self.state.mkdir(mode=0o700)

    def cli(self,*args):
        r=subprocess.run([sys.executable,"-I","-S","-B",str(self.art),*args],capture_output=True,
                         text=True,timeout=12)
        return r.returncode,r.stdout,r.stderr

    def test_reproducible_source_pins_and_artifact_members(self):
        self.assertEqual(build.build_bytes(),self.art.read_bytes())
        with zipfile.ZipFile(self.art) as z:
            self.assertEqual(set(z.namelist()),{"__main__.py",*(probe.entry_name(k) for k in probe.PINS)})
            for k,h in probe.PINS.items():
                self.assertEqual(hashlib.sha256(z.read(probe.entry_name(k))).hexdigest(),h)
        self.assertEqual(set(probe.PINS),{"amadeus.web_cloud_tts","amadeus.web_dashscope_tts"})

    def test_default_actual_pyz_is_offline_and_rejects_key_or_duplicate_modes(self):
        rc,out,err=self.cli()
        self.assertEqual((rc,json.loads(out),err),(0,{"status":"dry_run","requestsSent":0},""))
        for args in [("--api-key","unprintable-fixture-key"),("--workspace","ws-nolive"),
                     ("--run-tts-once",),("--run-tts-once","--check-runtime","--workspace","ws-test"),
                     ("--run-tts-once","--workspace","ws-a.invalid")]:
            rc,out,err=self.cli(*args)
            self.assertEqual((rc,out,json.loads(err)),(2,"",{"status":"invalid_arguments"}))
            self.assertNotIn("fixture",err)

    def test_diagnostics_project_keys_only(self):
        class E(ValueError): pass
        e=E("never-print"); e.http_status=200; e.code="LOCAL_SSE_INCOMPLETE"
        self.assertEqual(probe.diagnostics(e),{"httpStatus":200,"code":"LOCAL_SSE_INCOMPLETE"})
        for bad in [False, None, "200", 700]:
            e.http_status=bad; e.code="Bearer-this-is-not-a-code"
            self.assertEqual(probe.diagnostics(e),{"httpStatus":None,"code":"LOCAL_UNKNOWN"})

    def run_case(self,case):
        if not BASE.is_file(): self.skipTest("pinned ECS60 ZIP has not been built")
        r=subprocess.run([sys.executable,"-I","-S","-B","-c",DRIVER,str(self.art),str(BASE),
                          str(self.state),case],capture_output=True,text=True,timeout=20)
        self.assertEqual((r.returncode,r.stderr),(0,""))
        for raw in ("synthetic-secret-never-live","sensitive-id","こんにちは","must-not-fetch"):
            self.assertNotIn(raw,r.stdout)
        return [json.loads(line) for line in r.stdout.splitlines()]

    @unittest.skipUnless(sys.platform.startswith("linux"),"ECS uses Linux TTY and POSIX directory modes")
    def test_frozen_cli_compatible_new_sdk_frames_then_denies_relaunch(self):
        rows=self.run_case("ok")
        self.assertEqual([r["status"] for r in rows],["tts_ok","already_used"])
        self.assertEqual((set(rows[0]),rows[0]["pcmFrames"]),({"status","pcmFrames","elapsedMs"},2))

    @unittest.skipUnless(sys.platform.startswith("linux"),"ECS uses Linux TTY and POSIX directory modes")
    def test_frozen_cli_truncated_refused_http200_diagnostic(self):
        a,b=self.run_case("missing_stop")
        self.assertEqual((a["status"],a["httpStatus"],a["code"],b["status"]),
                         ("tts_failed",200,"LOCAL_SSE_INCOMPLETE","already_used"))
        self.assertEqual(set(a),{"status","httpStatus","code","elapsedMs"})

    @unittest.skipUnless(sys.platform.startswith("linux"),"ECS uses Linux TTY and POSIX directory modes")
    def test_frozen_cli_403_whitelisted_only(self):
        a,_=self.run_case("denied")
        self.assertEqual((a["httpStatus"],a["code"]),(403,"AccessDenied"))

    @unittest.skipUnless(sys.platform.startswith("linux"),"ECS uses Linux TTY and POSIX directory modes")
    def test_frozen_cli_remote_freeform_discarded(self):
        a,_=self.run_case("tainted")
        self.assertEqual((a["httpStatus"],a["code"]),(403,"LOCAL_HTTP_ERROR"))

    @unittest.skipUnless(sys.platform.startswith("linux"),"ECS uses Linux TTY and POSIX directory modes")
    def test_check_runtime_no_credentials_network_or_ledger(self):
        self.assertEqual(self.run_case("check"),[{"status":"runtime_ok","requestsSent":0}])
        self.assertFalse((self.state/probe.LEDGER).exists())

    @unittest.skipUnless(sys.platform.startswith("linux"),"ECS uses Linux TTY and POSIX directory modes")
    def test_nonprivate_folder_or_stale_marker_refused_before_key(self):
        import contextlib
        import io
        from unittest.mock import Mock
        read=Mock(side_effect=AssertionError("no credentials"))
        for mode,stale,status in ((0o755,False,"setup_refused"),(0o700,True,"already_used")):
            self.state.chmod(mode)
            if stale: (self.state/probe.LEDGER).touch()
            out=io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(probe.once((), "ws-test", self.state, read),1)
            self.assertEqual(json.loads(out.getvalue()),{"status":status})
            read.assert_not_called()

    def test_offline_reject_unpinned_base_and_nonallowlisted_overlay(self):
        if not BASE.is_file(): self.skipTest("pinned ECS60 ZIP has not been built")
        script="""import pathlib,sys,runpy
deny=lambda *args,**kw: (_ for _ in ()).throw(AssertionError('no network'))
import socket
socket.socket.connect=deny; socket.getaddrinfo=deny
g=runpy.run_path(sys.argv[1])
try: g['load_runtime'](pathlib.Path(sys.argv[2]),pathlib.Path(sys.argv[3]))
except ValueError as exc: print(str(exc))
else: print('unexpected accepted')
"""
        def check(base, overlay):
            r=subprocess.run([sys.executable,"-I","-S","-B","-c",script,
                              str(ROOT/"tools"/"dashscope_tts_recheck.py"),str(base),str(overlay)],
                              text=True,capture_output=True,timeout=12)
            self.assertEqual((r.returncode,r.stderr),(0,""))
            return r.stdout.strip()
        self.assertEqual(check(self.folder/"wrong.zip",self.art),"wrong_base")
        with zipfile.ZipFile(self.art) as z:
            good={name:z.read(name) for name in z.namelist()}
        for edits,result in [({"amadeus/__init__.py":b"raise AssertionError"},"wrong_overlay_members"),
                             ({"sealed/web_cloud_tts.py":b"raise AssertionError"},"wrong_overlay_digest")]:
            trial=self.folder/"bad.zip"
            with zipfile.ZipFile(trial,"w") as z:
                for k,v in {**good,**edits}.items(): z.writestr(k,v)
            self.assertEqual(check(BASE,trial),result)

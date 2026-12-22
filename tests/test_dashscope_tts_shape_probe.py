"""Compare sealed TTS72 and TTS78 directly with synthetic, non-networked responses."""
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import zipfile

from tools import build_dashscope_tts_recheck as old, build_dashscope_tts_shape_probe as new
from tools import dashscope_tts_recheck as entry72

ROOT=old.ROOT
BASE=ROOT/"build"/"web-unified-candidate"/entry72.BASE_SHA[:16]/entry72.BASE.name
SHA72="3733eb7b39072e1756846c95cd8726cfcdbd0fbfedf57af25628fac2181775e0"

_DRIVER=r"""
import io,json,runpy,socket,sys
from pathlib import Path
from contextlib import ExitStack
from unittest.mock import patch
from threading import Event
def deny(*a,**k): raise AssertionError("offline: no DNS / socket / text request")
socket.getaddrinfo=deny; socket.socket.connect=deny
pyz,base,state,mode=sys.argv[1:]; sys.argv=[pyz]
main=runpy.run_path(pyz)['main']; g=main.__globals__
ver='72' if '72' in Path(pyz).name else '78'
assert g['STATE']==Path('/var/lib/amadeus-tts-probe'+ver)
assert g['LEDGER']=='attempt'+ver+'.sqlite3'
g.update(BASE=Path(base),STATE=Path(state))
g['secret']=lambda: 'synthetic-key-no-value'
def frame(d,event='result'):
    return ('status:200\nevent:'+event+'\ndata:'+json.dumps(d)+'\n\n').encode()
def output(**kwargs): return frame({'request_id':'secret-id-123','output':kwargs})
meta=output(type='sentence-begin',sentence={'id':1})
audio=output(type='sentence-synthesis',audio={'data':'AQACAA=='})
stop=output(type='sentence-end',finish_reason='stop',audio={'url':'https://not-fetched.invalid/private'})
table={
  'ok':meta+audio+stop, 'metaonly':meta+stop,
  'shape':meta+output(type='sentence-synthesis',audio={'data':{'raw':'synthetic-key-no-value'}}),
  'badjson':meta+b'data:{do-not-print}\n\n', 'afterstop':meta+audio+stop+meta,
  'emptychunk':meta+output(type='sentence-synthesis',audio={'url':'https://not-fetched.invalid/private'}),
  'reason':meta+output(finish_reason='sensitive-unknown-value'),
  'done':meta+audio+b'data: [DONE]\n\n',
}
class Resp(io.BytesIO):
    status=200
    def __init__(self):
        raw=table[mode]; super().__init__(raw); self.size=len(raw)
    def getheader(self,name,default=None):
        if name=='Content-Type': return 'text/event-stream'
        if name=='Content-Length': return str(self.size)
        return default
class Conn:
    def __init__(self,host,port,**kw):
        assert (host,port)==('ws-synthetic.cn-beijing.maas.aliyuncs.com',443); self.sock=self
    def set_debuglevel(self,v): assert v==0
    def connect(self): pass
    def request(self,verb,path,body,headers):
        assert (verb,path)==('POST','/api/v1/services/aigc/multimodal-generation/generation')
        assert json.loads(body)=={'model':'qwen3-tts-flash','input':{
          'voice':'Maia','text':'こんにちは。','language_type':'Japanese'}}
        calls.append(True)
    def getresponse(self): return Resp()
    def close(self): pass
original=g['load_runtime']; calls=[]; backed=[]
with ExitStack() as stack:
    def loader(base,sidecar):
        if not backed:
            r=original(base,sidecar); backed.append(r)
            assert all(sys.modules[k].__spec__.origin=='sealed-tts'+ver for k in g['PINS'])
            if ver=='78':
                mod=sys.modules['amadeus.web_dashscope_tts']
                assert mod.DIAGNOSTIC_CODES|{'LOCAL_UNKNOWN'}==g['CODES']
            stack.enter_context(patch('amadeus.web_cloud_tts.http.client.HTTPSConnection',Conn))
            stack.enter_context(patch('amadeus.web_cloud_text._https_post',side_effect=deny))
        return backed[0]
    g['load_runtime']=loader
    if mode=='check':
        assert main(['--check-runtime'])==0 and not calls
        assert not (g['STATE']/g['LEDGER']).exists()
    else:
        args=['--run-tts-once','--workspace','ws-synthetic']
        expected=0 if mode=='ok' and ver=='78' else 1
        assert main(args)==expected
        assert calls==[True]
        assert main(args)==1 and calls==[True]
        q=backed[0][1].RequestBudget(g['STATE']/g['LEDGER']).usage()
        assert (q['day_text'],q['day_tts'],q['remaining'])==(0,1,0)
"""


class ShapeProbe(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.old=self.root/old.NAME
        self.old.write_bytes(old.build_bytes())
        self.new=self.root/new.NAME
        self.new.write_bytes(new.build_bytes())

    def test_72_remains_reproducible_and_78_has_exactly_expected_diff(self):
        self.assertEqual(hashlib.sha256(self.old.read_bytes()).hexdigest(),SHA72)
        self.assertEqual(self.new.read_bytes(),new.build_bytes())
        with zipfile.ZipFile(self.old) as a, zipfile.ZipFile(self.new) as b:
            names=set(a.namelist()); self.assertEqual(names,set(b.namelist()))
            self.assertEqual(len(names),3)
            self.assertEqual(a.read("sealed/web_cloud_tts.py"),b.read("sealed/web_cloud_tts.py"))
            self.assertEqual(hashlib.sha256(b.read("sealed/web_dashscope_tts.py")).hexdigest(),new.PROVIDER75)
            engine=b.read("__main__.py")
            self.assertIn(b"attempt78.sqlite3",engine)
            self.assertNotIn(b"attempt72.sqlite3",engine)
            self.assertNotIn(b"attempt69.sqlite3",engine)

    def test_pyz_default_cli_and_error_redaction(self):
        def run(*args):
            return subprocess.run([sys.executable,"-I","-S","-B",str(self.new),*args],
                                  text=True,capture_output=True,timeout=12)
        r=run()
        self.assertEqual((r.returncode,json.loads(r.stdout),r.stderr),
                         (0,{"status":"dry_run","requestsSent":0},""))
        r=run("--api-key","secret-do-not-print")
        self.assertEqual((r.returncode,r.stdout,json.loads(r.stderr)),(2,"",{"status":"invalid_arguments"}))

    def test_unapproved_module_or_source_never_imports(self):
        if not BASE.is_file(): self.skipTest("pinned ECS60 ZIP absent")
        with zipfile.ZipFile(self.new) as z: good={k:z.read(k) for k in z.namelist()}
        loader="""import pathlib,runpy,sys
g=runpy.run_path(sys.argv[1])['main'].__globals__
try: g['load_runtime'](pathlib.Path(sys.argv[2]),pathlib.Path(sys.argv[3]))
except ValueError as e: print(str(e))
else: raise AssertionError
"""
        for patch,exp in [({"amadeus/rogue.py":b"raise AssertionError"},"wrong_overlay_members"),
                          ({"sealed/web_dashscope_tts.py":b"raise AssertionError"},"wrong_overlay_digest")]:
            bad=self.root/"wrong.pyz"
            with zipfile.ZipFile(bad,"w") as z:
                for k,v in {**good,**patch}.items(): z.writestr(k,v)
            r=subprocess.run([sys.executable,"-I","-S","-B","-c",loader,str(self.new),str(BASE),str(bad)],
                             text=True,capture_output=True,timeout=12)
            self.assertEqual((r.returncode,r.stdout.strip(),r.stderr),(0,exp,""))

    def case(self,artifact,tag):
        if not BASE.is_file(): self.skipTest("pinned ECS60 ZIP absent")
        state=self.root/(artifact.name.split('.')[0]+tag); state.mkdir(mode=0o700)
        r=subprocess.run([sys.executable,"-I","-S","-B","-c",_DRIVER,str(artifact),str(BASE),str(state),tag],
                         text=True,capture_output=True,timeout=12)
        self.assertEqual((r.returncode,r.stderr),(0,""))
        for secret in ("do-not-print","secret-id-123","こんにちは","AQACAA==","sensitive-unknown-value",
                       "not-fetched.invalid","synthetic-key-no-value"):
            self.assertNotIn(secret,r.stdout)
        return [json.loads(v) for v in r.stdout.splitlines()]

    @unittest.skipUnless(sys.platform.startswith("linux"),"Linux operator CLI/permissions")
    def test_no_credential_preflight(self):
        self.assertEqual(self.case(self.new,"check"),[{"status":"runtime_ok","requestsSent":0}])

    @unittest.skipUnless(sys.platform.startswith("linux"),"Linux operator CLI/permissions")
    def test_same_synthetic_sentence_begin_old_denies_new_completes_then_no_retry(self):
        a,b=self.case(self.old,"ok"); c,d=self.case(self.new,"ok")
        self.assertEqual((a["httpStatus"],a["code"],b["status"]),(200,"LOCAL_SSE_SHAPE","already_used"))
        self.assertEqual((c["status"],c["pcmFrames"],d["status"]),("tts_ok",2,"already_used"))
        self.assertEqual(set(c),{"status","pcmFrames","elapsedMs"})

    @unittest.skipUnless(sys.platform.startswith("linux"),"Linux operator CLI/permissions")
    def test_project_only_fixed_shape_reason_no_url_or_derived_payload(self):
        for tag,reason in (("metaonly","LOCAL_AUDIO"),("shape","LOCAL_SSE_DATA_TYPE"),
                           ("badjson","LOCAL_SSE_JSON"),("afterstop","LOCAL_SSE_AFTER_STOP"),
                           ("emptychunk","LOCAL_SSE_EMPTY_CHUNK"),("reason","LOCAL_SSE_FINISH_REASON"),
                           ("done","LOCAL_SSE_DONE_MARKER")):
            with self.subTest(tag=tag):
                a,b=self.case(self.new,tag)
                self.assertEqual((a["status"],a["httpStatus"],a["code"],b["status"]),
                                 ("tts_failed",200,reason,"already_used"))
                self.assertEqual(set(a),{"status","httpStatus","code","elapsedMs"})

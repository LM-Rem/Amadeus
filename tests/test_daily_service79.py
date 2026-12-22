"""Offline release gate: the installed bytes/entry, synthetic current turn, and stopped-state rollback."""
from contextlib import contextmanager, closing
import hashlib
import io
import json
import os
from pathlib import Path
import select
import shutil
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import time
import unittest
from uuid import uuid4
import zipfile

from tools import build_daily_service79 as kit, daily_bundle79 as rt
from research.clients.web_host_smoke import Client, make_certificate, waiting

digest=lambda data:hashlib.sha256(data).hexdigest()


@unittest.skipUnless(kit.old.FROZEN.is_file(),"separately archived #56 needed")
class Artifact(unittest.TestCase):
    def test_exact_base_hashes_and_deterministic_contents(self):
        raw,sha=kit.package();self.assertEqual((raw,sha),kit.package())
        with zipfile.ZipFile(io.BytesIO(raw)) as outer:
            self.assertEqual(set(outer.namelist()),{*kit.KIT,*kit.LEGACY,"tools/__init__.py","tools/daily_bundle79.py",rt.BUNDLE,"runtime.sha256"})
            archive=outer.read(rt.BUNDLE);self.assertEqual(digest(archive),sha)
            pins=json.loads(outer.read("reviewed-sources.json"))
            with zipfile.ZipFile(io.BytesIO(archive)) as inner, zipfile.ZipFile(kit.old.FROZEN) as old:
                self.assertEqual(set(inner.namelist()),set(rt.MEMBERS)|{rt.MANIFEST})
                for n in rt.frozen.MEMBERS:
                    if n not in rt.PATCHED:self.assertEqual(inner.read(n),old.read(n))
                for n in (*rt.EXTRA,*rt.PATCHED):self.assertEqual(digest(inner.read(n)),pins[n])
            for out,src in kit.LEGACY.items():self.assertEqual(digest(outer.read(out)),pins[src])


@unittest.skipUnless(sys.platform.startswith("linux") and os.geteuid()!=0 and shutil.which("openssl") and kit.old.FROZEN.is_file(),"nonroot Linux / independent fixed base needed")
class Mounted(unittest.TestCase):
    def setUp(self):
        self.home=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.app=self.home/"app";self.state=self.home/"state";self.creds=self.home/"creds"; anchors=self.home/"anchors"
        for d in (self.app,self.state,self.creds,anchors):d.mkdir(mode=0o700)
        raw,self.sha=kit.package()
        with zipfile.ZipFile(io.BytesIO(raw)) as z:z.extractall(self.app)
        (self.app/"releases").mkdir();(self.app/"maintenance.lock").touch(mode=0o600)
        self.floor=anchors/"latest.json";self.floor.write_text('{"format":"amadeus-daily79-initial-floor"}')
        self.floor.chmod(0o600)
        self.cert,key=make_certificate(shutil.which("openssl"),self.home)
        self.password="sample-only-strong-password"
        for name,raw in (("cert.pem",self.cert.read_bytes()),("key.pem",key.read_bytes()),("password",self.password.encode())):
            f=self.creds/name;f.write_bytes(raw);f.chmod(0o400)
        self.trust=ssl.create_default_context(cafile=str(self.cert))
        self.env={k:v for k,v in os.environ.items() if not k.upper().startswith("AMADEUS_")}
        self.env.update(STATE_DIRECTORY=str(self.state),CREDENTIALS_DIRECTORY=str(self.creds),DAILY79_TEST_ROOT=str(self.home))
        self.py=[sys.executable,"-I","-S","-B","-X","utf8"]
        self.svc=self.py+[self.app/"service79.py","--rehearsal"]
        self.ops("stage","--bundle",self.app/rt.BUNDLE,"--sha",self.sha)
        self.ops("activate","--sha",self.sha,"--expect","none")
        self.cmd([*self.svc,"init"]);self.cmd([*self.svc,"check"],False)
        self.first=json.loads(self.ops("backup"))["id"]

    def cmd(self,args,good=True):
        with self.floor.open("rb") as f:
            r=subprocess.run(args,stdin=f,env=self.env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,timeout=18,text=True)
        self.assertEqual(r.returncode==0,good,r.stdout[-500:])
        return r.stdout

    def ops(self,*args,good=True):
        return self.cmd([*self.py,self.app/"ops79.py","--sandbox-root",self.home,*args],good)

    @contextmanager
    def run_server(self, *, stub=False):
        args=[*self.svc,"serve"]
        if stub:
            # Unshipped test harness only. Stock application code sees the real named profile;
            # all nonloopback connections/DNS are denied before any provider operation.
            harness="""import sys,json,runpy,os
from pathlib import Path
app=Path(sys.argv[1])
def audit(e,a):
    if e=='socket.getaddrinfo' and a[0]!='127.0.0.1' or e=='socket.connect' and (not isinstance(a[1],tuple) or a[1][0]!='127.0.0.1'): raise RuntimeError('fixture_no_egress')
sys.addaudithook(audit)
slot=json.loads((app/'active.json').read_text())['active']; sys.path.insert(0,str(app/'releases'/slot/'app'))
from amadeus import web_cloud_text
def fake(host,path,body,token,guard):
    q=json.loads(body);assert host=='ws-fixture.cn-beijing.maas.aliyuncs.com' and q['model']=='qwen-flash' and token=='synthetic-fake-credential-79'
    assert len(q['messages'])==2 and q['messages'][-1]['content']=='Paper test' and b'NEVER_CONTEXT' not in body
    return json.dumps({'model':'qwen-flash','choices':[{'finish_reason':'stop','message':{'role':'assistant','content':json.dumps({'ja':'紙を折ります。','zh':'我来折纸。'},ensure_ascii=False)}}]},ensure_ascii=False).encode()
web_cloud_text._https_post=fake
sys.argv=[str(app/'service79.py'),'--rehearsal','serve']; runpy.run_path(sys.argv[0],run_name='__main__')"""
            args=[*self.py,"-c",harness,self.app]
        with self.floor.open("rb") as floor,subprocess.Popen(args,stdin=floor,env=self.env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True) as p:
            try:
                self.assertTrue(select.select([p.stdout],[],[],12)[0])
                line=p.stdout.readline().strip();self.assertRegex(line,r"^https://127\.0\.0\.1:\d+/$")
                c=Client(int(line.split(":")[-1][:-1]),self.trust)
                self.assertEqual(c.call("/current76")[0],401)
                c.login(self.password,"fixture 79")
                self.assertIn(b'current76-open',c.call("/")[1])
                yield c
            finally:
                if p.poll() is None:p.terminate()
                try:p.wait(5)
                except subprocess.TimeoutExpired:p.kill();p.wait(5)

    def turn(self,c,text):
        q={"op_id":str(uuid4()),"text":text,"confirm_current_text":True}
        t=c.api("current76/new",q)["turn"]
        def shown():
            r=c.api("current76/show",{"turn":t})
            if r["status"] not in ("queued","running","done"):raise AssertionError("failed current turn")
            return r if r["status"]=="done" else None
        view=waiting(shown,"current answer not ready")
        self.assertTrue(view["parts"]);self.assertEqual(view["mode"],"mock")
        c.api("current76/speak",{"turn":t,"index":0},status=403)
        body={"turn":t,"index":0,"consent":"send-reviewed-japanese-segment-once"}
        self.assertTrue(c.api("current76/speak",body).startswith(b"RIFF"))
        c.api("current76/speak",body,status=409)
        return c.api("current76/stop",{"turn":t})

    def test_real_packaged_mock_then_stopped_rollback_and_inspection(self):
        self.cmd(["sh","-n",self.app/"prepare.sh"])
        if shutil.which("systemd-analyze"):
            self.cmd(["systemd-analyze","verify",self.app/"amadeus-daily79-init.service",self.app/"amadeus-daily79.service"])
        self.assertEqual(json.loads(self.cmd([*self.svc,"check"]))["textModel"],"mock")
        with self.run_server() as c:
            self.turn(c,"Paper test")
            item=c.api("agenda",{"op_id":str(uuid4()),"title":"Synthetic card","date":"2030-02-02"})["agenda"][0]
            self.ops("backup",good=False)
        active=self.app/rt.BUNDLE
        with zipfile.ZipFile(active) as z: contents={n:z.read(n) for n in rt.MEMBERS}
        contents["clients/web/style.css"]+=b"\n/* offline-compatible QA slot */\n"
        v2=rt.base._archive(rt.entries(contents));path=self.home/"second.zip";path.write_bytes(v2);sha2=digest(v2)
        self.ops("stage","--bundle",path,"--sha",sha2);self.ops("activate","--sha",sha2,"--expect",self.sha)
        with self.run_server() as c:
            self.assertIn(b"compatible QA",c.call("/style.css")[1])
            c.api("delete",{"op_id":str(uuid4()),"id":item["id"]})
            self.ops("rollback","--sha",self.sha,"--expect",sha2,good=False)
        latest=json.loads(self.ops("backup"))["id"]
        self.ops("rollback","--sha",self.sha,"--expect",sha2)
        with self.run_server() as c:
            self.assertEqual(c.api("state")["agenda"],[])
            self.assertNotIn(b"compatible QA",c.call("/style.css")[1])
        self.ops("inspect","--id",self.first,good=False)
        self.ops("inspect","--id",latest,"--into",self.home/"review");self.assertTrue((self.home/"review/INSPECTION_ONLY").is_file())
        with closing(sqlite3.connect(self.state/"budget.sqlite3")) as db:self.assertEqual(db.execute("SELECT sum(tts_calls) FROM usage").fetchone(),(1,))
        # Restore of the old budget alone must not give another allowance.
        shutil.copyfile(self.home/"backups"/self.first/"budget.sqlite3",self.state/"budget.sqlite3")
        self.cmd([*self.svc,"check"],False)

    def test_packaged_explicit_text_uses_same_runtime_and_persistent_segment_budget(self):
        for n,data in (("dashscope.key","synthetic-fake-credential-79"),("provider-policy.json",json.dumps({
                "version":1,"workspace":"ws-fixture","mode":"current-text","provider_billing_stop":"operator-verified"}))):
            f=self.creds/n;f.write_text(data);f.chmod(0o400)
        status=json.loads(self.cmd([*self.svc,"check"]));self.assertEqual((status["textModel"],status["tts"]),("qwen-flash","reviewed-segment-mock"))
        with self.run_server(stub=True) as c:
            self.assertEqual(c.call("/provider73")[0],200);self.assertNotIn(b"__TEXT_ROUTE__",c.call("/current76")[1])
            c.api("chat",{"op_id":str(uuid4()),"text":"NEVER_CONTEXT"})
            self.turn(c,"Paper test")
        with closing(sqlite3.connect(self.state/"budget.sqlite3")) as db:self.assertEqual(db.execute("SELECT sum(text_calls),sum(tts_calls) FROM usage").fetchone(),(1,1))
        self.ops("backup")
        with self.run_server(stub=True) as c:
            self.assertEqual(c.call("/current76")[0],200)
        self.assertNotIn("synthetic-fake",self.cmd([*self.svc,"check"]))

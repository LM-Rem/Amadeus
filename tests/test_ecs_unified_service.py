"""ECS60 artifacts and optional non-root Linux end-to-end without changing systemd."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import secrets
import select
import shutil
import sqlite3
import ssl
import subprocess
import sys
import tempfile
import unittest
import zipfile

from tools import build_ecs_unified_service as kit, build_web_unified as inner
from research.clients.web_host_smoke import Client, make_certificate, operation_id


class Artifacts(unittest.TestCase):
    @unittest.skipUnless(kit.FROZEN.is_file(), "requires separately built and pinned #56 release")
    def test_exact_inner_deterministic_code_only_kit(self):
        raw = kit.package()
        self.assertEqual(raw, kit.package())
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            self.assertEqual(sorted(z.namelist()), sorted([*kit.FILES, *("tools/"+n for n in kit.TOOLS),
                            "tools/__init__.py", inner.BUNDLE]))
            self.assertEqual(hashlib.sha256(z.read(inner.BUNDLE)).hexdigest(), kit.PIN)
        with tempfile.TemporaryDirectory() as d:
            wrong = Path(d)/"wrong.zip"
            wrong.write_bytes(b"not the reviewed release")
            with self.assertRaises(ValueError): kit.package(wrong)

    def test_units_are_distinct_and_never_enable_or_use_external_providers(self):
        for name in ("amadeus-unified60.service","amadeus-unified60-init.service"):
            unit=(kit.OPS/name).read_text().splitlines()
            for line in ("DynamicUser=yes","User=amadeus-u60","StateDirectory=amadeus-unified60","MemoryMax=256M",
                         "NoNewPrivileges=yes","ProtectSystem=strict","IPAddressDeny=any","Restart=no","SocketBindDeny=any"):
                self.assertIn(line,unit)
            self.assertNotIn("[Install]",unit)
            self.assertFalse(any("ecs45" in l or "0.0.0.0" in l or "Wants=" in l for l in unit))


def checked(cmd, *, good=True, env=None):
    r=subprocess.run(list(map(str,cmd)), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                     encoding="utf8", timeout=35, env=env)
    if (r.returncode==0) != good:
        raise AssertionError(f"Unexpected exit {r.returncode}: "+r.stdout[-500:])
    return r.stdout


@unittest.skipUnless(sys.platform.startswith("linux") and os.geteuid()!=0 and kit.FROZEN.is_file()
                     and shutil.which("openssl") and shutil.which("systemd-analyze"), "non-root Linux rehearsal only")
class LinuxRehearsal(unittest.TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.app=self.root/"app"; self.state=self.root/"state"; self.creds=self.root/"creds"
        for d in (self.app,self.state,self.creds): d.mkdir(mode=0o700)
        self.state.chmod(0o700)
        self.outer=self.root/"kit"
        with zipfile.ZipFile(io.BytesIO(kit.package())) as z: z.extractall(self.outer)
        for n in (*kit.FILES,"tools"):
            p=self.outer/n
            (shutil.copytree if p.is_dir() else shutil.copy)(p,self.app/n)
        (self.app/"releases").mkdir()
        (self.app/"maintenance.lock").touch(mode=0o600)
        self.cert, key=make_certificate(shutil.which("openssl"), self.creds)
        if self.cert.name!="cert.pem": shutil.copy(self.cert,self.creds/"cert.pem")
        if key.name!="key.pem": shutil.copy(key,self.creds/"key.pem")
        self.password=secrets.token_hex(32)
        (self.creds/"password").write_text(self.password+"\n")
        self.tls=ssl.create_default_context(cafile=str(self.cert))
        self.env={**os.environ,"CREDENTIALS_DIRECTORY":str(self.creds),"STATE_DIRECTORY":str(self.state),
                  "AMADEUS_LLM_ENABLED":"1","AMADEUS_TTS_ENABLED":"1","AMADEUS_TTS_API_KEY":"synthetic-unused"}
        self.anchors=self.root/"anchors"; self.anchors.mkdir(mode=0o700)
        (self.anchors/"latest.json").write_text('{"format":"ecs60-no-checkpoint"}')
        shutil.copyfile(self.anchors/"latest.json",self.creds/"floor.json")
        self.cmd=[sys.executable,"-I","-B","-X","utf8",self.app/"service.py"]

    def ops(self,action,*args,good=True):
        return checked([sys.executable,"-I","-B",self.app/"ops.py","--sandbox-root",self.root,action,*args], good=good)

    @contextlib.contextmanager
    def running(self):
        # Model systemd's credential snapshot at each start, not a live writable link.
        shutil.copyfile(self.anchors/"latest.json",self.creds/"floor.json")
        with subprocess.Popen([*self.cmd,"serve"],stdout=subprocess.PIPE,stderr=subprocess.STDOUT,
                              encoding="utf8",env=self.env) as proc:
            try:
                readable,_,_=select.select([proc.stdout],[],[],10)
                self.assertTrue(readable)
                self.assertIn("https://127.0.0.1:18760/",proc.stdout.readline())
                c=Client(18760,self.tls); s=c.login(self.password,"Synthetic ECS60")
                self.assertEqual((s["node"],s["unified_preview"],s["memory_sources"]),("cloud",True,False))
                self.assertEqual(c.api("voice")["backend"],"mock")
                self.assertEqual(c.api("compute")["backend"],"mock")
                self.assertEqual(c.call("/memory")[0],404)
                self.assertEqual(c.call("/_private/replica/exchange")[0],404)
                yield c
            finally:
                if proc.poll() is None: proc.terminate()
                try: proc.wait(timeout=6)
                except subprocess.TimeoutExpired:
                    proc.kill(); proc.wait(timeout=6)

    def test_real_wrapper_release_rollback_and_triplet_inspection_restore(self):
        checked(["systemd-analyze","verify",self.app/"amadeus-unified60.service",self.app/"amadeus-unified60-init.service"])
        checked(["sh","-n",self.app/"prepare.sh"])
        archive=self.outer/inner.BUNDLE
        self.ops("stage","--bundle",archive,"--sha",kit.PIN)
        self.ops("activate","--sha",kit.PIN,"--expect","none")
        checked([*self.cmd,"serve"],good=False,env=self.env)
        checked([*self.cmd,"init"],env=self.env)
        checked([*self.cmd,"init"],good=False,env=self.env)
        with self.running() as c:
            item=c.api("agenda",{"op_id":operation_id(),"title":"ECS60 fixture","date":"2034-04-08"})["agenda"][0]
            self.ops("backup",good=False)
        first=json.loads(self.ops("backup"))["id"]
        self.ops("inspect","--id",first)
        # A second, explicitly labelled development fixture changes only a comment, not data format.
        synthetic=self.root/"synthetic-source"
        inner.check(archive,expected=kit.PIN,extract=synthetic)
        css=synthetic/"clients/web/style.css"
        css.write_bytes(css.read_bytes()+b"\n/* second release fixture */\n")
        v2=self.root/"Compatible.zip"; sha2=inner.build(v2,repo=synthetic)["sha256"]
        self.ops("stage","--bundle",v2,"--sha",sha2)
        self.ops("activate","--sha",sha2,"--expect","none",good=False)
        self.ops("activate","--sha",sha2,"--expect",kit.PIN)
        with self.running() as c:
            self.assertIn(b"second release fixture",c.call("/style.css")[1])
            self.assertEqual(c.api("state")["agenda"],[item])
            c.api("delete",{"op_id":operation_id(),"id":item["id"]})
            self.ops("rollback","--sha",kit.PIN,"--expect",sha2,good=False)
        # Reserve *locally* in a disposable file, no provider object/credential/network call.
        with sqlite3.connect(self.state/"budget.sqlite3") as db:
            db.execute("INSERT INTO usage VALUES('2026-12-22',1,0)")
        latest=json.loads(self.ops("backup"))["id"]
        self.ops("inspect","--id",first,good=False)
        self.ops("rollback","--sha",kit.PIN,"--expect",sha2)
        with self.running() as c:
            self.assertNotIn(b"second release fixture",c.call("/style.css")[1])
            self.assertEqual(c.api("state")["agenda"],[])
            self.assertEqual(c.api("history",{"id":item["id"]})["history"],[])
        with sqlite3.connect(self.state/"budget.sqlite3") as db:
            self.assertEqual(db.execute("SELECT sum(text_calls) FROM usage").fetchone(),(1,))
        restored=self.root/"inspection"
        self.ops("inspect","--id",latest,"--into",restored)
        self.ops("inspect","--id",latest,"--into",restored,good=False)
        checked([*self.cmd,"serve"],env={**self.env,"STATE_DIRECTORY":str(restored)},good=False)
        # The stale budget alone must invalidate an otherwise-current triple; likewise a missing live budget.
        shutil.copyfile(self.root/"backups"/first/"budget.sqlite3", self.root/"backups"/latest/"budget.sqlite3")
        self.ops("inspect","--id",latest,good=False)
        # A valid but older budget file also fails against the independently loaded floor on boot.
        shutil.copyfile(self.root/"backups"/first/"budget.sqlite3", self.state/"budget.sqlite3")
        checked([*self.cmd,"serve"],env=self.env,good=False)
        (self.state/"budget.sqlite3").rename(self.root/"kept-budget")
        checked([*self.cmd,"serve"],env=self.env,good=False)
        self.assertFalse((self.state/"budget.sqlite3").exists())

"""The shipped offline ops, non-root Linux service and the browser-facing URLs from a clean filesystem."""
from contextlib import contextmanager
import io
import json
import os
from pathlib import Path
import select
import shutil
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from uuid import uuid4
import zipfile
from tests.test_daily_provider85 import doc
from amadeus import web_provider_profile85 as prof
from tools import build_daily_service85 as kit,daily_bundle85 as rt
from research.clients.web_host_smoke import Client,make_certificate,waiting


# Historical released installation, never the evolving checkout. The separate
# test_daily_provider85.Shape explicitly proves that rebuilding an unreviewed
# current source is refused and the reviewed bytes are unchanged.
FROZEN85_SHA="bbc07503d64836d60db04c02d8820ef4e70761a12568493e03c7efc0b6574acc"
FROZEN85_RUNTIME="db72bdbf85ca9a8c1db5b4453fae8f1b1b95ddc554d0023f1b7e3a7d39a6d4c6"
FROZEN85=kit.ROOT/"build/daily-service85"/FROZEN85_SHA[:16]/kit.OUT


def frozen85(case):
    if not FROZEN85.is_file():case.skipTest("historical reviewed #85 fixture missing: "+str(FROZEN85.relative_to(kit.ROOT)))
    raw=kit.base._read(FROZEN85,kit.base.MAX_ZIP)
    case.assertEqual(kit.base._sha(raw),FROZEN85_SHA,"historical #85 archive changed")
    with zipfile.ZipFile(io.BytesIO(raw)) as outer:
        inner=outer.read(rt.BUNDLE)
        case.assertEqual(kit.base._sha(inner),FROZEN85_RUNTIME,"historical #85 runtime changed")
        case.assertEqual(outer.read("runtime.sha256"),(FROZEN85_RUNTIME+"  "+rt.BUNDLE+"\n").encode("ascii"))
        with zipfile.ZipFile(io.BytesIO(inner)) as archive:
            case.assertEqual(set(archive.namelist()),set(rt.MEMBERS)|{rt.MANIFEST})
    return raw,FROZEN85_RUNTIME


@unittest.skipUnless(sys.platform.startswith("linux") and os.geteuid()!=0 and shutil.which("openssl"),"unprivileged Linux")
class Shipped(unittest.TestCase):
    def test_installed_entry_and_checkpoint_after_creating_ledger(self):
        home=Path(self.enterContext(TemporaryDirectory()));app=home/"app";creds=home/"creds";state=home/"state"
        for d in (app,creds,state,home/"anchors",home/"backups"):d.mkdir(mode=0o700)
        (app/"releases").mkdir();(app/"maintenance.lock").touch(mode=0o600)
        raw,sha=frozen85(self)
        with zipfile.ZipFile(io.BytesIO(raw)) as z:z.extractall(app)
        floor=home/"anchors/latest.json";floor.write_text('{"format":"amadeus-daily79-initial-floor"}');floor.chmod(0o600)
        pem,key=make_certificate(shutil.which("openssl"),home);password="synthetic-85-packaged-password"
        for n,v in (("password",password.encode()),("cert.pem",pem.read_bytes()),("key.pem",key.read_bytes())):
            f=creds/n;f.write_bytes(v);f.chmod(0o400)
        env=dict(PATH=os.defpath,DAILY79_TEST_ROOT=str(home),STATE_DIRECTORY=str(state),CREDENTIALS_DIRECTORY=str(creds))
        py=[sys.executable,"-I","-S","-B"];ops=[*py,app/"ops88.py","--sandbox-root",home]
        service=[*py,app/"service88.py","--rehearsal"];ledger=[*py,app/"ledger85.py","--rehearsal"]
        def run(cmd,ok=True):
            with floor.open("rb") as inp:
                p=subprocess.run(cmd,env=env,stdin=inp,capture_output=True,text=True,timeout=20)
            self.assertEqual(p.returncode==0,ok,p.stderr[-250:]);return p.stdout
        run([*ops,"stage","--bundle",app/rt.BUNDLE,"--sha",sha]);run([*ops,"activate","--sha",sha,"--expect","none"])
        run([*service,"init"]);run([*service,"check"],False);run([*ops,"backup"])
        self.assertEqual(json.loads(run([*service,"check"]))["profile"],"mock")
        with floor.open("rb") as inp,subprocess.Popen([*service,"serve"],stdin=inp,env=env,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,text=True) as p:
            try:
                self.assertTrue(select.select([p.stdout],[],[],10)[0]);url=p.stdout.readline().strip()
                self.assertRegex(url,r"^https://127\.0\.0\.1:\d+/$")
                c=Client(int(url.split(":")[-1][:-1]),ssl.create_default_context(cafile=str(pem)))
                self.assertEqual(c.call("/current76")[0],401);c.login(password,"Installed 85")
                self.assertIn(b"current76-open",c.call("/")[1]);self.assertEqual(c.call("/current76")[0],200)
                turn=c.api("current76/new",dict(op_id=str(uuid4()),text="Paper test",confirm_current_text=True))["turn"]
                def done():
                    r=c.api("current76/show",{"turn":turn});return r if r["status"]=="done" else None
                r=waiting(done,"no answer");self.assertEqual(r["mode"],"mock")
                q=dict(turn=turn,index=0,consent="send-reviewed-japanese-segment-once")
                self.assertTrue(c.api("current76/speak",q).startswith(b"RIFF"));c.api("current76/speak",q,status=409)
                run([*ops,"backup"],False)
            finally:
                if p.poll() is None:p.terminate()
                try:p.wait(4)
                except subprocess.TimeoutExpired:p.kill();p.wait(3)
        initial=json.loads(run([*ops,"backup"]))["id"]
        f=home/"owner-policy.json";f.write_text(json.dumps(doc(prof.SOFT)));f.chmod(0o600)
        plan=json.loads(run([*ledger,"render"]));self.assertIn("hosts: files",plan["nsswitch85.conf"])
        run([*ledger,"init-ledger"],False);self.assertFalse((state/"cost-soft.sqlite3").exists())
        run([*ledger,"init-ledger","--opening-nano","0","--previous-text","0","--previous-tts","0"])
        run([*service,"check"],False);new=json.loads(run([*ops,"backup"]))["id"];self.assertNotEqual(initial,new)
        self.assertEqual(json.loads(run([*service,"check"]))["profile"],"mock")
        run([*ops,"inspect","--id",initial],False);run([*ops,"inspect","--id",new])
        for n,b in (("provider-policy.json",f.read_bytes()),("dashscope.key",b"synthetic-key-packaged85")):
            path=creds/n;path.write_bytes(b);path.chmod(0o400)
        run([*service,"check"],False) # host's regular NSS/hosts are NOT accepted, despite a matching ledger.

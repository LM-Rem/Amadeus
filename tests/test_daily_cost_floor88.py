"""AMC1/AMS1 cost floors and isolated real CLI process; no network, real keys, or live files."""
from contextlib import closing
from datetime import date
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

from amadeus import web_cost_reservation as strict,web_soft_budget as soft
from tests.test_web_soft_budget import BASE,TTS,CHARS,voice
from tests.test_daily85_packaged import frozen85
from tools import build_daily_credential81 as reviewed79
from tools import build_daily_service79 as old,daily_bundle85 as rt
from tools import build_web_host_candidate as base

ROOT=Path(__file__).resolve().parents[1]
S="cost-strict.sqlite3";A="cost-soft.sqlite3"
DATE=date(2026,12,22)


@unittest.skipUnless(sys.platform.startswith("linux") and os.geteuid()!=0,"nonroot Linux staged CLI fixture")
class CostFloor88(unittest.TestCase):
    def setUp(self):
        self.h=Path(self.enterContext(TemporaryDirectory())).resolve();self.app=self.h/"app";self.st=self.h/"state"
        self.anc=self.h/"anchors";self.creds=self.h/"creds"; self.copies=self.h/"backups"
        for f in (self.app,self.st,self.anc,self.creds):f.mkdir(mode=0o700)
        # Both source slots are actual independently archived reviewed releases.
        # Rebuilding historical #79 or mixing #85 with today's shared sources
        # would not exercise the claimed old-to-new compatibility contract.
        if not reviewed79.SOURCE.is_file():self.skipTest("historical reviewed #79 fixture missing: "+str(reviewed79.SOURCE.relative_to(ROOT)))
        pack=base._read(reviewed79.SOURCE,base.MAX_ZIP);self.oldsha=reviewed79.RUNTIME
        self.assertEqual(base._sha(pack),reviewed79.OUTER,"historical #79 archive changed")
        with zipfile.ZipFile(io.BytesIO(pack)) as z:
            self.assertEqual(base._sha(z.read(old.rt.BUNDLE)),self.oldsha,"historical #79 runtime changed")
            self.assertEqual(z.read("runtime.sha256"),(self.oldsha+"  "+old.rt.BUNDLE+"\n").encode("ascii"))
            z.extractall(self.app)
        package85,sha85=frozen85(self)
        with zipfile.ZipFile(io.BytesIO(package85)) as z:
            for f in ("ops88.py","service88.py","cost_floor88.py","tools/daily_bundle85.py"):
                (self.app/f).write_bytes(z.read(f))
            with zipfile.ZipFile(io.BytesIO(z.read(rt.BUNDLE))) as archive:
                self.files={n:archive.read(n) for n in rt.MEMBERS}
        (self.app/"releases").mkdir();(self.app/"maintenance.lock").touch(mode=0o600)
        self.anchor=self.anc/"latest.json"
        self.anchor.write_text('{"format":"amadeus-daily79-initial-floor"}');self.anchor.chmod(0o600)
        self.env=dict(os.environ,STATE_DIRECTORY=str(self.st),CREDENTIALS_DIRECTORY=str(self.creds),DAILY79_TEST_ROOT=str(self.h))
        # The first stage must be byte-exact #85; a synthetic CSS patch is still
        # used later to produce a second switchable code-only slot.
        self.sha=self.stage(self.files)
        self.assertEqual(self.sha,sha85,"historical #85 stage must be byte-exact")
        self.ops("activate","--sha",self.sha,"--expect","none")
        self.svc("init")
        # check only needs mock credential metadata; never construct a provider or read a real key.
        for n,raw in (("password","synthetic-password"),("cert.pem","synthetic-fixture"),("key.pem","synthetic-fixture")):
            f=self.creds/n;f.write_text(raw);f.chmod(0o400)
        self.enterContext(patch.object(strict,"_today",return_value=DATE))
        self.enterContext(patch.object(soft,"_today",return_value=DATE))

    def call(self,command,*args,good=True):
        with self.anchor.open("rb") as inp:
            r=subprocess.run([sys.executable,"-I","-B","-S",str(self.app/command),*map(str,args)],
                             env=self.env,stdin=inp,capture_output=True,text=True,timeout=18)
        self.assertEqual(r.returncode==0,good,(r.stdout+r.stderr)[-700:])
        return r.stdout

    def ops(self,*args,good=True):
        return self.call("ops88.py","--sandbox-root",self.h,*args,good=good)

    def svc(self,*args,good=True):
        return self.call("service88.py","--rehearsal",*args,good=good)

    def stage(self,files):
        raw=base._archive(rt.entries(files));sha=hashlib.sha256(raw).hexdigest();f=self.h/(sha+".zip")
        f.write_bytes(raw);self.ops("stage","--bundle",f,"--sha",sha);return sha

    def backup(self):
        return json.loads(self.ops("backup"))["id"]

    def strict(self):
        return strict.CostLedger.create(self.st/S,opening_fen=3)

    def soft(self):
        return soft.SoftBudget.create(self.st/A,yuan=1,origin=BASE,consent=soft.CONSENT,opening_nano=0,previous_text=0,previous_tts=0)

    def test_exact_archives_new_ledger_gate_and_no_live_restore(self):
        self.svc("check",good=False)
        first=self.backup(); self.assertEqual(json.loads(self.svc("check"))["profile"],"mock")
        c=self.strict();a=self.soft()
        self.svc("check",good=False) # newly created, not anchored yet
        empty=self.backup();self.svc("check")
        c.reserve(TTS,voice());t=a.admit(TTS,voice());pending=self.backup()
        a.settle(t,CHARS);done=self.backup()
        self.assertEqual({p.name for p in (self.copies/done).iterdir()},
                         {"cloud.db","cloud.db.sync.sqlite3","budget.sqlite3",S,A})
        for k in (first,empty,pending):self.ops("inspect","--id",k,good=False)
        self.ops("inspect","--id",done,"--into",self.st,good=False)
        view=self.h/"inspection";self.ops("inspect","--id",done,"--into",view)
        self.assertTrue((view/"INSPECTION_ONLY").is_file())
        self.assertEqual(soft.SoftBudget(view/A).status()["unresolved"],0)
        self.ops("inspect","--id",done,"--into",view,good=False)
        # Receipt rollbacks cannot be hidden by an unchanged highest ticket.
        shutil.copyfile(self.copies/pending/A,self.st/A)
        self.svc("check",good=False); self.ops("backup",good=False)
        shutil.copyfile(self.copies/done/A,self.st/A);self.svc("check")
        shutil.copyfile(self.copies/empty/S,self.st/S);self.svc("check",good=False)
        shutil.copyfile(self.copies/done/S,self.st/S);self.svc("check")
        (self.st/S).unlink();self.svc("check",good=False)
        self.ops("backup",good=False)

    def test_rollback_compatible_code_only_and_reject_79_after_migration(self):
        # First backup stored in the authentic #79 format; this upgrades without clearing counters.
        prev=json.loads(self.call("ops79.py","--sandbox-root",self.h,"backup"))["id"]
        self.svc("check",good=False)
        c=self.strict();c.reserve(TTS,voice());key=self.backup()
        self.ops("inspect","--id",prev,good=False)
        self.call("ops79.py","--sandbox-root",self.h,"backup",good=False)
        self.svc("check")
        # An old service cannot accept an 88-shaped anchor (even with an 79-shaped active slot).
        self.call("ops79.py","--sandbox-root",self.h,"stage","--bundle",self.app/old.rt.BUNDLE,"--sha",self.oldsha)
        self.ops("activate","--sha",self.oldsha,"--expect",self.sha,good=False)
        before=json.loads((self.app/"active.json").read_text())
        self.assertEqual(before["active"],self.sha)
        self.call("ops79.py","--sandbox-root",self.h,"activate","--sha",self.oldsha,"--expect",self.sha)
        self.call("service79.py","--rehearsal","check",good=False)
        self.ops("activate","--sha",self.sha,"--expect",self.oldsha)
        altered=self.files.copy();altered["clients/web/style.css"]+=b"\n/* independent rehearsal slot */\n"
        newsha=self.stage(altered);self.ops("activate","--sha",newsha,"--expect",self.sha)
        self.svc("check");c.reserve(TTS,voice());second=self.backup()
        self.ops("rollback","--sha",self.sha,"--expect",newsha)
        self.svc("check");self.assertEqual(c.status()["ttsAttempts"],2)
        shutil.copyfile(self.copies/key/S,self.st/S)
        self.ops("rollback","--sha",newsha,"--expect",self.sha,good=False)
        self.assertEqual(json.loads((self.app/"active.json").read_text())["active"],self.sha)
        shutil.copyfile(self.copies/second/S,self.st/S)
        self.ops("inspect","--id",key,good=False);self.ops("inspect","--id",second)

    def test_soft_review_resolution_and_new_month_never_reopen_prior_checkpoint(self):
        a=self.soft();q=a.admit(TTS,voice());a.fail(q)
        disputed=self.backup();self.assertEqual(a.status()["unresolved"],1)
        a.recover_no_charge(q,provider_counted=False,operator_verified=True)
        self.svc("check");self.assertTrue(a.status()["auditHold"])
        held=self.backup()
        with patch.object(soft,"_today",return_value=date(2027,1,2)):
            a.review_bill(period="2026-12",through_ticket=q,total_nano=0,text_count=0,tts_count=0,complete=True,
                          window_input_tokens=0,window_output_tokens=0,window_tts_chars=0)
            a.begin_month(consent=soft.CONSENT,opening_nano=0,previous_text=0,previous_tts=0,previous_closed=True)
            self.assertEqual(a.status()["period"],"2027-01")
        recent=self.backup();self.svc("check")
        for stale in (disputed,held):
            self.ops("inspect","--id",stale,good=False)
            shutil.copyfile(self.copies/stale/A,self.st/A)
            self.svc("check",good=False);self.ops("backup",good=False)
            shutil.copyfile(self.copies/recent/A,self.st/A)

    @unittest.skipUnless(shutil.which("openssl"),"test-only TLS identity requires OpenSSL")
    def test_real_mock_login_and_maintenance_exclusion_under_same_service(self):
        import select
        import ssl
        from research.clients.web_host_smoke import Client,make_certificate
        cert,key=make_certificate(shutil.which("openssl"),self.h)
        password="local-only-fixture-88"
        for n,data in (("cert.pem",cert.read_bytes()),("key.pem",key.read_bytes()),("password",password.encode())):
            f=self.creds/n;f.chmod(0o600);f.write_bytes(data);f.chmod(0o400)
        self.backup()
        runner="""import runpy,sys
def gate(event,args):
 if event=='socket.getaddrinfo' and args[0]!='127.0.0.1' or event=='socket.connect' and (not isinstance(args[1],tuple) or args[1][0]!='127.0.0.1'): raise AssertionError('offline test')
sys.addaudithook(gate)
sys.argv=sys.argv[1:];runpy.run_path(sys.argv[0],run_name='__main__')"""
        with self.anchor.open("rb") as f,subprocess.Popen([sys.executable,"-I","-B","-S","-c",runner,str(self.app/"service88.py"),"--rehearsal","serve"],
                env=self.env,stdin=f,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True) as proc:
            try:
                self.assertTrue(select.select([proc.stdout],[],[],10)[0])
                line=proc.stdout.readline().strip();self.assertRegex(line,r"^https://127\.0\.0\.1:\d+/$")
                client=Client(int(line.split(":")[-1][:-1]),ssl.create_default_context(cafile=str(cert)))
                self.assertEqual(client.call("/current76")[0],401);client.login(password,"fixture 88")
                self.assertEqual(client.call("/current76")[0],200)
                self.ops("backup",good=False)
            finally:
                if proc.poll() is None:proc.terminate()
                try:proc.wait(5)
                except subprocess.TimeoutExpired:proc.kill();proc.wait(5)
        self.backup()

    def test_stopped_lock_and_aliased_foreign_or_tampered_cost_never_promoted(self):
        a=self.soft();baseline=self.backup()
        import fcntl
        with (self.app/"maintenance.lock").open("rb") as f:
            fcntl.flock(f,fcntl.LOCK_SH|fcntl.LOCK_NB)
            self.ops("backup",good=False)
        fd=os.open(self.st,os.O_RDONLY|os.O_DIRECTORY)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            self.ops("backup",good=False)
        finally:os.close(fd)
        extra=self.st/(A+"-wal");extra.touch()
        self.ops("backup",good=False);extra.unlink()
        saved=self.h/"detached";(self.st/A).rename(saved)
        self.soft();self.ops("backup",good=False) # independent identity even at identical counters
        (self.st/A).unlink();(self.st/A).symlink_to(saved)
        self.ops("backup",good=False);(self.st/A).unlink();saved.rename(self.st/A)
        with closing(sqlite3.connect(self.st/A)) as db:
            db.execute("UPDATE periods SET hold=1");db.commit() # same revision / different bytes
        self.ops("backup",good=False)
        self.assertEqual(json.loads(self.anchor.read_text())["id"],baseline)


if __name__=="__main__":unittest.main()


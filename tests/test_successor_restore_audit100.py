"""Independent Linux recovery audit; actual legacy service CLI and database schemas, all synthetic."""
from contextlib import closing, contextmanager
from datetime import date
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
from unittest import TestCase, skipUnless
from unittest.mock import patch

from amadeus import web_successor_budget as next_budget
from amadeus.web_cloud_budget import RequestBudget
from tests import test_daily_cost_floor88 as old_cli
from tests.test_web_soft_budget import BASE, TTS, CHARS, voice

D = date(2026,12,22)
FIVE = {"cloud.db","cloud.db.sync.sqlite3","budget.sqlite3","cost-strict.sqlite3","cost-soft.sqlite3"}
SIX = FIVE|{next_budget.NAME}


def digest(path):
    with path.open("rb") as f: return hashlib.file_digest(f,"sha256").hexdigest()


def digests(folder):
    return {p.name:digest(p) for p in folder.iterdir() if p.is_file() and p.name in SIX}


@contextmanager
def stopped(home, state):
    # Locks normally owned by the deploy/operator wrapper. SQLite ATTACH alone doesn't stop the app.
    import fcntl
    with (home/"maintenance.lock").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
        fd=os.open(state,os.O_DIRECTORY|os.O_RDONLY)
        try:
            fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
            yield
        finally: os.close(fd)


@skipUnless(sys.platform.startswith("linux") and os.geteuid()!=0, "requires non-root Linux file modes")
class StoppedServiceAudit(TestCase):
    def setUp(self):
        self.clock=self.enterContext(patch.object(next_budget,"_today",return_value=D))
        # Reuse only the previous release's CLI/bootstrap fixtures, NOT its computed expected outputs.
        self.legacy=h=old_cli.CostFloor88()
        self.addCleanup(h.doCleanups)
        h.setUp()
        strict, soft = h.strict(),h.soft()
        ticket=soft.admit(TTS,voice())
        soft.settle(ticket,CHARS)
        soft.review_bill(period="2026-12",through_ticket=ticket,total_nano=0,text_count=0,tts_count=1,
                         window_input_tokens=0,window_output_tokens=0,window_tts_chars=11,complete=True)
        strict.reserve(TTS,voice())
        h.backup()
        self.floor=json.loads(h.anchor.read_bytes()) # from operator directory, not from a donor
        self.archive=h.copies/self.floor["id"]
        self.assertEqual(set(digests(self.archive)),FIVE)
        h.ops("inspect","--id",self.floor["id"])
        h.svc("check")
        b=self.floor["state"]["business79"]
        self.assertEqual(tuple(b["business"][x] for x in ("main_sha256","ledger_sha256")),
                         tuple(digest(self.archive/x) for x in ("cloud.db","cloud.db.sync.sqlite3")))
        self.donors={f:self.floor["state"]["costs"][f]["sha256"] for f in ("cost-soft.sqlite3","cost-strict.sqlite3")}
        self.donors["budget.sqlite3"]=b["budget_sha256"]
        self.assertEqual(self.donors,{f:digest(self.archive/f) for f in self.donors})

    def change(self):
        h=self.legacy
        with stopped(h.app,h.st):
            return next_budget.SuccessorLedger.migrate(h.st/next_budget.NAME,
                origin=BASE,yuan=1,consent=next_budget.CONSENT,anchors=self.donors,
                old_routes_disabled=True,provider_reconciled=True,supplier_month_nano=44_000_000,
                known_unbilled_nano=3_000_000,previous_month_text=1,previous_month_tts=3,
                previous_day_text=0,previous_day_tts=0)

    def test_all_three_old_donors_retire_but_business_bytes_and_original_archive_stay(self):
        h=self.legacy
        before=digests(h.st)
        new=self.change()
        s=new.status()
        self.assertEqual((s["carriedMonthText"],s["carriedMonthTts"],s["carriedDayTts"]),(1,3,2))
        self.assertGreaterEqual(s["carriedNano"],47_000_000)
        self.assertEqual(s["reportedUsageListPriceNano"],0)
        self.assertEqual(set(digests(h.st)),SIX)
        self.assertEqual(before,digests(self.archive))
        for name in ("cloud.db","cloud.db.sync.sqlite3"):
            self.assertEqual(digest(h.st/name),before[name])
        for name in self.donors:
            with closing(sqlite3.connect((h.st/name).as_uri()+"?mode=ro",uri=True)) as db:
                self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0],next_budget.RETIRED)
                self.assertEqual(db.execute("SELECT lid,source_digest FROM successor97_retirement").fetchall(),
                                 [(s["ledgerId"],self.donors[name])])
        h.svc("check",good=False)
        h.svc("serve",good=False)
        for call in (lambda:old_cli.strict.CostLedger(h.st/"cost-strict.sqlite3").status(),
                     lambda:old_cli.soft.SoftBudget(h.st/"cost-soft.sqlite3").status(),
                     lambda:RequestBudget(h.st/"budget.sqlite3").usage()):
            with self.assertRaises(ValueError): call()

    def test_sealed_six_member_archive_and_external_floor(self):
        h=self.legacy
        ledger=self.change()
        root=h.h/"independent-floor100";root.mkdir(mode=0o700)
        earlier=h.h/"earlier100";shutil.copytree(h.st,earlier)
        # Carry two legacy attempts; even a different model waits for the next day.
        from amadeus import web_qwen38_text as txt
        req=txt.prepare(workspace="ws-fixture",model=txt.MODEL,region=txt.REGION,
                        current_text="合成",consent=txt.CONSENT)
        with self.assertRaisesRegex(ValueError,"hard_request_limit"):
            ledger.admit(req.target,req.body)  # two pooled legacy attempts already consumed today
        self.clock.return_value=date(2026,12,23)
        self.assertTrue(ledger.settle(ledger.admit(req.target,req.body),{"prompt_tokens":12,"completion_tokens":25,"total_tokens":37}))
        with stopped(h.app,h.st):
            receipt=ledger.checkpoint()
            sealed=h.h/"sealed100";shutil.copytree(h.st,sealed)
            anchor=root/"latest.json"
            anchor.write_text(json.dumps({"charge":receipt,"files":digests(h.st)}),"ascii");anchor.chmod(0o400)
        # The immutable floor is read outside both snapshots and is not recalculated during verification.
        fixed=json.loads(anchor.read_text("ascii"))
        self.assertEqual(set(fixed["files"]),SIX)
        self.assertEqual(fixed["files"],digests(sealed))
        self.assertNotEqual(fixed["files"],digests(earlier))
        with self.assertRaises(ValueError):
            next_budget.SuccessorLedger.open_checked(earlier/next_budget.NAME,floor=fixed["charge"],origin=BASE,yuan=1)
        (sealed/"INSPECTION_ONLY").touch(mode=0o400)
        for p in sealed.iterdir(): p.chmod(0o400)
        sealed.chmod(0o500)
        try:
            self.assertEqual(next_budget.inspect_checkpoint(sealed/next_budget.NAME,floor=fixed["charge"]),fixed["charge"])
            with self.assertRaises((ValueError,sqlite3.Error)):
                next_budget.SuccessorLedger.open_checked(sealed/next_budget.NAME,floor=fixed["charge"],origin=BASE,yuan=1)
            self.assertEqual(digests(sealed),fixed["files"])
            self.assertEqual({p.name for p in sealed.iterdir()},SIX|{"INSPECTION_ONLY"})
        finally:
            sealed.chmod(0o700)
            for p in sealed.iterdir(): p.chmod(0o600)
        # Writable scratch copies originating from inspection are also non-bootable.
        with self.assertRaises((ValueError,sqlite3.Error)):
            next_budget.SuccessorLedger.open_checked(sealed/next_budget.NAME,floor=fixed["charge"],origin=BASE,yuan=1)

    def test_business_withdrawal_changes_whole_service_floor_without_changing_money(self):
        from amadeus import daily99_snapshot as whole, web_provider_service as amf
        from uuid import uuid4
        h=self.legacy
        ledger=self.change()
        # Use the real AMF1 store and business mutation, not SQL or fabricated table bytes.
        main=amf._Store(h.st/"cloud.db","cloud")
        target=str(uuid4())
        r=main.apply("agenda",{"op_id":target,"title":"synthetic audit","date":"2026-12-26"})
        self.assertEqual([a["id"] for a in r["agenda"]],[target])
        root=h.h/"outside100";root.mkdir(mode=0o700)
        def freeze(name):
            with stopped(h.app,h.st):
                data=whole._capture_stopped(h.st)
                f=root/(name+".json");f.write_bytes(data);f.chmod(0o400)
                return f,hashlib.sha256(data).hexdigest()
        ea,ed=freeze("before-withdrawal")
        before=h.h/"before-withdrawal";shutil.copytree(h.st,before)
        receipt=ledger.checkpoint()
        self.assertFalse(main.apply("delete",{"op_id":str(uuid4()),"id":target})["agenda"])
        final,expected=freeze("after-withdrawal")
        self.assertEqual(receipt,ledger.checkpoint())
        self.assertNotEqual(ed,expected)
        self.assertEqual(whole.inspect(h.st,anchor=final,expected=expected,for_start=True)["files"],6)
        for state,anchor,wanted in ((before,final,expected),(before,ea,expected),(h.st,final,"0"*64)):
            with self.subTest(state=state.name,anchor=anchor.name,wanted=wanted[:6]):
                with self.assertRaises(ValueError):
                    whole.inspect(state,anchor=anchor,expected=wanted,for_start=True)
        # Even an exact copy without its optional-but-previously-recorded AMC1 must not pass.
        bad=h.h/"incomplete";shutil.copytree(h.st,bad);(bad/"cost-strict.sqlite3").unlink()
        with self.assertRaises(ValueError):whole.inspect(bad,anchor=final,expected=expected)
        # True read-only recovery view: touching or inventing new DB state is not acceptable.
        sealed=h.h/"after-withdrawal";shutil.copytree(h.st,sealed)
        m=sealed/"INSPECTION_ONLY";m.touch(mode=0o400)
        for p in sealed.iterdir():p.chmod(0o400)
        sealed.chmod(0o500)
        try:
            before_hashes=digests(sealed)
            self.assertEqual(whole.inspect(sealed,anchor=final,expected=expected),
                             {"status":"stopped-state-verified","files":6,"inspectionOnly":True,
                              "canDeploy":False,"revision":receipt["revision"]})
            with self.assertRaises(ValueError):whole.inspect(sealed,anchor=final,expected=expected,for_start=True)
            self.assertEqual(digests(sealed),before_hashes)
            self.assertEqual({p.name for p in sealed.iterdir()},SIX|{"INSPECTION_ONLY"})
        finally:
            sealed.chmod(0o700)
            for p in sealed.iterdir():p.chmod(0o600)

    def test_command_line_recovery_can_read_but_never_start_sealed_state(self):
        from amadeus import daily99_snapshot as whole
        import subprocess
        h=self.legacy
        self.change()
        root=h.h/"operator99";root.mkdir(mode=0o700)
        sealed=h.h/"archive99"
        with stopped(h.app,h.st):
            trusted=whole._capture_stopped(h.st)
            # Independent expected value is injected at the operator side, not supplied by the archive.
            anchor=root/"latest.json";anchor.write_bytes(trusted);anchor.chmod(0o400)
            expected=hashlib.sha256(trusted).hexdigest()
            shutil.copytree(h.st,sealed)
        candidate=getattr(self,"candidate_root",Path(__file__).resolve().parents[1])
        def run(action,state,wanted=expected,good=True):
            env={k:v for k,v in os.environ.items() if k not in ("PYTHONPATH","PYTHONHOME")}
            r=subprocess.run([sys.executable,"-B","-X","utf8","-m","amadeus.daily99",action,"--state",str(state),
                              "--anchor",str(anchor),"--expected-sha",wanted],
                             cwd=candidate,env=env,stdin=subprocess.DEVNULL,capture_output=True,timeout=8)
            self.assertEqual(r.returncode==0,good,(r.stdout+r.stderr).decode(errors="replace")[-420:])
            return json.loads(r.stdout) if good else None
        self.assertFalse(run("--check-state",h.st)["inspectionOnly"])
        (sealed/"INSPECTION_ONLY").touch(mode=0o400)
        for p in sealed.iterdir():p.chmod(0o400)
        sealed.chmod(0o500)
        try:
            old=digests(sealed)
            self.assertTrue(run("--inspect",sealed)["inspectionOnly"])
            run("--check-state",sealed,good=False)
            run("--inspect",sealed,wanted="1"*64,good=False)
            self.assertEqual(digests(sealed),old)
            self.assertEqual({p.name for p in sealed.iterdir()},SIX|{"INSPECTION_ONLY"})
        finally:
            sealed.chmod(0o700)
            for p in sealed.iterdir():p.chmod(0o600)
        run("--check-state",sealed,good=False)


def frozen_cli(archive, expected):
    """Developer-only: receive reviewed SHA separately, extract only to a fresh temporary tree."""
    import io
    import tempfile
    import unittest
    import zipfile
    from pathlib import PurePosixPath
    if sys.platform!="linux" or os.geteuid()==0:
        raise ValueError("nonroot Linux file modes required")
    path=Path(archive)
    if not path.is_file() or not 1<=path.stat().st_size<=16*1024*1024:
        raise ValueError("expected small candidate package")
    raw=path.read_bytes()
    if type(expected)!=str or hashlib.sha256(raw).hexdigest()!=expected:
        raise ValueError("candidate does not match independently supplied SHA")
    with tempfile.TemporaryDirectory(prefix="amadeus-audit100-") as d, zipfile.ZipFile(io.BytesIO(raw)) as z:
        names=z.namelist()
        if (len(names)!=len(set(names)) or len(names)>512 or sum(i.file_size for i in z.infolist())>32*1024*1024
                or any(not n or ":" in n or "\\" in n or n.startswith("/") or ".." in PurePosixPath(n).parts for n in names)):
            raise ValueError("unexpected candidate members")
        seal=json.loads(z.read("MANIFEST99.json"))
        if (seal["format"]!="daily99-review-v1" or seal["mode"]!="fresh-loopback-synthetic"
                or seal["canDeploy"] is not False or seal["liveProvider"] is not False):
            raise ValueError("local-only candidate required")
        pins=dict(seal["files"])
        if (len(pins)!=len(seal["files"]) or set(pins)!=(set(names)-{"MANIFEST99.json"})
                or any(hashlib.sha256(z.read(n)).hexdigest()!=sha for n,sha in pins.items())):
            raise ValueError("file manifest mismatch")
        extraction=Path(d)/"candidate";extraction.mkdir(mode=0o700)
        z.extractall(extraction)
        case=StoppedServiceAudit("test_command_line_recovery_can_read_but_never_start_sealed_state")
        case.candidate_root=extraction
        result=unittest.TextTestRunner(verbosity=1).run(unittest.TestSuite([case]))
        if not result.wasSuccessful() or result.skipped:raise SystemExit(1)
        print(json.dumps({"sha256":expected,"members":len(names),"frozenCli":"passed","deployed":False}))


if __name__=="__main__":
    import argparse
    parser=argparse.ArgumentParser(description="Independently audit one sealed local-only Daily99 package.")
    parser.add_argument("--frozen",required=True)
    parser.add_argument("--expected-sha",required=True)
    options=parser.parse_args();frozen_cli(options.frozen,options.expected_sha)

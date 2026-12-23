"""Synthetic UTC+8 QQ cloud ledger; no transport or provider is ever instantiated."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timezone
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import Mock

from amadeus.qq_cloud_budget import DailyQQCloudBudget as Budget

OWNER = "syntheticOwner-Q86"
MODEL = "qwen-flash"
WS = "llm-fixture86"
HOST = WS + ".cn-beijing.maas.aliyuncs.com"
ROUTE = "/compatible-mode/v1/chat/completions"


def utc(when):
    return datetime.fromisoformat(when).replace(tzinfo=timezone.utc).timestamp()


class Budget186(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.file = self.tmp / "synthetic.sqlite"
        self.now = utc("2026-12-23T15:59:59.900")
        self.clock = lambda: self.now

    def create(self, cap=16):
        Budget.initialize(self.file, OWNER, MODEL, WS, cap)
        return self.open()

    def open(self):
        return Budget(self.file, OWNER, self.clock)

    def spend(self, b, key):
        return b.debit(key, MODEL, HOST, ROUTE)

    def test_runtime_cannot_create_regrant_or_open_other_owner(self):
        with self.assertRaisesRegex(ValueError, "cloud_budget_unavailable"):
            self.open()
        self.assertFalse(self.file.exists())
        b = self.create()
        self.assertEqual(b.status(), {"enabled": True, "cap":16, "used":0, "remaining":16,
            "day":"2026-12-23","model":MODEL,"host":HOST,"path":ROUTE})
        with self.assertRaisesRegex(ValueError, "cloud_budget_exists"):
            Budget.initialize(self.file, OWNER, MODEL, WS)
        with self.assertRaisesRegex(ValueError, "cloud_budget_unavailable"):
            Budget(self.file,"synthetic-not-owner")
        self.assertEqual(self.open().status()["used"], 0)

    def test_route_exact_no_arbitrary_domain_model_path_or_rewrite(self):
        b = self.create()
        for m,h,p in ((MODEL,HOST.upper(),ROUTE),(MODEL,"ws-other.cn-beijing.maas.aliyuncs.com",ROUTE),
                      (MODEL, "https://" + HOST, ROUTE),(MODEL,HOST,ROUTE + "?x=1"),
                      ("qwen3.8-flash",HOST,ROUTE), ([],HOST,ROUTE), (MODEL,HOST,None)):
            with self.subTest(m=m,h=h,p=p),self.assertRaisesRegex(ValueError,"cloud_route_mismatch"):
                b.debit("event",m,h,p)
        self.assertEqual(b.status()["used"], 0)
        self.spend(b,"event")

    def test_init_rejects_bad_caps_or_grants_without_file(self):
        for cap,model,workspace in ((True,MODEL,WS),(0,MODEL,WS),(17,MODEL,WS),(2,"arbitrary",WS),
                                    (16,MODEL,"llm-fixture/path"),(16,MODEL,"llm-"+"x"*61)):
            with self.assertRaisesRegex(ValueError,"invalid_cloud_authorization"):
                Budget.initialize(self.file,OWNER,model,workspace,cap)
            self.assertFalse(self.file.exists())

    def test_exactly_16_shared_requests_even_at_night_no_refund_on_unknown_result(self):
        b = self.create()
        self.now = utc("2026-12-22T16:04:00")  # 00:04 locally; not quiet hours
        provider = Mock(side_effect=TimeoutError("synthetic ambiguous result"))
        self.spend(b,"reactive:uncertain")
        with self.assertRaises(TimeoutError):
            provider()
        with self.assertRaisesRegex(ValueError,"cloud_request_already_spent"):
            self.spend(self.open(),"reactive:uncertain")
        for i in range(15):
            self.spend(self.open(), ("reactive:" if i%2 else "proactive:") + str(i))
        self.assertEqual(self.open().status()["remaining"], 0)
        with self.assertRaisesRegex(ValueError,"cloud_quota_exhausted"):
            self.spend(b,"proactive:seventeenth")
        self.assertEqual(self.open().status()["used"],16)
        provider.assert_called_once()

    def test_process_exit_immediately_after_debit_keeps_uncertain_slot_spent(self):
        b = self.create()
        # Separate execution process dies after commit, before any outbound request/acknowledgement.
        program = ("import os,sys; from amadeus.qq_cloud_budget import DailyQQCloudBudget as B; "
                   "b=B(sys.argv[1],sys.argv[2],lambda:float(sys.argv[3])); "
                   "b.debit('uncertain-process',*sys.argv[4:]); os._exit(19)")
        child = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", program, str(self.file),
                                OWNER, str(self.now), MODEL, HOST, ROUTE], cwd=Path(__file__).resolve().parents[1],
                               capture_output=True, timeout=15)
        self.assertEqual(child.returncode,19,child.stderr)
        self.assertEqual(self.open().status()["used"],1)
        with self.assertRaisesRegex(ValueError,"cloud_request_already_spent"):
            self.spend(b,"uncertain-process")

    def test_utc8_midnight_restarts_and_old_event_stays_spent(self):
        b = self.create(cap=1)
        self.spend(b,"reactive:day1")
        self.now = utc("2026-12-23T16:00:00.000")
        self.assertEqual(self.open().status()["day"],"2026-12-24")
        self.assertEqual(self.open().status()["used"],0)
        with self.assertRaisesRegex(ValueError,"cloud_request_already_spent"):
            self.spend(self.open(),"reactive:day1")
        self.spend(self.open(),"proactive:day2")
        self.assertEqual(self.open().status()["remaining"],0)

    def test_rollback_fails_closed_across_day_and_never_refills_inside_same_day(self):
        b = self.create(cap=2)
        self.spend(b,"first")
        self.now = utc("2026-12-23T15:10:00")
        self.assertEqual(self.open().status()["remaining"],1)
        self.now = utc("2026-12-23T16:02:00")
        self.spend(b,"next")
        self.now = utc("2026-12-23T15:55:00")
        with self.assertRaisesRegex(ValueError,"cloud_clock_rollback"):
            self.spend(self.open(),"backdated")
        self.assertFalse(b.status()["enabled"])
        self.assertEqual(b.status()["remaining"],0)
        self.now = utc("2026-12-23T16:03:00")
        self.assertEqual(b.status()["remaining"],1)

    def test_independent_connections_race_shared_quota_and_global_key(self):
        b = self.create()
        def attempt(key):
            try:
                self.spend(self.open(),key)
                return "debited"
            except ValueError as e:
                return str(e)
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(attempt,["same"]*6))
            self.assertEqual(results.count("debited"),1)
            self.assertEqual(results.count("cloud_request_already_spent"),5)
            results = list(pool.map(attempt,["distinct:"+str(i) for i in range(24)]))
            self.assertEqual(results.count("debited"),15)
            self.assertEqual(results.count("cloud_quota_exhausted"),9)
        self.assertEqual(b.status()["used"],16)

    def test_revoke_persists_and_no_implicit_reactivate_or_refund(self):
        b = self.create()
        self.spend(b,"example")
        b.revoke()
        self.open().revoke()
        self.assertEqual(self.open().status()["used"],1)
        self.assertEqual(self.open().status()["remaining"],0)
        with self.assertRaisesRegex(ValueError,"cloud_not_authorized"):
            self.spend(b,"new")
        self.now += 86400
        self.assertFalse(self.open().status()["enabled"])
        with self.assertRaisesRegex(ValueError,"cloud_budget_exists"):
            Budget.initialize(self.file,OWNER,MODEL,WS)

    def test_only_identifiers_in_private_file_are_digests(self):
        b = self.create()
        key = "reactive:synthetic-platform-id-never-stored"
        self.spend(b,key)
        raw = self.file.read_bytes()
        self.assertNotIn(OWNER.encode(),raw)
        self.assertNotIn(key.encode(),raw)
        with closing(sqlite3.connect(self.file)) as db:
            self.assertEqual(db.execute("select typeof(id),length(id),day,slot from spent").fetchone(),
                             ("blob",32,"2026-12-23",1))
        for invalid in ("raw QQ text","a"*193,"../path","",b"binary",None,True):
            with self.assertRaisesRegex(ValueError,"invalid_cloud_request"):
                self.spend(b,invalid)
        self.assertEqual(b.status()["used"],1)

    def test_missing_or_corrupt_store_not_reinitialized_on_request(self):
        b = self.create()
        self.file.unlink()
        with self.assertRaisesRegex(ValueError,"cloud_budget_unavailable"):
            self.spend(b,"one")
        self.assertFalse(self.file.exists())
        self.file.write_bytes(b"synthetic-corrupt")
        self.file.chmod(0o600)
        with self.assertRaisesRegex(ValueError,"cloud_budget_unavailable"):
            self.open()
        self.assertEqual(self.file.read_bytes(),b"synthetic-corrupt")

    def test_invalid_clock_never_admits(self):
        b=self.create()
        for when in (None,True,float("inf"),float("nan"),"tomorrow"):
            self.now=when
            with self.assertRaisesRegex(ValueError,"cloud_clock_invalid"):
                self.spend(b,"test")
        self.now = utc("2026-12-23T15:59:59")
        self.assertEqual(b.status()["used"],0)

    @unittest.skipUnless(os.name=="posix","POSIX filesystem mode/symlink contract")
    def test_insecure_directory_file_or_link_rejected(self):
        self.tmp.chmod(0o755)
        try:
            with self.assertRaisesRegex(ValueError,"cloud_budget_unavailable"):
                self.create()
        finally:
            self.tmp.chmod(0o700)
        b=self.create()
        self.file.chmod(0o640)
        with self.assertRaisesRegex(ValueError,"cloud_budget_unavailable"):
            self.spend(b,"unsafe-mode")
        self.file.chmod(0o600)
        link=self.tmp/"hardlink"
        os.link(self.file,link)
        with self.assertRaisesRegex(ValueError,"cloud_budget_unavailable"):
            self.spend(b,"unsafe-link")
        link.unlink()
        link.symlink_to(self.file)
        with self.assertRaisesRegex(ValueError,"cloud_budget_unavailable"):
            Budget(link,OWNER,self.clock)

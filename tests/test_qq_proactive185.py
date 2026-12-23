"""Synthetic local clock + isolated outbox for owner-authorized full-day #185 policy."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from amadeus.qq_proactive import Candidate, Policy, QQProactiveOutbox


TZ = timezone(timedelta(hours=8))


def full_day():
    return Policy(daily_cap=16,quiet_start=None,quiet_end=None,cooldown_seconds=0)


class DailyPolicy185Tests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name)/"qq.sqlite"
        # At this moment 15:59 UTC is still the same UTC day as 16:00.
        self.now = int(datetime(2026,12,23,23,59,59,tzinfo=TZ).timestamp())
        self.owner = "synthetic-owner"
        self.sources = {}
        self.sends = []
        self.restart()
        self.box.set_enabled(self.owner,True)

    def restart(self,policy=None):
        self.box = QQProactiveOutbox(self.path,self.owner,clock=lambda:self.now,
                                     policy=policy if policy is not None else full_day())

    def queue(self,i):
        c = Candidate("interest",str(i),"v1",self.now+2*86400,"合成提醒"+str(i))
        self.sources[c.kind,c.source_id]=c
        return self.box.offer(self.owner,c)

    def send(self,receipt="synthetic-receipt",permitted=True):
        def transport(owner,text,token):
            self.sends.append(token)
            return receipt
        return self.box.dispatch(self.owner,resolve=lambda k,i:self.sources.get((k,i)),
                                 permitted=lambda _:permitted,send=transport)

    def test_defaults_and_explicit_window(self):
        default = Policy()
        self.assertEqual((default.daily_cap,default.quiet_start,default.quiet_end,
                          default.cooldown_seconds,default.recent_activity_seconds),(1,22,8,14400,1800))
        mid = self.now - 86399
        for h in range(24):
            quiet,t0 = full_day().window(mid + h*3600)
            self.assertIs(quiet,False)
            self.assertEqual(t0,mid)
            self.assertEqual(default.window(mid+h*3600)[0],h<8 or h>=22)

    def test_invalid_controls_fail_closed(self):
        for kwargs in ({"quiet_start":None},{"quiet_end":None},{"quiet_start":8},
                       {"quiet_start":False},{"quiet_end":True},{"quiet_start":"22"},{"quiet_end":24},
                       {"daily_cap":True},{"daily_cap":0},{"daily_cap":3},{"daily_cap":17},
                       {"cooldown_seconds":False},{"cooldown_seconds":-1},{"cooldown_seconds":1},
                       {"recent_activity_seconds":0},{"utc_offset_minutes":False}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                Policy(**kwargs)

    def test_16th_17th_restart_and_beijing_midnight(self):
        for i in range(18):
            self.assertEqual(self.queue(i),"queued")
        for _ in range(15):
            self.assertEqual(self.send(),"sent")
        self.restart()
        # Unknown receipt consumes the 16th attempt, even if immediately retried.
        self.assertEqual(self.send(receipt=None),"uncertain")
        self.restart()
        self.assertEqual(self.queue(15),"duplicate")
        self.assertEqual(self.send(),"daily_limit")
        self.now += 1
        self.assertEqual(datetime.fromtimestamp(self.now,timezone.utc).hour,16)
        self.assertEqual(self.send(),"sent")
        self.assertEqual(self.send(),"sent")
        self.assertEqual(len(self.sends), len(set(self.sends)))
        self.assertEqual(self.box.status(self.owner)["counts"],{"sent":17,"uncertain":1})

    def test_upgrade_and_rollback_do_not_reset_usage(self):
        # Simulates an existing conservative ledger opened with the new config.
        self.now -= 10*3600
        self.restart(Policy())
        for i in range(18):
            self.queue(i)
        self.assertEqual(self.send(),"sent")
        self.assertEqual(self.send(),"daily_limit")
        self.restart()
        for _ in range(15):
            self.assertEqual(self.send(),"sent")
        self.assertEqual(self.send(),"daily_limit")
        self.restart(Policy())
        self.assertEqual(self.send(),"daily_limit")

    def test_full_day_keeps_recent_activity_and_sources(self):
        self.queue(0)
        self.queue(1)
        self.box.note_activity(self.owner)
        self.now += 1799
        self.assertEqual(self.send(),"recent_activity")
        self.sources.pop(("interest","0"))
        self.now += 1
        self.assertEqual(self.send(permitted=False),"unconfirmed_permission")
        self.assertEqual(self.send(),"sent")
        self.assertEqual(self.box.status(self.owner)["counts"],{"cancelled":1,"sent":1})
        self.now -= 4
        self.assertEqual(self.send(),"clock_rollback")

    def test_concurrent_final_slot_only_once(self):
        for i in range(25):
            self.queue(i)
        for _ in range(15):
            self.assertEqual(self.send(),"sent")
        with ThreadPoolExecutor(8) as pool:
            results=list(pool.map(lambda _:self.send(),range(8)))
        self.assertEqual(results.count("sent"),1)
        self.assertEqual(results.count("daily_limit"),7)
        self.assertEqual(len(set(self.sends)),16)


if __name__ == "__main__":
    unittest.main()

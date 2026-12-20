from hashlib import sha256
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from amadeus.p9_pilot_desktop import BundleClient, DesktopPilotWindow, Rejected


class Fake:
    def __init__(self):
        self.calls=[]
        self.day=2; self.seq=1; self.rev=1
        self.uncertain=False
        self.epoch="a"*32
        self.revoked=False; self.acked=False

    def call(self, material, port, op, **kw):
        self.calls.append((op,kw))
        if op=="health":
            return {"epoch":self.epoch}
        if op=="checkpoint":
            return {"device":"desktop-fixture","lineage":self.epoch,"client_seq":self.seq,
                    "retired":["sample-appointment"] if self.revoked else []}
        if op=="sync":
            records=[] if self.revoked else [{"subject":"sample-appointment","revision":self.rev,
                       "seq":self.seq,"payload":{"day_offset":self.day,"phase":"planned"}}]
            if records and self.rev > 1:
                records.insert(0, {"subject":"sample-appointment", "revision":1, "seq":1,
                                   "payload":{"day_offset":2, "phase":"planned"}})
            kind="events"
            if self.revoked and not self.acked:
                kind="revocations"
                records=[{"subject":"sample-appointment","revision":self.rev,"seq":self.seq}]
            return {"kind":kind,"records":records,"more":False}
        if op=="ack":
            self.acked=True
            return {"acknowledged":kw["through"]}
        if self.uncertain:
            self.uncertain=False
            raise Rejected()
        if kw["revision"]!=self.rev or kw["sequence"]!=self.seq+1:
            raise Rejected(409,"revision_conflict")
        self.seq+=1; self.rev+=1
        if op=="revoke":
            self.revoked=True
        elif op=="put":
            self.day=kw["day"]
        return {"revision":self.rev}


class DesktopPilotTest(unittest.TestCase):
    def test_bundle_executes_verified_private_copy_and_scrubs_tls_environment(self):
        with TemporaryDirectory() as folder:
            folder=Path(folder).resolve()
            bundle=folder/"bundle.pyz"
            material=folder/"material"
            material.mkdir()
            payload=b"synthetic test executable"
            bundle.write_bytes(payload)
            staged=[]

            def stub(args,**opts):
                path=Path(args[3])
                self.assertNotEqual(path,bundle)
                self.assertEqual(path.read_bytes(),payload)
                self.assertNotIn("SSLKEYLOGFILE",opts["env"])
                self.assertNotIn("OPENSSL_CONF",opts["env"])
                self.assertNotIn("SSL_CERT_FILE",opts["env"])
                self.assertNotIn("SSL_CERT_DIR",opts["env"])
                self.assertEqual(args[-1],"health")
                staged.append(path)
                return SimpleNamespace(returncode=0,stdout=b'{"status":200,"response":{},"production_ready":false}')

            with (patch("amadeus.p9_pilot_desktop.BUNDLE_SHA256",sha256(payload).hexdigest()),
                  patch.dict(os.environ,{k:"fixture" for k in
                             ("SSLKEYLOGFILE","OPENSSL_CONF","SSL_CERT_FILE","SSL_CERT_DIR")}),
                  patch("amadeus.p9_pilot_desktop.subprocess.run",side_effect=stub)):
                self.assertEqual(BundleClient(bundle).call(material,48191,"health"),{})
                self.assertFalse(staged[0].exists())
                bundle.write_bytes(b"changed")
                with self.assertRaisesRegex(Rejected,"bundle_digest"):
                    BundleClient(bundle).call(material,48191,"health")
                self.assertEqual(len(staged),1)

    def test_explicit_conflict_retry_and_revoke_acks(self):
        try:
            root=tk.Tk()
        except tk.TclError:
            self.skipTest("Tk display not available")
        root.withdraw()
        window=DesktopPilotWindow(root)
        self.addCleanup(window.close)
        fake=window.client=Fake()

        def settle():
            end=monotonic()+5
            while window.busy and monotonic()<end:
                root.update()
                sleep(.01)
            self.assertFalse(window.busy)

        with TemporaryDirectory() as folder:
            window.material.set(str(Path(folder).resolve()))
            window.connect_btn.invoke(); settle()
            self.assertEqual([op for op,_ in fake.calls],["health","checkpoint"])
            window.sync_btn.invoke();settle()
            window.subject.set("sample-project")
            self.assertTrue(window.stage_btn.instate(["disabled"]))
            window.stage_put()
            self.assertIsNone(window.draft)
            window.subject.set("sample-appointment")
            window.day.set("7")
            window.stage_btn.invoke()
            self.assertFalse(any(op=="put" for op,_ in fake.calls))
            self.assertIn("D+2",window.draft_text.get())
            fake.seq=2;fake.rev=2;fake.day=3
            window.confirm_btn.invoke();settle()
            self.assertTrue(window.status.get().startswith("提交被拒绝"))
            self.assertIsNone(window.draft)
            self.assertTrue(window.confirm_btn.instate(["disabled"]))
            window.sync_btn.invoke();settle()
            self.assertEqual(window.rows["sample-appointment"]["payload"]["day_offset"],3)
            window.stage_btn.invoke()
            stable=window.draft.event_id
            fake.uncertain=True
            window.confirm_btn.invoke();settle()
            self.assertTrue(window.uncertain)
            window.confirm_btn.invoke();settle()
            self.assertEqual([kw["event_id"] for op,kw in fake.calls if op=="put"][-2:],[stable,stable])
            self.assertEqual(fake.day,7)
            self.assertIn("当前 D+7 / 原定 D+2", window.projection.get())
            window.revoke_btn.invoke()
            self.assertFalse(fake.revoked)
            window.confirm_btn.invoke();settle()
            self.assertTrue(fake.revoked)
            window.sync_btn.invoke();settle()
            self.assertNotIn("sample-appointment",window.rows)
            self.assertTrue(window.pending_ack)
            self.assertNotIn("D+", window.projection.get())
            self.assertFalse(fake.acked)
            window.ack_btn.invoke();settle()
            self.assertTrue(fake.acked)

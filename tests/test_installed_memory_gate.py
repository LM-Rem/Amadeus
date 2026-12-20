"""Boundary tests without real archives, models or device state."""
from contextlib import redirect_stderr, redirect_stdout
import io
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from research.clients import installed_memory_gate as gate
from tools import build_windows_daily_candidate as daily


class InstalledMemoryGateTests(unittest.TestCase):
    def test_unpinned_label_rejected_before_read(self):
        with patch.object(daily, "_read") as read, self.assertRaisesRegex(ValueError, "daily.PINS"):
            gate.run("../not-a-release")
        read.assert_not_called()

    def test_wrong_bundle_and_manager_rejected_without_executing(self):
        import hashlib
        data = b"synthetic good pinned bytes"
        pins = {n:hashlib.sha256(data).hexdigest() for n in (daily.BUNDLE, daily.MANAGER)}
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"build").mkdir()
            for payloads in ([b"wrong bundle"], [data, b"wrong manager"]):
                with self.subTest(payloads=payloads), patch.object(gate,"ROOT",root), \
                        patch.object(daily,"PINS",pins), patch.object(daily,"_read",side_effect=payloads), \
                        patch.object(gate.subprocess,"run") as child:
                    with self.assertRaisesRegex(ValueError,"digest mismatch"):
                        gate.run()
                    child.assert_not_called()
                    self.assertEqual(list((root/"build").iterdir()), [])

    def test_foreign_product_module_fails_origin_check(self):
        installed = Path("synthetic-install").resolve()
        fake = SimpleNamespace(__file__=str(gate.ROOT/"amadeus/core.py"))
        with patch.dict(gate.sys.modules, {"amadeus.core":fake}):
            with self.assertRaisesRegex(ValueError, "not from verified install"):
                gate.origins(installed)

    def test_checkout_cannot_be_worker(self):
        with self.assertRaises(ValueError):
            gate.replay(gate.ROOT)

    def test_incomplete_source_or_refusal_failure_never_returns_success(self):
        for passed, total, failed, code in (
                (40,40,[],0), (39,40,[{"errors":["source"]}],1),
                (39,40,[{"errors":["refusal"]}],1), (0,0,[],1),
                (40,40,[{"errors":["source"]}],1)):
            with self.subTest(passed=passed, failed=failed), redirect_stdout(io.StringIO()), \
                    patch.object(gate, "run", return_value=dict(passed=passed,total=total,failed=failed)):
                self.assertEqual(gate.main([]), code)

    def test_setup_failure_is_nonzero(self):
        with redirect_stderr(io.StringIO()), patch.object(gate, "run", side_effect=ValueError("wrong ZIP")):
            self.assertEqual(gate.main([]), 2)

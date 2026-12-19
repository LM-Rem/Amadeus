"""Check authenticated lineage used by the independent synthetic Android client."""
from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from amadeus.p9_lab import running_lab
from amadeus.p9_transfer import PrimaryPair
from amadeus.p9_transport import Transport

MOBILE = "mobile-fixture"


def checkpoint(lab, *, epoch=None, token=None):
    client = Transport(lab.port, lab.epoch, token or lab.tokens[MOBILE])
    return client.request("POST", "/checkpoint", {"epoch": epoch or lab.epoch})


class AndroidLabBindingTests(unittest.TestCase):
    def test_standalone_lineage_available_only_after_authorized_checkpoint(self):
        with running_lab() as first, running_lab() as second:
            status, state = checkpoint(first)
            self.assertEqual(status, 200)
            self.assertEqual(state["lineage"], first.epoch)
            self.assertEqual(state["device"], MOBILE)
            denied = checkpoint(first, token=second.tokens[MOBILE])
            self.assertEqual(denied, (401, {"error": "credential_required"}))
            public_health = Transport(first.port, first.epoch, "not-a-credential")
            self.assertEqual(public_health.request("GET", "/health"),
                             (200, {"mode": "synthetic-loopback", "epoch": first.epoch}))
            self.assertNotEqual(state["lineage"], checkpoint(second)[1]["lineage"])

    def test_checkpoint_lineage_survives_cutover_but_does_not_accept_old_epoch(self):
        with TemporaryDirectory() as tmp, ExitStack() as stack:
            pair = PrimaryPair(Path(tmp))
            old = stack.enter_context(running_lab(pair=pair, node="pc"))
            self.assertEqual(checkpoint(old)[1]["lineage"], pair.cluster_id)
            pair.freeze("pc", old.epoch)
            pair.promote("cloud", old.epoch)
            active = stack.enter_context(running_lab(pair=pair, node="cloud"))
            self.assertNotEqual(active.epoch, old.epoch)
            self.assertEqual(checkpoint(old), (503, {"error": "primary_unavailable"}))
            self.assertEqual(checkpoint(active, epoch=old.epoch),
                             (409, {"error": "epoch_mismatch"}))
            status, accepted = checkpoint(active)
            self.assertEqual(status, 200)
            self.assertEqual(accepted["lineage"], pair.cluster_id)
            self.assertEqual(accepted["client_seq"], 0)

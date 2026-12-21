import contextlib
import io
import json
import unittest

from tools import p9_pc_off_review as report


def consistent(source="rehearsal"):
    return dict(report.template(), source=source, same_synthetic_run="yes", independent_host="yes",
                pc_off_during_reschedule="yes", mobile_data_only_during_reschedule="yes",
                reschedule_read="cold-online", withdrawal_read="cold-online",
                phone_target_after_withdrawal="absent", phone_control_after_withdrawal="visible",
                server_target_after_withdrawal="absent", server_control_after_withdrawal="visible",
                server_original_day=2, phone_original_day=2, phone_current_day=7, server_current_day=7,
                server_revision_before=5, server_revision_after_edit=6, server_revision_after_withdrawal=7,
                server_target_mobile_edit_count_delta=1)


class PcOffReportTests(unittest.TestCase):
    def test_blank_and_rehearsal_are_not_field_evidence(self):
        self.assertEqual(report.review(report.template())["status"], "not-run")
        self.assertEqual(report.review(consistent())["status"], "rehearsal-only")

    def test_consistent_field_notes_remain_self_reported(self):
        got = report.review(consistent("field"))
        self.assertEqual(got["status"], "field-notes-consistent")
        self.assertEqual(got["synthetic_counts_revisions_and_days"]["server_revision_after_edit"], 6)
        self.assertFalse(got["independently_verified"])
        self.assertFalse(got["production_ready"])

    def test_same_pc_same_wifi_wrong_run_and_cached_view_do_not_count(self):
        for key, value in (("independent_host", "no"), ("pc_off_during_reschedule", "no"),
                           ("mobile_data_only_during_reschedule", "no"), ("same_synthetic_run", "no"),
                           ("reschedule_read", "cached"), ("reschedule_read", "offline")):
            with self.subTest(key=key, value=value):
                self.assertEqual(report.review(dict(consistent("field"), **{key: value}))
                                 ["pc_off_reschedule"], "inconsistent")

    def test_changed_original_wrong_date_duplicate_or_revision_gap(self):
        for key, value in (("phone_original_day", 7), ("server_current_day", 8),
                           ("server_target_mobile_edit_count_delta", 2), ("server_revision_after_edit", 8)):
            with self.subTest(key=key):
                self.assertEqual(report.review(dict(consistent("field"), **{key: value}))
                                 ["pc_off_reschedule"], "inconsistent")

    def test_withdrawal_is_separate_and_needs_control_and_fresh_read(self):
        for key, value, expected in (
                ("withdrawal_read", "not-run", "incomplete"), ("withdrawal_read", "cached", "inconsistent"),
                ("server_control_after_withdrawal", "absent", "inconsistent"),
                ("phone_target_after_withdrawal", "visible", "inconsistent"),
                ("server_revision_after_withdrawal", 20, "inconsistent")):
            with self.subTest(key=key):
                got = report.review(dict(consistent("field"), **{key: value}))
                self.assertEqual(got["pc_off_reschedule"], "field-notes-consistent")
                self.assertEqual(got["subsequent_withdrawal"], expected)
                self.assertEqual(got["status"], expected)

    def test_no_server_receipt_is_not_observed(self):
        got = report.review(dict(consistent("field"), server_target_mobile_edit_count_delta=None))
        self.assertEqual(got["pc_off_reschedule"], "incomplete")

    def test_strict_inputs(self):
        for bad in (dict(consistent(), note="PRIVATE-DUMMY"), dict(consistent(), schema=True),
                    dict(consistent(), server_revision_before=False), dict(consistent(), server_original_day=32),
                    dict(consistent(), independent_host=["yes"]), {"source": "field"}):
            with self.assertRaises(ValueError):
                report.review(bad)

    def test_cli_and_sensitive_values_never_echo(self):
        def invoke(raw):
            out, err = io.StringIO(), io.StringIO()
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                rc = report.main(["review"], io.BytesIO(raw))
            return rc, out.getvalue(), err.getvalue()

        for raw in (b'{"private":"PRIVATE-DUMMY"}', b'{"source":"PRIVATE-DUMMY","source":"field"}',
                    b"PRIVATE-DUMMY" * 500, b"\xff\xfe", b"[" * 1500):
            rc, out, err = invoke(raw)
            self.assertEqual(rc, 2)
            self.assertNotIn("PRIVATE-DUMMY", out + err)
            self.assertEqual(out, "")
        self.assertEqual(invoke(json.dumps(consistent()).encode())[0], 1)
        raw = json.dumps(consistent("field")).encode("utf-8-sig")
        rc, out, _ = invoke(raw)
        self.assertEqual(rc, 0)
        self.assertFalse(json.loads(out)["production_ready"])


if __name__ == "__main__":
    unittest.main()

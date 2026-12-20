import io
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless
from unittest.mock import patch
from contextlib import redirect_stdout
import json
import os
from zipfile import ZipFile
from hashlib import sha256

from tools import first_story_gate as gate

from tools.first_story_gate import GateFailure, assert_matching_android, main, run_story_tool


class FirstStoryGateTest(TestCase):
    def test_default_targets_match_field_and_standalone_upgrade(self):
        from tools import build_windows_daily_candidate as daily
        from tools import field_acceptance as field
        from research.clients import windows_story_upgrade as upgrade

        opts = gate.prepare().parse_args([])
        self.assertEqual(field.CANDIDATE, "0.1.0-preview.106")
        for role, path in (("windows", opts.after), ("manager", opts.manager)):
            self.assertIn(field.CANDIDATE, path.name)
            self.assertEqual(field.FILES[role][1], daily.PINS[path.name])
            self.assertEqual(path, gate.BASE/"build"/field.FILES[role][0])
        self.assertEqual(opts.before.name, "Amadeus-0.1.0-preview.93.zip")
        with patch.object(upgrade, "run", return_value={}) as run, redirect_stdout(io.StringIO()):
            self.assertEqual(upgrade.main([]), 0)
        self.assertEqual(tuple(gate.BASE/p for p in run.call_args.args),
                         (opts.manager, opts.before, opts.after))


    @skipUnless(os.name == "nt", "Windows release gate")
    def test_daily_mode_is_strict_without_starting_emulator(self):
        for initial, end, expected in (([], [], 0), (["viewer.js"], [], 3), ([], ["viewer.js"], 3)):
            report = {"daily_source_differences": initial, "fingerprints": {"after": "synthetic"}}
            with self.subTest(initial=initial, end=end), redirect_stdout(io.StringIO()) as output, \
                    patch.object(gate, "window_story", return_value=report), \
                    patch.object(gate, "apk_check", return_value={}), \
                    patch.object(gate, "windows_fingerprints", return_value=report["fingerprints"]), \
                    patch.object(gate, "source_differences", return_value=end), \
                    patch.object(gate, "replay") as replay:
                self.assertEqual(main(["--require-daily"]), expected)
                replay.assert_not_called()
                data = json.loads(output.getvalue().splitlines()[-1])
                self.assertEqual(data["local_requested_checks_passed"], expected == 0)
                self.assertFalse(data["production_ready"])

    def test_candidate_cli_refuses_overrides_and_existing_emulators(self):
        args = ["--daily-candidate", "--isolated-emulator", "--require-daily"]
        invalid = [["--daily-candidate"], ["--daily-candidate", "--require-daily"],
                   ["--daily-candidate", "--isolated-emulator"]]
        invalid += [flags + ["--conflict"] for flags in invalid]
        overrides = [args + [flag, value] for flag, value in (
            ("--manager", str(gate.prepare().parse_args([]).manager)), ("--after","new.zip"),
            ("--before","old.zip"), ("--pocket-arm64","a.apk"), ("--pocket-x64","b.apk"),
            ("--sdk","sdk"), ("--java","java.exe"), ("--adb-port","5231"),
            ("--serial","emulator-5616"))]
        invalid += overrides + [flags + ["--conflict"] for flags in overrides]
        for flags in invalid:
            with self.subTest(flags=flags), patch("sys.stderr"), self.assertRaises(SystemExit):
                main(flags)

    @skipUnless(os.name == "nt", "Windows release gate")
    def test_candidate_mode_uses_isolation_and_daily_parity(self):
        for conflict in (False, True):
            with self.subTest(conflict=conflict), redirect_stdout(io.StringIO()) as output, \
                    patch.object(gate, "window_story", return_value={
                        "bridge_source_matches_current_checkout":True, "daily_source_differences":[],
                        "fingerprints":{"after":"a"}}) as window, \
                    patch.object(gate, "apk_check", return_value={"fingerprints":{}}), \
                    patch.object(gate, "windows_fingerprints", return_value={"after":"a"}), \
                    patch.object(gate, "source_differences", return_value=[]), \
                    patch.object(gate, "replay", return_value={"synthetic":True}) as replay:
                args = ["--daily-candidate", "--isolated-emulator", "--require-daily"]
                self.assertEqual(main(args + (["--conflict"] if conflict else [])), 0)
                opts = window.call_args.args[0]
                self.assertEqual((opts.after, opts.manager), gate.candidate_paths())
                self.assertTrue(opts.require_daily)
                self.assertEqual((opts.adb_port, opts.serial, opts.conflict), (5231, "emulator-5616", conflict))
                replay.assert_called_once()
                report = json.loads(output.getvalue().splitlines()[-1])
                self.assertTrue(report["daily_candidate_requested"])
                self.assertEqual(report["conflict_requested"], conflict)
                self.assertFalse(report["production_ready"])
                self.assertEqual(report["steps"]["Daily Windows source parity"]["status"], "passed")

    def test_candidate_pins_versions_and_apks_fail_closed(self):
        from tools import build_windows_daily_candidate as daily
        from tools import field_acceptance as field
        opts = gate.prepare().parse_args(["--daily-candidate", "--isolated-emulator", "--require-daily"])
        version = "0.1.0-preview.999"
        after = gate.OUTPUT/f"Amadeus-{version}.zip"
        manager = gate.OUTPUT/f"Amadeus-Manager-{version}.pyz"
        frozen = {after.name:"a"*64, manager.name:"b"*64}
        with patch.object(daily,"VERSION",version), patch.object(daily,"PINS",frozen):
            # The default .106 pair must not masquerade as the generator's pair.
            with self.assertRaises(GateFailure):
                gate.frozen_identity(opts)
            opts.after, opts.manager = gate.candidate_paths()
            expected = {**field.artifact_identity(), "windows":"a"*64, "manager":"b"*64}
            self.assertEqual(gate.frozen_identity(opts), expected)
            for key in frozen:
                with patch.dict(frozen,{key:""}), self.assertRaises(GateFailure):
                    gate.frozen_identity(opts)
            fingerprints = {"after":"a"*64, "manager":"b"*64, "before":"old"}
            for key in ("after","manager"):
                with patch.object(gate,"windows_fingerprints",return_value={**fingerprints,key:"wrong"}), \
                        patch.object(gate,"run_tool") as run, self.assertRaises(GateFailure):
                    try:
                        gate.window_story(opts)
                    finally:
                        run.assert_not_called()
            # Even if archive digests were accepted, the install report must
            # name exactly the frozen upgrade and its rollback target.
            evidence = dict.fromkeys(("recovered_old_snapshot_plus_latest_deltas", "withdrawal_preserved",
                        "diary_review_work_rebuilt", "memory_schema_migrated", "pointer_only_rollback",
                        "ordinary_and_old_profile_unchanged"), True)
            evidence["versions"] = [gate.OLD, gate.NEW, gate.OLD]
            with patch.object(gate,"windows_fingerprints",return_value=fingerprints), \
                    patch.object(gate,"path_check",side_effect=lambda p,*args:p), \
                    patch.object(gate,"run_tool",return_value=json.dumps(evidence)), \
                    self.assertRaisesRegex(GateFailure,"版本"):
                gate.window_story(opts)
            apks = {"arm64-v8a":expected["pocket-arm64"], "x86_64":expected["pocket-x86_64"]}
            for abi in apks:
                with patch.object(gate,"source_differences",return_value=[]), \
                        self.assertRaisesRegex(GateFailure,"冻结四件"):
                    gate.replay(opts,{**apks,abi:"wrong"},fingerprints)

    def test_bridge_success_does_not_hide_viewer_drift(self):
        self.assertTrue(set(gate.STORY_SOURCES) <= set(gate.DAILY_SOURCES))
        viewer = "clients/live2d/viewer.js"
        self.assertIn(viewer, gate.DAILY_SOURCES)
        with TemporaryDirectory() as temp:
            root = Path(temp)
            bundle = root / "stage.zip"
            with ZipFile(bundle, "w") as out:
                for name in gate.DAILY_SOURCES:
                    (root/name).parent.mkdir(exist_ok=True, parents=True)
                    (root/name).write_bytes(b"current")
                    out.writestr(name, b"current")
            self.assertEqual(gate.source_differences(bundle, gate.DAILY_SOURCES, root), [])
            (root/viewer).write_bytes(b"changed")
            self.assertTrue(gate.bridge_sources_match(bundle, root))
            self.assertEqual(gate.source_differences(bundle, gate.DAILY_SOURCES, root), [viewer])
            (root/viewer).unlink()
            self.assertEqual(gate.source_differences(bundle, gate.DAILY_SOURCES, root), [viewer])

    def test_isolated_emulator_cannot_be_redirected(self):
        for flag, value in (("--serial", "emulator-5616"), ("--adb-port", "5231")):
            with patch("sys.stderr"), self.assertRaises(SystemExit):
                main(["--isolated-emulator", flag, value])
        from research.clients.p9_private_selection_smoke import run_linkclean
        for port, console in ((5037, 5616), (5231, 5617), (5231, 5554)):
            with self.assertRaises(ValueError):
                run_linkclean(port, console, lambda *_: None)

    def test_replay_requires_same_windows_and_both_apks_through_cleanup(self):
        with TemporaryDirectory() as temp:
            opts = gate.prepare().parse_args(["--isolated-emulator"])
            opts.serial, opts.adb_port = "emulator-5616", 5231
            fields = ("before", "after", "manager", "pocket_arm64", "pocket_x64")
            for field in fields:
                file = Path(temp) / getattr(opts, field).name
                file.write_bytes(field.encode())
                setattr(opts, field, file)
            apk = {abi: sha256(getattr(opts, field).read_bytes()).hexdigest()
                   for field, abi in zip(fields[-2:], ("arm64-v8a", "x86_64"))}
            fingerprints = gate.windows_fingerprints(opts)
            def launch(port, console, callback):
                self.assertEqual((port, console), (5231, 5616))
                callback(lambda *a, **k: "Success", lambda _: None, None)
            with patch.object(gate, "X64", opts.pocket_x64), \
                    patch("research.clients.pocket_smoke.run") as seed, \
                    patch.object(gate, "bridge_sources_match", return_value=True), \
                    patch.object(gate, "actual_pocket_story", return_value={"probe": "ok"}) as story, \
                    patch("research.clients.p9_private_selection_smoke.run_linkclean", side_effect=launch):
                self.assertEqual(gate.replay(opts, apk, fingerprints), {"probe": "ok"})
                self.assertTrue(seed.call_args.kwargs["seed_only"])
                for field in fields:
                    file = getattr(opts, field)
                    def changed(*args):
                        file.write_bytes(b"changed")
                        return {"probe": "ok"}
                    story.side_effect = changed
                    with self.subTest(field=field), self.assertRaises(GateFailure):
                        gate.replay(opts, apk, fingerprints)
                    story.reset_mock()
                    with self.assertRaises(GateFailure):
                        gate.replay(opts, apk, fingerprints)
                    story.assert_not_called()
                    file.write_bytes(field.encode())

    def test_conflict_needs_isolation_and_a_matching_windows_build(self):
        with patch("sys.stderr"), self.assertRaises(SystemExit):
            main(["--conflict"])
        opts = gate.prepare().parse_args(["--conflict", "--isolated-emulator"])
        with patch.object(gate, "windows_fingerprints", return_value={"manager":"wrong","after":"wrong"}), patch.object(gate,"run_tool") as run:
            with self.assertRaises(GateFailure):
                gate.window_story(opts)
            run.assert_not_called()

    @skipUnless(os.name == "nt", "Windows release gate")
    def test_conflict_requires_daily_sources_before_emulator(self):
        report = {"bridge_source_matches_current_checkout": True, "daily_source_differences":["viewer.js"]}
        with redirect_stdout(io.StringIO()) as output, patch.object(gate, "window_story", return_value=report), patch.object(gate,"apk_check", return_value={}), patch.object(gate,"replay") as replay:
            self.assertEqual(main(["--isolated-emulator","--conflict"]),3)
            replay.assert_not_called()
        data = json.loads(output.getvalue().splitlines()[-1])
        self.assertTrue(data["conflict_requested"])
        self.assertEqual(data["steps"]["Daily Windows source parity"]["status"], "blocked")

    def test_conflict_proof_and_command_are_specific(self):
        lines = ["Offline reason survived restart; only confirmed plan sent it",
                 "Pocket change count, latest reason, stale dialog removal and muted playback cleared",
                 "Actual Android/Windows journey 1s + same-store DPAPI restore/relaunch"]
        with TemporaryDirectory() as temp:
            file = Path(temp)/"fake.apk"
            file.write_bytes(b"synthetic")
            opts = gate.prepare().parse_args([])
            opts.pocket_x64 = file
            with patch("importlib.util.find_spec",return_value=True), patch("amadeus.speech.TTS_DIR",Path(temp)), patch.object(gate,"X64",file), patch.object(gate,"path_check",side_effect=lambda path,*_:path), patch.object(gate,"bridge_sources_match",return_value=True), patch.object(gate,"run_story_tool") as run:
                digest = sha256(b"synthetic").hexdigest()
                run.return_value = "\n".join(lines)
                self.assertNotIn("conflict_proof",gate.actual_pocket_story(opts,digest))
                self.assertNotIn("--conflict",run.call_args.args[0])
                opts.conflict = True
                both = [gate.CONFLICT_PROOF, gate.SAME_DATE_DELETE_PROOF]
                for incomplete in [lines, both[:1]+lines, both[1:]+lines,
                                   ["not "+both[0], both[1]]+lines,
                                   [both[0], both[1]+" (pending)"]+lines,
                                   both+lines[:-1], both+lines[1:]]:
                    run.return_value = "\n".join(incomplete)
                    with self.assertRaises(GateFailure):
                        gate.actual_pocket_story(opts,digest)
                run.return_value = "\n".join(both+lines)
                evidence = gate.actual_pocket_story(opts,digest)
                self.assertEqual(evidence["conflict_proof"], both[0])
                self.assertEqual(evidence["same_date_delete_proof"], both[1])
                self.assertIn("--conflict",run.call_args.args[0])

    def test_long_story_retains_exact_conflict_marker(self):
        code = "print("+repr("\n".join(gate.CONFLICT_MILESTONES))+"); print('progress\\n'*50)"
        with redirect_stdout(io.StringIO()):
            output = run_story_tool([sys.executable, "-B","-c",code],10)
        for marker in gate.CONFLICT_MILESTONES:
            self.assertIn(marker, output.splitlines())

    def test_compare_abi_signer_and_same_managed_payload(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            def fixture(name, code):
                path = root / name
                with ZipFile(path, "w") as output:
                    output.writestr("AndroidManifest.xml", b"same-header")
                    output.writestr("classes.dex", b"common")
                    output.writestr("classes10.dex", code)
                    output.writestr("lib/the-abi/not-shared", name)
                return path
            a = fixture("arm.apk", b"same")
            b = fixture("x64.apk", b"same")
            c = fixture("stale.apk", b"older")
            assert_matching_android(a,b,("a"*64,),("a"*64,))
            with self.assertRaisesRegex(GateFailure, "签名证书"):
                assert_matching_android(a,b,("a"*64,),("b"*64,))
            with self.assertRaisesRegex(GateFailure, "应用代码"):
                assert_matching_android(a,c,("a"*64,),("a"*64,))

    def test_emulator_requires_explicit_dedicated_serial_and_port(self):
        for args in (["--serial","emulator-5596"], ["--adb-port","5037","--serial","emulator-5596"],
                     ["--adb-port","5205","--serial","physical-device"]):
            with self.subTest(args=args), self.assertRaises(SystemExit), patch("sys.stderr"):
                main(args)

    def test_streamed_story_tail_and_nonzero_exit(self):
        with patch("sys.stdout", new_callable=io.StringIO) as stdout:
            log = run_story_tool([sys.executable, "-B", "-u", "-c", "print('ADB ready'); print('story complete')"], 10)
            self.assertIn("ADB ready", log)
            self.assertIn("story complete", stdout.getvalue())
            with self.assertRaisesRegex(GateFailure, "stage one only"):
                run_story_tool([sys.executable, "-B", "-u", "-c", "print('stage one only'); raise SystemExit(1)"], 10)

    def test_story_requires_the_installed_calendar_and_extractor(self):
        from tools.first_story_gate import STORY_SOURCES, bridge_sources_match
        self.assertIn("amadeus/calendar_reply.py", STORY_SOURCES)
        self.assertIn("amadeus/extraction.py", STORY_SOURCES)
        self.assertIn("amadeus/mobile_agenda.py", STORY_SOURCES)
        with TemporaryDirectory() as temp:
            root = Path(temp)
            (root / "amadeus").mkdir()
            bundle = root / "fixture.zip"
            with ZipFile(bundle, "w") as out:
                for name in STORY_SOURCES:
                    (root / name).write_bytes(b"synthetic")
                    out.writestr(name, b"synthetic")
            self.assertTrue(bridge_sources_match(bundle, root))
            for name in ("amadeus/calendar_reply.py", "amadeus/extraction.py", "amadeus/phone.py", "amadeus/mobile_agenda.py"):
                (root / name).write_bytes(b"changed")
                self.assertFalse(bridge_sources_match(bundle, root))
                (root / name).write_bytes(b"synthetic")

import tempfile
from pathlib import Path
import unittest

from research.voice.kurisu_pilot_data import choose_disjoint, lexical, safe_audio


def row(scene, text, checksum, group="game:demo"):
    return {"source_group": group, "scene": scene, "key": lexical(text), "sha256": checksum}


class KurisuPilotDataTests(unittest.TestCase):
    def test_normalize_without_losing_japanese(self):
        self.assertEqual(lexical("「デモ、ＡＢＣ…」"), "デモabc")
        self.assertEqual(lexical("ﾃﾞﾓ"), "デモ")

    def test_no_reference_or_cross_split_overlap(self):
        train = [row("r", "別の行", "a"), row("train", "参照用", "b"),
                 row("train", "Unseen!", "c"), row("train", "最後の日", "same"),
                 row("held", "隠し行", "d"), row("train", "許可した行", "train"),
                 row("held", "別作品の場面", "unique", group="game:other")]
        val = [row("val", "確認した行", "val"), row("val", "確認した行！", "v2")]
        test = [row("held", "ｕｎｓｅｅｎ", "same")]
        result = choose_disjoint({"train": train, "validation": val, "test": test},
                                 ("game:demo", "r"), "参照用", "ref")
        self.assertEqual([r["sha256"] for r in result["train"]], ["train", "unique"])
        self.assertEqual([r["sha256"] for r in result["validation"]], ["val"])
        self.assertEqual([r["sha256"] for r in result["test"]], ["same"])

    def test_resolves_local_wav_only(self):
        with tempfile.TemporaryDirectory() as work:
            base = Path(work).resolve()
            inside = base / "corpus"
            inside.mkdir()
            good, bad = inside / "good.wav", base / "bad.wav"
            good.touch()
            bad.touch()
            self.assertEqual(safe_audio(good, inside), good)
            with self.assertRaises(ValueError):
                safe_audio(inside / ".." / bad.name, inside)


from hashlib import sha256
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile

from tools import build_windows_conversation_candidate as pre, build_windows_voice_candidate as voice
from tools import build_windows_recovery_candidate as recovery


class VoiceCandidateTest(TestCase):
    def test_pinned_isolated_third_probe_and_no_old_overwrite(self):
        self.check_release(voice,pre.FILENAME)

    def test_recovery_probes_reuse_and_preserve_101(self):
        for name in ("probe_interrupt.py","probe_caption.py","probe_hold.py","check_conversation.py"):
            self.assertEqual(voice.PROBES[name],recovery.PROBES[name])
        self.assertEqual(recovery.PROBES["check_voice.py"],voice.PROBES["__main__.py"])
        self.assertEqual(set(recovery.PROBES)-set(voice.PROBES),
                         {"check_voice.py","probe_avatar_recovery.py","probe_voice_recovery.py"})
        self.check_release(recovery,voice.FILENAME)

    def check_release(self, release, older):
        with TemporaryDirectory() as folder:
            root=Path(folder)
            stage=root/"out"
            stage.mkdir()
            old=stage/older
            old.write_bytes(b"old candidate")
            def write(name, raw):
                path=root/name
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_bytes(raw)
            pins={}
            for name in release.PINS:
                data=b"fixture "+name.encode()
                write(Path("build/windows-preview")/name,data)
                pins[name]=sha256(data).hexdigest()
            for name in {*release.PROBES.values(),release.GUIDE,"deploy/windows-conversation/"+pre.PREFIX+".cmd"}:
                write(name,b"fixture")
            with patch.dict(release.PINS,pins,clear=True):
                out=release.build(root,stage)
                with ZipFile(out) as outer, ZipFile(BytesIO(outer.read(pre.PREFIX+".pyz"))) as checker:
                    self.assertEqual(set(checker.namelist()),{*release.PROBES,"release_pins.py"})
                    values={}
                    exec(checker.read("release_pins.py"),values)
                    self.assertEqual((values["VERSION"],values["PINS"]),(release.VERSION,pins))
                    self.assertEqual(set(outer.namelist()),
                                     {*pins,"README.md","SHA256SUMS",pre.PREFIX+".cmd",pre.PREFIX+".pyz"})
                self.assertEqual(old.read_bytes(),b"old candidate")
                with self.assertRaises(FileExistsError):
                    release.build(root,stage)
                other=root/"other";other.mkdir()
                write(Path("build/windows-preview")/next(iter(pins)),b"old .100 input")
                with self.assertRaisesRegex(ValueError,"digest"):
                    release.build(root,other)
                self.assertEqual(list(other.iterdir()),[])

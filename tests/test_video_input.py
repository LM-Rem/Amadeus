import shutil
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from io import BytesIO

from amadeus.core import Refused
from amadeus.pictures import dimensions
from amadeus.video_input import read_video


class VideoInputTest(unittest.TestCase):
    def test_reject_invalid_or_relative_mp4(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"fake.mp4"
            path.write_bytes(b"x"*80)
            with self.assertRaises(Refused):
                read_video(path)
        with self.assertRaises(Refused):
            read_video("relative.mp4")

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "local ffmpeg not installed")
    def test_ordinary_mp4_with_tail_moov_and_cancellation(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp)/"clip with spaces.mp4"
            subprocess.run(["ffmpeg","-v","error","-f","lavfi","-i",
                            "color=c=red:s=320x180:r=12","-t","2","-c:v","mpeg4",str(path)],
                           check=True, timeout=15)
            preview = read_video(path)
            self.assertEqual(preview.times, (.30, 1.00, 1.64))
            self.assertEqual(dimensions(preview.png), (720,160))
            from PIL import Image
            with Image.open(BytesIO(preview.png)) as sheet:
                for x in (120,360,600):
                    r,g,b = sheet.getpixel((x,65))
                    self.assertGreater(r,240)
                    self.assertLess(max(g,b),10)
            with self.assertRaises(KeyboardInterrupt):
                read_video(path, lambda: True)

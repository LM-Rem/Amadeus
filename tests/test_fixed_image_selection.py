"""Pixel previews share the Windows fixed-disk gate; all sources and bytes are synthetic."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import tkinter as tk
import unittest
from unittest.mock import patch

from amadeus import desktop
from amadeus.core import Refused
from amadeus.local import GEMMA, Ollama
from amadeus.pictures import MAX_FILE, dimensions, load_preview
from amadeus.session import Session
from research.personality.model_trial import panel


@unittest.skipUnless(os.name=="nt","Windows selection and hidden Tk")
class FixedImageTest(unittest.TestCase):
    def test_nonordinary_path_stops_before_any_file_handle(self):
        paths=(r"\\server.invalid\folder\safe.png",r"\\?\D:\safe.png","relative.PNG",
               r"D:\folder\..\safe.png",r"D:\folder\file.png:source",r"D:\NUL.jpeg",
               r"D:\folder. \file.jpg",r"D:\folder\file.pdf")
        with patch("amadeus.document_input._fixed_file") as opened:
            for path in paths:
                with self.subTest(path=path),self.assertRaises(Refused) as rejected:
                    load_preview(None,path)
                self.assertNotIn(path,str(rejected.exception))
            opened.assert_not_called()

    def test_mapped_drive_stops_at_type_check_not_file_or_decode(self):
        with patch("ctypes.WinDLL") as kernel,patch.object(tk,"PhotoImage") as decode:
            api=kernel.return_value
            api.GetDriveTypeW.return_value=4
            with self.assertRaisesRegex(Refused,"映射"):
                load_preview(None,r"Z:\synthetic.jpg")
            api.GetDriveTypeW.assert_called_once_with("Z:\\")
            api.CreateFileW.assert_not_called()
            decode.assert_not_called()

    def test_read_keeps_image_bound_under_short_reads(self):
        with TemporaryDirectory(prefix="image-input-bound-") as folder:
            png=Path(folder)/"data.png"
            png.write_bytes(panel(False))
            with patch("amadeus.document_input.os.read",side_effect=[b"x"*MAX_FILE,b"z"]) as read, \
                 patch.object(tk,"PhotoImage") as decode:
                with self.assertRaisesRegex(Refused,"图片过大"):
                    load_preview(None,png)
                self.assertEqual([c.args[1] for c in read.call_args_list],[MAX_FILE+1,1])
                self.assertEqual(len({c.args[0] for c in read.call_args_list}),1)
                decode.assert_not_called()

    def test_normal_synthetic_local_png_and_jpeg_still_preview(self):
        try:
            from PIL import Image
        except ImportError:
            Image=None
        with TemporaryDirectory(prefix="local-image-preview-") as folder:
            base=Path(folder)
            root=tk.Tk()
            root.withdraw()
            try:
                path=base/"panel.PNG"
                binary=panel(False)
                path.write_bytes(binary)
                snapshot,photo=load_preview(root,path)
                self.assertEqual(dimensions(snapshot),(photo.width(),photo.height()))
                self.assertEqual(path.read_bytes(),binary)
                if Image is not None:
                    jpeg=base/"panel.JPG"
                    picture=Image.new("RGB",(80,42),(88,30,220))
                    exif=picture.getexif()
                    exif[274]=6
                    exif[270]="SYNTHETIC_INPUT_TAG"
                    picture.save(jpeg,format="JPEG",exif=exif,quality=95)
                    jpeg_bytes=jpeg.read_bytes()
                    cropped,converted=load_preview(root,jpeg)
                    self.assertEqual(dimensions(cropped),(42,80))
                    self.assertEqual((converted.width(),converted.height()),(42,80))
                    self.assertNotIn(b"SYNTHETIC_INPUT_TAG",cropped)
                    self.assertEqual(jpeg.read_bytes(),jpeg_bytes)
            finally:
                root.destroy()

    def test_refusal_in_main_window_preserves_draft_and_never_asks_model(self):
        with TemporaryDirectory(prefix="local-image-window-") as folder:
            root=tk.Tk()
            root.withdraw()
            provider=Ollama(GEMMA)
            session=Session(Path(folder)/"synthetic.sqlite",provider)
            with patch.object(desktop,"attach_window_layout",return_value=None):
                window=desktop.Window(root,session)
            try:
                end=monotonic()+4
                while window.busy and monotonic()<end:
                    root.update()
                    sleep(.004)
                self.assertFalse(window.busy)
                window.entry.insert(0,"合成问图草稿")
                for message in ("不支持网络、映射或可移动磁盘。","不支持链接、云占位或非普通本机文件。"):
                    with self.subTest(message=message), \
                         patch.object(desktop.filedialog,"askopenfilename",return_value=r"D:\fixture.png"), \
                         patch("amadeus.document_input._fixed_file",side_effect=ValueError(message)), \
                         patch.object(desktop.messagebox,"showerror") as shown, \
                         patch.object(provider,"stream") as stream, \
                         patch.object(session,"request",wraps=session.request) as request:
                        window.picture_btn.invoke()
                        root.update()
                        shown.assert_called_once()
                        self.assertEqual(shown.call_args.args,("图片未发送",message))
                        self.assertEqual(window.entry.get(),"合成问图草稿")
                        self.assertIsNone(window.picture_dialog)
                        stream.assert_not_called()
                        self.assertNotIn("picture",[c.args[0] for c in request.call_args_list])
            finally:
                window.close()
                window.speaker.close()
                session.worker.join(4)
                self.assertFalse(session.worker.is_alive())


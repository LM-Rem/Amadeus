"""P7 crop through hidden Windows Tk; no personal files, no sockets, no model."""
from base64 import b64decode
from contextlib import closing
from io import BytesIO
import json
import os
from pathlib import Path
import sqlite3
import struct
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import tkinter as tk
import unittest
from unittest.mock import patch
import zlib

from amadeus import desktop
from amadeus.local import GEMMA, Ollama
from amadeus.pictures import dimensions, load_preview
from amadeus.session import Session

MARK = b"SYNTHETIC-CROP-EXCLUDE-METADATA"
QUESTION = "只看当前确认的合成图片。"


@unittest.skipUnless(os.name == "nt", "Windows actual Tk, synthetic static images")
class PictureCropTest(unittest.TestCase):
    def setUp(self):
        work = Path(self.enterContext(TemporaryDirectory(prefix="p7-crop-")))
        self.file, self.db = work/"synthetic-original.png", work/"sample.sqlite"
        self.root = tk.Tk()
        self.root.attributes("-alpha", 0)
        self.errors, self.requests = [], []
        self.root.report_callback_exception = lambda _, e, __: self.errors.append(e)
        original = tk.Toplevel.__init__

        def hide(instance, *args, **kwargs):
            original(instance,*args,**kwargs)
            instance.attributes("-alpha",0)

        self.enterContext(patch.object(tk.Toplevel, "__init__", hide))
        self.enterContext(patch("socket.socket.connect", side_effect=AssertionError("unexpected network")))
        self.provider = Ollama(GEMMA)
        self.enterContext(patch.object(self.provider,"stream",side_effect=self.respond))
        self.session = Session(self.db,self.provider)
        with patch.object(desktop,"attach_window_layout",return_value=None):
            self.win = desktop.Window(self.root,self.session)
        self.addCleanup(self.shutdown)
        self.until(lambda: not self.win.busy)
        self.win.entry.insert(0,QUESTION)

    def shutdown(self):
        self.win.close()
        self.win.speaker.close()
        self.session.worker.join(4)
        self.assertFalse(self.session.worker.is_alive())

    def respond(self, body, emit):
        self.requests.append(json.loads(body))
        emit("選んだ範囲を確認したよ。｜已查看选中的区域。")

    def until(self, predicate):
        end = monotonic()+5
        while monotonic() < end:
            self.root.update()
            if self.errors:
                raise self.errors.pop(0)
            if predicate():
                return
            sleep(.005)
        self.fail("window did not reach expected state")

    def solid(self, width=901, height=505, altered=False):
        photo = tk.PhotoImage(master=self.root,width=width,height=height)
        photo.put("#00fa00" if altered else "#b100cc",to=(0,0,width,height))
        if not altered and width > 522:
            photo.put("#e41a35",to=(202,162,522,362))
        raw = self.root.tk.call(str(photo),"data","-format","png")
        blob = b"tEXt" + b"Comment\0" + MARK
        self.file.write_bytes(raw[:33]+struct.pack(">I",len(blob)-4)+blob+
                              struct.pack(">I",zlib.crc32(blob))+raw[33:])
        return self.file.read_bytes()

    @staticmethod
    def button(win, label):
        return next(x for x in win.winfo_children() if isinstance(x,tk.Button) and x["text"]==label)

    def open(self):
        with patch.object(desktop.filedialog,"askopenfilename",return_value=str(self.file)):
            self.win.picture_btn.invoke()
        preview = self.win.picture_dialog
        self.assertIsNotNone(preview)
        self.root.update()
        return preview

    def start_crop(self, preview, p1, p2):
        self.button(preview,"裁剪图片…").invoke()
        tool, = [w for w in preview.winfo_children() if isinstance(w,tk.Toplevel)]
        self.root.update()
        board, = [w for w in tool.winfo_children() if isinstance(w,tk.Canvas)]
        self.assertEqual(self.button(tool,"应用选区")["state"],"disabled")
        board.event_generate("<ButtonPress-1>",x=p1[0],y=p1[1])
        board.event_generate("<B1-Motion>",x=p2[0],y=p2[1])
        board.event_generate("<ButtonRelease-1>",x=p2[0],y=p2[1])
        self.root.update()
        return tool

    def contents(self):
        with closing(sqlite3.connect(self.db)) as db:
            return (db.execute("SELECT png FROM pictures").fetchall(),
                    db.execute("SELECT question FROM turns").fetchall())

    def sent(self):
        body, = self.requests
        system, user = body["messages"]
        self.assertNotIn("images",system)
        self.assertEqual(user["content"],QUESTION)
        raw, = user["images"]
        sent = b64decode(raw,validate=True)
        self.assertNotIn(MARK,sent)
        self.assertNotIn(self.file.name,json.dumps(body))
        picture, question = self.contents()
        self.assertEqual(picture,[(raw,)])
        self.assertEqual(question,[("【图片】"+QUESTION,)])
        return sent

    @staticmethod
    def displayed(win):
        frame, = [w for w in win.winfo_children() if isinstance(w,tk.Frame)]
        thumb, = [w for w in frame.winfo_children() if isinstance(w,tk.Label)]
        return thumb

    def test_crop_only_transmits_and_persists_the_exact_scaled_png_rectangle(self):
        before = self.solid()
        preview = self.open()
        label = self.displayed(preview)
        self.assertIn("原尺寸",label["text"])
        label.event_generate("<Button-1>", x=1,y=1)
        self.root.update()
        detail, = [w for w in preview.winfo_children() if isinstance(w,tk.Toplevel)]
        self.root.tk.call(detail.protocol("WM_DELETE_WINDOW"))
        tool = self.start_crop(preview,(261,181),(101,81))
        self.assertEqual(self.button(tool,"应用选区")["state"],"normal")
        # Sending directly while the crop tool has focus must not even queue a model.
        self.button(preview,"发送图片并保存问答").invoke()
        self.assertFalse(self.requests)
        self.button(tool,"应用选区").invoke()
        self.assertFalse(self.requests)
        self.assertEqual(self.file.read_bytes(),before)
        chosen = self.displayed(preview)
        self.assertEqual(chosen["text"],"320 × 200")
        self.assertEqual(chosen.image.get(0,0),(228,26,53))
        self.assertEqual(chosen.image.get(319,199),(228,26,53))
        self.assertEqual(self.contents(),([],[]))
        self.solid(altered=True)
        self.button(preview,"发送选区并保存问答").invoke()
        self.until(lambda: not self.win.busy)
        sent = self.sent()
        self.assertEqual(dimensions(sent),(320,200))
        view = tk.PhotoImage(master=self.root,data=sent,format="png")
        for x,y in [(0,0),(319,0),(319,199),(0,199)]:
            self.assertEqual(view.get(x,y),(228,26,53))

    def test_cancel_crop_and_restore_original_preview_without_reopening_file(self):
        self.solid(240,120)
        expected, _ = load_preview(self.root,self.file)
        preview = self.open()
        tool = self.start_crop(preview,(20,20),(20,20))
        self.assertEqual(self.button(tool,"应用选区")["state"],"disabled")
        self.button(tool,"取消裁剪").invoke()
        self.assertEqual(self.displayed(preview)["text"],"240 × 120")
        tool = self.start_crop(preview,(10,8),(50,40))
        self.button(tool,"应用选区").invoke()
        self.assertEqual(self.displayed(preview)["text"],"40 × 32")
        self.solid(232,110,altered=True)
        self.button(preview,"恢复整图").invoke()
        self.assertEqual(self.displayed(preview)["text"],"240 × 120")
        self.assertFalse(self.requests)
        self.button(preview,"发送图片并保存问答").invoke()
        self.until(lambda:not self.win.busy)
        self.assertEqual(self.sent(),expected)

    def test_esc_and_private_discard_crop_before_any_send(self):
        self.solid(240,120)
        preview = self.open()
        crop = self.start_crop(preview,(17,11),(125,84))
        self.win.stop()  # Shared handler for Escape and the actual stop button.
        self.assertFalse(preview.winfo_exists())
        self.assertFalse(crop.winfo_exists())
        self.assertEqual(self.win.entry.get(),QUESTION)
        preview = self.open()
        crop = self.start_crop(preview,(17,11),(125,84))
        self.button(crop,"应用选区").invoke()
        self.win.privacy.invoke()
        self.until(lambda:not self.win.busy and self.win.private)
        self.assertFalse(preview.winfo_exists())
        self.assertFalse(self.requests)
        self.assertEqual(self.contents(),([],[]))

    def test_exif_oriented_jpeg_crop_matches_displayed_png_not_file_orientation(self):
        try:
            from PIL import Image
        except ImportError:
            self.skipTest("Optional Pillow missing")
        self.file = self.file.with_suffix(".jpeg")
        jpg = Image.new("RGB",(100,60),(220,14,18))
        jpg.paste((20,40,233),(50,0,100,60))
        exif = jpg.getexif()
        exif[274] = 6
        exif[270] = MARK.decode()
        source = BytesIO()
        jpg.save(source,format="JPEG",quality=96,exif=exif,subsampling=0)
        data = source.getvalue()
        self.file.write_bytes(data)
        preview = self.open()
        self.assertEqual(self.displayed(preview)["text"],"60 × 100")
        crop = self.start_crop(preview,(11,55),(49,85))
        self.button(crop,"应用选区").invoke()
        self.assertEqual(self.displayed(preview)["text"],"38 × 30")
        self.assertEqual(self.file.read_bytes(),data)
        self.assertFalse(self.requests)
        self.button(preview,"发送选区并保存问答").invoke()
        self.until(lambda:not self.win.busy)
        sent = self.sent()
        self.assertEqual(dimensions(sent),(38,30))
        view = tk.PhotoImage(master=self.root,data=sent,format="png")
        r,g,b = view.get(18,14)
        self.assertTrue(r<30 and g<50 and b>220)


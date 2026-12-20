from types import SimpleNamespace
import tkinter as tk
import unittest
from unittest.mock import patch

from amadeus.mini import MiniWindow


class MiniTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root=tk.Tk()
        except tk.TclError:
            self.skipTest("Tk display unavailable")
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.shared=tk.BooleanVar(master=self.root,value=True)
        self.entry=tk.Entry(self.root)
        self.calls=[]
        self.owner=SimpleNamespace(root=self.root,private=False,busy=False,recorder=None,
                                   stopped=False,action=None,voiced=self.shared,entry=self.entry,
                                   send=lambda:self.calls.append(("send",self.entry.get())),
                                   stop=lambda:self.calls.append(("stop",None)),
                                   mute=lambda:self.calls.append(("mute",self.shared.get())))
        self.mini=MiniWindow(self.owner)
        self.addCleanup(self.mini.close)

    def show(self):
        with patch.object(self.mini.win,"deiconify"),patch.object(self.mini.win,"lift"):
            return self.mini.show()

    def test_caption_modes_clear_and_private_refusal(self):
        self.owner.busy=True
        self.owner.action="review"
        self.assertFalse(self.show())
        self.owner.action="send"
        self.assertTrue(self.show())
        self.assertFalse(self.mini.topmost.get())
        self.assertTrue(self.mini.caption("紙です。","是纸。"))
        self.assertEqual(self.mini.display.get(),"是纸。")
        self.mini.mode.set("both")
        self.mini._render()
        self.assertEqual(self.mini.display.get(),"是纸。\n紙です。")
        self.mini.mode.set("off")
        self.mini._render()
        self.mini.mode.set("zh")
        self.mini._render()
        self.assertEqual(self.mini.display.get(),"")
        self.owner.private=True
        self.assertFalse(self.mini.caption("秘密","机密"))
        self.assertEqual(self.mini.display.get(),"")
        with patch.object(self.root,"deiconify"),patch.object(self.root,"lift"):
            self.assertTrue(self.mini.restore())
        self.assertFalse(self.show())

    def test_existing_entry_and_owner_controls(self):
        self.owner.recorder=object()
        self.assertFalse(self.show())
        self.owner.recorder=None
        with patch.object(self.root,"grab_current",return_value=object()):
            self.assertFalse(self.show())
        self.assertTrue(self.show())
        self.entry.insert(0,"主窗草稿")
        self.mini.entry.insert(0,"小窗文本")
        self.assertEqual(self.mini.send(),"break")
        self.assertEqual(self.calls,[])
        self.entry.delete(0,"end")
        self.mini.send()
        self.assertEqual(self.calls,[("send","小窗文本")])
        self.assertEqual(self.mini.entry.get(),"")
        self.shared.set(False)
        self.mini._mute()
        self.mini.caption("あ"*500,"字"*500)
        self.assertLessEqual(len(self.mini.display.get()),240)
        self.assertEqual(self.mini._stop(),"break")
        self.assertEqual(self.calls[-2:],[("mute",False),("stop",None)])
        self.assertEqual(self.mini.display.get(),"")


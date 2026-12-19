from contextlib import ExitStack
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
import unittest

from amadeus.p9_window import DAYS, ITEM, PrimaryPair, build, running_lab


class DeskTest(unittest.TestCase):
    def test_switching_preserves_unsubmitted_draft_and_withdrawal(self):
        with TemporaryDirectory() as root, ExitStack() as stack:
            try:
                window = tk.Tk()
            except tk.TclError as exc:
                self.skipTest(str(exc))
            window.withdraw()
            stack.callback(window.destroy)
            pair = PrimaryPair(root)
            lab = stack.enter_context(running_lab(pair=pair, node="pc"))
            pc, phone = build(window, Path(root), lab, stack)
            switch, = [child for frame in window.winfo_children() for child in frame.winfo_children()
                       if isinstance(child, tk.Button) and child["text"] == "迁到模拟云端"]
            phone.change.invoke()
            switch.invoke()
            self.assertEqual(switch["text"], "迁回电脑")
            self.assertEqual(phone.replica.view(ITEM)["draft"]["day"], 4)
            self.assertEqual(phone.current["text"], DAYS[1])
            phone.send.invoke()
            pc.send.invoke()
            self.assertEqual(pc.current["text"], DAYS[4])
            pc.remove.invoke()
            pc.send.invoke()
            switch.invoke()
            self.assertEqual(switch["text"], "迁到模拟云端")
            phone.restore.invoke()
            self.assertEqual(phone.current["text"], "已删除")
            self.assertEqual(phone.change["state"], "disabled")

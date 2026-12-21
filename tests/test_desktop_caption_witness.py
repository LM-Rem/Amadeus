"""Caption-gate telemetry is local to the test window and never credits an unmapped view."""
from types import SimpleNamespace
import tkinter as tk
import unittest

from research.clients.desktop_lifecycle import CaptionWitness


class ProbeWindow:
    def __init__(self):
        self.bindings={}
        self.mode="normal"
        self.mapped=True
        self.viewable=True
    def state(self): return self.mode
    def winfo_ismapped(self): return self.mapped
    def winfo_viewable(self): return self.viewable
    def bind(self,key,fn,add=None):
        if add!="+":
            raise AssertionError("test probe cannot replace production bindings")
        self.bindings[key]=fn
    def event(self,name,widget=None):
        self.bindings["<"+name+">"](SimpleNamespace(widget=self if widget is None else widget))


class CaptionWitnessTest(unittest.TestCase):
    def test_unmapped_delivery_cannot_credit_visible_caption(self):
        root=ProbeWindow()
        probe=CaptionWitness(root)
        probe.begin()
        root.mode,root.mapped,root.viewable="iconic",False,False
        root.event("Unmap")
        probe.received_line(probe.layout(),caption_stored=False)
        self.assertFalse(probe.eligible_caption("stale synthetic caption",ordinary=True))
        snapshot=probe.snapshot()
        self.assertEqual(snapshot["classification"],"window_not_viewable_at_lines")
        self.assertEqual(snapshot["window"],{"wm":"iconic","mapped":False,"viewable":False})
        self.assertEqual([row["event"] for row in snapshot["recent_root_events"]],["Unmap"])
        self.assertNotIn("stale synthetic caption",repr(snapshot))

    def test_unmap_after_eligible_caption_and_focus_only_are_distinguished(self):
        root=ProbeWindow()
        probe=CaptionWitness(root)
        probe.begin()
        root.event("FocusOut")
        root.event("Unmap",widget=object())
        probe.received_line(probe.layout(),caption_stored=True)
        self.assertTrue(probe.eligible_caption(True,ordinary=True))
        self.assertFalse(probe.eligible_caption(True,ordinary=False))
        self.assertEqual(probe.snapshot()["classification"],"eligible_caption_observed")
        root.mode,root.mapped,root.viewable="withdrawn",False,False
        root.event("Unmap")
        self.assertFalse(probe.eligible_caption(True,ordinary=True))
        snapshot=probe.snapshot()
        self.assertEqual(snapshot["classification"],"window_lost_viewability_after_caption")
        self.assertEqual([row["event"] for row in snapshot["recent_root_events"]],["FocusOut","Unmap"])

    def test_absent_line_and_viewable_line_without_caption_are_distinguished(self):
        root=ProbeWindow()
        probe=CaptionWitness(root)
        probe.begin()
        self.assertEqual(probe.snapshot()["classification"],"no_window_line")
        probe.received_line(probe.layout(),caption_stored=False)
        self.assertEqual(probe.snapshot()["classification"],"viewable_line_without_stored_caption")
        probe.begin()
        self.assertEqual(probe.snapshot()["classification"],"no_window_line")
        for _ in range(25):
            root.event("Visibility")
        self.assertEqual(len(probe.snapshot()["recent_root_events"]),12)

    def test_never_mapped_real_tk_stays_ineligible(self):
        try:
            root=tk.Tk()
        except tk.TclError:
            self.skipTest("Tk unavailable")
        try:
            root.withdraw()  # never enter a main loop with a visible Tk root
            probe=CaptionWitness(root)
            root.update()
            probe.begin()
            probe.received_line(probe.layout(),caption_stored=False)
            self.assertFalse(probe.eligible_caption(True,ordinary=True))
            self.assertEqual(probe.snapshot()["classification"],"window_not_viewable_at_lines")
            self.assertEqual(probe.snapshot()["window"]["wm"],"withdrawn")
        finally:
            root.destroy()

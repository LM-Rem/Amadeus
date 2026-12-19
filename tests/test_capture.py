import unittest
from threading import Event
from unittest.mock import MagicMock

from amadeus.capture import HoldRecorder, MAX_BYTES


class CaptureTest(unittest.TestCase):
    def setUp(self):
        self.notifications = []
        self.ready = Event()
        self.stream = MagicMock()
        self.recorder = HoldRecorder(self.notify, self.open)
        self.addCleanup(self.recorder.finish, True)

    def notify(self, kind, data):
        self.notifications.append(kind)
        if kind == "listening":
            self.ready.set()

    def open(self, callback):
        self.callback = callback
        return self.stream

    def listen(self):
        self.recorder.start()
        self.assertTrue(self.ready.wait(2))
        self.callback(bytes(9600),4800,None,False)

    def ended(self):
        self.recorder.worker.join(2)
        self.assertFalse(self.recorder.worker.is_alive())
        self.assertEqual(self.notifications[-1], "recorded")

    def test_release_and_late_frames(self):
        self.stream.start.assert_not_called()
        self.listen()
        self.recorder.finish()
        self.callback(bytes(16000),8000,None,False)
        self.ended()
        self.assertEqual(len(self.recorder.data),9600)
        self.stream.abort.assert_called_once()
        self.stream.close.assert_called_once()

    def test_cancel(self):
        self.listen()
        self.recorder.finish(cancel=True)
        self.ended()
        self.assertFalse(self.recorder.data)

    def test_late_open(self):
        opening, unlocked = Event(), Event()
        def slow(callback):
            opening.set()
            unlocked.wait(2)
            return self.stream
        self.recorder.factory = slow
        self.recorder.start()
        self.assertTrue(opening.wait(2))
        self.recorder.finish(cancel=True)
        unlocked.set()
        self.ended()
        self.stream.start.assert_not_called()
        self.stream.close.assert_called_once()

    def test_limit_and_overflow(self):
        self.listen()
        self.callback(bytes(MAX_BYTES),MAX_BYTES//2,None,False)
        self.ended()
        self.assertEqual(len(self.recorder.data),MAX_BYTES)

    def test_overflow_discards(self):
        self.listen()
        self.callback(bytes(640),320,None,True)
        self.ended()
        self.assertFalse(self.recorder.data)

    def test_unavailable(self):
        self.recorder.factory = MagicMock(side_effect=OSError())
        self.recorder.start()
        self.ended()
        self.assertEqual(self.notifications,["recorded"])

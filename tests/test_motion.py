import math
from threading import Event
from types import SimpleNamespace
import unittest

from amadeus.motion import Controller, LIBRARY, Clip, Output, Pose, Affect, SPEAK, LISTEN, IDLE


class ClockTest(unittest.TestCase):
    def test_late_cancel_handoff(self):
        old = Event()
        clip = Clip(old,None,16000)
        clip.sync(0,320,.04,1)
        self.assertEqual(clip.cursor(1.02),-1)
        self.assertIn(clip.cursor(1.051), (10,11))
        self.assertEqual(clip.cursor(1.07),-1)
        old.set()
        clip.sync(320,320,0,1.07)
        self.assertEqual(clip.cursor(1.055),-1)
        current = Clip(Event(),None,16000)
        current.sync(320,320,0,1.07)
        self.assertIn(current.cursor(1.08), (29,30))
        current.sync(0,320,0,1.081)
        self.assertGreaterEqual(current.cursor(1.082),29)

    def test_bad_timing(self):
        clip = Clip(Event(),None,16000)
        for bad in (math.nan,-1,math.inf,20):
            clip.sync(0,320,bad,1)
        self.assertEqual(clip.cursor(1), -1)


@unittest.skipUnless(LIBRARY.is_file(), "build native controller with python tools/build_motion.py")
class MotionTest(unittest.TestCase):
    def setUp(self):
        self.native = Controller()

    def test_curve(self):
        wave = [0.]*160 + [.33]*1600 + [0.]*4800
        curve = self.native.envelope(wave,16000)
        self.assertEqual(curve[0],0.)
        self.assertGreater(curve[2],.7)
        self.assertLess(curve[11],curve[10])
        self.assertEqual(curve[-1],0.)
        self.assertEqual(len(self.native.envelope([0.]*11026,11025)),101)
        for pcm in ([],[math.nan],[math.inf]):
            with self.assertRaises(ValueError):
                self.native.envelope(pcm,16000)

    def test_replay_and_bounds(self):
        curve = self.native.envelope([.4]*1600,16000)
        affect = Affect(-.7,.9,-.2,.5,.3)
        def pose(t):
            return self.native.pose(t,SPEAK,affect,curve,t%200)
        expected = {t:bytes(pose(t)) for t in range(0,60000,20)}
        for t in reversed(expected):
            frame = pose(t)
            self.assertEqual(expected[t],bytes(frame))
            for field,_ in Pose._fields_:
                self.assertLessEqual(abs(getattr(frame,field)),1)
            if t%200 >= 100:
                self.assertEqual(frame.mouth,0)
        self.assertEqual(self.native.pose(200,LISTEN,affect,curve,50).mouth,0)
        with self.assertRaises(ValueError):
            self.native.pose(300,99)
        with self.assertRaises(ValueError):
            self.native.pose(300,IDLE,Affect(math.nan))

    def test_display_tracks_output_time(self):
        now = [1.]
        sink = Output(self.native,clock=lambda:now[0])
        ticket = Event()
        sink.active = Clip(ticket,self.native.envelope([.3]*1600,16000),16000)
        sink.active.sync(0,1600,.04,1)
        self.assertEqual(sink.frame(10,IDLE,None).mouth,0)
        now[0] = 1.070
        self.assertGreater(sink.frame(70,IDLE,None).mouth,.8)
        ticket.set()
        self.assertEqual(sink.frame(71,IDLE,None).mouth,0)

    def test_callback_output_with_partial_tail(self):
        class Buffer:
            def fill(self, value):
                pass
            def __setitem__(self, key, data):
                copied.extend(data)
        class Driver:
            class CallbackStop(Exception):
                pass
            class CallbackAbort(Exception):
                pass
            class OutputStream:
                def __init__(self, **kw):
                    self.kw = kw
                def start(self):
                    try:
                        for i in range(5):
                            self.kw["callback"](Buffer(),320,SimpleNamespace(
                                outputBufferDacTime=1+i*.02,currentTime=1),None)
                    except Driver.CallbackStop:
                        self.kw["finished_callback"]()
                def close(self):
                    closed.set()
        copied, closed = [], Event()
        sink = Output(self.native,Driver)
        samples = [.2]*802
        sink(samples,16000,Event())
        self.assertTrue(closed.is_set())
        self.assertEqual(copied,samples)
        self.assertIsNone(sink.active)

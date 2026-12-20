from contextlib import closing
import gc
import json
import os
from pathlib import Path
from sqlite3 import connect
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import tkinter as tk
import unittest

from amadeus.desktop import Window
from amadeus.providers import Mock
from amadeus.session import Session
from amadeus.window_layout import Preferences, Rect, SUFFIX, decode, default_position, fit


class PlacementTest(unittest.TestCase):
    def test_signed_monitors_and_missing_screen_use_one_work_area(self):
        left=Rect(-1920,0,1920,1040)
        old=Rect(-1800,90,920,650)
        self.assertEqual(fit(old,left),old)
        self.assertEqual(fit(old,Rect(0,38,1280,682)),Rect(0,70,920,650))
        self.assertEqual(fit(Rect(4700,220,1500,1100),Rect(0,38,1024,700)),Rect(0,38,1024,700))
        self.assertEqual(default_position(left,(910,690),True),Rect(-1898,50,910,690))
        with self.assertRaises(ValueError):
            fit(old,Rect(0,0,0,1))

    def test_strict_sidecar_has_only_geometry(self):
        with TemporaryDirectory() as folder:
            saved=Preferences(Path(folder)/"test.local.json")
            self.assertIsNone(saved.read())
            rect=Rect(-400,10,950,640)
            saved.save(rect)
            self.assertEqual(saved.read(),rect)
            value=json.loads(saved.path.read_text())
            self.assertEqual(set(value),{"schema","bounds"})
            for bad in ({"schema":True,"bounds":rect.numbers()},
                        {"schema":1,"bounds":[False,5,950,640]},
                        {"schema":1,"bounds":[4,5,200000,640]},
                        {"schema":1,"bounds":rect.numbers(),"draft":"synthetic"}):
                with self.assertRaises(ValueError):
                    decode(bad)
            saved.path.write_bytes(b"x"*513)
            with self.assertRaises(ValueError):
                saved.read()
            saved.clear()
            self.assertIsNone(saved.read())


@unittest.skipUnless(os.name=="nt","real Windows window and monitor API")
class ActualWindowPlacementTest(unittest.TestCase):
    def test_menu_save_restart_private_detach_and_reset(self):
        # Keep repeated real Tcl interpreters in a bounded child. Other tests
        # run worker threads and cannot be allowed to finalize a Tk interpreter.
        if os.environ.get("AMADEUS_LAYOUT_TEST_CHILD")!="1":
            env={**os.environ,"AMADEUS_LAYOUT_TEST_CHILD":"1"}
            result=subprocess.run([sys.executable,"-B","-X","utf8","-m","unittest","discover",
                                   "-s","tests","-p","test_window_layout.py","-v"],
                                   cwd=Path(__file__).resolve().parents[1],env=env,timeout=35,
                                   capture_output=True,encoding="utf-8")
            self.assertEqual(result.returncode,0,result.stdout+result.stderr)
            self.assertIn("test_menu_save_restart_private_detach_and_reset",result.stderr)
            self.assertNotIn("skipped=",result.stderr,"Windows Tk fixture was not actually exercised")
            return
        with TemporaryDirectory() as folder:
            db=Path(folder)/"fixture.sqlite3"
            saved=Preferences(db.with_name(db.name+SUFFIX))

            def open_window():
                try:
                    root=tk.Tk()
                except tk.TclError:
                    self.skipTest("Tk display unavailable")
                # A mapped Win32 window without showing test content over the user.
                root.attributes("-alpha",0)
                session=Session(db,Mock(0))
                window=Window(root,session)
                errors=[]
                root.report_callback_exception=lambda _,value,tb:errors.append(value)
                def wait():
                    end=monotonic()+5
                    while monotonic()<end:
                        root.update()
                        if errors:
                            raise errors[0]
                        if not window.busy:
                            root.update_idletasks()
                            return
                        sleep(.01)
                    self.fail("Windows test View did not become ready")
                wait()
                self.assertIsNotNone(window.layout,"Windows layout menu should be available")
                self.assertEqual(root.state(),"normal")
                return root, session, window, wait

            def close(session,window):
                window.close()
                session.worker.join(5)
                window.speaker.close()
                self.assertFalse(session.worker.is_alive())

            root,session,window,wait=open_window()
            try:
                self.assertIsNone(saved.read(), "opening does not save position")
                native=window.layout.native
                bounds=native.bounds()
                work=native.work(bounds)
                desired=fit(Rect(work.x+45,work.y+35,852,562),work)
                native.place(desired)
                root.update()
                window.layout.menu.invoke(0)
                first=saved.read()
                self.assertIsNotNone(first,window.status.get())
                self.assertEqual(first,fit(native.bounds(),work))
                original=saved.path.read_bytes()
                window.start("private")
                wait()
                self.assertTrue(window.private)
                native.place(fit(Rect(work.x+99,work.y+80,920,600),work))
                root.update()
                window.layout.menu.invoke(0)
                window.layout.menu.invoke(2)
                self.assertEqual(saved.path.read_bytes(),original,"private save/reset never writes")
            finally:
                close(session,window)

            root,session,window,wait=open_window()
            try:
                native=window.layout.native
                expected=fit(first,native.work(first))
                self.assertEqual(native.bounds(),expected)
            finally:
                close(session,window)

            # A former monitor to the far left is unavailable. The real Windows
            # monitor query must choose an existing work area; saved layout stays
            # unchanged until selected explicitly.
            missing=Rect(-30000,-18000,1200,820)
            saved.save(missing)
            root,session,window,wait=open_window()
            try:
                native=window.layout.native
                expected=fit(missing,native.work(missing))
                self.assertEqual(native.bounds(),expected)
                self.assertEqual(saved.read(),missing)
                native.place(missing)
                root.update()
                window.layout.menu.invoke(1)
                root.update()
                self.assertEqual(native.bounds(),expected)
                window.layout.menu.invoke(2)
                root.update()
                self.assertIsNone(saved.read())
                bounds=native.bounds()
                self.assertEqual(fit(bounds,native.work(bounds)),bounds)
            finally:
                close(session,window)


            # A damaged preference cannot prevent an ordinary conversation window
            # from opening, nor should it silently replace the source file.
            broken=b'{"schema":1,"bounds":[0,0,-1,400]}'
            saved.path.write_bytes(broken)
            root,session,window,wait=open_window()
            try:
                native=window.layout.native
                bounds=native.bounds()
                self.assertEqual(fit(bounds,native.work(bounds)),bounds)
                self.assertEqual(saved.path.read_bytes(),broken)
            finally:
                close(session,window)
            with closing(connect(db)) as connection:
                self.assertEqual(connection.execute("select count(*) from turns").fetchone(),(0,))
            del root,session,window,wait,native
            gc.collect()


if __name__=="__main__":
    unittest.main()

"""Use the real Windows Tk and tray with a disposable synthetic Session."""
from ctypes import wintypes as w
from pathlib import Path
from tempfile import TemporaryDirectory
import tkinter as tk
from time import monotonic, sleep

from amadeus.companion import CALLBACK, EXIT, RESTORE
from amadeus.desktop import Window
from amadeus.providers import Mock
from amadeus.session import Session


def run():
    with TemporaryDirectory() as temp:
        root = tk.Tk()
        root.withdraw()
        session = Session(Path(temp)/"pc.sqlite",Mock(0),motion=True)
        app = Window(root,session,companion=True)
        errors = []
        root.report_callback_exception = lambda _,exc,tb: errors.append(exc)

        def settle():
            end = monotonic()+4
            while True:
                root.update()
                if errors:
                    raise errors[0]
                if not app.busy:
                    break
                if monotonic() > end:
                    raise TimeoutError()
                sleep(.01)

        try:
            settle()
            pet = app.companion
            assert root.state()=="withdrawn" and pet.win.winfo_ismapped()
            assert str(pet.win.attributes("-transparentcolor"))=="#010203"
            pet.rig.render(monotonic())
            assert pet.rig.find_withtag("rig") and not pet.rig.find_withtag("caption")
            pet.resize(24)
            pet.move(1,1,True)
            settle()
            assert pet.win.winfo_width()==286 and pet.win.winfo_x()==pet.area()[0]
            print("tray", pet.tray.registered, "shortcuts",pet.tray.hotkeys)
            if pet.tray.safe:
                user = pet.user
                user.WindowFromPoint.restype = w.HWND
                user.GetAncestor.restype = w.HWND
                point = w.POINT(pet.win.winfo_rootx()+143,pet.win.winfo_rooty()+104)
                def hit():
                    return user.GetAncestor(w.HWND(user.WindowFromPoint(point)),2)
                original = hit()
                assert original == user.GetParent(w.HWND(pet.win.winfo_id()))
                pet.toggle()
                settle()
                assert pet.clickthrough and hit() != original
                pet.user.PostMessageW(pet.tray.hwnd,0x312,RESTORE,0)
                until = monotonic()+1
                while pet.clickthrough and monotonic()<until:
                    settle()
                    sleep(.01)
                assert not pet.clickthrough and hit() == original
                pet.hide()
                settle()
                assert not pet.win.winfo_ismapped() and not pet.rig.visible
                pet.user.PostMessageW(pet.tray.hwnd,CALLBACK,1,0x203)
                until = monotonic()+1
                while not pet.rig.visible and monotonic()<until:
                    settle()
                    sleep(.01)
                assert pet.rig.visible
            else:
                pet.toggle()
                assert not pet.clickthrough
            pet.chat()
            settle()
            app.entry.insert(0,"明天有面试")
            app.send()
            settle()
            assert "面接" in app.log.get("1.0","end")
            pet.show()
            settle()
            assert pet.win.winfo_ismapped()
            print("transparent, motion, resize, snap, recovery, shared chat OK")
            if pet.tray.safe:
                pet.user.PostMessageW(pet.tray.hwnd,0x312,EXIT,0)
                until = monotonic()+2
                while app.companion and monotonic()<until:
                    root.update()
                    sleep(.01)
                assert not app.companion and not pet.tray.thread.is_alive()
        finally:
            if app.companion:
                app.close()
            app.speaker.close()
            session.worker.join(4)
        assert not session.worker.is_alive()


if __name__ == "__main__":
    run()

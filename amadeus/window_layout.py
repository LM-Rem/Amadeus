"""Explicit per-profile Windows chat placement; never stores conversation state."""
import ctypes as c
from ctypes import wintypes as w
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
import tkinter as tk

from .windows_release import _chain

LIMIT = 512
SUFFIX = ".window-layout.local.json"
DISPLAY_COORD = 100_000
MAX_SIZE = 32_000


@dataclass(frozen=True)
class Rect:
    x: int
    y: int
    width: int
    height: int

    def numbers(self):
        return [self.x, self.y, self.width, self.height]


def decode(value):
    if (type(value) is not dict or set(value) != {"schema","bounds"}
            or type(value["schema"]) is not int or value["schema"] != 1):
        raise ValueError("不是本机布局。")
    b = value["bounds"]
    if (type(b) is not list or len(b)!=4 or any(type(v) is not int for v in b)
            or any(abs(v)>DISPLAY_COORD for v in b[:2])
            or not 150<=b[2]<=MAX_SIZE or not 120<=b[3]<=MAX_SIZE):
        raise ValueError("位置或尺寸无效。")
    return Rect(*b)


def fit(bounds, work):
    """Use one active monitor's work area; don't clamp into gaps between screens."""
    if min(work.width,work.height)<1:
        raise ValueError("没有可用的显示区域。")
    width,height=min(bounds.width,work.width),min(bounds.height,work.height)
    x=max(work.x,min(bounds.x,work.x+work.width-width))
    y=max(work.y,min(bounds.y,work.y+work.height-height))
    return Rect(x,y,width,height)


def default_position(work, size, beside=False):
    width,height=min(work.width,size[0]),min(work.height,size[1])
    x=work.x+22 if beside else work.x+(work.width-width)//2
    y=work.y+50 if beside else work.y+(work.height-height)//2
    return fit(Rect(x,y,width,height),work)


class Preferences:
    def __init__(self, path):
        self.path = path

    def read(self):
        _chain(self.path)
        if not self.path.exists():
            return None
        if not self.path.is_file():
            raise ValueError("布局路径不是普通文件。")
        with self.path.open("rb") as reader:
            value = reader.read(LIMIT+1)
        if len(value)>LIMIT:
            raise ValueError("布局文件过大。")
        return decode(json.loads(value))

    def save(self,bounds):
        _chain(self.path)
        record={"schema":1,"bounds":bounds.numbers()}
        decode(record)
        candidate=None
        try:
            with NamedTemporaryFile(mode="w",encoding="utf-8",prefix=".layout-",
                                    dir=self.path.parent,delete=False) as stream:
                candidate=Path(stream.name)
                json.dump(record,stream,separators=(",",":"))
            candidate.replace(self.path)
        finally:
            if candidate:
                candidate.unlink(missing_ok=True)

    def clear(self):
        _chain(self.path)
        self.path.unlink(missing_ok=True)


class MonitorInfo(c.Structure):
    _fields_ = [("size",w.DWORD),("monitor",w.RECT),("work",w.RECT),("flags",w.DWORD)]


class WindowsPlacement:
    """Work-area coordinates from user32; no display IDs, names or window pixels."""
    def __init__(self, root):
        self.root=root
        u = c.WinDLL("user32",use_last_error=True)
        self.ancestor = u.GetAncestor
        self.ancestor.argtypes, self.ancestor.restype = [w.HWND,w.UINT],w.HWND
        self.get_rect = u.GetWindowRect
        self.get_rect.argtypes, self.get_rect.restype = [w.HWND,c.POINTER(w.RECT)],w.BOOL
        self.monitor = u.MonitorFromRect
        self.monitor.argtypes, self.monitor.restype = [c.POINTER(w.RECT),w.DWORD],w.HMONITOR
        self.monitor_info = u.GetMonitorInfoW
        self.monitor_info.argtypes, self.monitor_info.restype = [w.HMONITOR,c.POINTER(MonitorInfo)],w.BOOL
        self.move = u.SetWindowPos
        self.move.argtypes, self.move.restype = [w.HWND,w.HWND,c.c_int,c.c_int,c.c_int,c.c_int,w.UINT],w.BOOL
        self.drive = c.WinDLL("kernel32",use_last_error=True).GetDriveTypeW
        self.drive.argtypes, self.drive.restype = [w.LPCWSTR],w.UINT

    def handle(self):
        hwnd=self.ancestor(self.root.winfo_id(),2)  # GA_ROOT, not Tk's inner child HWND.
        if not hwnd:
            raise OSError("聊天窗口尚未就绪。")
        return hwnd

    @staticmethod
    def rect(raw):
        return Rect(raw.left,raw.top,raw.right-raw.left,raw.bottom-raw.top)

    def bounds(self):
        raw=w.RECT()
        if not self.get_rect(self.handle(),c.byref(raw)):
            raise OSError("无法读取窗口位置。")
        return self.rect(raw)

    def work(self, desired):
        native=w.RECT(desired.x,desired.y,desired.x+desired.width,desired.y+desired.height)
        monitor=self.monitor(c.byref(native),2)  # Prefer largest overlap, otherwise nearest.
        info=MonitorInfo()
        info.size=c.sizeof(info)
        if not monitor or not self.monitor_info(monitor,c.byref(info)):
            raise OSError("无法确定可用显示区域。")
        return self.rect(info.work)

    def place(self, rectangle):
        # Use signed screen coordinates: Tk's '-X' geometry denotes distance
        # from the opposite edge rather than a negative virtual-screen origin.
        if not self.move(self.handle(),None,*rectangle.numbers(),0x0014):  # NOACTIVATE | NOZORDER
            raise OSError("无法移动聊天窗。")

    def preferences(self, database):
        if not database:
            return None
        path=Path(database)
        if (not path.is_absolute() or ".." in path.parts or not re.fullmatch("[A-Za-z]:",path.drive)
                or self.drive(path.anchor)!=3):
            return None
        return Preferences(path.with_name(path.name+SUFFIX))


class LayoutMenu:
    def __init__(self, root, native, preferences, ordinary, notify, default_size, beside):
        self.root,self.native,self.preferences=root,native,preferences
        self.ordinary,self.notify=ordinary,notify
        self.default_size,self.beside=default_size,beside
        menubar=self.menubar=tk.Menu(root,tearoff=False)
        self.menu=tk.Menu(menubar,tearoff=False)
        self.menu.add_command(label="保存当前窗口布局",command=self.save)
        self.menu.add_command(label="移回可见区域",command=self.recover,accelerator="Ctrl+Alt+Home")
        self.menu.add_command(label="清除保存并恢复默认",command=self.reset)
        menubar.add_cascade(label="窗口",menu=self.menu)
        root.configure(menu=menubar)
        self.key_binding=root.bind("<Control-Alt-Home>",self.recover,add="+")
        self.map_binding=self.restore_timer=None
        # Tk applies its startup geometry during the first native map.
        # Restoring before that map lets Tk overwrite SetWindowPos.
        self.waiting_for_map = not root.winfo_ismapped()
        if self.waiting_for_map:
            self.map_binding=root.bind("<Map>",self.mapped,add="+")
        else:
            self.restore_timer=root.after_idle(self.restore)

    def mapped(self,event):
        if event.widget is self.root and self.waiting_for_map:
            self.waiting_for_map=False
            self.restore_timer=self.root.after_idle(self.restore)

    def close(self):
        # Release Tcl callbacks on the UI thread before the root is destroyed.
        if self.restore_timer is not None:
            self.root.after_cancel(self.restore_timer)
            self.restore_timer=None
        if self.map_binding:
            self.root.unbind("<Map>",self.map_binding)
        if self.key_binding:
            self.root.unbind("<Control-Alt-Home>",self.key_binding)
        self.root.configure(menu="")
        self.menubar.destroy()
        self.ordinary=self.notify=None

    def restore(self):
        self.restore_timer=None
        if not self.ordinary():
            return
        try:
            saved=self.preferences.read()
            if saved:
                self.native.place(fit(saved,self.native.work(saved)))
        except (OSError,ValueError,tk.TclError):
            self.notify("布局不可用，已保持会话窗口的默认位置。")

    def save(self):
        if not self.ordinary():
            self.notify("私密模式不保存窗口布局。")
            return
        if self.root.state()!="normal":
            self.notify("请先将窗口还原到普通大小，再保存布局。")
            return
        try:
            bounds=self.native.bounds()
            self.preferences.save(fit(bounds,self.native.work(bounds)))
        except (OSError,ValueError,tk.TclError):
            self.notify("窗口布局未保存。")
            return
        self.notify("窗口布局已保存。")

    def recover(self, _event=None):
        try:
            if self.root.state() in ("zoomed","iconic"):
                self.root.state("normal")
                self.root.update_idletasks()
            bounds=self.native.bounds()
            self.native.place(fit(bounds,self.native.work(bounds)))
        except (OSError,ValueError,tk.TclError):
            self.notify("无法调整窗口位置。")
        return "break"

    def reset(self):
        if not self.ordinary():
            self.notify("私密模式不修改已保存的窗口布局。")
            return
        try:
            self.preferences.clear()
            self.root.state("normal")
            self.root.update_idletasks()
            primary=self.native.work(Rect(0,0,1,1))
            old=self.native.bounds()
            size=(self.default_size[0]+max(0,old.width-self.root.winfo_width()),
                  self.default_size[1]+max(0,old.height-self.root.winfo_height()))
            self.native.place(default_position(primary,size,self.beside))
        except (OSError,ValueError,tk.TclError):
            self.notify("无法清除布局或恢复默认位置。")
            return
        self.notify("已清除保存的布局并恢复默认。")


def attach(root, database, *, ordinary, notify, size, beside):
    if os.name!="nt":
        return None
    try:
        native=WindowsPlacement(root)
        preferences=native.preferences(database)
        return LayoutMenu(root,native,preferences,ordinary,notify,size,beside) if preferences else None
    except (AttributeError,OSError,ValueError,tk.TclError):
        return None

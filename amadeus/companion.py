"""Transparent Windows companion sharing the working window's output and session."""
import ctypes as c
from ctypes import wintypes as w
import tkinter as tk
from tkinter import messagebox

from .preview import Preview

KEY = "#010203"
BG = "#101317"
GOLD = "#ffb36b"
CALLBACK = 0x8000 + 36
RESTORE, EXIT = 0x4131, 0x4132


class Icon(c.Structure):
    _fields_ = [("size",w.DWORD),("hwnd",w.HWND),("id",w.UINT),("flags",w.UINT),
                ("message",w.UINT),("icon",w.HICON),("tip",w.WCHAR*128),
                ("state",w.DWORD),("mask",w.DWORD),("info",w.WCHAR*256),
                ("timeout",w.UINT),("title",w.WCHAR*64),("infoflags",w.DWORD),
                ("guid",c.c_byte*16),("balloon",w.HICON)]


class Tray:
    """A dedicated Win32 message loop never re-enters Tk's window procedure."""
    def __init__(self, root, restore, menu, exit_app):
        from queue import SimpleQueue
        from threading import Event, Thread
        self.root = root
        self.user = c.WinDLL("user32", use_last_error=True)
        self.events = SimpleQueue()
        self.restore, self.menu, self.exit_app = restore, menu, exit_app
        self.hotkeys = []
        self.registered = False
        self.ready = Event()
        self.thread = Thread(target=self.run, daemon=True)
        self.thread.start()
        self.ready.wait(2)
        self.timer = root.after(40,self.poll)

    def run(self):
        u = self.user
        notify = c.WinDLL("shell32").Shell_NotifyIconW
        notify.argtypes = [w.DWORD,c.POINTER(Icon)]
        u.LoadIconW.restype = w.HICON
        u.CreateWindowExW.restype = w.HWND
        self.hwnd = w.HWND(u.CreateWindowExW(0,"STATIC","AmadeusTray",0,0,0,0,0,None,None,None,None))
        if not self.hwnd:
            self.ready.set()
            return
        data = Icon(c.sizeof(Icon),self.hwnd,1,7,CALLBACK,u.LoadIconW(None,32512),
                    "Amadeus · 双击恢复，右键菜单")
        taskbar = u.RegisterWindowMessageW("TaskbarCreated")
        try:
            self.registered = bool(notify(0,c.byref(data)))
            for key, vk in ((RESTORE,0x79),(EXIT,0x7a)):
                if u.RegisterHotKey(self.hwnd,key,0x4003,vk):
                    self.hotkeys.append(key)
            self.ready.set()
            msg = w.MSG()
            while u.GetMessageW(c.byref(msg),None,0,0)>0:
                if msg.message == 0x10:
                    break
                if msg.message == CALLBACK:
                    if msg.lParam == 0x203:
                        self.events.put(self.restore)
                    elif msg.lParam == 0x205:
                        self.events.put(self.menu)
                elif msg.message == 0x312 and msg.wParam in self.hotkeys:
                    self.events.put(self.restore if msg.wParam == RESTORE else self.exit_app)
                elif msg.message == taskbar:
                    self.registered = bool(notify(0,c.byref(data)))
                    if not self.registered:
                        self.events.put(self.restore)
                else:
                    u.TranslateMessage(c.byref(msg))
                    u.DispatchMessageW(c.byref(msg))
        finally:
            for key in self.hotkeys:
                u.UnregisterHotKey(self.hwnd,key)
            if self.registered:
                notify(2,c.byref(data))
            u.DestroyWindow(self.hwnd)

    def poll(self):
        self.timer = self.root.after(40,self.poll)
        if not self.events.empty():
            self.events.get()()

    @property
    def safe(self):
        return self.registered and len(self.hotkeys) == 2 and self.thread.is_alive()

    def close(self):
        self.root.after_cancel(self.timer)
        if self.thread.is_alive():
            self.user.PostMessageW(self.hwnd,0x10,0,0)
            self.thread.join(2)


class Rig(Preview):
    def draw_grid(self):
        pass

    def render(self, now):
        super().render(now)
        self.delete("caption")
        scale = self.winfo_width()/262
        self.scale("rig",131,self.center,scale,scale)
        self.move("rig",self.winfo_width()/2-131,0)


class Companion:
    def __init__(self, owner, output):
        self.owner, self.root = owner, owner.root
        self.win = win = tk.Toplevel(self.root,bg=KEY)
        win.withdraw()
        win.overrideredirect(True)
        win.attributes("-transparentcolor",KEY,"-topmost",True)
        self.top = tk.BooleanVar(win,True)
        self.clickthrough = False
        self.width = 262
        self.origin = None
        self.rig = Rig(win,output,owner.activity)
        self.rig.configure(bg=KEY,cursor="hand2")
        self.rig.pack(fill="both",expand=True)
        controls = tk.Frame(win,bg=KEY)
        controls.pack()
        for text, action in (("聊天",self.chat),("停止",owner.stop),("更多",self.menu)):
            tk.Button(controls,text=text,command=action,bg=BG,fg=GOLD,relief="flat",
                      padx=10,pady=4,cursor="hand2").pack(side="left",padx=1)
        self.rig.bind("<ButtonPress-1>",self.press)
        self.rig.bind("<B1-Motion>",self.drag)
        self.rig.bind("<ButtonRelease-1>",self.snap)
        self.rig.bind("<Double-Button-1>",lambda _: self.chat())
        self.rig.bind("<MouseWheel>",lambda e: self.resize(24 if e.delta>0 else -24))
        win.bind("<Button-3>",lambda _: self.menu())
        win.bind("<Escape>",owner.stop)
        win.update_idletasks()
        self.tray = Tray(self.root,self.restore,self.menu,owner.close)
        self.user = self.tray.user
        self.user.GetParent.restype = w.HWND
        self.user.GetWindowLongW.argtypes = [w.HWND,c.c_int]
        self.user.SetWindowLongW.argtypes = [w.HWND,c.c_int,w.DWORD]
        self.popup = tk.Menu(win,tearoff=False,bg=BG,fg="#f3eee8",activebackground="#782838")
        for title, fn in (("返回聊天",self.chat),("记忆管理中心",self.manage),
                          ("停止输出",owner.stop),("放大",lambda:self.resize(24)),
                          ("缩小",lambda:self.resize(-24))):
            self.popup.add_command(label=title,command=fn)
        self.popup.add_checkbutton(label="始终置顶",variable=self.top,
                                   command=lambda:win.attributes("-topmost",self.top.get()))
        self.popup.add_command(label="鼠标穿透 · Ctrl+Alt+F10 恢复",command=self.toggle,
                               state="normal" if self.tray.safe else "disabled")
        self.popup.add_command(label="收起到托盘",command=self.hide,
                               state="normal" if self.tray.safe else "disabled")
        self.popup.add_command(label="退出 · Ctrl+Alt+F11",command=owner.close)
        self.root.protocol("WM_DELETE_WINDOW",self.show)
        self.show(initial=True)

    def area(self):
        rect = w.RECT()
        if self.user.SystemParametersInfoW(48,0,c.byref(rect),0):
            return rect.left,rect.top,rect.right,rect.bottom
        return 0,0,self.root.winfo_screenwidth(),self.root.winfo_screenheight()

    def move(self,x,y,snap=False):
        left,top,right,bottom = self.area()
        height = int(self.width*.88)+42
        x,y = max(left,min(x,right-self.width)),max(top,min(y,bottom-height))
        if snap:
            if x-left<32: x = left
            if right-x-self.width<32: x = right-self.width
            if y-top<32: y = top
            if bottom-y-height<32: y = bottom-height
        self.win.geometry(f"{self.width}x{height}+{x}+{y}")

    def press(self,event):
        self.origin = event.x_root-self.win.winfo_x(), event.y_root-self.win.winfo_y()

    def drag(self,event):
        if self.origin:
            self.move(event.x_root-self.origin[0],event.y_root-self.origin[1])

    def snap(self,event):
        self.origin = None
        self.move(self.win.winfo_x(),self.win.winfo_y(),True)

    def resize(self,delta):
        self.width = max(214,min(454,self.width+delta))
        self.move(self.win.winfo_x(),self.win.winfo_y())

    def toggle(self):
        if not self.clickthrough and not self.tray.safe:
            return
        hwnd = self.user.GetParent(w.HWND(self.win.winfo_id()))
        style = self.user.GetWindowLongW(hwnd,-20)
        target = style & ~32 if self.clickthrough else style | 32
        self.user.SetWindowLongW(hwnd,-20,target)
        self.clickthrough = bool(self.user.GetWindowLongW(hwnd,-20) & 32)

    def restore(self):
        if self.clickthrough:
            self.toggle()
        self.win.deiconify()
        self.rig.visible = True
        self.resize(0)
        self.win.lift()

    def show(self,initial=False):
        if self.root.grab_current():
            return
        if self.owner.recorder:
            self.owner.stop()
        self.root.withdraw()
        self.restore()
        if initial:
            _,_,right,bottom = self.area()
            self.move(right-self.width-18,bottom-self.width-38)

    def hide(self):
        if not self.tray.safe or self.root.grab_current():
            return
        self.owner.stop()
        self.rig.visible = False
        self.win.withdraw()
        self.root.withdraw()

    def chat(self):
        if self.clickthrough:
            self.toggle()
        self.win.withdraw()
        self.rig.visible = False
        self.root.deiconify()
        self.root.lift()
        self.owner.entry.focus_set()

    def manage(self):
        self.chat()
        if not self.owner.busy and not self.owner.private:
            self.owner.start("center")
        elif self.owner.private:
            messagebox.showinfo("记忆管理","私密模式不读取普通记录。",parent=self.root)

    def menu(self):
        self.restore()
        try:
            self.popup.tk_popup(*self.win.winfo_pointerxy())
        finally:
            self.popup.grab_release()

    def close(self):
        self.tray.close()

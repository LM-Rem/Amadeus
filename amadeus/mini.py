"""Opt-in compact companion controls backed by the existing desktop session."""
import tkinter as tk
from tkinter import ttk

MAX_CAPTION = 240
CAPTION_CHOICES = (("中文","zh"),("日语","ja"),("双语","both"),("隐藏","off"))


def caption_text(mode, ja, zh):
    return {"zh": zh, "ja": ja, "both": "\n".join(x for x in (zh,ja) if x)}.get(mode,"")


def _safe_caption(text):
    if not isinstance(text,str):
        return ""
    text=" ".join("".join(c for c in text[:MAX_CAPTION+1] if c.isprintable() or c.isspace()).split())
    if len(text)>MAX_CAPTION:
        return text[:MAX_CAPTION-1]+"…"
    return text


class LiveCaption:
    """A brief, local-only view of the latest validated ordinary reply line."""
    DISPLAY_MS = 8000

    def __init__(self, owner, *, bg, panel, fg):
        self.root = owner.root
        self.timer = None
        self._pair = ("","")
        self.mode = tk.StringVar(master=self.root,value="zh")
        self.mode.trace_add("write", lambda *_: owner.resume.captions.clear() if self.mode.get() == "off" else None)
        self.display = tk.StringVar(master=self.root,value="")
        self.frame = tk.Frame(self.root,bg=bg)
        self.frame.pack(side="bottom",fill="x",pady=(4,0))
        self.controls = tk.Frame(self.frame,bg=bg)
        self.controls.pack(fill="x")
        tk.Label(self.controls,text="实时字幕：",bg=bg,fg=fg).pack(side="left")
        self.choices = {}
        for name,value in CAPTION_CHOICES:
            button = tk.Radiobutton(self.controls,text=name,value=value,variable=self.mode,
                                    command=self.render,bg=bg,fg=fg,selectcolor=bg,
                                    activebackground=bg,activeforeground=fg)
            self.choices[value] = button
            button.pack(side="left",padx=(0,5))
        self.label = tk.Label(self.frame,bg=panel,fg=fg,textvariable=self.display,
                              wraplength=620,justify="left",anchor="w",padx=9,pady=4)
        self.frame.bind("<Configure>", self.resize)

    def resize(self, event):
        self.label.configure(wraplength=max(1,event.width-18))

    def available(self, enabled):
        self.clear()
        if enabled:
            self.controls.pack(fill="x")
        else:
            self.controls.pack_forget()

    def caption(self, ja, zh):
        self.clear()
        if self.mode.get() == "off":
            return
        self._pair = (_safe_caption(ja),_safe_caption(zh))
        self.render()
        if self.display.get():
            self.timer = self.root.after(self.DISPLAY_MS,self.expire)

    def render(self):
        if self.mode.get() == "off":
            self.clear()
            return
        text = caption_text(self.mode.get(),*self._pair)
        self.display.set(text)
        if text:
            self.label.pack(fill="x")
        else:
            self.label.pack_forget()

    def expire(self):
        self.timer = None
        self.clear()

    def clear(self):
        if self.timer is not None:
            self.root.after_cancel(self.timer)
            self.timer = None
        self._pair = ("","")
        self.display.set("")
        self.label.pack_forget()


class MiniWindow:
    def __init__(self, owner):
        self.owner,self.root=owner,owner.root
        self.visible=False
        self._closed=False
        self._ja=self._zh=""
        self.win=tk.Toplevel(self.root)
        self.win.withdraw()
        self.win.title("Amadeus · 小窗")
        self.win.minsize(265,90)
        self.win.protocol("WM_DELETE_WINDOW",self.restore)
        self.win.bind("<Escape>",self._stop)
        self.mode=tk.StringVar(master=self.win,value="zh")
        self.topmost=tk.BooleanVar(master=self.win,value=False)
        self.display=tk.StringVar(master=self.win,value="")
        self.win.attributes("-topmost",False)
        body=ttk.Frame(self.win,padding=9)
        body.pack(fill="both",expand=True)
        controls=ttk.Frame(body)
        controls.pack(fill="x")
        ttk.Button(controls,text="回主窗口",command=self.restore).pack(side="left")
        ttk.Button(controls,text="停止",command=self._stop).pack(side="left",padx=4)
        ttk.Checkbutton(controls,text="朗读",variable=owner.voiced,command=self._mute).pack(side="left")
        ttk.Checkbutton(controls,text="置顶",variable=self.topmost,command=self._top).pack(side="right")
        modes=ttk.Frame(body)
        modes.pack(fill="x",pady=(5,0))
        ttk.Label(modes,text="字幕：").pack(side="left")
        for name,value in (("中文","zh"),("日文","ja"),("双语","both"),("关闭","off")):
            ttk.Radiobutton(modes,text=name,value=value,variable=self.mode,command=self._render).pack(side="left")
        ttk.Label(body,textvariable=self.display,wraplength=360,justify="left",anchor="w").pack(fill="x",pady=(4,0))
        compose=ttk.Frame(body)
        compose.pack(fill="x",pady=(4,0))
        self.entry=ttk.Entry(compose,exportselection=False)
        self.entry.pack(side="left",expand=True,fill="x")
        self.entry.bind("<Return>",self.send)
        ttk.Button(compose,text="发送",command=self.send).pack(side="right",padx=(4,0))
        self.status=tk.StringVar(master=self.win,value="")
        ttk.Label(body,textvariable=self.status,wraplength=360).pack(anchor="w")

    def _dialogs_open(self):
        if self.root.grab_current():
            return True
        pending=list(self.root.winfo_children())
        while pending:
            widget=pending.pop()
            if widget is self.win:
                continue
            if isinstance(widget,tk.Toplevel) and widget.state() not in ("withdrawn","iconic"):
                return True
            pending.extend(widget.winfo_children())
        return False

    def show(self):
        if self._closed or self.visible or self.owner.private or (self.owner.busy and getattr(self.owner,"action",None)!="send") or self.owner.recorder or self._dialogs_open():
            return False
        self.clear()
        self.visible=True
        self.win.deiconify()
        self.win.lift()
        self.root.withdraw()
        return True

    def restore(self):
        if self._closed or not self.visible:
            return False
        self.clear()
        self.root.deiconify()
        self.root.lift()
        self.visible=False
        self.topmost.set(False)
        self._top()
        self.win.withdraw()
        return True

    def close(self):
        """Dispose on main-window shutdown; do not open new windows here."""
        if not self._closed:
            self.clear()
            self.visible=False
            self._closed=True
            self.win.destroy()

    def _clear_caption(self):
        self._ja=self._zh=""
        if not self._closed:
            self.display.set("")

    def clear(self):
        self._clear_caption()
        if not self._closed:
            self.entry.delete(0,"end")
            self.status.set("")

    def send(self, _event=None):
        if self._closed or not self.visible or self.owner.private or self.owner.recorder:
            self.clear()
            return "break"
        if self.owner.busy or self.owner.entry.get() or self._dialogs_open():
            self.status.set("忙碌或主窗口已有草稿，未发送。")
            return "break"
        text=self.entry.get().strip()
        if not text:
            return "break"
        if len(text)>MAX_CAPTION or not text.isprintable():
            self.status.set("小窗限 240 个可打印字符。")
            return "break"
        self.clear()
        self.owner.entry.insert(0,text)
        self.owner.send()
        return "break"

    def caption(self, ja, zh):
        if self._closed or not self.visible or self.owner.private or self.owner.stopped:
            self._clear_caption()
            return False
        self._ja,self._zh=_safe_caption(ja),_safe_caption(zh)
        self._render()
        return True

    def _render(self):
        if not self.visible or self.owner.private or self.owner.stopped:
            self._clear_caption()
            return
        mode=self.mode.get()
        if mode=="off":
            self._clear_caption()
        else:
            self.display.set(caption_text(mode,self._ja,self._zh))

    def _top(self):
        self.win.attributes("-topmost",bool(self.visible and self.topmost.get()))

    def _mute(self):
        self.owner.mute()

    def _stop(self, _event=None):
        self.clear()
        self.owner.stop()
        return "break"


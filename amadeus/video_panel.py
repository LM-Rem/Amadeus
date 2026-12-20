"""Isolated frozen video preview and transient answer."""
from queue import Empty, Queue
from threading import Event, Thread
import tkinter as tk
from tkinter import filedialog
from tkinter.scrolledtext import ScrolledText

from .core import Refused
from .document_panel import _replace
from .document_qa import normalized_question
from .video_input import read_video
from .video_qa import ask


class VideoPanel:
    def __init__(self, owner):
        self.owner = owner
        self.preview = self.photo = self.job = self.timer = None
        self.inferring = False
        self.win = win = tk.Toplevel(owner.root)
        win.title("本机短视频临时问答")
        win.transient(owner.root)
        win.protocol("WM_DELETE_WINDOW", owner.close_video)
        win.bind("<Escape>", lambda event: (owner.close_video(), "break")[1])
        self.status = tk.StringVar(win, "主动选取一份本地 MP4；只抽看三帧，不听音频、不保存。")
        tk.Label(win, textvariable=self.status, wraplength=650).pack(fill="x")
        tk.Button(win, text="选择本机 MP4", command=self.choose).pack()
        self.visual = tk.Label(win)
        self.visual.pack(fill="both", expand=True)
        self.form = tk.Entry(win)
        self.form.pack(fill="x")
        self.button = tk.Button(win, text="确认将这三帧交给本机 Gemma", command=self.submit, state="disabled")
        self.button.pack()
        self.answer = ScrolledText(win, height=5, state="disabled")
        self.answer.pack(fill="both", expand=True)

    def active(self):
        return (self.owner.video_panel is self and not self.owner.private
                and self.win.winfo_exists())

    def wipe(self):
        self.preview = self.photo = None
        self.visual.configure(image="")
        _replace(self.answer, "")
        self.form.delete(0, "end")
        self.button.configure(state="disabled")

    def choose(self):
        path = filedialog.askopenfilename(parent=self.win, filetypes=[("MP4", "*.mp4")])
        if path and self.active():
            self.cancel()
            self.wipe()
            self.status.set("正在本机读取三帧……")
            self.start(lambda stop: read_video(path, stop.is_set), self.show)

    def show(self, preview):
        self.photo = tk.PhotoImage(master=self.win, data=preview.png, format="png")
        self.preview = preview
        self.visual.configure(image=self.photo)
        self.status.set("请核对这三帧，再输入问题并明确确认。")
        self.button.configure(state="normal")

    def submit(self):
        if not self.active() or self.preview is None or self.job is not None:
            return
        try:
            question = normalized_question(self.form.get())
            model = self.owner.video_model()
        except (Refused, ValueError) as exc:
            self.status.set(str(exc))
            return
        preview, self.preview = self.preview, None
        _replace(self.answer, "")
        self.status.set("本机 Gemma 正在查看已确认的三帧……")
        self.start(lambda stop: ask(model, preview, question, stop), self.show_answer, inferring=True)

    def show_answer(self, result):
        _replace(self.answer, "\n\n".join(result))
        self.status.set("只根据三张采样画面回答；没有保存。")

    def start(self, fn, callback, *, inferring=False):
        token, inbox = Event(), Queue(maxsize=1)
        self.job = token
        self.inferring = inferring
        self.button.configure(state="disabled")

        def work():
            try:
                result = True, fn(token)
            except KeyboardInterrupt:
                return
            except Refused as exc:
                result = False, str(exc)
            except Exception:
                result = False, "没有完成本机短视频问答。"
            if not token.is_set():
                inbox.put_nowait(result)

        def poll():
            if self.job is not token:
                return
            if not self.active():
                self.owner.close_video() if self.owner.video_panel is self else self.close()
                return
            try:
                good, result = inbox.get_nowait()
            except Empty:
                self.timer = self.win.after(60, poll)
                return
            self.job = self.timer = None
            self.inferring = False
            try:
                if not good:
                    self.wipe()
                    self.status.set(result)
                    return
                callback(result)
            except Exception:
                self.wipe()
                self.status.set("无法展示本机结果，已清空临时内容。")
                return
            if self.preview is not None:
                self.button.configure(state="normal")

        Thread(target=work, daemon=True).start()
        self.timer = self.win.after(60, poll)

    def cancel(self):
        self.inferring = False
        if self.job is not None:
            self.job.set()
            self.job = None
        if self.timer is not None:
            self.win.after_cancel(self.timer)
            self.timer = None

    def close(self):
        self.cancel()
        if self.win.winfo_exists():
            self.wipe()
            self.win.destroy()

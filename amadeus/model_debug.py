"""Opt-in, one-turn, in-memory model inspection for the local debug launcher."""
from threading import Lock

from .avatar import EXPRESSION_ASSETS, MOTIONS


EMPTY = "尚无记录。请在普通模式发一条文字消息。"
WAITING = "正在处理，尚未向 Ollama 发送请求。"
ATTEMPT = "本轮 Ollama 请求已发起，等待模型回复。"
NO_CALL = "本轮未发起 Ollama 请求（可能由本机规则直接回答）。"
NO_REPLY = "本轮发起了 Ollama 请求，但未收到模型正文。"
PARTIAL = "模型流未完整结束；下方是已收到的原始正文。"
RECEIVED = "下方显示双语和表情／动作校验之前的原始正文。"

class ModelTrace:
    def __init__(self):
        self._lock = Lock()
        self.clear()

    def _set(self, status, request=None, reply=None):
        self._revision += 1
        self._snapshot = (self._revision, status, request, reply)

    def clear(self):
        with self._lock:
            self._token = None
            self._revision = getattr(self, "_revision", 0)
            self._set(EMPTY)

    def arm(self, token):
        with self._lock:
            self._token = token
            self._set(WAITING)

    def _current(self, token):
        return token is not None and self._token is token and not token.is_set()

    def begin(self, token, body):
        with self._lock:
            if not self._current(token) or self._snapshot[1] != WAITING:
                return False
            self._set(ATTEMPT, body.decode("utf-8"))
            return True

    def receive(self, token, parts, complete):
        with self._lock:
            if not self._current(token) or self._snapshot[1] != ATTEMPT:
                return
            state = (RECEIVED if complete else PARTIAL) if parts else NO_REPLY
            self._set(state, self._snapshot[2], "".join(parts) if parts else None)

    def finish(self, token):
        with self._lock:
            if self._current(token):
                if self._snapshot[1] == WAITING:
                    self._set(NO_CALL)
                elif self._snapshot[1] == ATTEMPT:
                    self._set(NO_REPLY, self._snapshot[2])
                self._token = None

    def snapshot(self):
        with self._lock:
            return self._snapshot


class ExpressionDebug:
    """Tk-thread-only notes; never carry conversation text or audio."""
    def __init__(self):
        self.reset()

    def reset(self):
        self.notes = []
        self.phase = None

    def note(self, text, phase=None):
        if phase is not None:
            self.phase = phase
        if not self.notes or self.notes[-1] != text:
            self.notes = [*self.notes[-7:], text]

    def display(self):
        return "\n".join(self.notes) or "尚无表情记录。可先手动试播。"


class TracePanel:
    def __init__(self, root, trace, stop, *, expression=None, preview=None, reset=None, abort_preview=None):
        self.root, self.trace, self.stop = root, trace, stop
        self.expression, self.preview = expression, preview
        self.reset_expression, self.abort_preview = reset, abort_preview
        self.window = None

    def open(self):
        if self.window is not None:
            self.window.deiconify()
            self.window.lift()
            return
        import json
        import tkinter as tk
        from tkinter import ttk
        from tkinter.scrolledtext import ScrolledText

        self.window = win = tk.Toplevel(self.root)
        win.title("Amadeus · 本轮模型调试")
        win.geometry("920x650")
        win.minsize(520, 360)
        controls = ttk.Frame(win, padding=8)
        controls.pack(fill="x")
        ttk.Button(controls, text="清空本轮", command=self.clear).pack(side="right")
        ttk.Label(controls, text="只保存本轮调试数据在内存；请求可能含调试会话中的上下文。").pack(anchor="w")
        status = tk.StringVar(master=win)
        ttk.Label(controls, textvariable=status).pack(anchor="w")
        tabs = ttk.Notebook(win)
        tabs.pack(fill="both", expand=True, padx=8, pady=(0, 8))
        views = []
        for label in ("实际请求 · JSON", "原始回复 · 模型正文"):
            page = ttk.Frame(tabs)
            tabs.add(page, text=label)
            view = ScrolledText(page, wrap="word", state="disabled", undo=False)
            view.pack(fill="both", expand=True)
            views.append(view)
        self.views = tuple(views)
        expression_text = None
        if self.expression is not None:
            page = ttk.Frame(tabs, padding=12)
            tabs.add(page, text="Live2D 表情与动作")
            ttk.Label(page, text="保持角色窗可见。可单独试播，也可组合；不请求模型，不朗读。",
                      wraplength=640, justify="left").pack(anchor="w")
            row = ttk.Frame(page)
            row.pack(fill="x", pady=12)
            ttk.Label(row, text="表情").pack(side="left")
            face = ttk.Combobox(row, values=("neutral", *EXPRESSION_ASSETS), state="readonly", width=14)
            face.set("neutral")
            face.pack(side="left", padx=4)
            ttk.Label(row, text="动作").pack(side="left")
            motion = ttk.Combobox(row, values=("none", *MOTIONS), state="readonly", width=13)
            motion.set("none")
            motion.pack(side="left", padx=4)
            ttk.Button(row, text="试播", command=lambda: self.preview(face.get(), motion.get())).pack(side="left", padx=4)
            ttk.Button(row, text="归中", command=lambda: self.preview("neutral")).pack(side="left", padx=4)
            ttk.Label(page, text="确认送出后，到角色窗左上角对照相同序号及 Core 参数；两处不是同一层。",
                      wraplength=640, justify="left").pack(anchor="w", pady=(0, 8))
            expression_text = tk.StringVar(master=win)
            ttk.Label(page, textvariable=expression_text, wraplength=650, justify="left").pack(anchor="w")
        self._revision = None

        def refresh():
            self._after = None
            rev, state, request, reply = self.trace.snapshot()
            if rev != self._revision:
                self._revision = rev
                status.set(state)
                formatted = json.dumps(json.loads(request), ensure_ascii=False, indent=2) if request else ""
                for view, value in zip(self.views, (formatted, reply or "")):
                    view.configure(state="normal")
                    view.delete("1.0", "end")
                    if value:
                        view.insert("1.0", value)
                    view.configure(state="disabled")
            if expression_text is not None:
                text = self.expression.display()
                if text != expression_text.get():
                    expression_text.set(text)
            self._after = win.after(100, refresh)

        win.protocol("WM_DELETE_WINDOW", self.close)
        win.bind("<Escape>", self.stop)
        refresh()

    def clear(self):
        self.trace.clear()
        if self.reset_expression is not None:
            self.reset_expression()
        if self.window is not None:
            for view in self.views:
                view.configure(state="normal")
                view.delete("1.0", "end")
                view.configure(state="disabled")

    def close(self):
        if self.window is not None:
            if self.abort_preview is not None:
                self.abort_preview()
            self.window.after_cancel(self._after)
            self.window.destroy()
            self.window = None
            self.views = ()

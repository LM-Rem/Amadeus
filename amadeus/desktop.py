"""Local Windows workbench. Only a user-held button may start the microphone."""
import argparse
from datetime import datetime, timedelta
import os
from pathlib import Path
from queue import Empty
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog

from .local import GEMMA, MODELS, Ollama
from .core import Refused
from .pictures import PREFIX, dimensions, load_preview
from .persona import CARDS, pair
from .playback import Speaker
from .providers import Mock
from .session import Session
from .review import PERIODS
from .episodes import PAGE as EXPERIENCE_PAGE
from .self_view import PAGE as SELF_PAGE
from .reflection import can_generate, format_diary
from .speech import JapaneseVoice, VOICES
from .extraction import event_parts
from .capture import HoldRecorder
from .motion import Controller, Output, LISTEN, THINK, IDLE
from .preview import Preview

BG, PANEL, FG, MUTED, GOLD, RED = "#101317", "#1D232A", "#F3EEE8", "#BAC3CC", "#FFB36B", "#782838"
FONT = "Microsoft YaHei UI"


class Window:
    def __init__(self, root, session, style="F1"):
        self.root, self.session = root, session
        self.label = getattr(session.provider, "model", "离线模拟")
        self.busy, self.private, self.stopped = True, False, False
        self.stop_event, self.ticket = None, None
        self.recorder = None
        self.preview = None
        self.action = None
        output = None
        if session.motion:
            try:
                output = Output(Controller())
            except (OSError, AttributeError, ValueError):
                session.motion = False
        options = {"sink":output} if output else {}
        self.speaker = Speaker(self.receipt, lambda: JapaneseVoice(style), **options)
        self.voiced = tk.BooleanVar(value=False)
        self.status = tk.StringVar(value="正在打开本机记录…")
        self.mode = tk.StringVar(value=self.label + "   /   本机明文记录")
        root.title("Amadeus   ·   对话实验室   ·   " + session.persona)
        root.geometry("1060x690" if output else "920x690")
        root.minsize(670, 480)
        root.configure(bg=BG, padx=22, pady=18)
        root.option_add("*Font", (FONT, 11))
        top = tk.Frame(root, bg=BG)
        top.pack(fill="x", pady=(0,16))
        tk.Label(top, text="AMADEUS", font=("Segoe UI", 17, "bold"), bg=BG, fg=GOLD).pack(side="left")
        tk.Label(top, textvariable=self.mode, bg=BG, fg=MUTED).pack(side="left", padx=14)
        self.privacy = self.button(top, "进入私密", lambda: self.start("private"))
        self.privacy.pack(side="right")
        self.library = self.button(top, "记忆", lambda: self.start("memory"))
        self.library.pack(side="right", padx=6)
        self.search = self.button(top, "查原文", self.find)
        self.search.pack(side="right")
        if output:
            self.toggle_btn = self.button(top, "隐藏预览", self.toggle_preview)
            self.toggle_btn.pack(side="right", padx=6)
            root.minsize(850,520)
        bar = tk.Frame(root, bg=BG)
        bar.pack(side="bottom", fill="x", pady=(9,0))
        self.voice = tk.Checkbutton(bar, text="日语朗读 " + style, variable=self.voiced, bg=BG,
                                    activebackground=BG, activeforeground=GOLD, fg=FG,
                                    selectcolor=BG, command=self.mute)
        self.voice.pack(side="left")
        self.file_btn = self.button(bar, "转写文件", self.choose)
        self.file_btn.pack(side="left", padx=6)
        self.talk = self.button(bar, "按住说话", lambda: None)
        self.talk.pack(side="left")
        self.talk.bind("<ButtonPress-1>", self.press)
        self.talk.bind("<ButtonRelease-1>", self.release)
        root.bind("<FocusOut>", self.check_focus)
        root.bind("<Unmap>", self.unmapped)
        self.button(bar, "停止  Esc", self.stop, RED).pack(side="right")
        tk.Label(bar, textvariable=self.status, fg=MUTED, bg=BG, anchor="e").pack(fill="x", padx=8)
        compose = tk.Frame(root, bg=PANEL)
        compose.pack(side="bottom", fill="x", pady=(12,0))
        self.send_btn = self.button(compose, "发送  ↵", self.send, GOLD, BG)
        self.send_btn.pack(side="right", padx=8, pady=8)
        self.picture_btn = None
        if self.label == GEMMA:
            self.picture_btn = self.button(compose, "选图片", self.choose_picture)
            self.picture_btn.pack(side="right", pady=8)
        self.entry = tk.Entry(compose, bg=PANEL, fg=FG, insertbackground=GOLD, relief="flat", font=(FONT,13))
        self.entry.pack(fill="x", expand=True, padx=14, pady=12)
        self.entry.bind("<Return>", self.send)
        root.bind("<Escape>", self.stop)
        self.log = tk.Text(root, bg=BG, fg=FG, relief="flat", wrap="char", state="disabled",
                           padx=8, pady=10, spacing1=3, spacing3=4, font=(FONT,12))
        scroll = tk.Scrollbar(root, command=self.log.yview)
        scroll.pack(side="right", fill="y")
        self.log.configure(yscrollcommand=scroll.set)
        if output:
            self.preview = Preview(root, output, self.activity)
            self.preview.pack(side="left", fill="y", padx=(0,14))
        self.log.pack(expand=True, fill="both")
        self.log.tag_configure("author", foreground=GOLD, font=(FONT,10,"bold"), spacing1=12)
        self.log.tag_configure("ja", foreground=MUTED, font=("Yu Gothic UI",12))
        self.log.tag_configure("note", foreground=MUTED, font=(FONT,10))
        self.log.tag_configure("user", justify="right", background=PANEL, rmargin=10, spacing1=10, spacing3=10)
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.entry.focus_set()
        self.poll()

    def activity(self):
        if self.recorder and not self.recorder.release.is_set():
            return LISTEN
        if self.busy and not self.stopped and self.action in ("send","picture","pcm","transcribe"):
            return THINK
        return IDLE

    def toggle_preview(self):
        self.preview.visible = not self.preview.visible
        if self.preview.visible:
            self.preview.pack(side="left", fill="y", padx=(0,14),before=self.log)
        else:
            self.preview.pack_forget()
        self.toggle_btn.configure(text="隐藏预览" if self.preview.visible else "显示预览")

    @staticmethod
    def button(parent, label, action, bg=PANEL, fg=FG):
        return tk.Button(parent, text=label, command=action, bg=bg, fg=fg, activebackground=MUTED,
                         activeforeground=BG, padx=12, pady=5, relief="flat", cursor="hand2")

    def write(self, text, tag="", clear=False):
        self.log.configure(state="normal")
        if clear:
            self.log.delete("1.0", "end")
        self.log.insert("end", text + "\n", tag)
        self.log.configure(state="disabled")
        self.log.see("end")

    def answer(self, line):
        try:
            ja, zh = pair(line)
        except ValueError:
            self.write(line)
            return
        self.write(ja, "ja")
        self.write(zh)

    def start(self, action, value=None):
        if self.busy or self.recorder:
            return
        self.ticket = self.speaker.cancel()
        self.busy, self.stopped, self.index = True, False, 0
        self.action = action
        self.status.set("正在生成…" if action == "send" else "处理中…")
        if action == "picture":
            self.status.set("Gemma 正在本机看图…")
        self.stop_event = self.session.request(action, value)
        self.send_btn.configure(state="disabled")
        if self.picture_btn:
            self.picture_btn.configure(state="disabled")
        for widget in (self.privacy, self.library, self.file_btn, self.search, self.talk):
            widget.configure(state="disabled")

    def send(self, event=None):
        text = self.entry.get().strip()
        if self.busy or self.recorder or not text:
            return
        self.entry.delete(0, "end")
        self.write(text, "user")
        self.write("AMADEUS", "author")
        self.start("send", text)

    def mute(self):
        if not self.voiced.get():
            self.speaker.cancel()

    def stop(self, event=None):
        self.stopped = True
        if self.recorder:
            self.recorder.finish(cancel=True)
        if self.stop_event:
            self.stop_event.set()
        self.speaker.cancel()
        self.status.set("已停止输出，等待本轮结束" if self.busy else "已停止朗读")

    def press(self, event=None):
        if self.busy or self.private or self.recorder:
            return "break"
        if self.entry.get():
            self.status.set("请先处理输入框中的草稿")
            return "break"
        self.ticket = self.speaker.cancel()
        self.recorder = HoldRecorder(lambda name, value: self.session.events.put((name, value)))
        self.talk.configure(text="松开结束", bg=RED)
        self.status.set("正在打开麦克风…")
        self.recorder.start()
        return "break"

    def release(self, event=None):
        if self.recorder:
            self.recorder.finish()
            self.status.set("正在关闭麦克风…")
        return "break"

    def check_focus(self, event):
        if self.recorder:
            self.root.after_idle(self.cancel_if_inactive)

    def cancel_if_inactive(self):
        if self.recorder and self.root.focus_displayof() is None:
            self.recorder.finish(cancel=True)

    def unmapped(self, event):
        if event.widget is self.root and self.recorder:
            self.recorder.finish(cancel=True)

    def choose_picture(self):
        if self.busy or self.private or self.recorder:
            return
        path = filedialog.askopenfilename(parent=self.root, title="选择一张本机 PNG 图片",
                                          filetypes=[("PNG 图片", "*.png")])
        if not path:
            return
        try:
            data, photo = load_preview(self.root, path)
        except Refused as exc:
            messagebox.showerror("图片未发送", str(exc), parent=self.root)
            return
        win = self.dialog("分享一张图片给本机 Gemma")
        self.show_thumbnail(win, photo)
        tk.Label(win, text="只发送本图与问题。成功后图片副本和问答保存在本机明文库。\n"
                 "可在「查原文」搜索“图片”回看或删除。透明区域按白底处理。",
                 bg=BG, fg=MUTED).pack(pady=8)
        question = tk.Entry(win, width=48, bg=PANEL, fg=FG, insertbackground=FG, font=(FONT,12))
        question.pack(fill="x", ipady=6)
        question.insert(0, self.entry.get().strip() or "这张图里有什么？")
        question.focus_set()
        question.selection_range(0, "end")
        def confirm():
            text = question.get().strip()
            if not text or self.busy or self.private or self.recorder:
                return
            win.destroy()
            self.entry.delete(0,"end")
            self.write(PREFIX + text,"user")
            self.write("AMADEUS","author")
            self.start("picture", (text, data))
        self.button(win,"取消",win.destroy).pack(side="left",pady=10)
        self.button(win,"发送图片并保存问答",confirm,GOLD,BG).pack(side="right",pady=10)

    def show_thumbnail(self, win, photo):
        width, height = photo.width(), photo.height()
        scale = max(1, (width+599)//600, (height+319)//320)
        thumb = photo.subsample(scale, scale)
        caption = f"{width} × {height}" + ("   ·   点击查看原尺寸" if scale > 1 else "")
        label = tk.Label(win, image=thumb, text=caption, compound="top", fg=GOLD, bg=BG)
        label.image = thumb
        label.pack()
        if scale > 1:
            def inspect(event):
                detail = tk.Toplevel(win, bg=BG)
                detail.title("原尺寸 · 拖动画面查看")
                detail.transient(win)
                detail.grab_set()
                view = tk.Canvas(detail, width=min(width, 900), height=min(height, 540),
                                 scrollregion=(0,0,width,height), highlightthickness=0, cursor="fleur")
                view.create_image(0,0,image=photo,anchor="nw")
                view.pack(fill="both", expand=True)
                view.bind("<ButtonPress-1>",lambda e: view.scan_mark(e.x,e.y))
                view.bind("<B1-Motion>",lambda e: view.scan_dragto(e.x,e.y,gain=1))
                def back(event=None):
                    detail.destroy()
                    win.grab_set()
                detail.protocol("WM_DELETE_WINDOW",back)
                detail.bind("<Escape>",back)
            label.configure(cursor="hand2")
            label.bind("<Button-1>",inspect)

    def choose(self):
        if self.busy or self.private or self.recorder:
            return
        if self.entry.get():
            self.status.set("请先处理输入框中的草稿")
            return
        path = filedialog.askopenfilename(filetypes=[("本机音频", "*.wav *.flac *.ogg")])
        if path and not str(Path(path)).startswith("\\\\"):
            self.start("transcribe", path)

    def receipt(self, index, status):
        if status == "unavailable":
            self.session.events.put(("audio_error", self.ticket))

    def handle(self, kind, value):
        if kind == "fatal":
            messagebox.showerror("本机会话", value)
            self.close()
            return
        if kind == "affect" and self.preview:
            self.preview.reflect(value)
        elif kind == "listening" and self.recorder is value and not value.release.is_set():
            self.status.set("● 录音中  ·  最长 60 秒")
        elif kind == "recorded":
            recorder, error = value
            if recorder is not self.recorder:
                recorder.data.clear()
                return
            self.recorder = None
            self.talk.configure(text="按住说话", bg=PANEL)
            if recorder.cancelled.is_set() or self.private or self.busy:
                recorder.data.clear()
                self.status.set("录音已丢弃")
            elif error:
                self.status.set(error)
            else:
                self.start("pcm", recorder.data)
                self.status.set("麦克风关闭 · 本地转写中")
        elif kind == "ready":
            self.busy = False
            if self.picture_btn:
                self.picture_btn.configure(state="disabled" if self.private else "normal")
            self.send_btn.configure(state="normal")
            self.privacy.configure(state="normal")
            for widget in (self.library, self.file_btn, self.search, self.talk):
                widget.configure(state="disabled" if self.private else "normal")
            if self.stopped:
                self.status.set("已停止输出")
            elif self.status.get() in ("正在生成…", "Gemma 正在本机看图…", "处理中…", "正在打开本机记录…", "麦克风关闭 · 本地转写中"):
                self.status.set("就绪   ·   麦克风关闭")
        elif kind == "history":
            self.write("最近对话" if value else "今天想聊什么？", "note", clear=True)
            for q, a, state in value:
                self.write(q, "user")
                self.write("AMADEUS", "author")
                for line in a.splitlines():
                    self.answer(line)
                if state != "done":
                    self.write("未完成 · " + state, "note")
        elif kind == "line" and not self.stopped:
            self.answer(value.strip())
            if self.voiced.get() and not self.private:
                self.index += 1
                if not self.speaker.submit(self.ticket, self.index, pair(value)[0]):
                    self.status.set("本句仅显示文字")
        elif kind == "private":
            self.private = value
            self.voiced.set(False)
            self.entry.delete(0, "end")
            self.mode.set("私密模拟   /   仅内存" if value else self.label + "   /   本机明文记录")
            self.privacy.configure(text="返回普通" if value else "进入私密")
            for widget in (self.voice, self.library, self.file_btn):
                widget.configure(state="disabled" if value else "normal")
        elif kind == "draft" and not self.stopped:
            if not value.strip():
                self.status.set("没听清，请重试")
            elif not self.entry.get():
                self.entry.insert(0, value)
                self.status.set("转写草稿，请核对后发送")
            else:
                self.write("未发送的转写草稿 · " + value, "note")
        elif kind == "memory":
            self.show_memory(value)
        elif kind == "review":
            self.show_review(value)
        elif kind == "diary":
            self.show_diary(value)
        elif kind == "reflection_draft" and not self.stopped and not self.private:
            self.show_reflection(value)
        elif kind == "self_view":
            self.show_self_view(*value)
        elif kind == "experiences":
            self.show_experiences(*value)
        elif kind == "matches":
            self.show_matches(*value)
        elif kind == "picture_data" and not self.private:
            seq, data = value
            try:
                dimensions(data)
                photo = tk.PhotoImage(master=self.root, data=data, format="png")
            except (Refused, tk.TclError):
                self.status.set("无法显示图片副本")
                return
            win = self.dialog(f"图片副本 · #{seq}")
            self.show_thumbnail(win, photo)
            self.button(win, "关闭", win.destroy).pack(pady=6)
        elif kind == "confirm_erase":
            self.root.after_idle(self.confirm_erase, value)
        elif kind == "erased":
            self.status.set(f"已删除本机记录 {value} 轮")
        elif kind == "detail":
            self.show_detail(*value)
        elif kind == "error":
            self.speaker.cancel()
            self.write(value, "note")
        elif kind == "audio_error" and value is self.ticket:
            self.status.set("朗读不可用，请检查语音环境")
        elif kind == "saved":
            self.status.set("已更新记忆 · " + value)
        elif kind == "muted":
            self.status.set("已暂停召回，仍可手动查看" if value else "已恢复召回")

    def find(self):
        if self.busy or self.private or self.recorder:
            return
        query = simpledialog.askstring("查历史原文", "当前模式 · 请输入 1–64 字。包含已暂停召回的历史。", parent=self.root)
        if query and query.strip():
            self.start("find", (query.strip(), None))

    def show_matches(self, query, rows):
        win = self.dialog("历史原文 · " + query)
        win.geometry("620x490")
        win.minsize(390, 270)
        def older():
            win.destroy()
            self.start("find", (query, rows[9].seq))
        if len(rows) > 10:
            self.button(win, "更早的记录", older).pack(side="bottom", pady=5)
        def select():
            seq = simpledialog.askinteger("删除本机原文", "请输入本页显示的对话编号", parent=win)
            if seq is None:
                return
            if seq not in {r.seq for r in rows[:10]}:
                messagebox.showinfo("查原文", "本页没有该编号。", parent=win)
                return
            win.destroy()
            self.start("preview", seq)
        if rows:
            self.button(win, "按编号删除…", select, RED).pack(side="bottom", pady=5)
        tk.Label(win, text="北京时间 · 历史原文可能已更正，不代表当前状态", bg=BG, fg=MUTED).pack()
        box = tk.Text(win, bg=PANEL, fg=FG, relief="flat", wrap="char", padx=10, pady=8, spacing3=5)
        bar = tk.Scrollbar(win, command=box.yview)
        bar.pack(side="right", fill="y")
        box.configure(yscrollcommand=bar.set)
        box.pack(fill="both", expand=True)
        box.tag_configure("time", foreground=GOLD, spacing1=10)
        if not rows:
            box.insert("end", "没有匹配的历史记录。")
        def view(seq):
            win.destroy()
            self.start("view_picture", seq)
        for item in rows[:10]:
            box.insert("end", f"#{item.seq}    {item.when()}    {item.status}\n", "time")
            if item.picture:
                tag = f"picture{item.seq}"
                box.tag_configure(tag, underline=True, foreground=GOLD)
                box.tag_bind(tag, "<Button-1>", lambda event, seq=item.seq: view(seq))
                box.insert("end", "查看图片副本\n", tag)
            box.insert("end", f"你 · {item.question}\nAmadeus · {item.answer}\n")
        box.configure(state="disabled")

    def confirm_erase(self, plan):
        if self.private:
            return
        message = (f"#{plan.seq}    {plan.question[:180]}\n\n"
                   f"删除该轮及明确引用链，共 {len(plan.ids)} 轮？\n"
                   "本机操作无法撤销。历史备份和独立复述可能仍有副本。")
        if messagebox.askyesno("删除本机原文", message, parent=self.root, default="no"):
            self.start("erase", plan)

    def show_review(self, result):
        win = self.dialog("记忆回顾")
        win.geometry("680x465")
        win.minsize(475, 290)
        def open_view(action, value):
            win.destroy()
            self.start(action, value)
        def navigate(period, anchor):
            open_view("review", (period, anchor.isoformat() if anchor else None))
        nav = tk.Frame(win, bg=BG)
        nav.pack(pady=6)
        self.button(nav, "上一期", lambda: navigate(result.period, result.start - timedelta(days=1))).pack(side="left")
        for period, label in PERIODS.items():
            self.button(nav, label, lambda p=period: navigate(p, result.anchor),
                        RED if period == result.period else PANEL).pack(side="left", padx=2)
        self.button(nav, "下一期", lambda: navigate(result.period, result.stop)).pack(side="left")
        self.button(nav, "回到本期", lambda: navigate(result.period, None)).pack(side="left", padx=5)
        tk.Label(win, text=result.title, fg=GOLD, bg=BG).pack(pady=4)
        tk.Label(win, text="按记录日期汇总 · 已排除暂停项 · 点击主题查看来源", fg=MUTED, bg=BG).pack()
        box = tk.Text(win, bg=PANEL, fg=FG, relief="flat", wrap="char", padx=14, pady=10)
        bar = tk.Scrollbar(win, command=box.yview)
        bar.pack(side="right", fill="y")
        box.configure(yscrollcommand=bar.set)
        box.pack(fill="both", expand=True, pady=6)
        if not result.topics:
            box.insert("end", "这段时间没有可回顾的修订。")
        for i, topic in enumerate(result.topics):
            tag = f"topic{i}"
            box.tag_configure(tag, foreground=GOLD, underline=True, spacing1=8)
            box.tag_bind(tag, "<Button-1>", lambda event, k=topic.key: open_view("detail", k))
            box.insert("end", topic.key + "\n", tag)
            box.insert("end", topic.summary + "\n\n")
        box.configure(state="disabled")

    def show_experiences(self, label, rows, links):
        win = self.dialog("经历时间线 · " + label)
        win.geometry("660x480")
        tk.Label(win, text="按记录时间 · 更正与此前原文并列 · 不代表已核实的事实",
                 fg=MUTED, bg=BG).pack(pady=6)
        page = rows[:EXPERIENCE_PAGE]
        if len(rows) > EXPERIENCE_PAGE:
            def older():
                win.destroy()
                self.start("experiences", (label, page[-1].original.seq))
            self.button(win, "更早的来源", older).pack(side="bottom", pady=6)
        box = tk.Text(win, bg=PANEL, fg=FG, relief="flat", wrap="char", padx=12, pady=8)
        bar = tk.Scrollbar(win, command=box.yview)
        bar.pack(side="right", fill="y")
        box.configure(yscrollcommand=bar.set)
        box.pack(fill="both", expand=True)
        box.tag_configure("source", foreground=GOLD, spacing1=7)
        if not page:
            box.insert("end", "此标签暂无可回顾的来源。")
        for row in page:
            original = row.original
            action = "更正记录" if row.note.correction else "经历记录"
            box.insert("end", f"#{original.seq}  {original.when()}  ·  {action}\n", "source")
            box.insert("end", row.note.body + "\n\n")
        if links:
            box.insert("end", "关联经历 · 依用户原文，不自动推断因果\n", "source")
        def follow(other):
            win.destroy()
            self.start("experiences", (other, None))
        for i, link in enumerate(links):
            tag = f"link{i}"
            box.tag_configure(tag, foreground=GOLD, underline=True, spacing1=6)
            box.tag_bind(tag, "<Button-1>", lambda event, other=link.other: follow(other))
            box.insert("end", f"打开「{link.other}」", tag)
            box.insert("end", f"  ·  #{link.original.seq}  {link.original.when()}\n"
                              f"「{link.left}」↔「{link.right}」 · {link.body}\n\n")
        box.configure(state="disabled")

    def show_diary(self, result):
        win = self.dialog("本机日记预览")
        win.geometry("660x490")
        nav = tk.Frame(win, bg=BG)
        nav.pack(pady=6)
        def navigate(day):
            win.destroy()
            self.start("diary", day.isoformat() if day else None)
        self.button(nav, "前一天", lambda: navigate(result.day - timedelta(days=1))).pack(side="left")
        self.button(nav, "后一天", lambda: navigate(result.day + timedelta(days=1))).pack(side="left", padx=4)
        self.button(nav, "今天", lambda: navigate(None)).pack(side="left")
        if result.sources and can_generate(self.session.provider):
            def draft():
                win.destroy()
                self.start("draft_reflection", result.day.isoformat())
            self.button(nav, "生成本机反思草稿", draft).pack(side="left", padx=8)
        box = tk.Text(win, bg=PANEL, fg=FG, relief="flat", wrap="char", padx=12, pady=8)
        bar = tk.Scrollbar(win, command=box.yview)
        bar.pack(side="right", fill="y")
        box.configure(yscrollcommand=bar.set)
        box.pack(fill="both", expand=True)
        box.insert("end", format_diary(result))
        box.configure(state="disabled")

    def show_reflection(self, draft):
        win = self.dialog("反思草稿 · " + draft.day.isoformat())
        win.geometry("660x485")
        tk.Label(win, text="仅供核对 · 只核对编号是否存在，不保证模型理解正确 · 未保存、未安排",
                 fg=MUTED, bg=BG).pack(pady=6)
        box = tk.Text(win, bg=PANEL, fg=FG, relief="flat", wrap="char", padx=12, pady=8)
        bar = tk.Scrollbar(win, command=box.yview)
        bar.pack(side="right", fill="y")
        box.configure(yscrollcommand=bar.set)
        box.pack(fill="both", expand=True)
        box.insert("end", draft.ja + "\n\n" + draft.zh + "\n\n原文节选\n")
        for item in draft.sources:
            box.insert("end", f"#{item.seq} · {item.kind}「{item.label}」：{item.excerpt}\n")
        box.configure(state="disabled")

    def show_self_view(self, label, rows):
        win = self.dialog("Amadeus 自我记录 · " + label)
        win.geometry("660x480")
        tk.Label(win, text=f"{self.session.persona} · 仅已完成的发言 · 承诺不是定时任务",
                 fg=MUTED, bg=BG).pack(pady=6)
        page = rows[:SELF_PAGE]
        if len(rows) > SELF_PAGE:
            def older():
                win.destroy()
                self.start("self_view", (label, page[-1].source.seq))
            self.button(win, "更早的发言", older).pack(side="bottom", pady=6)
        box = tk.Text(win, bg=PANEL, fg=FG, relief="flat", wrap="char", padx=12, pady=8)
        bar = tk.Scrollbar(win, command=box.yview)
        bar.pack(side="right", fill="y")
        box.configure(yscrollcommand=bar.set)
        box.pack(fill="both", expand=True)
        box.tag_configure("source", foreground=GOLD, spacing1=8)
        if not page:
            box.insert("end", "此标签暂无当前角色版的可核对发言。")
        for row in page:
            src = row.source
            kind = "承诺提案（未安排）" if row.inquiry.kind == "承诺" else row.inquiry.kind
            box.insert("end", f"#{src.seq}  {src.when()}  ·  {kind}\n", "source")
            box.insert("end", f"你 · {row.inquiry.question}\n")
            for line in src.answer.splitlines():
                box.insert("end", line.replace("｜", "\n", 1) + "\n" if row.lang == "dual" else line + "\n")
            box.insert("end", "\n")
        box.configure(state="disabled")

    def show_memory(self, facts):
        win = self.dialog("当前记忆")
        def open_review():
            win.destroy()
            self.start("review", ("week", None))
        self.button(win, "记忆回顾", open_review).pack(pady=4)
        def open_experiences():
            label = simpledialog.askstring(
                "经历时间线", "输入经历标签。可在聊天框输入「经历「标签」：正文」记录新经历。", parent=win)
            if label and label.strip():
                win.destroy()
                self.start("experiences", (label, None))
        self.button(win, "经历时间线", open_experiences).pack(pady=4)
        def open_self():
            label = simpledialog.askstring(
                "Amadeus 自我记录", "输入标签。可先发送：问观点「构图」：你会选哪一种？", parent=win)
            if label and label.strip():
                win.destroy()
                self.start("self_view", (label, None))
        self.button(win, "自我记录", open_self).pack(pady=4)
        def open_diary():
            win.destroy()
            self.start("diary")
        self.button(win, "日记预览", open_diary).pack(pady=4)
        tk.Label(win, text="选择一条查看修订和来源" if facts else "暂无记录", fg=MUTED, bg=BG).pack(pady=10)
        rows = tk.Listbox(win, bg=PANEL, fg=FG, selectbackground=RED, relief="flat", width=52, height=14)
        rows.pack(expand=True, fill="both")
        for f in facts:
            rows.insert("end", f"  #{f.revision}    {f.key}    {f.value}")
        def select(event=None):
            if rows.curselection():
                key = facts[rows.curselection()[0]].key
                win.destroy()
                self.start("detail", key)
        rows.bind("<Double-1>", select)
        rows.bind("<Return>", select)
        self.button(win, "查看详情", select).pack(pady=8)

    def dialog(self, title):
        win = tk.Toplevel(self.root, bg=BG, padx=15, pady=12)
        win.title(title)
        win.transient(self.root)
        win.grab_set()
        win.bind("<Escape>", lambda e: win.destroy())
        return win

    def show_detail(self, key, rows, count, muted, archived):
        win = self.dialog(key + "  ·  修订记录")
        box = tk.Text(win, width=52, height=14, bg=PANEL, fg=FG, wrap="char", padx=8, pady=8)
        box.pack(fill="both", expand=True)
        for f, source in rows:
            when = datetime.fromtimestamp(f.at).strftime("%Y-%m-%d %H:%M")
            box.insert("end", f"#{f.revision}    {when}    {f.value}\n{source}\n\n")
        box.configure(state="disabled")
        def forget():
            note = "\n恢复会重放撤销，已有加密备份中的旧内容尚未物理清除。" if archived else ""
            if messagebox.askyesno("删除本机记录", f"删除「{key}」的 {len(rows)} 个版本和 {count} 条关联对话？无法撤销。" + note,
                                   parent=win, default="no"):
                win.destroy()
                self.start("forget", key)
        def correct():
            updated = simpledialog.askstring("更正记录", key, initialvalue=rows[0][0].value, parent=win)
            if updated is not None:
                win.destroy()
                self.start("correct", (key, updated))
        def toggle():
            win.destroy()
            self.start("mute", (key, not muted))
        self.button(win, "恢复召回" if muted else "暂停召回，保留记录", toggle).pack(pady=6)
        if event_parts(key)[0]:
            tk.Label(win, text="请在聊天中输入“" + key + "改到下周一”等明确指令", fg=MUTED, bg=BG).pack()
        elif rows:
            self.button(win, "更正并保留修订记录", correct).pack(pady=6)
        self.button(win, "删除全部版本及关联对话", forget, RED).pack(pady=8)

    def poll(self):
        try:
            while True:
                kind, value = self.session.events.get_nowait()
                self.handle(kind, value)
                if kind == "fatal":
                    return
        except Empty:
            self.root.after(25, self.poll)

    def close(self):
        self.stop()
        if self.recorder:
            self.recorder.worker.join(timeout=1)
            if not self.recorder.worker.is_alive():
                self.recorder.data.clear()
        self.session.request("exit")
        self.root.destroy()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--local", action="store_true", help="使用本机 Ollama")
    parser.add_argument("--model", choices=MODELS, help="选择已安装的本机模型")
    parser.add_argument("--preview", action="store_true", help="启用原创表现测试载体，需要先编译控制器")
    parser.add_argument("--voice", choices=VOICES, default="F1", help="选择固定声，仍需勾选朗读")
    parser.add_argument("--persona", choices=CARDS, default=CARDS[0], help="本次启动使用的角色卡")
    args = parser.parse_args()
    if args.model and not args.local:
        parser.error("--model 仅与 --local 配合使用")
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
    root = tk.Tk()
    session = Session(base / "Amadeus" / "p1.sqlite3", Ollama(args.model or MODELS[0]) if args.local else Mock(),
                      motion=args.preview, persona=args.persona)
    window = Window(root, session, args.voice)
    if args.preview and not window.preview:
        window.write("未加载表现组件。请运行 python tools/build_motion.py 后重启。","note")
    try:
        root.mainloop()
    finally:
        window.speaker.close()
        session.worker.join(timeout=1)


if __name__ == "__main__":
    main()

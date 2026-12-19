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
from .threads import format_threads
from .followup import Exchange, describe as describe_followup
from .speech import JapaneseVoice, VOICES
from .extraction import event_parts
from .capture import HoldRecorder
from .motion import Controller, Output, LISTEN, THINK, IDLE
from .preview import Preview
from .avatar import Avatar
from .ollama_service import LocalOllama
from .kurisu_tts import KurisuOrFixed, STYLES as QWEN_VOICES

BG, PANEL, FG, MUTED, GOLD, RED = "#101317", "#1D232A", "#F3EEE8", "#BAC3CC", "#FFB36B", "#782838"
FONT = "Microsoft YaHei UI"


class Window:
    def __init__(self, root, session, style="F1", *, live2d=False, qwen_voice=None, companion=False):
        self.root, self.session = root, session
        self.bridge = None
        self.companion = None
        self.center = None
        self.open_center = False
        self.qwen_voice = qwen_voice
        self.label = getattr(session.provider, "model", "离线模拟")
        self.busy, self.private, self.stopped = True, False, False
        self.stop_event, self.ticket = None, None
        self.recorder = None
        self.preview = self.avatar = None
        self.avatar_problem = None
        self.action = None
        output = None
        if session.motion:
            try:
                output = Output(Controller())
            except (OSError, AttributeError, ValueError):
                session.motion = False
        if live2d:
            if output is None:
                self.avatar_problem = "表现控制器未加载，请运行 python tools/build_motion.py。"
            else:
                try:
                    self.avatar = Avatar(root, output, self.activity, lambda: self.private)
                except (OSError, ValueError):
                    self.avatar_problem = "角色资源或浏览器未就绪，仍可对话和朗读。参见 Live2D 使用说明。"
        options = {"sink":output} if output else {}
        def fixed():
            return JapaneseVoice(style)
        def fallback_notice():
            session.events.put(("voice_fallback", style))
        def voice_factory():
            return KurisuOrFixed(qwen_voice, fixed, fallback_notice) if qwen_voice else fixed()
        self.speaker = Speaker(self.receipt, voice_factory, warmup=live2d, segment=live2d,
                               chunk_size=40 if qwen_voice else 240, **options)
        self.voiced = tk.BooleanVar(value=live2d)
        self.status = tk.StringVar(value="正在打开本机记录…")
        self.mode = tk.StringVar(value=self.label + "   /   本机明文记录")
        root.title("Amadeus   ·   对话实验室   ·   " + session.persona)
        side_by_side = live2d and self.avatar and root.winfo_screenwidth() >= 1490
        root.geometry("910x690+22+50" if side_by_side else ("1060x690" if output and not live2d else "920x690"))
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
        self.manage = self.button(top, "管理中心", lambda: self.start("center"))
        self.manage.pack(side="right",padx=4)
        if self.avatar:
            self.button(top, "打开角色", self.show_avatar).pack(side="right", padx=6)
        elif self.avatar_problem:
            tk.Label(top, text="角色未就绪", fg=GOLD, bg=BG).pack(side="right", padx=6)
        if output and not live2d and not companion:
            self.toggle_btn = self.button(top, "隐藏预览", self.toggle_preview)
            self.toggle_btn.pack(side="right", padx=6)
            root.minsize(850,520)
        self.top = top
        bar = tk.Frame(root, bg=BG)
        bar.pack(side="bottom", fill="x", pady=(9,0))
        voice_name = "Kurisu 0.6B 试验" if qwen_voice == "pilot" else qwen_voice
        voice_label = f"{voice_name} · CPU 试听（备用 {style}）" if qwen_voice else style
        self.voice = tk.Checkbutton(bar, text="日语朗读 " + voice_label, variable=self.voiced, bg=BG,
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
        if output and not live2d and not companion:
            self.preview = Preview(root, output, self.activity)
            self.preview.pack(side="left", fill="y", padx=(0,14))
        self.log.pack(expand=True, fill="both")
        self.log.tag_configure("author", foreground=GOLD, font=(FONT,10,"bold"), spacing1=12)
        self.log.tag_configure("ja", foreground=MUTED, font=("Yu Gothic UI",12))
        self.log.tag_configure("note", foreground=MUTED, font=(FONT,10))
        self.log.tag_configure("user", justify="right", background=PANEL, rmargin=10, spacing1=10, spacing3=10)
        root.protocol("WM_DELETE_WINDOW", self.close)
        if companion and output:
            from .companion import Companion
            self.companion = Companion(self, output)
            self.button(top, "桌面", self.companion.show).pack(side="right",padx=5)
            self.button(top, "退出", self.close).pack(side="right")
        elif companion:
            self.write("桌面陪伴未加载，请用 python tools/build_motion.py 构建控制器。","note")
        self.entry.focus_set()
        self.poll_timer = None
        self.poll()
        if self.avatar:
            root.after_idle(self.show_avatar)
        elif self.avatar_problem:
            self.write(self.avatar_problem, "note")

    def enable_phone(self):
        from .phone import Bridge, Link
        link = Link(self.session, self.speaker)
        self.bridge = Bridge(link)
        self.session.link = link
        self.session.request("link")

        def pairing():
            if not self.private:
                messagebox.showinfo("手机连接 · 仅限可信 USB",
                    "本次连接码  " + link.code + "\n手机将能读取近期普通对话、安排并发送消息。"
                    "\n关闭本窗口所在的桌面程序可让连接码失效。", parent=self.root)

        self.button(self.top, "手机", pairing).pack(side="right", padx=4)

    def show_avatar(self):
        if self.avatar:
            try:
                self.avatar.show()
            except OSError:
                self.write("无法打开角色窗；仍可使用本机对话和日语朗读。", "note")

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
        if self.qwen_voice and action in ("send", "picture") and self.voiced.get() and not self.private:
            self.speaker.prepare_next(self.ticket)
        self.status.set("正在生成…" if action == "send" else "处理中…")
        if action == "picture":
            self.status.set("Gemma 正在本机看图…")
        self.stop_event = self.session.request(action, value)
        self.send_btn.configure(state="disabled")
        if self.picture_btn:
            self.picture_btn.configure(state="disabled")
        for widget in (self.privacy, self.library, self.manage, self.file_btn, self.search, self.talk):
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
        if kind == "affect":
            if self.companion:
                self.companion.rig.reflect(value)
            if self.preview:
                self.preview.reflect(value)
            if self.avatar and not self.private:
                self.avatar.reflect(value)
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
            if self.open_center:
                self.open_center = False
                self.root.after_idle(self.manage.invoke)
            elif self.action in ("erase","mute","correct","forget") and self.center and self.center.win.winfo_exists():
                self.root.after_idle(self.center.resume)
            if self.picture_btn:
                self.picture_btn.configure(state="disabled" if self.private else "normal")
            self.send_btn.configure(state="normal")
            self.privacy.configure(state="normal")
            for widget in (self.library, self.manage, self.file_btn, self.search, self.talk):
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
                output = self.bridge.link.outputs if self.bridge else self.speaker
                if not output.submit(self.ticket, self.index, pair(value)[0]):
                    self.status.set("本句仅显示文字")
        elif kind == "recall_sources" and not self.private and not self.stopped:
            self.write(value, "note")
        elif kind == "private":
            self.private = value
            if self.avatar:
                self.avatar.host.reset()
                self.avatar.reflect(None)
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
        elif kind == "center" and not self.private:
            from .center import Center
            if not self.center or not self.center.win.winfo_exists():
                self.center = Center(self)
            self.center.display(value)
        elif kind == "maintained":
            messagebox.showinfo("本机数据维护",value,parent=self.root)
            if self.center and self.center.win.winfo_exists():
                self.root.after_idle(self.center.refresh)
        elif kind == "memory":
            self.show_memory(value)
        elif kind == "agenda" and not self.private:
            self.show_agenda(*value)
        elif kind == "review":
            self.show_review(value)
        elif kind == "threads" and not self.private:
            win = self.dialog("自然经历 · 待核对")
            win.geometry("660x490")
            def preview_followup():
                win.destroy()
                self.start("followup")
            self.button(win, "跟进预览", preview_followup).pack(pady=5)
            self.show_report(win, format_threads(value))
        elif kind == "followup" and not self.private and not self.stopped:
            self.show_followup(*value)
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
            if self.center and self.center.win.winfo_exists():
                self.center.notice.set(value)
        elif kind == "voice_fallback":
            self.voice.configure(text="日语朗读 " + value)
            self.write("本机角色声暂不可用，本次已回退固定声 " + value + "。", "note")
        elif kind == "phone_error":
            self.status.set("手机请求未完成，请核对最近记录")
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
        parent = self.center.win if self.center and self.center.win.winfo_exists() else self.root
        if messagebox.askyesno("删除本机原文", message, parent=parent, default="no"):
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
        if result.projects:
            box.insert("end", "本期项目 · 仅描述当期记录\n\n")
            def show_project(project):
                win.destroy()
                detail = self.dialog(project.key + " · 回顾来源")
                detail.geometry("660x460")
                def back():
                    detail.destroy()
                    self.start("review", (result.period, result.anchor.isoformat()))
                self.button(detail, "返回本期", back).pack(side="bottom", pady=5)
                self.show_report(detail, project.details())
            for i, project in enumerate(result.projects):
                tag = f"project{i}"
                box.tag_configure(tag, foreground=GOLD, underline=True, spacing1=8)
                box.tag_bind(tag, "<Button-1>", lambda event, p=project: show_project(p))
                box.insert("end", project.key + "\n", tag)
                box.insert("end", project.summary + "\n\n")
            if result.topics:
                box.insert("end", "结构化记忆\n")
        if not result.topics and not result.projects:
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
        self.show_report(win, format_diary(result))

    def show_followup(self, result, wording):
        win = self.dialog("跟进预览 · 未发送")
        win.geometry("660x480")
        text = describe_followup(result)
        if isinstance(wording, Exchange):
            text += "\n\n开场\n" + wording.opening.replace("｜", "\n")
            text += "\n\n模拟回应 · " + (wording.reply or "未回应")
            if wording.response:
                text += "\n\n接话\n" + wording.response.replace("｜", "\n")
            else:
                text += "\n\n到这里停下，不再追问。"
        elif wording:
            text += "\n\n开场草稿\n" + wording.replace("｜", "\n")
        if result.candidate and can_generate(self.session.provider):
            buttons = tk.Frame(win, bg=BG)
            buttons.pack(side="bottom", pady=6)
            def generate(style):
                win.destroy()
                self.start("draft_followup", (result.candidate, style))
            self.button(buttons, "说句感想", lambda: generate("share")).pack(side="left")
            self.button(buttons, "邀请聊聊", lambda: generate("invite")).pack(side="left", padx=6)
            self.button(buttons, "保持安静", win.destroy).pack(side="left")
            if isinstance(wording, str):
                tk.Label(win, text="模拟回应（可留空） · 演练只将开场和此行交给本机 Gemma，不写入对话",
                         bg=BG, fg=MUTED).pack(side="bottom")
                row = tk.Frame(win, bg=BG)
                row.pack(side="bottom", fill="x", pady=5)
                reply = tk.Entry(row, bg=PANEL, fg=FG, insertbackground=FG)
                reply.pack(side="left", fill="x", expand=True)
                def rehearse():
                    line = reply.get()
                    win.destroy()
                    self.start("rehearse_followup", (result.candidate, line))
                self.button(row, "演练接话", rehearse).pack(side="left", padx=6)
        self.show_report(win, text)

    def show_report(self, win, text):
        box = tk.Text(win, bg=PANEL, fg=FG, relief="flat", wrap="char", padx=12, pady=8)
        bar = tk.Scrollbar(win, command=box.yview)
        bar.pack(side="right", fill="y")
        box.configure(yscrollcommand=bar.set)
        box.pack(fill="both", expand=True)
        box.insert("end", text)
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
        eligible = {r.source.seq: r.inquiry.label for r in page if r.inquiry.kind in ("观点", "复议")}
        if eligible:
            def prepare_reply():
                if self.entry.get():
                    messagebox.showinfo("保留草稿", "聊天框已有内容，请先处理后再复议。", parent=win)
                    return
                seq = simpledialog.askinteger("复议观点", "选择本页原文编号。发送时仅引用所选观点链。\n"
                                               + "　".join(f"#{n}" for n in eligible), parent=win)
                if seq is None:
                    return
                if seq not in eligible:
                    messagebox.showinfo("编号不可用", "请选择本页的观点或复议。", parent=win)
                    return
                win.destroy()
                self.entry.insert(0, f"复议观点「{eligible[seq]}」#{seq}：")
                self.entry.icursor("end")
                self.entry.focus_set()
                self.status.set("补充新情况后发送 · 本机将读取所选观点链")
            self.button(win, "复议观点 · 填入聊天框", prepare_reply).pack(side="bottom", pady=4)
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
            kind = row.inquiry.title()
            box.insert("end", f"#{src.seq}  {src.when()}  ·  {kind}\n", "source")
            box.insert("end", f"你 · {row.inquiry.question}\n")
            for line in src.answer.splitlines():
                box.insert("end", line.replace("｜", "\n", 1) + "\n" if row.lang == "dual" else line + "\n")
            box.insert("end", "\n")
        box.configure(state="disabled")

    def show_agenda(self, facts, hidden):
        win = self.dialog("近期安排 · 北京时间")
        hint = "按日期排列，选择一项查看修订和来源。不会发送提醒。" if facts else "暂无待办日期。"
        tk.Label(win, text=hint, fg=MUTED, bg=BG).pack(pady=8)
        rows = tk.Listbox(win, bg=PANEL, fg=FG, selectbackground=RED, relief="flat", width=52, height=14)
        rows.pack(expand=True, fill="both")
        for fact in facts:
            suffix = " · 已暂停召回" if fact.key in hidden else ""
            rows.insert("end", f"  {fact.value}    {fact.key}    #{fact.revision}{suffix}")

        def select(event=None):
            if rows.curselection():
                key = facts[rows.curselection()[0]].key
                win.destroy()
                self.start("detail", key)

        if facts:
            rows.selection_set(0)
            rows.bind("<Double-1>", select)
            rows.bind("<Return>", select)
            self.button(win, "查看详情", select).pack(pady=8)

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
        def open_threads():
            win.destroy()
            self.start("threads")
        previews = tk.Frame(win, bg=BG)
        previews.pack(pady=4)
        self.button(previews, "日记预览", open_diary).pack(side="left")
        self.button(previews, "自然经历", open_threads).pack(side="left", padx=4)
        def open_agenda():
            win.destroy()
            self.start("agenda")
        self.button(previews, "近期安排", open_agenda).pack(side="left")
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
        if self.center and self.center.win.winfo_exists():
            center = self.center
            win.transient(center.win)
            def returned(event):
                if event.widget is win and center.win.winfo_exists():
                    self.root.after_idle(center.resume)
            win.bind("<Destroy>",returned)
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
                self.start("forget", (key,tuple(f.revision for f,_ in rows),count))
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
        self.poll_timer = None
        try:
            while True:
                kind, value = self.session.events.get_nowait()
                self.handle(kind, value)
                if kind == "fatal":
                    return
        except Empty:
            self.poll_timer = self.root.after(25, self.poll)

    def close(self):
        if self.poll_timer:
            self.root.after_cancel(self.poll_timer)
            self.poll_timer = None
        self.stop()
        if self.companion:
            self.companion.close()
            self.companion = None
        if self.recorder:
            self.recorder.worker.join(timeout=1)
            if not self.recorder.worker.is_alive():
                self.recorder.data.clear()
        self.session.request("exit")
        if self.avatar:
            self.avatar.close()
        self.root.destroy()


def recover_missing(root, path):
    """Offer the existing verified recovery path before the normal writer opens."""
    from .core import cli_store
    if path.exists() or not Path(str(path)+".recovery.sqlite3").exists():
        return True
    confirm = simpledialog.askstring("主库缺失",
        "检测到同机恢复凭据。输入 RESTORE 从最新快照和增量恢复全部普通记录与账本。取消将退出。",parent=root)
    if confirm != "RESTORE":
        return False
    try:
        with cli_store(path,recover=True) as store:
            store.archive.verify()
    except (OSError,ValueError,Refused) as exc:
        messagebox.showerror("恢复未完成",str(exc),parent=root)
        return False
    return True


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--local", action="store_true", help="使用本机 Ollama")
    parser.add_argument("--phone", action="store_true", help="启用 USB 手机对话与同步")
    parser.add_argument("--model", choices=MODELS, help="选择已安装的本机模型")
    presentation = parser.add_mutually_exclusive_group()
    presentation.add_argument("--manage", action="store_true", help="打开记忆管理中心")
    presentation.add_argument("--companion", action="store_true", help="Windows 透明桌面陪伴")
    presentation.add_argument("--preview", action="store_true", help="启用原创表现测试载体，需要先编译控制器")
    presentation.add_argument("--live2d", action="store_true", help="打开本机 Live2D 角色窗并启用固定声朗读")
    parser.add_argument("--voice", choices=VOICES, default="F1", help="选择固定声，仍需勾选朗读")
    parser.add_argument("--qwen-voice", choices=QWEN_VOICES, help="可选 CPU 角色声，仅限 Live2D；默认仍是固定声 F1")
    parser.add_argument("--persona", choices=CARDS, default=CARDS[0], help="本次启动使用的角色卡")
    args = parser.parse_args()
    if args.companion and os.name != "nt":
        parser.error("桌面陪伴需要 Windows")
    if args.model and not args.local:
        parser.error("--model 仅与 --local 配合使用")
    if args.live2d and not args.local:
        parser.error("--live2d 仅与 --local 配合使用")
    if args.qwen_voice and not args.live2d:
        parser.error("--qwen-voice 仅与 --live2d 配合使用")
    base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share")
    service = LocalOllama() if args.live2d or ((args.phone or args.companion) and args.local) else None
    session = window = None
    try:
        connected = service.start() if service else True
        root = tk.Tk()
        path = base / "Amadeus" / "p1.sqlite3"
        if args.manage and not recover_missing(root,path):
            root.destroy()
            return
        session = Session(path, Ollama(args.model or MODELS[0]) if args.local else Mock(),
                          motion=args.preview or args.live2d or args.companion, persona=args.persona)
        options = {"live2d": True} if args.live2d else {}
        if args.companion:
            options["companion"] = True
        if args.qwen_voice:
            options["qwen_voice"] = args.qwen_voice
        window = Window(root, session, args.voice, **options)
        if args.manage:
            if window.busy:
                window.open_center = True
            else:
                root.after_idle(window.manage.invoke)
        if args.phone:
            try:
                window.enable_phone()
            except OSError:
                window.write("手机端口不可用，未开启跨端同步。", "note")
        if args.preview and not window.preview:
            window.write("未加载表现组件。请运行 python tools/build_motion.py 后重启。","note")
        if not connected:
            window.write("本机 Ollama 未就绪。请检查安装和已存在的 Gemma 模型；不会自动下载。", "note")
        root.mainloop()
    finally:
        if window:
            if window.bridge:
                window.bridge.close()
            window.speaker.close()
        if session:
            session.worker.join(timeout=1)
        if service:
            service.close()


if __name__ == "__main__":
    main()

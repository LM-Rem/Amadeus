"""Local Windows workbench. Only a user-held button may start the microphone."""
import argparse
from dataclasses import replace
from datetime import datetime, timedelta
import os
from pathlib import Path
from queue import Empty
from time import monotonic
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog

from .local import GEMMA, MODELS, Ollama
from .core import Refused
from .pictures import PREFIX, dimensions, load_preview
from .persona import CARDS, pair
from .playback import Speaker
from .voice_fast import first_sound_blocks
from .speech_resume import Resume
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
from .local_readiness import ReadinessJobs
from .readiness_panel import ReadinessPanel
from .kurisu_tts import KurisuOrFixed, STYLES as QWEN_VOICES

BG, PANEL, FG, MUTED, GOLD, RED = "#101317", "#1D232A", "#F3EEE8", "#BAC3CC", "#FFB36B", "#782838"
FONT = "Microsoft YaHei UI"
LOCAL_WAIT = "等本机答复 · Esc 停止"
WORK_WRITES = frozenset(("send","picture","correct","mute","erase","forget","private","pocket_apply",
                         "work_enable","work_dismiss","work_defer"))


class Window:
    def __init__(self, root, session, style="F1", *, live2d=False, qwen_voice=None, companion=False, voice_lab=False, installed_preview=None):
        self.root, self.session = root, session
        self.session.notify_speech_complete = True
        self.bridge = None
        self.companion = None
        self.center = None
        self.work = None
        self.work_source = None
        self.work_generation = self.work_copy_counter = 0
        self.work_query = self.work_expiry = None
        self.last_work_check = None
        self.work_dirty = True
        self.readiness_panel = None
        self.document_panel = None
        self.video_panel = None
        self.mini = None
        self.readiness_jobs = ReadinessJobs()
        self.wait_notice = None
        self.pending_local_draft = None
        self.open_center = False
        self.qwen_voice = qwen_voice
        self.readiness_voice, self.readiness_live2d = style, live2d
        self.avatar_launch_failed = False
        self.label = getattr(session.provider, "model", "离线模拟")
        self.warm_capture = live2d and not qwen_voice and self.label == GEMMA
        self.voice_lab = voice_lab and self.warm_capture and style == "F1"
        self.busy, self.private, self.stopped = True, False, False
        self.stop_event, self.ticket = None, None
        self.index = 0
        self.recorder = None
        self.preview = self.avatar = None
        self.avatar_problem = None
        self.action = None
        output = None
        if session.motion:
            try:
                output = Output(installed_preview[2] if installed_preview else Controller(), prefer_wasapi=live2d and not qwen_voice)
            except (OSError, AttributeError, ValueError):
                session.motion = False
        if live2d:
            if output is None:
                self.avatar_problem = "表现控制器未加载，请运行 python tools/build_motion.py。"
            else:
                try:
                    self.avatar = (Avatar(root, output, self.activity, lambda: self.private, verified_files=installed_preview[0])
                                   if installed_preview else Avatar(root, output, self.activity, lambda: self.private))
                except (OSError, ValueError):
                    self.avatar_problem = "角色资源或浏览器未就绪，仍可对话和朗读。参见 Live2D 使用说明。"
        options = {"sink":output} if output else {}
        def fixed():
            if installed_preview:
                return JapaneseVoice(style, model_dir=installed_preview[1])
            return JapaneseVoice(style, allow_cancel=True) if self.voice_lab else JapaneseVoice(style)
        def fallback_notice():
            session.events.put(("voice_fallback", style))
        def voice_factory():
            return KurisuOrFixed(qwen_voice, fixed, fallback_notice) if qwen_voice else fixed()
        self.speaker = Speaker(self.receipt, voice_factory, warmup=live2d, segment=live2d,
                               chunk_size=40 if qwen_voice else 240, **options)
        self.resume = Resume()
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
        self.mini_btn = self.button(top, "迷你窗", self.open_mini)
        self.mini_btn.pack(side="right", padx=4)
        self.top = top
        bar = tk.Frame(root, bg=BG)
        bar.pack(side="bottom", fill="x", pady=(9,0))
        voice_name = "Kurisu 0.6B 试验" if qwen_voice == "pilot" else qwen_voice
        voice_label = f"{voice_name} · CPU 试听（备用 {style}）" if qwen_voice else style
        if self.voice_lab:
            voice_label += " · 低延迟实验"
        self.voice = tk.Checkbutton(bar, text="日语朗读 " + voice_label, variable=self.voiced, bg=BG,
                                    activebackground=BG, activeforeground=GOLD, fg=FG,
                                    selectcolor=BG, command=self.mute)
        self.voice.pack(side="left")
        self.resume_btn = self.button(bar,"继续朗读",self.resume_speech)
        self.resume_btn.configure(state="disabled")
        self.resume_btn.pack(side="left")
        self.file_btn = self.button(bar, "转写文件", self.choose)
        self.file_btn.pack(side="left", padx=6)
        self.talk = self.button(bar, "按住说话", lambda: None)
        self.talk.pack(side="left")
        self.talk.bind("<ButtonPress-1>", self.press)
        self.talk.bind("<ButtonRelease-1>", self.release)
        root.bind("<FocusOut>", self.check_focus)
        root.bind("<FocusIn>", self.work_focus, add="+")
        root.bind("<Unmap>", self.unmapped)
        self.button(bar, "停止  Esc", self.stop, RED).pack(side="right")
        self.work_btn = self.button(bar,"工作",self.toggle_work)
        self.work_btn.pack(side="right",padx=6)
        self.readiness_btn = None
        if session.provider.name == "ollama":
            self.readiness_btn = self.button(bar,"本机就绪",self.open_readiness)
            self.readiness_btn.pack(side="right",padx=(0,4))
        tk.Label(bar, textvariable=self.status, fg=MUTED, bg=BG, anchor="e").pack(fill="x", padx=8)
        compose = tk.Frame(root, bg=PANEL)
        compose.pack(side="bottom", fill="x", pady=(12,0))
        self.send_btn = self.button(compose, "发送  ↵", self.send, GOLD, BG)
        self.send_btn.pack(side="right", padx=8, pady=8)
        self.picture_btn = None
        self.document_btn = self.screenshot_btn = self.video_btn = None
        if self.label == GEMMA:
            self.picture_btn = self.button(compose, "选图片", self.choose_picture)
            self.picture_btn.pack(side="right", pady=8)
            if os.name == "nt" and isinstance(session.provider,Ollama):
                self.document_btn = self.button(compose, "问文档", self.open_document)
                self.document_btn.pack(side="right", padx=5, pady=8)
                self.screenshot_btn = self.button(compose, "贴截图", self.open_screenshot)
                self.screenshot_btn.pack(side="right", padx=(0,4), pady=8)
                self.video_btn = self.button(compose, "问视频", self.open_video)
                self.video_btn.pack(side="right", padx=(0,4), pady=8)
        self.entry = tk.Entry(compose, bg=PANEL, fg=FG, insertbackground=GOLD, relief="flat", font=(FONT,13))
        self.entry.pack(fill="x", expand=True, padx=14, pady=12)
        self.entry.bind("<Return>", self.send)
        root.bind("<Escape>", self.stop)
        self.log = tk.Text(root, bg=BG, fg=FG, relief="flat", wrap="char", state="disabled",
                           padx=8, pady=10, spacing1=3, spacing3=4, font=(FONT,12))
        scroll = self.chat_scroll = tk.Scrollbar(root, command=self.log.yview)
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
        self.resume_btn.configure(text="接续朗读")
        self.update_resume()
        self.session.request("link")

        def pairing():
            if self.private:
                return
            win = self.dialog("手机连接 · 仅限可信 USB")
            win.geometry("530x435")
            tk.Label(win,text="联机对话与朗读  ·  Link 连接码",bg=BG,fg=GOLD).pack(anchor="w")
            tk.Label(win,text="查看电脑近期对话、发送普通消息、核对日期和接管朗读。",bg=BG,fg=MUTED).pack(anchor="w")
            field=tk.Entry(win,fg=FG,readonlybackground=PANEL,relief="flat")
            field.insert(0,link.code)
            field.configure(state="readonly")
            field.pack(fill="x",pady=(3,16))
            tk.Label(win,text="连接电脑记忆  ·  Pocket 同步码",bg=BG,fg=GOLD).pack(anchor="w")
            tk.Label(win,wraplength=465,justify="left",bg=BG,fg=FG,text=
               "用于手机普通对话同步和改期草稿。连接后会上传手机最近的普通已完成对话，"
               "仅返回电脑近期安排。需要同机加密备份。切换页面后请使用对应的码重新连接。").pack(anchor="w",pady=6)
            with link.lock:
                old_code = link.pocket.code
            status=tk.StringVar(value=old_code or "未开启")
            display=tk.Entry(win,textvariable=status,fg=FG,readonlybackground=PANEL,relief="flat",state="readonly")
            display.pack(fill="x",pady=4)
            def enable():
                if self.private:
                    return
                if messagebox.askyesno("开启 Pocket 同步",
                       "仅对此 USB 连接授权：Pocket 普通已完成原文写入此电脑，近期安排在手机临时显示。需同机加密备份。新版将按安装登记原文撤回核对结果和改期草稿状态，保留随机标识摘要及核对时间。每码限一个登记安装。开启？",
                       parent=win,default="no"):
                    code = link.authorize_pocket()
                    status.set(code or "未开启；请先在版本与恢复中启用备份。")
            def disable():
                link.stop_pocket()
                status.set("已停止，旧同步码失效。")
            self.button(win,"开启 Pocket 同步",enable).pack(fill="x",pady=3)
            self.button(win,"停止 Pocket 同步",disable).pack(fill="x",pady=3)
            self.button(win,"打开备份设置",lambda:(win.destroy(),self.start("center",("system","",None)))).pack(fill="x",pady=3)
            tk.Label(win,text="切入私密即暂停共享并撤销 Pocket 码。关闭桌面后两码均失效。",bg=BG,fg=MUTED).pack(anchor="w")

        self.button(self.top, "手机", pairing).pack(side="right", padx=4)

    def show_avatar(self):
        if self.avatar:
            try:
                self.avatar.show()
                self.avatar_launch_failed = False
            except OSError:
                self.avatar_launch_failed = True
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

    def toggle_work(self):
        if self.work:
            self._cancel_work_query()
            self._close_work_source()
            self.work.close()
            self.work = None
        elif not self.busy and not self.private:
            from .work_sidebar import WorkSidebar
            self.work = WorkSidebar(self)
            self.start("work_peek")

    def _cancel_work_query(self):
        self.work_generation += 1
        if self.work_query is not None:
            self.work_query.set()
            self.work_query = None

    def _close_work_source(self):
        source,self.work_source = self.work_source,None
        if source is not None and source.winfo_exists():
            source.destroy()

    def _clear_work_badge(self):
        if self.work_expiry is not None:
            self.root.after_cancel(self.work_expiry)
            self.work_expiry = None
        self.work_btn.configure(text="工作")

    def _invalidate_work(self):
        self.work_dirty = True
        self._cancel_work_query()
        self._clear_work_badge()
        self._close_work_source()
        if self.work:
            self.work.display(None)
            self.work.mark_stale_pending()

    def _expire_work_card(self):
        self.work_expiry = None
        self.work_btn.configure(text="工作")
        self._close_work_source()
        if self.work:
            # Expiring an in-app suggestion is not an agenda mutation.
            self.work.display(None)

    def _show_work_badge(self, deadline):
        self._clear_work_badge()
        left = deadline - monotonic() if deadline is not None else 0
        if self.private or left <= 0:
            return False
        self.work_btn.configure(text="工作 · 1")
        # Pure window presentation expiry. Never wakes the app or rereads a DB.
        self.work_expiry = self.root.after(max(1,int(left*1000)),self._expire_work_card)
        return True

    def _render_work(self, view, agenda, live):
        if self.work and view is not None:
            if view.has_item and not live:
                view = replace(view,candidate=None,agenda=None,token=(),source_ids=(),
                               valid_until=None,reason="这条建议已过期，可刷新。")
            self.work.display(view,agenda)

    def _refresh_work_surface(self):
        if (self.busy or self.private or self.recorder
                or self.session.provider.name not in ("mock","ollama")):
            return
        self._cancel_work_query()
        self.last_work_check = monotonic()
        self.work_dirty = False
        draft = self.work.draft_token if self.work else None
        self.work_query = self.session.request("work_surface",(self.work_generation,self.work is not None,draft))

    def work_focus(self, event):
        if (event.widget is self.root and self.last_work_check is not None
                and monotonic()-self.last_work_check >= 30):
            self._refresh_work_surface()

    def request_work_copy(self, token):
        self.work_copy_counter += 1
        self.session.request("work_copy_check",(self.work_copy_counter,token))
        return self.work_copy_counter

    def document_inference(self):
        return ((self.document_panel is not None and self.document_panel.inferring)
                or (self.video_panel is not None and self.video_panel.inferring))

    def open_mini(self):
        if self.private or self.recorder or self.document_panel or self.video_panel:
            return
        if self.mini is None:
            from .mini import MiniWindow
            self.mini = MiniWindow(self)
        self.mini.show()

    def video_model(self):
        if (self.private or self.busy or self.recorder or self.bridge or
                self.video_panel is None or not isinstance(self.session.provider, Ollama)
                or self.session.provider.model != GEMMA):
            raise Refused("短视频问答仅可在普通、空闲的本机 Gemma 使用。")
        return self.session.provider

    def open_video(self):
        if self.busy or self.private or self.recorder or self.bridge or not self.video_btn:
            return
        if self.document_panel:
            self.document_panel.win.lift()
            self.status.set("请先关闭另一个临时问答窗口。")
            return
        if self.video_panel:
            self.video_panel.win.lift()
            return
        from .video_panel import VideoPanel
        self.video_panel = VideoPanel(self)
        self.video_panel.choose()

    def close_video(self):
        panel, self.video_panel = self.video_panel, None
        if panel:
            panel.close()

    def open_document(self):
        if self.busy or self.private or self.recorder or not self.document_btn:
            return
        if self.video_panel:
            self.video_panel.win.lift()
            return
        if self.document_panel:
            self.document_panel.win.lift()
            if self.document_panel.screenshot:
                self.status.set("请先关闭临时截图问答，再问文档。")
            return
        from .document_panel import DocumentPanel
        self.document_panel = DocumentPanel(self)
        self.document_panel.choose()

    def open_screenshot(self):
        if self.busy or self.private or self.recorder or not self.screenshot_btn:
            return
        if self.video_panel:
            self.video_panel.win.lift()
            return
        if self.document_panel:
            self.document_panel.win.lift()
            if self.document_panel.screenshot:
                self.document_panel.choose()
            else:
                self.status.set("请先关闭临时文档问答，再贴截图。")
            return
        from .document_panel import DocumentPanel
        self.document_panel = DocumentPanel(self,screenshot=True)
        self.document_panel.choose()

    def close_document(self):
        panel,self.document_panel = self.document_panel,None
        if panel:
            panel.close()

    def open_readiness(self):
        if self.private or self.recorder or (self.busy and self.action == "private") or self.readiness_btn is None:
            return
        if self.readiness_panel:
            self.readiness_panel.win.lift()
            return
        self.readiness_panel = ReadinessPanel(self)
        self.readiness_panel.refresh()

    def close_readiness(self):
        self.readiness_jobs.invalidate()
        panel, self.readiness_panel = self.readiness_panel, None
        if panel:
            panel.close()

    def _clear_wait_notice(self):
        if self.wait_notice is not None:
            self.root.after_cancel(self.wait_notice)
            self.wait_notice = None

    def _slow_local(self, stop):
        self.wait_notice = None
        if self.busy and not self.stopped and self.stop_event is stop and not stop.is_set():
            self.status.set(LOCAL_WAIT)

    def start(self, action, value=None):
        if self.busy or self.recorder:
            return
        if self.video_panel and self.video_panel.inferring and action != "private":
            self.status.set("请等待视频问答，或关闭其窗口。")
            return
        if self.mini:
            self.mini.clear()
        self._clear_wait_notice()
        if action in WORK_WRITES:
            self._invalidate_work()
        if action == "private":
            self.close_video()
            if self.mini and self.mini.visible:
                self.mini.restore()
            self.close_document()
            self.close_readiness()
            if self.readiness_btn:
                self.readiness_btn.configure(state="disabled")
        self.ticket = (self.bridge.link.cancel_pc(starting=action == "send") if self.bridge
                       else self.speaker.cancel())
        self.busy, self.stopped, self.index = True, False, 0
        self.resume.reset(action == "send" and self.session.provider.name in ("mock", "ollama")
                          and self.voiced.get() and not self.private and not self.bridge)
        self.update_resume()
        self.action = action
        if self.qwen_voice and action in ("send", "picture") and self.voiced.get() and not self.private:
            self.speaker.prepare_next(self.ticket)
        self.status.set("正在生成…" if action == "send" else "处理中…")
        if action == "picture":
            self.status.set("Gemma 正在本机看图…")
        if self.voice_lab and action == "send" and self.voiced.get() and not self.private and not self.bridge:
            def prepare(ja, ticket=self.ticket):
                self.speaker.prepare_phrase(ticket,first_sound_blocks(ja)[0])
            self.stop_event = self.session.request(action, value, prepare_voice=prepare)
        else:
            self.stop_event = self.session.request(action, value)
        if (action == "send" and self.readiness_btn is not None
                and not self.private):
            stop = self.stop_event
            self.wait_notice = self.root.after(2500,lambda:self._slow_local(stop))
        self.send_btn.configure(state="disabled")
        if self.picture_btn:
            self.picture_btn.configure(state="disabled")
        if self.document_btn:
            self.document_btn.configure(state="disabled")
        if self.screenshot_btn:
            self.screenshot_btn.configure(state="disabled")
        if self.video_btn:
            self.video_btn.configure(state="disabled")
        for widget in (self.privacy, self.library, self.manage, self.file_btn, self.search, self.talk, self.work_btn):
            widget.configure(state="disabled")

    def send(self, event=None):
        text = self.entry.get().strip()
        if self.busy or self.recorder or not text:
            return
        if self.document_inference():
            self.status.set("请等文档问答完成，或关闭文档窗口。")
            return
        self.entry.delete(0, "end")
        self.write(text, "user")
        self.write("AMADEUS", "author")
        if self.readiness_btn is not None and not self.private and not self.bridge:
            self.pending_local_draft = text
        self.start("send", text)

    def mute(self):
        if not self.voiced.get():
            if self.bridge:
                self.bridge.link.cancel_pc()
            else:
                self.speaker.cancel()
            self.resume.reset()
        self.update_resume()

    def update_resume(self):
        allowed = (self.bridge or self.resume.paused) and not self.busy and not self.private and self.voiced.get()
        self.resume_btn.configure(state="normal" if allowed else "disabled")

    def resume_speech(self):
        if self.busy or self.private or self.recorder or not self.voiced.get():
            return
        if self.bridge:
            link = self.bridge.link
            claim = link.request_return()
            def resume_when_stopped():
                if self.busy or self.private or self.recorder or not self.voiced.get():
                    return
                result = link.poll_return(claim) if claim else link.resume_pc()
                if result is None:
                    self.status.set("等待手机停止并归还播放权…")
                    self.root.after(80, resume_when_stopped)
                    return
                ticket, message = result
                if ticket is not None:
                    self.ticket = ticket
                if message:
                    self.status.set(message)
            resume_when_stopped()
            return
        blocks = self.resume.take()
        if blocks:
            self.ticket = self.speaker.cancel()
            for index, text in blocks:
                if not self.speaker.submit(self.ticket,index,text):
                    self.speaker.cancel()
                    self.resume.reset()
                    break
            else:
                self.status.set("继续朗读未确认的语句")
        self.update_resume()

    def stop(self, event=None):
        self.pending_local_draft = None
        self.close_video()
        self.close_document()
        if self.mini:
            self.mini.clear()
        self._clear_wait_notice()
        self.stopped = True
        if self.recorder:
            self.recorder.finish(cancel=True)
        if self.stop_event:
            self.stop_event.set()
        if self.bridge:
            self.ticket = self.bridge.link.cancel_pc(stop_remote=True)
            self.resume.reset()
        elif not self.busy and not self.private and self.voiced.get():
            self.ticket, receipts = self.speaker.cancel_report(self.ticket)
            self.resume.pause(receipts)
        else:
            self.speaker.cancel()
            self.resume.reset()
        if self.avatar:
            self.avatar.host.reset()
        self.update_resume()
        self.status.set("已停止输出，等待本轮结束" if self.busy else "已停止朗读")

    def press(self, event=None):
        if self.busy or self.private or self.recorder or self.video_panel:
            return "break"
        if self.entry.get():
            self.status.set("请先处理输入框中的草稿")
            return "break"
        self.ticket = self.bridge.link.cancel_pc() if self.bridge else self.speaker.cancel()
        self.resume.reset()
        self.update_resume()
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
        if self.document_inference():
            self.status.set("请等文档问答完成，或关闭文档窗口。")
            return
        path = filedialog.askopenfilename(parent=self.root, title="选择一张本机 PNG 或 JPEG 图片",
                                          filetypes=[("图片", ("*.png", "*.jpg", "*.jpeg")), ("PNG 图片", "*.png"),
                                                     ("JPEG 图片", ("*.jpg", "*.jpeg"))])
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
            if not text or self.busy or self.private or self.recorder or self.document_inference():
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
            if self.warm_capture and not self.private:
                self.session.prepare_capture()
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
        elif kind == "speech_complete" and not self.stopped:
            self.resume.finish()
        elif kind == "ready":
            self.pending_local_draft = None
            self._clear_wait_notice()
            if self.voice_lab and self.index == 0:
                self.speaker.discard_preview(self.ticket)
            self.busy = False
            self.update_resume()
            if self.open_center:
                self.open_center = False
                self.root.after_idle(self.manage.invoke)
            elif self.action in ("erase","mute","correct","forget","pocket_apply") and self.center and self.center.win.winfo_exists():
                self.root.after_idle(self.center.resume)
            if self.picture_btn:
                self.picture_btn.configure(state="disabled" if self.private else "normal")
            if self.document_btn:
                self.document_btn.configure(state="disabled" if self.private else "normal")
            if self.screenshot_btn:
                self.screenshot_btn.configure(state="disabled" if self.private else "normal")
            if self.video_btn:
                self.video_btn.configure(state="disabled" if self.private or self.bridge else "normal")
            self.mini_btn.configure(state="disabled" if self.private else "normal")
            self.send_btn.configure(state="normal")
            self.privacy.configure(state="normal")
            if self.readiness_btn:
                self.readiness_btn.configure(state="disabled" if self.private else "normal")
            for widget in (self.library, self.manage, self.file_btn, self.search, self.talk, self.work_btn):
                widget.configure(state="disabled" if self.private else "normal")
            if self.stopped:
                self.status.set("已停止输出")
            elif self.status.get() in (LOCAL_WAIT, "正在生成…", "Gemma 正在本机看图…", "处理中…", "正在打开本机记录…", "麦克风关闭 · 本地转写中"):
                self.status.set("就绪   ·   麦克风关闭")
            if self.work_dirty:
                self._refresh_work_surface()
        elif kind == "history":
            if self.bridge and not self.private and not self.busy:
                self._invalidate_work()
                self._refresh_work_surface()
            self.write("最近对话" if value else "今天想聊什么？", "note", clear=True)
            for q, a, state in value:
                self.write(q, "user")
                self.write("AMADEUS", "author")
                for line in a.splitlines():
                    self.answer(line)
                if state != "done":
                    self.write("未完成 · " + state, "note")
        elif kind == "line" and not self.stopped:
            self.pending_local_draft = None
            self._clear_wait_notice()
            self.answer(value.strip())
            if self.mini and self.action == "send" and not self.private:
                try:
                    ja, zh = pair(value)
                except ValueError:
                    self.mini.clear()
                else:
                    self.mini.caption(ja, zh)
            if self.bridge and not self.voiced.get():
                # Muted lines still occupy their original position in the shared reply.
                self.index += 1
            if self.voiced.get() and not self.private:
                output = self.bridge.link.outputs if self.bridge else self.speaker
                text = pair(value)[0]
                blocks = first_sound_blocks(text) if self.voice_lab and self.action == "send" and not self.bridge else (text,)
                for block in blocks:
                    self.index += 1
                    if output.submit(self.ticket, self.index, block):
                        self.resume.add(self.index, block)
                    else:
                        if self.voice_lab:
                            self.speaker.discard_preview(self.ticket)
                        self.resume.reset()
                        self.status.set("本句仅显示文字")
                        break
        elif kind == "recall_sources" and not self.private and not self.stopped:
            self.write(value, "note")
        elif kind == "private":
            self.pending_local_draft = None
            self.private = value
            if self.mini:
                self.mini.clear()
                if value and self.mini.visible:
                    self.mini.restore()
            if value:
                self.close_video()
                self.close_document()
                self.close_readiness()
            if value and self.work:
                self.work.close()
                self.work = None
            if value and self.work_source and self.work_source.winfo_exists():
                self.work_source.destroy()
            if value and self.center and self.center.win.winfo_exists():
                self.center.win.destroy()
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
        elif kind == "center_source" and not self.private and not self.stopped:
            if self.center and self.center.win.winfo_exists():
                parent = self.center.win
                win = tk.Toplevel(parent, bg=BG, padx=15, pady=12)
                win.title("核对原文 · 历史说法")
                win.geometry("660x485")
                win.transient(parent)
                win.grab_set()
                win.bind("<Escape>", lambda _: win.destroy())
                win.bind("<Destroy>", lambda e: parent.grab_set()
                         if e.widget is win and parent.winfo_exists() else None)
                self.show_report(win, value)
        elif kind == "pocket_plan" and not self.private and not self.stopped:
            if self.center and self.center.win.winfo_exists():
                self.center.import_preview(*value)
        elif kind == "pocket_merged" and not self.private:
            self.status.set(f"已合并 {value} 轮手机原文")
            if self.center and self.center.win.winfo_exists():
                self.center.notice.set(f"已合并 {value} 轮。")
        elif kind == "work_surface":
            generation,deadline,view,agenda,draft_token,allowed = value
            if not self.private and not self.busy and generation == self.work_generation:
                self.work_query = None
                live = self._show_work_badge(deadline)
                self._render_work(view,agenda,live)
                if self.work and view is not None:
                    self.work.verify_current(draft_token,allowed)
        elif kind == "work_inbox" and not self.private and not self.stopped:
            view,agenda,deadline = value
            self._render_work(view,agenda,self._show_work_badge(deadline))
        elif kind == "work_brief" and self.work and not self.private and not self.stopped:
            self.work.edit_brief(*value)
        elif kind == "work_copy_checked" and self.work and not self.private:
            request,allowed = value
            if self.work.pending_copy is not None and self.work.pending_copy[0] == request:
                self.work.copy_checked(request,allowed)
                if not allowed:
                    self._invalidate_work()
                    self._refresh_work_surface()
        elif kind == "work_source" and self.work and not self.private and not self.stopped:
            self.work_source = self.dialog("工作侧栏 · 原文")
            self.show_report(self.work_source,value)
        elif kind == "index_progress" and not self.private:
            if self.center and self.center.win.winfo_exists():
                self.center.show_index_progress(*value)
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
            seq, data, notes = value
            try:
                dimensions(data)
                photo = tk.PhotoImage(master=self.root, data=data, format="png")
            except (Refused, tk.TclError):
                self.status.set("无法显示图片副本")
                return
            win = self.dialog(f"图片副本 · #{seq}")
            self.show_thumbnail(win, photo)
            if notes:
                box = tk.Text(win, height=5, wrap="word")
                box.pack(fill="x", pady=4)
                for note_seq, text in notes:
                    box.insert("end", f"观察 #{note_seq} · {text}\n")
                box.configure(state="disabled")
            def remember():
                if self.private or self.busy:
                    return
                text = simpledialog.askstring(
                    "手写图片观察", "写下你亲自核对的内容（最多 280 字）。只存本机，不自动用作事实。",
                    parent=win)
                if text is not None and not self.private and not self.busy:
                    win.destroy()
                    self.start("picture_observe", (seq, text))
            self.button(win, "保存手写观察", remember).pack(pady=4)
            self.button(win, "关闭", win.destroy).pack(pady=6)
        elif kind == "picture_observed" and not self.private:
            self.status.set("图片观察已保存，可在图片副本或查原文查看。")
        elif kind == "confirm_erase":
            self.root.after_idle(self.confirm_erase, value)
        elif kind == "erased":
            self.status.set(f"已删除本机记录 {value} 轮")
        elif kind == "detail":
            self.show_detail(*value)
        elif kind == "error":
            self.speaker.cancel()
            draft,self.pending_local_draft = self.pending_local_draft,None
            if draft and not self.private and not self.stopped and not self.bridge and not self.entry.get():
                self.entry.insert(0,draft)
                self.status.set("未收到回复 · 草稿已放回，核对后可重发")
            self.write(value, "note")
            if self.center and self.center.win.winfo_exists():
                self.center.notice.set(value)
        elif kind == "voice_fallback":
            self.voice.configure(text="日语朗读 " + value)
            self.write("本机角色声暂不可用，本次已回退固定声 " + value + "。", "note")
        elif kind == "phone_plan":
            if not self.private:
                self._invalidate_work()
                self._refresh_work_surface()
            self.status.set(value)
        elif kind == "phone_error":
            self.status.set("手机请求未完成，请核对最近记录")
        elif kind == "audio_error" and value is self.ticket:
            self.resume.reset()
            self.update_resume()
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
            if item.status == "observation":
                box.insert("end", f"{item.question}\n手写 · {item.answer}\n")
            else:
                box.insert("end", f"你 · {item.question}\nAmadeus · {item.answer}\n")
        box.configure(state="disabled")

    def confirm_erase(self, plan):
        if self.private:
            return
        message = (f"#{plan.seq}    {plan.question[:180]}\n\n"
                   f"删除该轮及明确引用链，共 {len(plan.ids)} 轮？\n"
                   "本机操作无法撤销。历史备份和独立复述可能仍有副本。")
        if plan.scope == "pocket":
            message += "\n电脑将阻止再次导入。新版手机重连后，需在「核对撤回」中确认删除手机副本。"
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
        def open_episode_directory():
            win.destroy()
            self.start("center",("episodes","",None))
        self.button(win, "经历目录", open_episode_directory).pack(pady=4)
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
            if any(f.due for f, _ in rows):
                note += "\n离线 Pocket 可能仍有草稿。重连后请在「版本与恢复」核对。"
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
        self._cancel_work_query()
        self._clear_work_badge()
        self._close_work_source()
        if self.work:
            self.work.close()
            self.work = None
        self.close_readiness()
        if self.poll_timer:
            self.root.after_cancel(self.poll_timer)
            self.poll_timer = None
        self.stop()
        if self.mini:
            self.mini.close()
            self.mini = None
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
    from sqlite3 import Error as DatabaseError
    from .core import cli_store
    from .recovery import recovery_state
    state = recovery_state(path)
    if state == "normal":
        return True
    if state in ("unrecognized","populated"):
        detail = ("现有主库包含记录，不会覆盖。" if state == "populated"
                  else "无法只读核实主库，可能存在未知表、损坏或占用。")
        messagebox.showerror("未恢复本机记录", detail + "已保留原文件和备份。", parent=root)
        return False
    reason = "主库缺失" if state == "missing" else "可重试恢复到空主库"
    confirm = simpledialog.askstring(reason,
        "检测到同机恢复凭据。输入 RESTORE 从最新快照和增量恢复全部普通记录与账本。取消将退出。",parent=root)
    if confirm != "RESTORE":
        return False
    try:
        with cli_store(path,recover=True,
                       recovery_check=lambda p: recovery_state(p) in ("missing","empty")) as store:
            store.archive.verify()
    except DatabaseError:
        messagebox.showerror("恢复未完成",
            "无法读取主库或备份中的数据库。请保留原文件，核对这一组备份，再重开管理入口。",
            parent=root)
        return False
    except (OSError,ValueError,Refused) as exc:
        messagebox.showerror("恢复未完成",str(exc) + " 请保留原文件，核对后重开管理入口。",parent=root)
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
    parser.add_argument("--voice-lab", action="store_true", help="显式启用本机 Gemma＋F1 低延迟实验，不改变普通入口")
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
    if args.voice_lab and (os.name != "nt" or not args.live2d or args.model != GEMMA or args.voice != "F1"
                           or args.phone or args.qwen_voice):
        parser.error("--voice-lab 仅用于 Windows 本机 Live2D + Gemma + F1，不支持 USB 或其他音色")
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
                          motion=args.preview or args.live2d or args.companion, persona=args.persona,
                          idle_index=True)
        options = {"live2d": True} if args.live2d else {}
        if args.companion:
            options["companion"] = True
        if args.qwen_voice:
            options["qwen_voice"] = args.qwen_voice
        if args.voice_lab:
            options["voice_lab"] = True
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

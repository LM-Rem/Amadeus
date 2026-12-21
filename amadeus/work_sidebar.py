"""Ordinary-mode work rail. Suggestions and drafts are local and never sent."""
import tkinter as tk
from datetime import datetime
from math import ceil
from time import monotonic
from .extraction import ZONE
from .desktop import BG, PANEL, FG, GOLD, MUTED


class WorkSidebar:
    def __init__(self, owner):
        self.owner = owner
        self.frame = tk.Frame(owner.root, bg=PANEL, width=250, padx=12, pady=10)
        self.frame.pack(side="right", fill="y", padx=(12,0), before=owner.chat_scroll)
        self.frame.pack_propagate(False)
        canvas = tk.Canvas(self.frame,bg=PANEL,highlightthickness=0)
        scroll = tk.Scrollbar(self.frame,command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right",fill="y")
        canvas.pack(side="left",fill="both",expand=True)
        self.body = tk.Frame(canvas,bg=PANEL)
        embedded=canvas.create_window(0,0,window=self.body,anchor="nw")
        self.body.bind("<Configure>",lambda _:canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>",lambda e:canvas.itemconfigure(embedded,width=e.width))
        canvas.bind("<MouseWheel>",lambda e:canvas.yview_scroll(-int(e.delta/120),"units"))
        tk.Label(self.body,text="工作侧栏",bg=PANEL,fg=GOLD,anchor="w",
                 font=("Microsoft YaHei UI",13,"bold")).pack(fill="x",pady=(4,8))
        self.draft_area = tk.Frame(self.body,bg=PANEL)
        self.draft_area.pack(fill="x")
        self.undo_area = tk.Frame(self.body,bg=PANEL)
        self.undo_area.pack(fill="x")
        self.undo_expiry = self.undo_generation = None
        self.cards = tk.Frame(self.body,bg=PANEL)
        self.cards.pack(fill="x")
        self.brief = self.brief_editor = self.draft_token = self.pending_copy = None
        self.notice = tk.StringVar(value="")
        self.draft_notice = tk.Label(self.draft_area,textvariable=self.notice,bg=PANEL,fg=MUTED,
                                     wraplength=198,anchor="w",justify="left")
        self.display(None)

    def close(self):
        self.clear_dismiss_undo()
        self._close_brief()
        self.frame.destroy()

    def clear_dismiss_undo(self):
        self.undo_generation = None
        if self.undo_expiry is not None:
            self.frame.after_cancel(self.undo_expiry)
            self.undo_expiry = None
        for child in self.undo_area.winfo_children():
            child.destroy()

    def show_dismiss_undo(self, token, sequences, deadline):
        self.clear_dismiss_undo()
        left = deadline - monotonic()
        if left <= 0:
            return
        generation = self.undo_generation = object()

        def expire():
            # This local callback only clears the displayed action. It does
            # not request a new view, consume data, or undo the actual ignore.
            if self.undo_generation is generation:
                self.undo_expiry = None
                self.clear_dismiss_undo()

        def undo():
            if self.undo_generation is generation:
                if monotonic() >= deadline:
                    self.clear_dismiss_undo()
                else:
                    self.owner.start("work_undo_dismiss",token)

        sources = "、".join("#"+str(seq) for seq in sequences)
        tk.Label(self.undo_area,text="已忽略 · 原文 "+sources,bg=PANEL,fg=MUTED,
                 wraplength=198,anchor="w",justify="left").pack(fill="x")
        self.owner.button(self.undo_area,"撤销本次忽略",undo).pack(fill="x",pady=3)
        self.undo_expiry = self.frame.after(ceil(left*1000),expire)

    def display(self, view, agenda=()):
        owner = self.owner
        for child in self.cards.winfo_children():
            child.destroy()
        body = self.cards

        def label(text, color=FG):
            tk.Label(body,text=text,bg=PANEL,fg=color,wraplength=198,
                     anchor="w",justify="left").pack(fill="x",pady=(4,8))

        def link(text, action, value=None):
            return owner.button(body,text,lambda:owner.start(action,value)).pack(fill="x",pady=3)

        label("主动建议收件箱", GOLD)
        if view is None:
            label("等待核对当前普通模式。",MUTED)
        else:
            link("关闭本机建议" if view.enabled else "开启本机建议","work_enable",not view.enabled)
            label(view.reason,MUTED)
            card = view.agenda
            if card:
                label("会前准备 · " + card.key)
                label(card.due + " · 原文 #" + str(card.seq) + " / 修订 #" + str(card.revision),MUTED)
                link("为这条起草","work_brief",card.token)
            elif view.candidate:
                item=view.candidate
                label("主题 · " + item.topic)
                label("待处理 · " + (item.part or "未单独说明"))
                label("原文 " + "、".join("#"+str(seq) for seq in item.sources),MUTED)
            if view.has_item:
                link("核对原文","work_source",view.token)
                if view.can_wait_hour:
                    link("一小时后再看","work_defer",("hour",view.token))
                if view.can_wait_day:
                    link("当天再看","work_defer",("day",view.token))
                link("忽略这条","work_dismiss",view.token)
            for hold in view.holds:
                when = datetime.fromtimestamp(hold.until, ZONE).strftime("%m月%d日 %H:%M")
                label(f"原文 #{hold.entry.seq} · 暂缓至北京时间 {when}",MUTED)
                link("撤销暂缓","work_defer",("undo",hold.token))
        link("刷新建议","work_peek")
        label("暂缓结束后，回到窗口或刷新时再核对。静默时段不展示，不发通知。",MUTED)
        link("近期安排","agenda")
        link("记忆管理中心","center")
        link("手机原文","center",("pocket","",None))
        if owner.picture_btn:
            owner.button(body,"选图问答",owner.choose_picture).pack(fill="x",pady=3)
        for item in agenda:
            label(item.due + " · " + item.key,MUTED)
            link("核对日期与改期原因","work_dates",item.token)
            link("会前简报草稿","work_brief",item.token)

    def edit_brief(self, token, text):
        self._close_brief()
        self.draft_token = token
        frame = self.brief = tk.Frame(self.draft_area,bg=PANEL)
        frame.pack(fill="x")
        tk.Label(frame,text="本机草稿 · 不发送、不保存",bg=PANEL,fg=GOLD,wraplength=198).pack(fill="x")
        editor = self.brief_editor = tk.Text(frame,width=19,height=10,wrap="char",bg=BG,fg=FG,undo=True)
        editor.insert("1.0",text)
        editor.edit_modified(False)
        editor.pack(fill="x",pady=4)

        def edited(_event):
            if self.brief_editor is editor and editor.edit_modified():
                editor.edit_modified(False)
                self.cancel_pending_copy("草稿已修改，未复制。请重新点复制。")

        editor.bind("<<Modified>>",edited)

        def copy():
            if self.owner.private or self.owner.busy or self.pending_copy is not None:
                return
            current = editor.get("1.0","end-1c")
            if not current.strip():
                return
            # This explicit click authorizes the current snapshot, not an
            # earlier editor event or any later edit.
            editor.edit_modified(False)
            self._notice("正在复核所选安排…")
            request = self.owner.request_work_copy(self.draft_token)
            self.pending_copy = request,self.draft_token,current
            self.copy_btn.configure(state="disabled")

        self.copy_btn = self.owner.button(frame,"复制草稿",copy)
        self.copy_btn.pack(fill="x",pady=3)
        self.owner.button(frame,"丢弃草稿",self._close_brief).pack(fill="x",pady=3)

    def _notice(self, text):
        self.notice.set(text)
        if self.draft_notice.winfo_manager() != "pack":
            self.draft_notice.pack(fill="x",pady=(2,5))

    def cancel_pending_copy(self, message):
        if self.pending_copy is not None:
            self.pending_copy = None
            self.copy_btn.configure(state="normal")
            self._notice(message)

    def mark_stale_pending(self):
        if self.brief is not None:
            self.pending_copy = None
            self.copy_btn.configure(state="disabled")
            self._notice("安排重新核对中，暂不复制。")

    def verify_current(self, token, allowed):
        if not self.brief or token != self.draft_token:
            return
        if not allowed:
            self._close_brief()
            self._notice("原安排已变化、暂停或失效，旧草稿已清空。")
        elif self.pending_copy is None:
            self.copy_btn.configure(state="normal")
            self.notice.set("")

    def copy_checked(self, request, allowed):
        draft = self.pending_copy
        if not self.brief or not draft or draft[0] != request:
            return
        self.pending_copy = None
        if draft[1] != self.draft_token or self.owner.private:
            return
        if not allowed:
            self.verify_current(self.draft_token,False)
            return
        self.copy_btn.configure(state="normal")
        editor = self.brief_editor
        if editor.edit_modified() or editor.get("1.0","end-1c") != draft[2]:
            # Reject even if Tk has not delivered the queued edit event.
            self._notice("草稿已修改，未复制。请重新点复制。")
            return
        if self.owner.busy:
            self._notice("当前忙，请在就绪后重新点复制。")
            return
        try:
            self.owner.root.clipboard_clear()
            self.owner.root.clipboard_append(draft[2])
        except tk.TclError:
            self._notice("系统剪贴板暂不可用，可再次尝试。")
            return
        self._notice("已核对安排，并复制到系统剪贴板。")

    def _close_brief(self):
        if self.brief is not None:
            self.brief.destroy()
        self.brief = self.brief_editor = self.draft_token = self.pending_copy = None
        self.notice.set("")
        self.draft_notice.pack_forget()


"""Independent management window. All database work stays on the Session thread."""
import tkinter as tk
from tkinter import filedialog, messagebox, simpledialog
from datetime import datetime
from .extraction import ZONE
from .desktop import BG, PANEL, RED, FG, GOLD, MUTED, FONT

SECTIONS = {"timeline":"时间线","favorites":"我的收藏","facts":"记忆与修订","episodes":"经历目录",
            "graph":"经历图谱","pocket":"手机原文","system":"版本与恢复"}


class Center:
    def __init__(self, owner):
        self.owner = owner
        self.win = win = owner.dialog("Amadeus · 记忆管理中心")
        win.geometry("960x610")
        win.minsize(750,455)
        self.notice = tk.StringVar()
        self.page = None
        self.pages = []
        head = tk.Frame(win,bg=BG)
        head.pack(fill="x")
        tk.Label(head,text="记忆管理中心",bg=BG,fg=FG,font=(FONT,16,"bold")).pack(side="left")
        self.info = tk.Label(head,bg=BG,fg=MUTED)
        self.info.pack(side="left",padx=20)
        owner.button(head,"返回聊天",win.destroy).pack(side="right")
        tk.Label(win,textvariable=self.notice,bg=BG,fg=GOLD,anchor="w",wraplength=720).pack(side="bottom",fill="x",pady=8)
        rail = tk.Frame(win,bg=BG)
        rail.pack(side="left",fill="y",padx=(0,14),pady=12)
        self.tabs = {}
        for section,title in SECTIONS.items():
            btn = owner.button(rail,title,lambda s=section:self.goto(s,"",None))
            btn.pack(fill="x",pady=2)
            self.tabs[section] = btn
        tk.Frame(rail,bg=PANEL,height=2).pack(fill="x",pady=10)
        for title,op,value in (("近期安排","agenda",None),("记忆回顾","review",("week",None)),
                               ("日记预览","diary",None),("自然经历","threads",None),("主题管理","memory",None)):
            owner.button(rail,title,lambda a=op,v=value:owner.start(a,v)).pack(fill="x",pady=2)
        self.body = tk.Frame(win,bg=BG)
        self.body.pack(side="left",expand=True,fill="both",pady=12)

    def refresh(self):
        p = self.page
        if p and self.win.winfo_exists() and not self.owner.busy:
            self.owner.start("center",(p.section,p.query,p.before))

    def resume(self):
        if not self.win.winfo_exists() or self.win.grab_current() not in (None,self.win):
            return
        self.win.grab_set()
        if not self.owner.busy:
            self.refresh()

    def goto(self,section,query,before,history=False):
        if self.owner.busy:
            return
        if not history:
            self.pages.clear()
        self.owner.start("center",(section,query,before))

    def display(self,p):
        previous = self.page
        self.page = p
        for widget in self.body.winfo_children():
            widget.destroy()
        for name,btn in self.tabs.items():
            active = name==p.section or (name=="timeline" and p.section=="day")
            btn.configure(bg=RED if active else PANEL,fg=FG if active else MUTED)
        self.info.configure(text=f"{p.scope}   /   {p.turn_count} 轮对话   ·   {p.revision_count} 条修订")
        self.notice.set("手动查看含已暂停记录。历史原文仅说明当时的说法。")
        if p.section=="favorites":
            self.notice.set("按原文编号倒序，含已暂停记录。取消收藏保留原文，删除原文同时移除收藏。")
        if p.section=="day":
            self.notice.set("北京时间 · 当天已完成对话，含已暂停记录。可输入其他日期，按原文编号倒序。")
        if p.section=="system":
            self.system(p)
            return
        if p.section=="episodes":
            self.notice.set("搜索标签的一部分，再打开原文时间线。仅列仍有原始记录的显式经历，不是自动摘要。")
        if p.section=="graph":
            self.notice.set("仅列有双方原文的明确关联。用「关联经历「甲」「乙」：说明」建立关系。")
        if p.section=="pocket":
            self.notice.set("从 Pocket 手动合并的普通原文；显示手机记录时间，按导入编号分页。不会进入模型或推导电脑记忆。")
            def choose():
                path = filedialog.askopenfilename(parent=self.win,title="选择复制到本机的 Pocket 历史交接文件",
                                                  filetypes=(("Pocket JSON","*.json"),))
                if path:
                    self.owner.start("pocket_read",path)
            self.owner.button(self.body,"预览手机交接文件",choose).pack(anchor="w",pady=(0,8))
        bar = tk.Frame(self.body,bg=BG)
        bar.pack(fill="x",pady=(0,10))
        search = tk.Entry(bar,relief="flat",bg=PANEL,fg=FG,insertbackground=FG)
        search.insert(0,p.query)
        search.pack(side="left",expand=True,fill="x",ipady=6)
        search.bind("<Return>",lambda _:self.goto(p.section,search.get(),None))
        self.owner.button(bar,"查日期" if p.section=="day" else "搜索",
                          lambda:self.goto(p.section,search.get(),None)).pack(side="left",padx=5)
        self.owner.button(bar,"全部",lambda:self.goto("timeline" if p.section=="day" else p.section,"",None)).pack(side="left")
        self.owner.button(bar,"刷新",self.refresh).pack(side="left",padx=(5,0))
        footer = tk.Frame(self.body,bg=BG)
        footer.pack(fill="x",side="bottom",pady=(10,0))
        def older():
            if not self.owner.busy:
                self.pages.append(p.before)
                self.goto(p.section,p.query,p.older,True)
        def newer():
            if not self.owner.busy and self.pages:
                self.goto(p.section,p.query,self.pages.pop(),True)
        if self.pages:
            self.owner.button(footer,"上一页",newer).pack(side="left")
        if p.older is not None:
            self.owner.button(footer,"下一页",older).pack(side="left",padx=6)
        pane = tk.PanedWindow(self.body,orient="horizontal",bg=BG,sashwidth=8,bd=0)
        pane.pack(expand=True,fill="both")
        listing = tk.Frame(pane,bg=PANEL)
        pane.add(listing,width=310,minsize=175)
        rows = tk.Listbox(listing,bg=PANEL,fg=FG,selectbackground=RED,relief="flat",
                          highlightthickness=0,exportselection=False,activestyle="none")
        scrollbar = tk.Scrollbar(listing,command=rows.yview)
        rows.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side="right",fill="y")
        rows.pack(expand=True,fill="both")
        for item in p.rows:
            rows.insert("end","  "+item.title.replace("\n"," "))
        box = tk.Text(pane,wrap="char",bg=PANEL,fg=FG,relief="flat",padx=15,pady=15,spacing3=6,width=30)
        box.tag_configure("trail",foreground=GOLD,spacing1=6)
        pane.add(box,minsize=220)
        actions = tk.Frame(footer,bg=BG)
        actions.pack(side="right")
        def button(title,op,value,danger=False):
            self.owner.button(actions,title,lambda:self.owner.start(op,value),RED if danger else PANEL).pack(side="left",padx=3)
        def select(event=None):
            for widget in actions.winfo_children():
                widget.destroy()
            self.selected = rows.curselection()[0] if rows.curselection() else None
            item = p.rows[self.selected] if self.selected is not None else None
            box.configure(state="normal")
            box.delete("1.0","end")
            if item and item.trails:
                for trail in item.trails:
                    box.insert("end",trail.summary+"\n","trail")
                    if trail.action:
                        op, arg, title = "detail", trail.key, "核对修订"
                        if trail.action=="experiences":
                            op, arg, title = "experiences", (trail.key,None), "核对经历与关联"
                        link = self.owner.button(box,title,lambda a=op,v=arg:self.owner.start(a,v),BG,GOLD)
                        box.window_create("end",window=link)
                        box.insert("end","\n")
                box.insert("end","\n以下为当时的原文\n")
            empty = "在时间线选中已完成的对话，点「收藏原文」留作回顾。" if p.section=="favorites" and not p.query and not p.before else "没有符合条件的记录。"
            box.insert("end",item.text if item else empty)
            box.yview_moveto(0)
            box.configure(state="disabled")
            if not item:
                return
            for title, turn_id in item.sources:
                button(title, "center_source", turn_id)
            if item.action=="detail":
                button("查看来源与管理","detail",item.value)
            elif item.action=="experience":
                button("打开经历时间线","experiences",(item.value,None))
            elif item.action=="edge":
                for key in item.value:
                    button(key[:10],"experiences",(key,None))
                button("删除关联…","preview",item.seq,True)
            else:
                if item.turn_id:
                    button("取消收藏" if item.favorite else "收藏原文", "favorite",
                           (item.turn_id, not item.favorite, (p.section,p.query,p.before)))
                    if p.section!="day" and item.value.stamp is not None:
                        date = datetime.fromtimestamp(item.value.stamp,ZONE).date().isoformat()
                        self.owner.button(actions,"回看当天",lambda:self.goto("day",date,None)).pack(side="left",padx=3)
                if item.value.picture:
                    button("图片副本","view_picture",item.seq)
                button("删除原文…","pocket_remove" if p.section=="pocket" else "preview",item.seq,True)
        if p.rows:
            index = 0
            if previous and (previous.section,previous.query,previous.before)==(p.section,p.query,p.before):
                old = getattr(self,"selected",None)
                if old is not None and old < len(previous.rows):
                    uid = previous.rows[old].turn_id
                    if uid:
                        index = next((i for i,r in enumerate(p.rows) if r.turn_id==uid),
                                     min(old,len(p.rows)-1))
            rows.selection_set(index)
            rows.see(index)
        rows.bind("<<ListboxSelect>>",select)
        select()

    def import_preview(self,plan,archived):
        win = tk.Toplevel(self.win,bg=BG,padx=15,pady=12)
        win.title("手机交接 · 合并预览")
        win.geometry("650x500")
        win.transient(self.win)
        win.grab_set()
        win.bind("<Escape>",lambda _:win.destroy())
        win.bind("<Destroy>",lambda e:self.owner.root.after_idle(self.resume) if e.widget is win else None)
        states = {"new":"可加入","duplicate":"重复","removed":"曾删除","conflict":"冲突"}
        lines = [f"{plan.additions} 轮可加入。重复、冲突和曾删除的条目都不写入。"]
        if not archived:
            lines.append("未启用同机加密快照。先在「版本与恢复」导出并验证快照，再打开这份文件。")
        for entry in plan.entries:
            t = entry.turn
            label = datetime.fromtimestamp(t.at/1000,ZONE).strftime("%Y-%m-%d %H:%M:%S")
            body = (f"\n你：{t.q}\nAmadeus：{t.a}" if entry.state in ("new","conflict") else "")
            lines.append(f"{states[entry.state]} · {label}（北京时间）{body}")
        actions=tk.Frame(win,bg=BG)
        actions.pack(side="bottom",fill="x",pady=(8,0))
        self.owner.button(actions,"取消",win.destroy).pack(side="right",padx=6)
        def commit():
            if (not self.owner.private and not self.owner.busy and messagebox.askyesno(
                    "确认合并手机原文",f"写入预览中的 {plan.additions} 轮普通历史？不会改写电脑对话或手机。",parent=win,default="no")):
                win.destroy()
                self.owner.start("pocket_apply",plan)
        confirm=self.owner.button(actions,"合并可加入的原文",commit)
        confirm.pack(side="right")
        if not archived or not plan.additions:
            confirm.configure(state="disabled")
        self.owner.show_report(win,"\n\n".join(lines))

    def show_index_progress(self,state,done):
        if not self.page or self.page.section!="system":
            return
        titles = {"absent":"准备索引","running":"暂停准备","paused":"继续准备",
                  "failed":"重试准备","ready":"已就绪"}
        messages = {"absent":"可在窗口空闲时分批准备，关闭后下次接续。",
                    "running":f"已分批处理 {done:,} 轮，可继续聊天。",
                    "paused":f"已暂停，已分批处理 {done:,} 轮。",
                    "failed":"准备中断，请检查磁盘空间和 SQLite 版本。",
                    "ready":"查原文和项目回忆已使用本机全文索引。"}
        self.index_info.configure(text=messages[state])
        action = "pause" if state=="running" else "resume"
        self.index_button.configure(text=titles[state], state="disabled" if state=="ready" else "normal",
                                    command=lambda:self.owner.start("index_control",action))

    def system(self,p):
        self.notice.set("本机备份包含所有普通模式。私密内容不入库。")
        actions = tk.Frame(self.body,bg=BG)
        actions.pack(side="bottom",fill="x",pady=8)
        def export():
            confirm = simpledialog.askstring("启用或更新同机加密备份",
                "导出所有普通记录、图片和账本，启用增量记录。旧快照仍可能保留。输入 BACKUP 确认。",parent=self.win)
            if confirm=="BACKUP":
                self.owner.start("maintenance","BACKUP")
        self.owner.button(actions,"导出加密快照",export).pack(side="left")
        verify = self.owner.button(actions,"恢复演练",lambda:self.owner.start("maintenance","verify"))
        verify.pack(side="left",padx=8)
        if not p.archived:
            verify.configure(state="disabled")
        self.owner.button(actions,"重建原文索引",lambda:self.owner.start("maintenance","index")).pack(side="left")
        progress = tk.Frame(self.body,bg=BG)
        progress.pack(fill="x",pady=(0,8))
        self.index_button = self.owner.button(progress,"检查索引",lambda:None)
        self.index_button.configure(state="disabled")
        self.index_button.pack(side="right")
        tk.Label(progress,text="全文索引",bg=BG,fg=GOLD).pack(side="left")
        self.index_info = tk.Label(progress,bg=BG,fg=FG,anchor="w",wraplength=390)
        self.index_info.pack(side="left",padx=10)
        state = "已启用同机增量备份" if p.archived else "未启用备份"
        cards = "\n".join(f"{card}    {count} 轮" for card,count in p.card_counts) or "暂无对话"
        self.owner.button(actions,"刷新状态",self.refresh).pack(side="right")
        body = (f"{p.history_status}\n"
                "按安装统计最近 30 轮。发现撤回项时，请在手机点「核对撤回」。不含导出文件或独立复述。\n\n"
                f"{p.cache_status}\n"
                "重连后点刷新。仅表示各安装上次核对时的草稿文件，不含聊天、旧版、未登记安装或备份。\n\n"
                f"当前人格   {p.persona}\n{cards}\n\n"
                f"账本   本月及待核预留共 {p.usage[0]/1000000:.4f} 元   ·   待核 {p.usage[1]} 项\n"
                "此窗口不申请采集、工具或付费权限。\n\n"
                f"归档 v1   ·   {state}\n"
                "恢复演练在内存重放最新快照、增量和删除记录，并与当前库逐表核对。\n\n"
                "迁移与恢复\n"
                "仅限同机同一 Windows 用户。升级前先运行演练，保留主库、备份目录和独立恢复凭据。"
                "换机直接导入不可用。主库丢失后关闭所有窗口，在仓库根执行 python -m amadeus --restore，"
                "只恢复到空白库。不要回滚恢复凭据。\n\n"
                "删除只清除本机当前库的关联记录。已启用的备份通过增量重放撤销，历史快照没有物理擦除。"
                "手机 USB 视图重连后刷新，独立手机应用的记录需在该应用内清空。")
        box = tk.Text(self.body,bg=PANEL,fg=FG,relief="flat",wrap="char",padx=18,pady=15,spacing3=5)
        box.pack(fill="both",expand=True)
        box.insert("end",body)
        box.configure(state="disabled")

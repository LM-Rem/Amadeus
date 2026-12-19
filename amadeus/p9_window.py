"""Interactive, disposable PC and Pocket replicas. Never opens a user profile."""
from contextlib import ExitStack
from datetime import date, timedelta
from http.client import HTTPException
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import tkinter as tk
from tkinter import ttk

from .p9_lab import running_lab
from .p9_ledger import DEVICES, SUBJECTS, LedgerError
from .p9_replica import Replica
from .p9_transfer import PrimaryPair

BG, PANEL, TEXT, MUTED, AMBER = "#101317", "#1A2027", "#F3EEE8", "#BAC3CC", "#FFB36B"
DAYS = [(date(2027, 1, 7) + timedelta(days=i)).strftime("%m 月 %d 日") for i in range(32)]
ITEM = SUBJECTS[0]


def label(parent, text, size=11, color=TEXT):
    widget = tk.Label(parent, text=text, bg=parent["bg"], fg=color, anchor="w",
                      font=("Microsoft YaHei UI", size), justify="left")
    widget.pack(fill="x", pady=3)
    return widget


def button(parent, text, command, color="#303A47"):
    widget = tk.Button(parent, text=text, command=command, bg=color, fg=TEXT,
                       activebackground=AMBER, activeforeground=BG, relief="flat",
                       font=("Microsoft YaHei UI", 10), padx=10, pady=6)
    widget.pack(side="left", padx=(0, 6))
    return widget


class Card:
    def __init__(self, parent, replica, name):
        self.replica = replica
        panel = tk.Frame(parent, bg=PANEL, padx=18, pady=16)
        panel.pack(side="left", fill="both", expand=True, padx=5)
        label(panel, name, 14)
        self.status = label(panel, "", color=AMBER)
        self.current = label(panel, "", 20)
        self.origin = label(panel, "", color=MUTED)
        self.pending = label(panel, "", color=AMBER)
        self.choice = ttk.Combobox(panel, values=DAYS, state="readonly", font=("Microsoft YaHei UI", 11))
        self.choice.current(4)
        self.choice.pack(fill="x", pady=10)
        actions = tk.Frame(panel, bg=PANEL)
        actions.pack(fill="x")
        self.change = button(actions, "拟改期", lambda: self.edit(self.choice.current()))
        self.remove = button(actions, "拟删除", lambda: self.edit(None), "#782838")
        self.cancel = button(actions, "丢弃草稿", self.discard)
        footer = tk.Frame(panel, bg=PANEL)
        footer.pack(fill="x", pady=(16, 0))
        self.send = button(footer, "提交并同步", self.sync, "#46596C")
        self.restore = button(footer, "恢复初始快照", self.recover)
        self.render("已同步")

    def render(self, status):
        self.status.config(text=status)
        view = self.replica.view(ITEM) if self.replica.ready else {}
        row, draft = view.get("current"), view.get("draft")
        self.current.config(text=DAYS[row["day"]] if row else "已删除" if view.get("retired") else "待核对")
        self.origin.config(text=f"原定 {DAYS[row['original']]}    ·    修订 {row['revision']}" if row else "—")
        hint = "没有待提交的改动"
        if draft:
            intent = "删除" if draft["day"] is None else DAYS[draft["day"]]
            hint = ("冲突，请丢弃后重拟" if draft["conflict"] else "待提交") + "  ·  " + intent
        self.pending.config(text=hint if view else "请重新同步")
        editable = bool(row and not draft)
        self.choice.config(state="readonly" if editable else "disabled")
        for widget in (self.change, self.remove):
            widget.config(state="normal" if editable else "disabled")
        self.cancel.config(state="normal" if draft else "disabled")
        self.restore.config(state="normal" if view and not draft else "disabled")

    def edit(self, day):
        self.replica.queue(ITEM, day)
        self.render("◇ 离线草稿，仅本端可见")

    def discard(self):
        self.replica.discard(ITEM)
        self.render("已丢弃，显示上次同步结果")

    def sync(self, lab=None):
        try:
            if lab is None:
                self.replica.sync()
            else:
                self.replica.reconnect(lab)
        except PermissionError:
            self.render("凭据失效，请关闭实验")
        except (OSError, HTTPException, RuntimeError, sqlite3.Error):
            self.render("同步未完成，可重试")
        else:
            self.render("已核对本端版本")

    def recover(self):
        self.snapshot.db.backup(self.replica.db)
        self.replica.cursor = 0
        self.sync()


def build(root, directory, lab, stack):
    root.title("Amadeus  ·  双端日程演练")
    root.configure(bg=BG, padx=18, pady=15)
    label(root, "AMADEUS    /    P9     ·     本机合成演练", color=AMBER)
    label(root, "同一场面试，两端接续", 18)
    label(root, "模拟 2027 年。切主时两端只拉取，点击「提交并同步」才会发送草稿。", color=MUTED)
    cards = tk.Frame(root, bg=BG)
    cards.pack(fill="both", expand=True, pady=15)
    backup = directory / "snapshot"
    backup.mkdir()
    result = []
    for device, name in zip(DEVICES, ("电脑    /    Windows", "手机    /    Pocket")):
        replica = Replica(directory, lab, device)
        stack.callback(replica.close)
        replica.sync()
        if device == DEVICES[0]:
            replica.queue(ITEM, 1)
            replica.sync()
        card = Card(cards, replica, name)
        card.snapshot = Replica(backup, lab, device)
        stack.callback(card.snapshot.close)
        replica.db.backup(card.snapshot.db)
        result.append(card)
    if lab.pair:
        TransferBar(root, result, lab, stack)
    label(root, "试一试    手机拟改到周一 → 手机提交并同步 → 电脑同步，核对原定日与现日期。")
    label(root, "再由电脑拟删除并提交，手机同步后恢复初始快照。已删除的面试不会重新出现。", color=MUTED)
    label(root, "仅限临时样本，关闭窗口即清理。重新打开可从头演练。", 10, MUTED)
    return result


class TransferBar:
    def __init__(self, root, cards, lab, stack):
        self.cards, self.lab = cards, lab
        self.node = "pc"
        self.service = ExitStack()
        stack.callback(self.service.close)
        bar = tk.Frame(root, bg=BG)
        bar.pack(fill="x", pady=(0, 8))
        self.switch = button(bar, "迁到模拟云端", self.transfer)
        self.info = tk.Label(bar, text="当前主库  ·  电脑", bg=BG, fg=AMBER)
        self.info.pack(side="left", padx=8)

    def transfer(self):
        pair = self.lab.pair
        target = "cloud" if self.node == "pc" else "pc"
        self.switch.config(state="disabled")
        self.info.config(text="正在冻结、重建并核对撤销记录…")
        self.info.update_idletasks()
        try:
            tip = pair.freeze(self.node, self.lab.epoch)
            pair.promote(target, self.lab.epoch)
            self.service.close()
            self.lab = self.service.enter_context(running_lab(pair=pair, node=target))
        except (LedgerError, OSError, RuntimeError, sqlite3.Error):
            self.info.config(text="切换未完成，已停止同步。请关闭后重新演练。")
            for card in self.cards:
                card.replica.ready = False
                card.render("待核对")
                card.send.config(state="disabled")
            return
        self.node = target
        name = "模拟云端" if target == "cloud" else "电脑"
        self.info.config(text=f"当前主库  ·  {name}    已核对 {tip} 条事件")
        self.switch.config(text="迁回电脑" if target == "cloud" else "迁到模拟云端", state="normal")
        for card in self.cards:
            card.sync(self.lab)


def main():
    with TemporaryDirectory(prefix="p9-cards-") as directory, ExitStack() as stack:
        pair = PrimaryPair(directory)
        lab = stack.enter_context(running_lab(pair=pair, node="pc"))
        root = tk.Tk()
        build(root, Path(directory), lab, stack)
        root.mainloop()


if __name__ == "__main__":
    main()

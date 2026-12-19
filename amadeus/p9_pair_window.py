"""Explicitly operated Tk panel for the disposable P9 pairing lab."""
import argparse
import tkinter as tk
from tkinter import ttk

from .p9_pairing import PairingError

DEVICES = ("desktop-fixture", "mobile-fixture")
SCOPES = ("read", "read-write")


class PairWindow:
    def __init__(self, root, lab, controller):
        self.root, self.lab, self.controller = root, lab, controller
        self.invite_window = self.invite_entry = None
        self.requests = self.active = ()
        root.title("Amadeus · P9 本机配对实验")
        root.minsize(680, 500)
        body = ttk.Frame(root, padding=16)
        body.pack(fill="both", expand=True)
        boundary = ("仅本机回环和合成数据。关闭服务后保留本试验档案与批准/撤销。"
                    if getattr(controller, "recoverable", False) else
                    "只限本机回环与合成数据。关闭窗口结束实验；不使用真实记忆。")
        ttk.Label(body, text=boundary).pack(anchor="w")
        ttk.Label(body, text=f"地址：127.0.0.1:{lab.port}").pack(anchor="w", pady=(4, 10))
        ttk.Label(body, text=f"Android 实验代次与集群：{lab.epoch}").pack(anchor="w", pady=(0, 9))
        row = ttk.Frame(body)
        row.pack(fill="x")
        self.device = tk.StringVar(value=DEVICES[0])
        self.scope = tk.StringVar(value="read")
        ttk.Label(row, text="设备槽").pack(side="left")
        ttk.Combobox(row, textvariable=self.device, values=DEVICES, state="readonly", width=18).pack(side="left", padx=5)
        ttk.Label(row, text="权限").pack(side="left")
        ttk.Combobox(row, textvariable=self.scope, values=SCOPES, state="readonly", width=12).pack(side="left", padx=5)
        self.invite = ttk.Button(row, text="创建一次性邀请", command=self.create)
        self.invite.pack(side="left", padx=5)
        self.reload = ttk.Button(row, text="刷新审核与授权", command=self.refresh)
        self.reload.pack(side="left", padx=5)
        self.cancel_slot = ttk.Button(body, text="取消上方设备槽的邀请或授权", command=self.do_cancel_slot)
        self.cancel_slot.pack(anchor="w", pady=(6, 0))

        pending = ttk.LabelFrame(body, text="等待明确批准（选择一项）", padding=8)
        pending.pack(fill="both", expand=True, pady=(10, 5))
        self.review = tk.Listbox(pending, height=5, exportselection=False)
        self.review.pack(fill="both", expand=True)
        self.approve = ttk.Button(pending, text="批准所选请求", command=self.do_approve)
        self.approve.pack(anchor="e", pady=(5, 0))
        self.review.bind("<<ListboxSelect>>", self._buttons)

        granted = ttk.LabelFrame(body, text="当前有效授权（选择一项）", padding=8)
        granted.pack(fill="both", expand=True, pady=5)
        self.devices = tk.Listbox(granted, height=4, exportselection=False)
        self.devices.pack(fill="both", expand=True)
        self.revoke = ttk.Button(granted, text="撤销所选设备", command=self.do_revoke)
        self.revoke.pack(anchor="e", pady=(5, 0))
        self.devices.bind("<<ListboxSelect>>", self._buttons)
        self.status = tk.StringVar(value="")
        ttk.Label(body, textvariable=self.status, wraplength=650).pack(anchor="w", pady=(5, 0))
        root.protocol("WM_DELETE_WINDOW", self.close)
        self.refresh()

    def _buttons(self, _event=None):
        self.approve.configure(state="normal" if self.review.curselection() else "disabled")
        self.revoke.configure(state="normal" if self.devices.curselection() else "disabled")

    def refresh(self):
        try:
            self.requests = tuple(self.controller.pending())
            self.active = tuple(self.controller.grants())
        except PairingError:
            self.requests = self.active = ()
            self.invite.configure(state="disabled")
            self.cancel_slot.configure(state="disabled")
            self.status.set("授权档案不可用，无法确认任何新授权或撤销。请关闭并核对试验档案。")
        self.review.delete(0, "end")
        for item in self.requests:
            self.review.insert("end", f'{item["device"]}  ·  {item["scope"]}  ·  请求 {item["request_id"]}')
        self.devices.delete(0, "end")
        for item in self.active:
            self.devices.insert("end", f'{item["device"]}  ·  {item["scope"]}  ·  约 {int(item["expires_in"])} 秒')
        self._buttons()

    def _hide_invite(self):
        win, self.invite_window = self.invite_window, None
        self.invite_entry = None
        if win is not None:
            win.destroy()

    def create(self):
        self._hide_invite()
        try:
            code = self.controller.create_invite(self.device.get(), self.scope.get())
        except PairingError as exc:
            self.status.set("此设备已有有效授权；请先选择该设备并撤销。" if exc.code == "revoke_device_first"
                            else "无法为所选设备创建邀请。")
            self.refresh()
            return
        win = self.invite_window = tk.Toplevel(self.root)
        if not self.root.winfo_viewable():
            win.withdraw()
        win.title("一次性实验邀请")
        win.transient(self.root)
        win.protocol("WM_DELETE_WINDOW", self._hide_invite)
        ttk.Label(win, text="只展示一次。可手动复制，关闭后不再显示。配对仍需明确批准。",
                  padding=10).pack(anchor="w")
        entry = self.invite_entry = ttk.Entry(win, exportselection=False, width=72)
        entry.insert(0, code)
        entry.configure(state="readonly")
        entry.pack(fill="x", padx=12, pady=6)
        ttk.Button(win, text="关闭邀请", command=self._hide_invite).pack(padx=12, pady=(3, 10), anchor="e")
        self.status.set("已生成临时邀请。设备申请后，请刷新并审核请求编号、设备槽和权限。")
        self.refresh()

    def do_approve(self):
        pick = self.review.curselection()
        if pick:
            item = self.requests[pick[0]]
            try:
                self.controller.approve(item["request_id"])
            except PairingError:
                self.status.set("请求已变化或过期，未批准。")
            else:
                self.status.set("已批准所选请求。申请方仍需完成领取。")
            self._hide_invite()
            self.refresh()

    def do_cancel_slot(self):
        device = self.device.get()
        self._revoke(device, f"已取消 {device} 的未用邀请、待领取请求和现有授权。")

    def do_revoke(self):
        pick = self.devices.curselection()
        if pick:
            item = self.active[pick[0]]
            self._revoke(item["device"], "已撤销所选设备的实验授权。")

    def _revoke(self, device, notice):
        try:
            self.controller.revoke(device)
        except PairingError:
            notice = "撤销未确认，请勿认为已完成。"
        self._hide_invite()
        self.refresh()
        self.status.set(notice)

    def close(self):
        self._hide_invite()
        self.root.destroy()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--smoke", action="store_true")
    mode.add_argument("--restart-smoke", action="store_true")
    mode.add_argument("--workspace", metavar="NAME", help="open an explicit recoverable synthetic lab")
    parser.add_argument("--port", type=int, default=0, help="explicit IPv4 loopback port in workspace mode")
    args = parser.parse_args(argv)
    if args.port and args.workspace is None:
        parser.error("--port requires --workspace")
    if args.smoke:
        from research.clients.p9_pair_window_smoke import main as smoke
        return smoke()
    if args.restart_smoke:
        from research.clients.p9_pair_restart_smoke import main as restart_smoke
        return restart_smoke()
    from .p9_lab import running_lab
    from .p9_pairing import PairingController
    from .p9_workspace import WorkspaceError, named_workspace, running_recoverable_lab
    from pathlib import Path
    try:
        holder = (running_lab(pairing=PairingController()) if args.workspace is None else
                  running_recoverable_lab(named_workspace(Path(__file__).absolute().parents[1], args.workspace),
                                          port=args.port))
        with holder as lab:
            root = tk.Tk()
            PairWindow(root, lab, lab.pairing)
            root.mainloop()
    except (WorkspaceError, RuntimeError, OSError) as exc:
        print("P9 配对实验未开启：" + str(exc))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())


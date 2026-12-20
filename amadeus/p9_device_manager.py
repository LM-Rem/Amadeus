"""Windows Tk frontend for explicitly reviewed offline P9 trial administration."""
from concurrent.futures import ThreadPoolExecutor
import os
import subprocess
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .p9_device_manager_backend import Manager, Refused


class Dialogs:
    def confirm(self, parent, title, body):
        return messagebox.askyesno(title, body, parent=parent, default="no")

    def directory(self, parent, initial):
        return filedialog.askdirectory(parent=parent, title="打开这个窗口建立的独立试点",
                                        initialdir=initial, mustexist=True)

    def request(self, parent):
        return filedialog.askopenfilename(parent=parent, title="选择手机导出的公开申请",
                                          filetypes=[("手机公开申请", "*.pem")])

    def output(self, parent):
        return filedialog.asksaveasfilename(parent=parent, title="保存唯一公开回包",
                                            defaultextension=".json",
                                            initialfile="amadeus-approved-device.json",
                                            filetypes=[("公开回包", "*.json")])


class DeviceWindow:
    def __init__(self, root, manager, dialogs=None):
        self.root, self.manager = root, manager
        self.dialogs = dialogs or Dialogs()
        self.trial = self.review = self.current = self.future = None
        self.executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="p9-offline")
        root.title("Amadeus · 离线设备管理")
        root.minsize(850, 600)
        root.geometry("960x705")
        root.protocol("WM_DELETE_WINDOW", self.close)
        main = ttk.Frame(root, padding=16)
        main.pack(fill="both", expand=True)
        ttk.Label(main, text="离线设备管理", font=("Segoe UI", 20, "bold")).pack(anchor="w")
        ttk.Label(main, text="仅限独立合成试点。这个窗口不会启动服务、联网或打开日常 Pocket/Amadeus 档案。").pack(anchor="w",pady=(2,10))
        self.path_text = tk.StringVar(value="未选工作区")
        self.note = tk.StringVar(value="先新建或打开本窗口的独立试点。")
        ttk.Label(main,textvariable=self.path_text,wraplength=910).pack(fill="x",anchor="w")
        self.tabs = ttk.Notebook(main)
        self.tabs.pack(fill="both",expand=True,pady=(8,8))
        self.work_tab=ttk.Frame(self.tabs,padding=12)
        self.device_tab=ttk.Frame(self.tabs,padding=12)
        self.tabs.add(self.work_tab,text="1. 工作区")
        self.tabs.add(self.device_tab,text="2. 审批和挂失")
        ttk.Label(main, textvariable=self.note, wraplength=910, foreground="#173864").pack(fill="x", anchor="w")
        self.entries, self.buttons = {}, {}
        self._work()
        self._devices()
        self._buttons()

    def _entry(self, frame, row, name, label, *, value="", readonly=False):
        ttk.Label(frame,text=label).grid(row=row,column=0,sticky="w",pady=4,padx=(0,10))
        variable=tk.StringVar(value=value)
        field=ttk.Entry(frame,textvariable=variable,width=64,state="readonly" if readonly else "normal")
        field.grid(row=row,column=1,sticky="ew",pady=4)
        self.entries[name]=variable
        return field

    def _button(self, frame, name, label, action, row, column):
        widget=ttk.Button(frame,text=label,command=action)
        widget.grid(row=row,column=column,sticky="w",pady=4,padx=(0,6))
        self.buttons[name]=widget
        return widget

    def _text(self, frame, row, height):
        box=tk.Text(frame,height=height,wrap="word",state="disabled",font=("Segoe UI",10))
        box.grid(row=row,column=0,columnspan=3,sticky="nsew",pady=(4,7))
        frame.rowconfigure(row,weight=1)
        return box

    @staticmethod
    def _put(box, text):
        box.configure(state="normal")
        box.delete("1.0","end")
        box.insert("1.0",text)
        box.configure(state="disabled")

    def _work(self):
        area=self.work_tab
        area.columnconfigure(1,weight=1)
        ttk.Label(area,text="新建时必须已经知道两个设备的受控私网地址；准备只生成本机合成材料。").grid(
            row=0,column=0,columnspan=3,sticky="w",pady=(0,8))
        self._entry(area,1,"address","服务私网 IPv4")
        self._entry(area,2,"port","试点端口",value="46979")
        self._entry(area,3,"desktop","桌面来源 IPv4")
        self._entry(area,4,"mobile","首次手机来源 IPv4")
        self._button(area,"create","新建独立试点",self.create,5,0)
        self._button(area,"open","打开已有本窗口试点",self.open,5,1)
        self.status_box=self._text(area,6,10)
        self._button(area,"refresh","重新读取设备状态",self.refresh,7,0)
        self._put(self.status_box,"只识别本窗口在当前 Windows 用户目录中新建的工作区。旧试点或日常档案会被拒绝。")

    def _devices(self):
        area=self.device_tab
        area.columnconfigure(1,weight=1)
        self._entry(area,0,"request","手机公开申请",readonly=True)
        self._button(area,"choose","选择 PEM…",self.select_request,0,2)
        self._entry(area,1,"replacement","换机时的新手机 IPv4")
        self._button(area,"review","审查公开申请（不发证）",self.examine,2,0)
        self.preview=self._text(area,3,8)
        self._entry(area,4,"request_pin","手动填手机显示的申请 SHA‑256")
        self._entry(area,5,"server_pin","手动填可信服务 CA SHA‑256")
        self._button(area,"approve","确认并批准…",self.approve,6,0)
        self._button(area,"export","导出／重取公开回包…",self.export,6,1)
        ttk.Separator(area).grid(row=7,column=0,columnspan=3,sticky="ew",pady=5)
        self._entry(area,8,"revoke_pin","核对并填现役手机证书 SHA‑256")
        self._button(area,"revoke","挂失现役手机…",self.revoke,9,0)
        self.entries["replacement"].trace_add("write",lambda *_: self.invalidate())
        self._put(self.preview,"审批前先审查公开申请，再分别对照手机与可信 Windows 信息。指纹不会自动填入。")

    def _buttons(self):
        idle=self.future is None
        current=self.current or {}
        has=self.trial is not None and idle
        state=current.get("phone")
        enabled={
            "create":idle, "open":idle, "refresh":has, "choose":has and state in ("pending","revoked"),
            "review":has and state in ("pending","revoked") and bool(self.entries.get("request") and self.entries["request"].get()),
            "approve":has and self.review is not None, "export":has and state=="active",
            "revoke":has and state=="active",
        }
        for name,button in self.buttons.items():
            button.configure(state="normal" if enabled[name] else "disabled")

    def _busy(self, work, done, label):
        if self.future is not None:
            return
        self.note.set(label)
        self.future=self.executor.submit(work)
        self._buttons()
        def wait():
            if not self.future.done():
                self.root.after(30,wait)
                return
            future,self.future=self.future,None
            try:
                done(future.result())
            except Refused as e:
                self.note.set(str(e))
            except (OSError,ValueError,RuntimeError,TypeError,KeyError,subprocess.SubprocessError):
                self.note.set("本机离线操作未完成；请核对工作区、机型或已安装组件。没有启动服务。")
            finally:
                self._buttons()
        self.root.after(30,wait)

    def _show(self, status):
        self.current=status
        t=self.trial
        self.path_text.set(str(t.directory))
        roles={"pending":"等待首次申请","active":"手机已获准","revoked":"手机已挂失"}
        text=(f"类型：独立合成 v3；状态：{roles[status['phone']]}\n"
              f"授权代次：{status['authority_generation']}；桌面：保留\n"
              f"服务：amadeus-editor.test / {t.address}:{t.port}\n"
              f"桌面来源：{t.desktop}；手机来源（待审或当前）：{status.get('phone_ip',t.initial_phone)}\n"
              f"服务 CA SHA‑256：\n{t.server_ca}")
        if "phone_certificate_sha256" in status:
            text+=f"\n手机签发证书 SHA‑256（挂失核对，不是申请指纹）：\n{status['phone_certificate_sha256']}"
        self._put(self.status_box,text)

    def _selected(self, args):
        self.trial,status=args
        for field in ("request","replacement","revoke_pin"):
            self.entries[field].set("")
        self.invalidate()
        self._show(status)
        self.tabs.select(self.work_tab)
        self.note.set("已离线核对工作区。切到「审批和挂失」继续；未启动服务。")

    def invalidate(self):
        self.review=None
        self.entries["request_pin"].set("")
        self.entries["server_pin"].set("")
        self._put(self.preview,"先审查当前手机的公开申请；此前的核对已失效。")
        self._buttons()

    def create(self):
        values=[self.entries[x].get() for x in ("address","port","desktop","mobile")]
        if not self.dialogs.confirm(self.root,"确认新建独立合成试点",
                                "只在当前账户创建新的试点目录和本机证书。不会签发任何手机，也不会上线。继续吗？"):
            return
        def work():
            trial=self.manager.create(*values)
            return trial,self.manager.status(trial)
        self._busy(work,self._selected,"正在离线准备新的合成试点…")

    def open(self):
        choice=self.dialogs.directory(self.root,str(self.manager.home))
        if not choice:
            return
        def work():
            trial=self.manager.open(Path(choice))
            return trial,self.manager.status(trial)
        self._busy(work,self._selected,"正在核对是否由此窗口创建…")

    def refresh(self):
        t=self.trial
        if t is None:
            return
        def done(status):
            self.invalidate()
            self._show(status)
            self.note.set("已读取当前状态。没有改动授权或联网。")
        self._busy(lambda:self.manager.status(t),done,"检查本机设备状态…")

    def select_request(self):
        value=self.dialogs.request(self.root)
        if value:
            self.entries["request"].set(value)
            self.invalidate()

    def examine(self):
        p=self.entries["request"].get()
        t=self.trial
        source=self.entries["replacement"].get()
        self.invalidate()
        def done(review):
            if p!=self.entries["request"].get() or source!=self.entries["replacement"].get():
                self.note.set("选项已变，先重新审查。")
                return
            self.review=review
            self._put(self.preview,
                f"只读审查 · {'首次登记' if not review.generation else '挂失后接任'}；当前代次 {review.generation}\n"
                f"手机来源：{review.source}；服务：amadeus-editor.test / {t.address}:{t.port}\n"
                f"预期账本：{review.lineage}\n"
                f"申请 SHA‑256：\n{review.request_pin}\n服务 CA SHA‑256：\n{t.server_ca}\n"
                f"设备签发 CA SHA‑256：\n{review.issuer}")
            self.note.set("尚未签发。与手机和可信 Windows 显示逐字核对，在下方分别填两项 SHA‑256。")
        self._busy(lambda:self.manager.review(t,Path(p),source),done,"正在检查公开请求，不签发…")

    def approve(self):
        review=self.review
        r=self.entries["request_pin"].get()
        ca=self.entries["server_pin"].get()
        if review is None:
            return
        if r.strip().lower()!=review.request_pin or ca.strip().lower()!=review.trial.server_ca:
            self.note.set("申请指纹或服务 CA 指纹没有完整匹配，未签发。")
            return
        if not self.dialogs.confirm(self.root,"二次确认 · 批准手机",
                                    f"你已独立核对完整指纹？\n手机来源：{review.source}\n"
                                    f"申请 SHA‑256：{review.request_pin}\n"
                                    f"服务 CA SHA‑256：{review.trial.server_ca}\n"
                                    f"预期账本：{review.lineage}\n"
                                    "只允许这一台试点手机，不自动导出、发送或连接。"):
            return
        def done(value):
            status,digest=value
            self.invalidate()
            self._show(status)
            self._put(self.preview,"已离线批准，由操作者另行导出一份公开 JSON。\n"
                      f"服务：amadeus-editor.test / {review.trial.address}:{review.trial.port}\n预期账本：{review.lineage}\n"
                      f"申请 SHA‑256：\n{review.request_pin}\n服务 CA SHA‑256：\n{review.trial.server_ca}\n"
                      f"设备签发 CA SHA‑256：\n{review.issuer}\n完整回包 SHA‑256：\n{digest}")
            self.note.set("已批准；尚未导出或启动服务。")
        self._busy(lambda:self.manager.approve(review,r,ca),done,"正在离线批准当前身份…")

    def revoke(self):
        t=self.trial
        status=self.current or {}
        pin=status.get("phone_certificate_sha256","")
        supplied=self.entries["revoke_pin"].get()
        if status.get("phone")!="active" or not pin or supplied.strip().lower()!=pin:
            self.note.set("请填写与当前手机签发证书完全相同的摘要；未挂失。")
            return
        if not self.dialogs.confirm(self.root,"二次确认 · 挂失现役手机",
            f"当前代次：{status['authority_generation']}\n现役手机证书：{pin}\n"
            "只撤销合成试点手机的授权，不删预约或桌面权限；不能靠旧回包撤销此决定。"):
            return
        def done(result):
            self.entries["revoke_pin"].set("")
            self.invalidate()
            self._show(result)
            self.note.set("已离线挂失；保留桌面，旧回包不能重取。")
        self._busy(lambda:self.manager.revoke(t,status["authority_generation"],pin,supplied),done,"正在离线撤销这台手机…")

    def export(self):
        t=self.trial
        name=self.dialogs.output(self.root)
        if not name:
            return
        def done(info):
            self._put(self.preview,f"已保存一份公开 JSON；不会自动发送。\n服务：{info['service']}\n"
                      f"预期账本：{info['lineage']}\n申请 SHA‑256：\n{info['request']}\n"
                      f"服务 CA SHA‑256：\n{info['server_ca']}\n设备签发 CA SHA‑256：\n{info['issuer']}\n"
                      f"完整回包 SHA‑256：\n{info['digest']}")
            self.note.set("请仅把选定 JSON 给这次新手机，手机逐项核对后明确确认；不会自动连接。")
        self._busy(lambda:self.manager.export(t,Path(name)),done,"正在核对现役身份并导出同一回包…")

    def close(self):
        if self.future is not None:
            self.note.set("正在完成离线操作；结束后可以安全关闭。")
            return
        self.executor.shutdown(wait=True)
        self.root.destroy()


def boot(delivery, pins):
    if os.name!="nt" or not os.environ.get("LOCALAPPDATA"):
        raise SystemExit("Amadeus offline device manager requires a Windows user profile.")
    manager=Manager(delivery,pins,Path(os.environ["LOCALAPPDATA"])/"Amadeus-P9-Offline-Manager")
    root=tk.Tk()
    app=DeviceWindow(root,manager)
    root.mainloop()
    return app


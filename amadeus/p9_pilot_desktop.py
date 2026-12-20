"""Standalone Windows Tk front end for the pinned synthetic P9 mTLS pilot."""
import argparse
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
from queue import Empty, Queue
import re
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import tkinter as tk
from tkinter import filedialog, ttk
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_BUNDLE = ROOT/"build/p9-pilot/Amadeus-P9-Pilot.pyz"
BUNDLE_SHA256 = "ab4652671f3d4d738961b7753cfcc80b1c855ae07d9d293b110658ae8e91008a"
SUBJECTS = ("sample-appointment","sample-project")
DEVICES = ("desktop-fixture","mobile-fixture")
EPOCH = re.compile(r"[0-9a-f]{32}")
CONFLICTS = {"revision_conflict","client_sequence_conflict","epoch_mismatch",
             "ack_revocations_first","fixture_revoked","cursor_ahead","event_identity_conflict"}


class Rejected(Exception):
    def __init__(self, status=0, code=""):
        self.status, self.code = status, code


def local_path(value, directory=False):
    path = Path(value)
    if not path.is_absolute() or ".." in path.parts:
        raise Rejected()
    if os.name == "nt":
        from ctypes import WinDLL
        if (not re.fullmatch(r"[A-Za-z]:",path.drive) or
                any(":" in p or p.rstrip(" .") != p for p in path.parts[1:]) or
                WinDLL("kernel32").GetDriveTypeW(path.anchor) != 3):
            raise Rejected()
    for part in (*reversed(path.parents),path):
        info = part.lstat()
        kind = stat.S_ISDIR if part != path or directory else stat.S_ISREG
        if not kind(info.st_mode) or getattr(info,"st_file_attributes",0)&0x400:
            raise Rejected()
    return path


class BundleClient:
    def __init__(self, bundle):
        self.bundle = Path(bundle)

    def call(self, material, port, op, **kwargs):
        bundle = local_path(self.bundle)
        with bundle.open("rb") as stream:
            raw = stream.read(1024*1024+1)
        if len(raw)>1024*1024 or sha256(raw).hexdigest()!=BUNDLE_SHA256:
            raise Rejected(0,"bundle_digest")
        # Only the pinned zipapp talks to the endpoint; no network implementation
        # here, no shell, no redirect handler, no secret arguments or secret output.
        args=["client","--material",str(material),"--port",str(port),op]
        for key,value in kwargs.items():
            args.extend(("--"+key.replace("_","-"),str(value)))
        blocked={"SSLKEYLOGFILE","OPENSSL_CONF","OPENSSL_MODULES","SSL_CERT_FILE","SSL_CERT_DIR"}
        env={key:value for key,value in os.environ.items() if key.upper() not in blocked}
        try:
            # Stage only verified executable bytes (not selected material) in
            # an isolated local temporary directory, then delete them on exit.
            with TemporaryDirectory(prefix="amadeus-p9-pinned-") as tmp:
                staged=local_path(tmp,directory=True)/"pilot.pyz"
                with staged.open("xb") as stream:
                    stream.write(raw)
                process=subprocess.run([sys.executable,"-I","-B",str(staged),*args],
                                       stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                                       stderr=subprocess.DEVNULL,timeout=12,env=env,
                                       creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            if len(process.stdout)>8192:
                raise Rejected()
            reply=json.loads(process.stdout)
            if not isinstance(reply,dict) or reply.get("production_ready") is not False:
                raise Rejected()
            code, body = reply.get("status"),reply.get("response")
            if not isinstance(body,dict) or type(code) is not int:
                raise Rejected()
            if code not in (200,201):
                raise Rejected(code,body.get("error",""))
            if process.returncode:
                raise Rejected()
            return body
        except (OSError,ValueError,subprocess.SubprocessError):
            raise Rejected() from None


def number(value, lower=0, upper=2000):
    if type(value) is not int or not lower<=value<=upper:
        raise Rejected()
    return value


@dataclass(frozen=True)
class Draft:
    operation: str
    epoch: str
    subject: str
    revision: int
    sequence: int
    event_id: str
    original: int | None
    day: int | None

    def arguments(self):
        args=dict(epoch=self.epoch,subject=self.subject,revision=self.revision,
                  sequence=self.sequence,event_id=self.event_id)
        if self.operation=="put":
            args.update(day=self.day,phase="rescheduled" if self.revision else "planned")
        return args


class DesktopPilotWindow:
    def __init__(self, root, bundle=DEFAULT_BUNDLE):
        self.root = root
        self.client = BundleClient(bundle)
        self.epoch = self.role = self.endpoint = self.draft = None
        self.rows = {}
        self.retired = set()
        self.sequence = self.pending_ack = 0
        self.synced = self.busy = self.closed = self.uncertain = False
        self.generation = 0
        self.timer = None
        self.material = tk.StringVar(root)
        self.port = tk.StringVar(root,value="48191")
        self.subject = tk.StringVar(root,value=SUBJECTS[0])
        self.day = tk.StringVar(root,value="7")
        self.status = tk.StringVar(root,value="未连接。请选择仅含合成试点客户端证书的文件夹。")
        self.draft_text = tk.StringVar(root)
        self.projection = tk.StringVar(root,value="尚未同步")
        root.title("Amadeus P9 Windows 合成 TLS 试点")
        root.protocol("WM_DELETE_WINDOW",self.close)
        box=ttk.Frame(root,padding=14)
        box.pack(fill="both",expand=True)
        ttk.Label(box,text="仅限合成资料 · 固定回环 127.0.0.1 · 本窗口不保存资料").pack(anchor="w")
        endpoint=ttk.Frame(box);endpoint.pack(fill="x")
        ttk.Button(endpoint,text="选择合成证书目录",command=self.choose).pack(side="left")
        ttk.Label(endpoint,textvariable=self.material,width=38).pack(side="left")
        ttk.Label(endpoint,text="端口").pack(side="left")
        ttk.Entry(endpoint,textvariable=self.port,width=7).pack(side="left")
        connection=ttk.Frame(box);connection.pack(fill="x")
        self.connect_btn=self._button(connection,"连接 / 核实身份",self.connect)
        self.sync_btn=self._button(connection,"同步合成日程",self.sync)
        self.ack_btn=self._button(connection,"确认本地撤回",self.ack)
        ttk.Label(box,textvariable=self.status,wraplength=620).pack(fill="x")
        ttk.Label(box,textvariable=self.projection).pack(fill="x")
        fields=ttk.Frame(box);fields.pack(fill="x")
        ttk.Combobox(fields,values=SUBJECTS,textvariable=self.subject,state="readonly",width=24).pack(side="left")
        ttk.Label(fields,text="新日期偏移 D+").pack(side="left")
        ttk.Entry(fields,textvariable=self.day,width=5).pack(side="left")
        self.stage_btn=self._button(fields,"暂存改期",self.stage_put)
        self.revoke_btn=self._button(fields,"暂存撤回",self.stage_revoke)
        ttk.Label(box,textvariable=self.draft_text,wraplength=620).pack(fill="x")
        buttons=ttk.Frame(box);buttons.pack(fill="x")
        self.confirm_btn=self._button(buttons,"确认提交所示操作",self.confirm)
        self.discard_btn=self._button(buttons,"丢弃暂存",self.discard)
        for var in (self.material,self.port):
            var.trace_add("write",self._endpoint_change)
        for var in (self.subject,self.day):
            var.trace_add("write",self._input_change)
        self._paint()

    def _button(self, box, text, command):
        button=ttk.Button(box,text=text,command=command)
        button.pack(side="left",padx=(0,4),pady=2)
        return button

    def _display_row(self, key):
        if key in self.retired:
            return f"{key}：已撤回"
        row = self.rows.get(key)
        if row is None:
            return f"{key}：无日程"
        history = ""
        if row["revision"] > 1 and row.get("original_day") is not None:
            history = f" / 原定 D+{row['original_day']}"
        return f"{key}：当前 D+{row['payload']['day_offset']}{history} / 修订 {row['revision']}"

    def _paint(self):
        if self.closed:
            return
        self.projection.set("\n".join(self._display_row(key) for key in SUBJECTS)
                            if self.synced and not self.uncertain else "尚未同步；不显示旧投影")
        if self.draft is None:
            self.draft_text.set("")
        else:
            d=self.draft
            intent="撤回" if d.operation=="revoke" else f"D+{d.day}"
            previous="无日程" if d.original is None else f"D+{d.original}"
            self.draft_text.set(f"{d.subject}：{previous} → {intent}；源修订 {d.revision}；服务代次 {d.epoch}。"
                                + (" 上次结果未知，只可原样重试。" if self.uncertain else ""))
        writable=(not self.busy and self.synced and self.role=="desktop-fixture"
                  and not self.pending_ack and not self.uncertain and self.subject.get() not in self.retired)
        for button, on in ((self.connect_btn,not self.busy and not self.uncertain),
                           (self.sync_btn,self.epoch and not self.busy and not self.uncertain),
                           (self.stage_btn,writable and self.subject.get() in self.rows),(self.revoke_btn,writable and self.subject.get() in self.rows),
                           (self.confirm_btn,not self.busy and self.draft is not None),
                           (self.discard_btn,not self.busy and self.draft is not None and not self.uncertain),
                           (self.ack_btn,not self.busy and self.pending_ack and not self.uncertain)):
            button.configure(state="normal" if on else "disabled")

    def _endpoint_change(self,*_):
        self.generation += 1
        self.endpoint=self.epoch=self.role=self.draft=None
        self.pending_ack=0
        self.rows.clear();self.retired.clear();self.synced=False
        if self.busy:
            self.uncertain = True  # An active request may resolve after the edit.
        self.status.set("连接条件已更改。请重新连接并同步；若有未确认的提交，请关闭窗口并核对服务。"
                        if self.uncertain else "连接条件已更改。请重新连接并同步。")
        self._paint()

    def _input_change(self,*_):
        if self.draft and not self.busy and not self.uncertain:
            self.discard()
        else:
            self._paint()

    def choose(self):
        if self.busy or self.uncertain:
            return
        path=filedialog.askdirectory(parent=self.root,mustexist=True)
        if path:
            self.material.set(path)

    def _run(self, work, accepted, failed=None):
        if self.closed or self.busy:
            return
        self.busy=True
        generation=self.generation
        self._paint()
        queue=Queue(maxsize=1)

        def perform():
            try:
                queue.put((True,work()))
            except Rejected as exc:
                queue.put((False,exc))
            except Exception:
                queue.put((False,Rejected()))

        def poll():
            if self.closed:
                return
            try:
                good, data=queue.get_nowait()
            except Empty:
                self.timer=self.root.after(35,poll)
                return
            self.timer=None
            self.busy=False
            if generation==self.generation:
                if good:
                    accepted(data)
                elif failed:
                    failed(data)
                else:
                    self.status.set("连接或同步被拒绝。请核对材料与端口。")
            self._paint()

        Thread(target=perform,daemon=True).start()
        self.timer=self.root.after(35,poll)

    def _params(self):
        if not re.fullmatch(r"[0-9]{4,5}",self.port.get()):
            raise Rejected()
        port=number(int(self.port.get()),1024,65535)
        return local_path(self.material.get(),directory=True),port

    def connect(self):
        if self.busy or self.uncertain:
            return
        try:
            endpoint=self._params()
        except (OSError,Rejected):
            self.status.set("请选择本机合成证书目录，并输入 1024–65535 的数字端口。")
            return
        self.draft=None
        self.endpoint=self.epoch=self.role=None
        self.synced=False
        self.rows.clear();self.retired.clear();self.pending_ack=0
        self.status.set("正在核实回环 TLS 和证书身份……")
        def work():
            health=self.client.call(*endpoint,"health")
            epoch=health.get("epoch")
            if not isinstance(epoch,str) or not EPOCH.fullmatch(epoch):
                raise Rejected()
            cp=self.client.call(*endpoint,"checkpoint",epoch=epoch)
            role=cp.get("device")
            if role not in DEVICES or cp.get("lineage")!=epoch:
                raise Rejected()
            return epoch,role
        def good(data):
            self.endpoint=endpoint
            self.epoch,self.role=data
            self.status.set(f"已连接 · {self.role} · "+("可读写" if self.role=="desktop-fixture" else "只读")+ "。请手动同步。")
        self._run(work,good)

    def sync(self):
        if self.busy or not self.epoch or self.uncertain:
            return
        self.draft=None
        self.synced=False
        self.rows.clear()
        endpoint,epoch,role=self.endpoint,self.epoch,self.role
        self.status.set("正在核对合成投影……")
        def work():
            cp=self.client.call(*endpoint,"checkpoint",epoch=epoch)
            if cp.get("device")!=role or cp.get("lineage")!=epoch:
                raise Rejected()
            sequence=number(cp.get("client_seq"))
            retired=set(cp.get("retired",()))
            if not retired.issubset(SUBJECTS):
                raise Rejected()
            rows={}
            after=pending=0
            for _ in range(126):
                page=self.client.call(*endpoint,"sync",epoch=epoch,after=after)
                kind=page.get("kind")
                if kind not in ("events","revocations"):
                    raise Rejected()
                for row in page["records"]:
                    key=row["subject"]
                    if key not in SUBJECTS:
                        raise Rejected()
                    number(row["revision"],1)
                    if kind=="revocations":
                        retired.add(key); rows.pop(key,None)
                        pending=max(pending,number(row["seq"],1))
                        continue
                    if key not in retired:
                        number(row["payload"]["day_offset"],0,31)
                        original = (row["payload"]["day_offset"] if row["revision"] == 1
                                    else rows.get(key, {}).get("original_day"))
                        rows[key] = {**row, "original_day": original}
                if pending or not page["more"]:
                    # No earlier page is eligible while withdrawal ACK is owed.
                    return ({} if pending else rows),retired,sequence,pending
                after=number(page["next_after"],after+1)
            raise Rejected()
        def good(data):
            self.rows,self.retired,self.sequence,self.pending_ack=data
            self.synced=True
            self.status.set("已移除撤回日程。请确认本地撤回后再同步。" if self.pending_ack else "已同步合成日程。")
        self._run(work,good)

    def _stage(self, operation):
        key=self.subject.get()
        if (self.busy or not self.synced or self.role!="desktop-fixture" or self.pending_ack
                or self.uncertain or key not in SUBJECTS or key in self.retired):
            return
        row=self.rows.get(key)
        if not row:
            return
        desired=self.day.get()
        if operation=="put" and (not re.fullmatch(r"[0-9]{1,2}",desired) or int(desired)>31):
            self.status.set("日期偏移必须是 0–31 的整数。")
            return
        self.draft=Draft(operation,self.epoch,key,row["revision"] if row else 0,self.sequence+1,
                         str(uuid4()),row["payload"]["day_offset"] if row else None,
                         int(desired) if operation=="put" else None)
        self.status.set("已暂存，尚未提交。请核对原日期、新日期与源修订。")
        self._paint()

    def stage_put(self):
        self._stage("put")

    def stage_revoke(self):
        self._stage("revoke")

    def discard(self):
        if not self.busy and not self.uncertain:
            self.draft=None
            self.status.set("暂存已丢弃。")
            self._paint()

    def confirm(self):
        if self.busy or not self.draft or self.draft.epoch!=self.epoch:
            return
        d,endpoint=self.draft,self.endpoint
        self.status.set("正在提交已明确确认的合成操作……")
        def work():
            response=self.client.call(*endpoint,d.operation,**d.arguments())
            number(response["revision"],1)
            return response
        def good(response):
            self.draft=None
            self.uncertain=False
            self.sequence=d.sequence
            if d.operation=="revoke":
                self.rows.pop(d.subject,None); self.retired.add(d.subject)
            else:
                original = self.rows[d.subject].get("original_day")
                self.rows[d.subject] = {"revision": response["revision"], "original_day": original,
                                        "payload": {"day_offset": d.day}}
            self.status.set("已提交撤回。请同步并确认本地撤回。" if d.operation=="revoke" else "已提交合成改期。")
            if d.operation=="revoke":
                self.synced=False
        def fail(exc):
            if exc.status in (400,401,403,409,410,429):
                self.draft=None; self.synced=False; self.uncertain=False
                self.rows.clear()
                self.status.set("提交被拒绝：原修订已变或服务条件已变。请先同步，再重新暂存。")
            else:
                self.uncertain=True
                self.status.set("提交结果未知。只可明确确认原样重试；不会产生新事件。")
        self._run(work,good,fail)

    def ack(self):
        if self.busy or not self.pending_ack or self.uncertain:
            return
        endpoint,epoch,through=self.endpoint,self.epoch,self.pending_ack
        def work():
            reply=self.client.call(*endpoint,"ack",epoch=epoch,through=through)
            if reply.get("acknowledged")!=through:
                raise Rejected()
            return through
        def good(_):
            self.pending_ack=0;self.synced=False
            self.status.set("已确认本地撤回。请手动同步其他日程。")
        self._run(work,good)

    def close(self):
        self.closed=True
        self.generation+=1
        if self.timer is not None:
            self.root.after_cancel(self.timer)
        self.draft=None; self.rows.clear()
        self.root.destroy()


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.parse_args(argv)
    root=tk.Tk()
    DesktopPilotWindow(root)
    root.mainloop()
    return 0


if __name__=="__main__":
    raise SystemExit(main())

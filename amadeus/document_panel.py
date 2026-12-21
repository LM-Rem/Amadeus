"""A transient viewer for explicitly selected plain text or pasted screenshot."""
from queue import Empty, Queue
from threading import Event, Thread
import tkinter as tk
from tkinter import filedialog
from tkinter.scrolledtext import ScrolledText

from .core import Refused
from .document_input import read_document
from .document_qa import ask, normalized_question
from .local import LocalAttachmentUnreachable
from .pictures import dimensions
from .screenshot_qa import ask as ask_screenshot

UI_BG = "#1D232A"
UI_TEXT = "#F3EEE8"
UI_HINT = "#BAC3CC"
NO_BASIS = "这份短文没有足够依据回答这个问题。"


def _replace(widget, text):
    widget.configure(state="normal")
    widget.delete("1.0","end")
    widget.insert("1.0",text)
    widget.configure(state="disabled")


def _work(fn, args, stop, result, action):
    if stop.is_set():
        return
    try:
        value = fn(*args, stop) if action == "ask" else fn(*args)
        report = "ok",value
    except KeyboardInterrupt:
        if stop.is_set():
            return
        report = "error","本机临时问答已取消。"
    except LocalAttachmentUnreachable as exc:
        report = "unreachable",str(exc)
    except Refused as exc:
        report = "error",str(exc)
    except ValueError as exc:
        report = "error",str(exc) if action == "load" else "未能核对本机回答。"
    except Exception:
        report = "error","未完成这次本机操作；没有将内容写入聊天或发往外网。"
    if not stop.is_set():
        result.put_nowait(report)


class DocumentPanel:
    def __init__(self, owner, *, screenshot=False):
        self.owner = owner
        self.screenshot = screenshot
        self.document = None
        self.preview_photo = None
        self.job = None
        self.timer = None
        self.win = tk.Toplevel(owner.root)
        self.win.title("本机截图临时问答" if screenshot else "本机短文本临时问答")
        self.win.transient(owner.root)
        self.win.configure(bg=UI_BG,padx=14,pady=12)
        self.win.minsize(490,440)
        self.win.geometry("730x590")
        self.win.protocol("WM_DELETE_WINDOW",owner.close_document)
        self.win.bind("<Escape>",lambda event:(owner.close_document(),"break")[1])
        self.status = tk.StringVar(master=self.win,value=(
            "先由你在 Windows 截图。此处只在点击时读取剪贴板图片。" if screenshot else
            "选取一份本机 UTF-8 TXT 或 Markdown。"))
        tk.Label(self.win,text=("只处理这张截图一次，不保存、不朗读；关闭或 Esc 清空。" if screenshot else
                 "只在本机处理。正文、问题、答案和引文不保存；关闭或 Esc 清空。"),
                 bg=UI_BG,fg=UI_HINT,anchor="w",justify="left",wraplength=670).pack(fill="x")
        tk.Label(self.win,textvariable=self.status,bg=UI_BG,fg=UI_TEXT,anchor="w",justify="left",
                 wraplength=670).pack(fill="x",pady=(5,3))
        if screenshot:
            self.preview = tk.Label(self.win,bg="#101317",fg=UI_TEXT)
        else:
            self.preview = ScrolledText(self.win,height=13,wrap="word",bg="#101317",fg=UI_TEXT,state="disabled")
        self.preview.pack(fill="both",expand=True)
        row = tk.Frame(self.win,bg=UI_BG)
        row.pack(fill="x",pady=(10,6))
        self.form = tk.Entry(row,bg="#101317",fg=UI_TEXT,insertbackground=UI_TEXT)
        self.form.pack(side="left",fill="x",expand=True,ipady=4,padx=(0,6))
        self.form.bind("<Return>",self.submit)
        self.ask_btn = owner.button(row,"确认并在本机问",self.submit)
        self.ask_btn.pack(side="right")
        self.ask_btn.configure(state="disabled")
        self.answer = ScrolledText(self.win,height=8,wrap="word",bg="#101317",fg=UI_TEXT,state="disabled")
        self.answer.pack(fill="both",expand=True)
        controls = tk.Frame(self.win,bg=UI_BG)
        controls.pack(fill="x",pady=(8,0))
        self.choose_btn = owner.button(controls,"重新贴截图" if screenshot else "另选文件",self.choose)
        self.choose_btn.pack(side="left")
        owner.button(controls,"清空并关闭",owner.close_document).pack(side="right")

    def active(self):
        return not self.owner.private and self.owner.document_panel is self

    @property
    def inferring(self):
        return self.job is not None and self.job[0] == "ask"

    def _retire_job(self):
        if self.timer is not None:
            self.win.after_cancel(self.timer)
            self.timer = None
        if self.job is not None:
            self.job[1].set()
            self.job = None

    def _clear(self):
        self._retire_job()
        self.document = None
        self.form.delete(0,"end")
        if self.screenshot:
            self.preview.configure(image="")
            self.preview_photo = None
        else:
            _replace(self.preview,"")
        _replace(self.answer,"")
        self.ask_btn.configure(text="确认并在本机问", state="disabled")

    def choose(self):
        if not self.active() or self.owner.busy or self.owner.recorder:
            return
        self._clear()
        if self.screenshot:
            from .clipboard_image import read_png
            self.status.set("正在读取一次剪贴板图片；尚未交给模型。")
            self._run("load",read_png,())
            return
        try:
            selected = filedialog.askopenfilename(parent=self.win,title="选一份本机短文本",
                        filetypes=[("短文本（UTF-8）",("*.txt","*.md","*.markdown"))])
        except tk.TclError:
            if self.active():
                self.owner.close_document()
            return
        if not self.active():
            return
        if not selected:
            self.owner.close_document()
            return
        self.status.set("正在读取所选本机文件；还没有交给模型。")
        self._run("load",read_document,(selected,))

    def submit(self, event=None):
        if not self.active() or self.document is None or self.job is not None:
            return "break"
        if self.owner.busy or self.owner.recorder:
            self.status.set("请等普通对话或录音结束，再确认临时问答。")
            return "break"
        try:
            question=normalized_question(self.form.get())
        except Refused as exc:
            self.status.set(str(exc))
            return "break"
        _replace(self.answer,"")
        self.ask_btn.configure(text="确认并在本机问")
        self.status.set("本机 Gemma 正在读取这份预览。Esc 可撤回。")
        source = self.document
        if self.screenshot:
            self.document = None  # One submission per explicit clipboard snapshot.
        self._run("ask",ask_screenshot if self.screenshot else ask,(self.owner.session.provider,source,question))
        return "break"

    def _run(self, action, fn, args):
        stop, result = Event(), Queue(maxsize=1)
        self.job = action,stop,result
        self.ask_btn.configure(state="disabled")
        # Leave «另选文件» available; that explicit action withdraws this job.
        try:
            Thread(target=_work,args=(fn,args,stop,result,action),name="local-attachment",daemon=True).start()
        except RuntimeError:
            self.job = None
            self._clear()
            self.status.set("暂时无法启动本机临时问答，内容已释放。")
            return
        self._poll()

    def _poll(self):
        self.timer = None
        if not self.active() or self.job is None:
            return
        action,stop,result = self.job
        try:
            state,value = result.get_nowait()
        except Empty:
            self.timer = self.win.after(35,self._poll)
            return
        self.job = None
        if stop.is_set() or not self.active():
            return
        if (state == "unreachable" and action == "ask" and not self.screenshot
                and self.document is not None):
            self.status.set(value+" 已保留当前预览和问题，服务恢复后可点「确认重试」。")
            self.ask_btn.configure(text="确认重试", state="normal")
            return
        if state in ("error", "unreachable"):
            self._clear()
            self.status.set(value+(" 请重新贴截图。" if self.screenshot else " 请重新选择文件。"))
            return
        if action == "load":
            if self.screenshot:
                try:
                    width,height = dimensions(value)
                    bitmap = tk.PhotoImage(master=self.win,data=value,format="png")
                    scale = max(1,(width+599)//600,(height+279)//280)
                    self.preview_photo = bitmap.subsample(scale,scale) if scale > 1 else bitmap
                    self.preview.configure(image=self.preview_photo)
                except (Refused,tk.TclError):
                    self._clear()
                    self.status.set("无法预览这张截图；未交给模型。")
                    return
                self.status.set(f"{width} × {height} · 这张预览已冻结，确认后仅问一次。")
            else:
                _replace(self.preview,"\n".join(f"{i:>3}  {line}" for i,line in enumerate(value.lines,1)))
                self.status.set(f"{len(value.lines)} 行 · 已冻结此预览，确认后才给本机模型。")
            self.document = value
            self.form.focus_set()
        elif self.screenshot:
            _replace(self.answer,"\n".join(value))
            self.status.set("本机截图问答完成 · 不保存；要再问请重新贴图。")
        elif value is None:
            _replace(self.answer,NO_BASIS)
            self.status.set("本机问答完成 · 没有找到可引用依据。")
        else:
            refs = "\n".join(f"第{ref.line}行  {ref.quote}" for ref in value.citations)
            _replace(self.answer,value.ja+"\n"+value.zh+"\n\n原文摘句（请核对）：\n"+refs)
            self.status.set("本机问答完成 · 不保存；再问不会沿用前一问。")
        self.ask_btn.configure(state="normal" if self.document is not None else "disabled")

    def close(self):
        self._clear()
        self.win.destroy()


"""A user-opened Tk readout for local status; only the owner touches widgets."""
import tkinter as tk
from tkinter.scrolledtext import ScrolledText
from functools import partial

from .local_readiness import model_lines
from .startup_dependencies import inspect_dependencies

ENGINE = {"idle":"未尝试初始化", "starting":"正在准备", "loaded":"合成器已初始化", "failed":"上次初始化未成功"}
OUTPUT = {"untested":"未实测播放", "drained":"上次设备已确认输出队列排空",
          "failed":"上次设备输出失败"}


class ReadinessPanel:
    def __init__(self, owner):
        self.owner = owner
        self.timer = None
        self.win = tk.Toplevel(owner.root)
        self.win.title("本机就绪检查")
        self.win.transient(owner.root)
        self.win.configure(bg="#1D232A",padx=18,pady=14)
        self.win.minsize(478,300)
        self.win.protocol("WM_DELETE_WINDOW",owner.close_readiness)
        self.win.bind("<Escape>",lambda event: (owner.close_readiness(),"break")[1])
        self.model = tk.StringVar(master=self.win, value="尚未检查")
        self.features = tk.StringVar(master=self.win, value="")
        tk.Label(self.win,textvariable=self.model,bg="#1D232A",fg="#F3EEE8",justify="left",
                 anchor="w",wraplength=450,font=("Microsoft YaHei UI",11,"bold")).pack(fill="x",pady=7)
        details = ScrolledText(self.win,bg="#1D232A",fg="#F3EEE8",wrap="char",height=14,
                               relief="flat",font=("Microsoft YaHei UI",10),state="disabled")
        details.pack(fill="both",expand=True,pady=7)
        def show_details(*_):
            details.configure(state="normal")
            details.delete("1.0","end")
            details.insert("1.0",self.features.get())
            details.configure(state="disabled")
        self.details_trace = self.features.trace_add("write",show_details)
        tk.Label(self.win,text="只读检查。不会加载对话模型、开启麦克风、试播或发送任何内容。",
                 bg="#1D232A",fg="#BAC3CC",wraplength=430,justify="left",anchor="w").pack(fill="x",pady=7)
        self.button = owner.button(self.win,"重新检查",self.refresh)
        self.button.pack(anchor="e",pady=4)

    def snapshot(self, dependencies=None):
        owner = self.owner
        synth, device = owner.speaker.readiness()
        speech = "日语朗读已静音。" if not owner.voiced.get() else "日语朗读："+ENGINE[synth]+"，"+OUTPUT[device]+"。"
        avatar = owner.avatar
        if avatar and avatar.process and avatar.process.poll() is None:
            role = "本机角色窗进程在运行；未验证是否渲染出画面。"
        elif owner.avatar_retry is not None:
            role = "主窗已明确请求重试角色。只读检查不会另开窗口。"
        elif owner.avatar_launch_failed or owner.avatar_problem:
            role = ("角色窗未打开。补齐材料后到聊天主窗点「重试角色」。文字对话仍可用。"
                    if owner.avatar_btn is not None else
                    "角色控制器未加载；补齐后重启客户端。文字对话仍可用。")
        elif avatar and avatar.process is not None:
            role = "角色窗进程已退出；检查不会重开。"
        else:
            role = "本机角色窗未打开。"
        if dependencies is None:
            inventory = ("依赖尚未核实；未检查麦克风设备。",)
        else:
            inventory = dependencies.lines
        self.features.set("\n".join((*inventory,speech,role)))

    def refresh(self):
        if self.owner.private:
            return
        if self.owner.recorder:
            self.model.set("请先松开「按住说话」，再重新检查。")
            return
        self.snapshot()
        owner = self.owner
        options = {"asr_root":owner.session.asr_root} if getattr(owner.session,"asr_preview",False) else {}
        probe = partial(inspect_dependencies,owner.readiness_voice,owner.qwen_voice,owner.readiness_live2d,**options)
        if not owner.readiness_jobs.start(owner.label,probe):
            self.model.set("另一项本机检查正在结束，稍后可重新检查。")
            return
        self.model.set("仅在本机检查当前模型及依赖…")
        self.button.configure(state="disabled")
        self._consume()

    def _consume(self):
        self.timer = None
        if self.owner.private or self.owner.readiness_panel is not self:
            return
        value = self.owner.readiness_jobs.take()
        if value is None:
            self.timer = self.win.after(45,self._consume)
        else:
            model, report = value
            self.model.set("\n".join(model_lines(model)))
            self.owner.local_model_checked(model)
            self.snapshot(report)
            self.button.configure(state="normal")

    def close(self):
        if self.timer is not None:
            self.win.after_cancel(self.timer)
            self.timer = None
        self.features.trace_remove("write",self.details_trace)
        self.win.destroy()


"""A user-opened Tk readout for local status; only the owner touches widgets."""
import tkinter as tk

from .local_readiness import model_lines
from .speech import ASR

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
        for variable, font in ((self.model,("Microsoft YaHei UI",11,"bold")),
                               (self.features,("Microsoft YaHei UI",10))):
            tk.Label(self.win,textvariable=variable,bg="#1D232A",fg="#F3EEE8",justify="left",
                     anchor="w",wraplength=430,font=font).pack(fill="x",pady=7)
        tk.Label(self.win,text="只读检查。不会加载对话模型、开启麦克风、试播或发送任何内容。",
                 bg="#1D232A",fg="#BAC3CC",wraplength=430,justify="left",anchor="w").pack(fill="x",pady=7)
        self.button = owner.button(self.win,"重新检查",self.refresh)
        self.button.pack(anchor="e",pady=4)

    def snapshot(self):
        owner = self.owner
        synth, device = owner.speaker.readiness()
        speech = "日语朗读已静音。" if not owner.voiced.get() else "日语朗读："+ENGINE[synth]+"，"+OUTPUT[device]+"。"
        files = all((ASR / name).is_file() for name in ("model.int8.onnx","tokens.txt"))
        mic = ("本机转写所需模型文件存在" if files else "本机转写模型文件不完整")+"；未检查麦克风设备。"
        avatar = owner.avatar
        if avatar and avatar.process and avatar.process.poll() is None:
            role = "本机角色窗进程已打开；此处不检查角色画面。"
        elif owner.avatar_problem:
            role = "角色资源或显示入口未就绪；文字对话仍可用。"
        else:
            role = "本机角色窗未打开。"
        self.features.set("\n".join((speech,mic,role)))

    def refresh(self):
        if self.owner.private:
            return
        if self.owner.recorder:
            self.model.set("请先松开「按住说话」，再重新检查。")
            return
        self.snapshot()
        if not self.owner.readiness_jobs.start(self.owner.label):
            self.model.set("另一项本机检查正在结束，稍后可重新检查。")
            return
        self.model.set("仅在本机检查当前模型…")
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
            self.model.set("\n".join(model_lines(value)))
            self.snapshot()
            self.button.configure(state="normal")

    def close(self):
        if self.timer is not None:
            self.win.after_cancel(self.timer)
            self.timer = None
        self.win.destroy()


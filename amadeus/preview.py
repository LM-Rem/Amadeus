"""Original instrument-shaped test rig. No character textures or external assets."""
import math
import tkinter as tk
from time import perf_counter

from .motion import Affect, IDLE, LISTEN, THINK


class Preview(tk.Canvas):
    def __init__(self, parent, output, state):
        super().__init__(parent, width=262, bg="#151b22", highlightthickness=0)
        self.output, self.state = output, state
        self.start = self.changed = perf_counter()
        self.affect = Affect()
        self.last = None
        self.visible = True
        self.center = 131
        self.bind("<Configure>", self.resize)
        self.draw_grid()
        self.timer = self.after(25, self.tick)

    def destroy(self):
        self.after_cancel(self.timer)
        super().destroy()

    def resize(self, event):
        self.center = event.height // 2
        self.draw_grid()

    def draw_grid(self):
        self.delete("grid")
        for x in range(11,262,20):
            for y in range(48,self.center*2-36,20):
                self.create_line(x,y,x+1,y,fill="#33414d",tags="grid")
        self.create_text(18,22,anchor="w",text="MOTION   /   01",font=("Consolas",10,"bold"),
                         fill="#ffb36b",tags="grid")
        for radius in (97,107):
            self.create_oval(131-radius,self.center-radius-10,131+radius,self.center+radius-10,
                             outline="#293847",tags="grid")
        for i in range(36):
            a = math.pi*i/18
            end = 119 if i%3==0 else 114
            self.create_line(131+110*math.cos(a),self.center-10+110*math.sin(a),
                             131+end*math.cos(a),self.center-10+end*math.sin(a),
                             fill="#566573" if i%3==0 else "#303c48",tags="grid")
        self.tag_lower("grid")

    def reflect(self, mood):
        self.changed = perf_counter()
        self.affect = Affect(*(getattr(mood,n) for n,_ in Affect._fields_))

    def tick(self):
        if self.visible and self.winfo_ismapped():
            self.render(perf_counter())
        self.timer = self.after(16 if self.visible and self.winfo_ismapped() else 180,self.tick)

    def render(self, now):
        elapsed = max(0,int((now-self.start)*1000))
        age = max(0,now-self.changed)
        affect = Affect(*(getattr(self.affect,n)*2**(-age/h)
                          for (n,_),h in zip(Affect._fields_, (900,300,600,1200,180))))
        state = self.state()
        pose = self.output.frame(elapsed,state,affect)
        self.last = pose
        self.delete("rig")

        def ellipse(x,y,w,h,color,outline=""):
            self.create_oval(x-w,y-h,x+w,y+h,fill=color,outline=outline,tags="rig")

        def line(*points, color, width):
            self.create_line(*points,fill=color,width=width,capstyle="round",smooth=True,tags="rig")

        x = 131 + pose.head_x*55
        y = self.center-19 + pose.head_y*50 - pose.breath*5
        chest = 131 + pose.torso_x*70
        ellipse(131,self.center+84,39-5*pose.breath,5,"#0d1219")
        ellipse(chest,self.center+40,42,32,"#526576")
        ellipse(chest,self.center+34,40,32,"#d7d7cc")
        ellipse(chest,self.center+51,12,9,"#293847")
        ellipse(chest,self.center+51,7,4,"#ffb36b")
        for sign in (-1,1):
            ellipse(x+sign*67,y,13,23,"#8b4929","#eb8c56")
            ellipse(x+sign*70,y-3,8,15,"#ffb36b")
        ellipse(x,y,70,56,"#8596a3")
        ellipse(x,y-5,69,54,"#eee7d9")
        fx,fy = x+pose.head_x*24,y+pose.head_y*12
        ellipse(fx,fy,59,40,"#2b414e")
        ellipse(fx,fy+2,57,37,"#10202c")
        for sign in (-1,1):
            ex,ey = fx+sign*24+pose.gaze_x*15,fy-4+pose.gaze_y*13
            height = 1+pose.lids*9
            ellipse(ex,ey,5,height,"#8de6dc")
            if height>6:
                ellipse(ex-1,ey-3,2,3,"#e4fffb")
            line(ex-7,ey-16-sign*pose.brow*4,ex+7,ey-16+sign*pose.brow*4,
                 color="#72aaa8",width=2)
        jaw = fy+17
        if pose.mouth>.035:
            ellipse(fx,jaw,7+3*pose.smile,1+pose.mouth*10,"#ffb36b")
        else:
            line(fx-8,jaw-pose.smile*6,fx,jaw+pose.smile*7,fx+8,jaw-pose.smile*6,
                 color="#ffb36b",width=2)
        title = {IDLE:"待机", LISTEN:"倾听", THINK:"思考"}[state]
        clip = self.output.active
        if clip and not clip.ticket.is_set():
            title = "朗读"
        self.create_text(131,2*self.center-25,text=title+"   ·   表现预览",
                         fill="#bac3cc",font=("Microsoft YaHei UI",10),tags=("rig","caption"))

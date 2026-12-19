"""Exercise real Windows launcher controls without touching real phone or store."""
from datetime import date, datetime, timedelta
import json
from pathlib import Path
import socket
from struct import pack
from tempfile import TemporaryDirectory
from time import monotonic,sleep
import tkinter as tk
from unittest.mock import patch

from amadeus.desktop import Window
from amadeus.core import Chat
from amadeus.phone import Bridge
from amadeus.providers import Mock
from amadeus.session import Session


def main():
    clock=[int(datetime(2026,12,17,10).timestamp())]
    with TemporaryDirectory() as tmp, patch("amadeus.session.Chat",
            side_effect=lambda *a,**kw:Chat(*a,clock=lambda:clock[0],**kw)):
        root=tk.Tk()
        root.geometry("800x560+-3000+-3000")
        session=Session(Path(tmp)/"fixture.sqlite",Mock(0))
        window=Window(root,session)
        issues=[]
        root.report_callback_exception=lambda *p:issues.append(p[1])

        def wait():
            end=monotonic()+8
            while monotonic()<end:
                root.update()
                if issues:
                    raise issues[0]
                if not window.busy and window.work_query is None:
                    return
                sleep(.015)
            raise TimeoutError("Windows fixture")

        def descendants(widget):
            for child in widget.winfo_children():
                yield child
                yield from descendants(child)

        def button(text):
            return next(w for w in descendants(root) if isinstance(w,tk.Button) and w["text"]==text)

        try:
            root.geometry("800x560-3000-3000")
            wait()
            normal=button("工作")
            stop=button("停止  Esc")
            assert normal.winfo_ismapped() and normal.winfo_parent()==stop.winfo_parent()
            assert normal.winfo_rootx()<stop.winfo_rootx()
            assert normal.winfo_rooty()>window.entry.winfo_rooty()
            normal.invoke()
            wait()
            assert window.work and window.work.frame.winfo_ismapped()
            normal.invoke()
            window.start("maintenance","BACKUP")
            with patch("tkinter.messagebox.showinfo"):
                wait()
            window.entry.insert(0,"明天有面试")
            window.send()
            wait()
            clock[0]+=3700
            normal.invoke()
            wait()
            button("开启本机建议").invoke()
            wait()
            assert normal["text"]=="工作 · 1"
            button("当天再看").invoke()
            wait()
            assert normal["text"]=="工作" and button("撤销暂缓")
            with patch("amadeus.phone.Bridge",side_effect=lambda link:Bridge(link,0)):
                window.enable_phone()
            button("手机").invoke()
            root.update()
            with patch("tkinter.messagebox.askyesno",return_value=False):
                button("开启 Pocket 同步").invoke()
                assert not window.bridge.link.pocket.code
            with patch("tkinter.messagebox.askyesno",return_value=True):
                button("开启 Pocket 同步").invoke()
                assert window.bridge.link.pocket.code and window.bridge.link.pocket.code!=window.bridge.link.code
            link = window.bridge.link
            def call(op, ident="", payload=None):
                text = "" if payload is None else json.dumps(payload,ensure_ascii=False)
                raw=f"{link.pocket.code}\t{op}\t0\t{ident}\t{text}".encode()
                with socket.create_connection(window.bridge.server_address,3) as s, s.makefile("rb") as fp:
                    s.sendall(pack(">I",len(raw))+raw)
                    data=fp.read(int.from_bytes(fp.read(4),"big")).decode().split("\t",2)
                    assert fp.read(4)==bytes(4)
                return data
            _,_,state=call("pocket_view")
            original,=json.loads(state)["agenda"]
            chosen=(date.fromisoformat(original["due"])+timedelta(days=3)).isoformat()
            token="7"*32
            assert call("pocket_plan",token,dict(key=original["key"],revision=original["revision"],
                                                  original=original["due"],due=chosen,source=original["source"]))[0]=="pending"
            end=monotonic()+10
            while monotonic()<end:
                root.update()
                if "已接续一条手机改期" in window.status.get():
                    break
                sleep(.02)
            else:
                raise TimeoutError("Windows did not show committed mobile change")
            assert chosen in window.log.get("1.0","end") and "手机离线改期" in window.log.get("1.0","end")
            wait()
            assert not any(w["text"]=="撤销暂缓" for w in descendants(root) if isinstance(w,tk.Button))
            clock[0]+=86400
            window._refresh_work_surface()
            wait()
            assert normal["text"]=="工作"
            clock[0]+=3*86400
            window._refresh_work_surface()
            wait()
            assert normal["text"]=="工作 · 1" and button("为这条起草")
            assert any(chosen in w["text"] for w in descendants(window.work.cards) if isinstance(w,tk.Label))
            print("Pocket revision cleared the live hold; quiet on original date, new date card verified")
            button("停止 Pocket 同步").invoke()
            root.update()
            assert not window.bridge.link.pocket.code
            print("Windows visible 工作 placement, drawer; separate Pocket UI ask/allow/revoke and actual revision receipt OK")
        finally:
            window.close()
            window.speaker.close()
            session.worker.join(5)


if __name__=="__main__":
    main()


"""Exercise shipped Tk widgets and exact offline backends with disposable Windows fixtures."""
from hashlib import sha256
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
from tempfile import TemporaryDirectory
import time
import tkinter as tk
from zipfile import ZipFile

ROOT=Path(__file__).resolve().parents[2]
BUNDLE=ROOT/"build/p9-device-manager/Amadeus-P9-Device-Manager-Windows.zip"
OPENSSL=Path("D:/Code/Git/mingw64/bin/openssl.exe")
PKG="Amadeus-P9-Device-Manager.pyz"


class Dialogs:
    def __init__(self):
        self.allow=True
        self.prompts=[]
        self.choice=self.pem=self.save=None

    def confirm(self,parent,title,body):
        self.prompts.append((title,body))
        return self.allow

    def directory(self,parent,initial):
        return str(self.choice or "")

    def request(self,parent):
        return str(self.pem or "")

    def output(self,parent):
        return str(self.save or "")


def prepare(folder):
    drop=folder/"unpacked"
    drop.mkdir()
    with ZipFile(BUNDLE) as pack:
        manifest=json.loads(pack.read("artifact-manifest.json"))
        assert manifest["auto_listen"] is False and manifest["workspace_generation"]==3
        assert len(pack.namelist())==len(manifest["files"])+1
        for name,digest in manifest["files"].items():
            assert Path(name).name==name and not any(x in name.lower() for x in (".pem","key","sqlite"))
            data=pack.read(name)
            assert sha256(data).hexdigest()==digest
            (drop/name).write_bytes(data)
    return drop


def identity(folder,name):
    req=folder/(name+".pem")
    env={k:v for k,v in os.environ.items()
         if k not in ("SSLKEYLOGFILE","OPENSSL_CONF","OPENSSL_MODULES","SSL_CERT_FILE","SSL_CERT_DIR")}
    subprocess.run([str(OPENSSL),"req","-x509","-newkey","ec","-pkeyopt","ec_paramgen_curve:prime256v1",
                    "-nodes","-days","1","-subj","/CN=Amadeus P9 Synthetic Device","-keyout",
                    str(folder/(name+".fixture-key")),"-out",str(req)],capture_output=True,
                   check=True,timeout=13,env=env)
    return req,sha256(ssl.PEM_cert_to_DER_cert(req.read_text("ascii"))).hexdigest()


def main():
    assert os.name=="nt"
    with TemporaryDirectory(dir=ROOT/"build",prefix="p9-device-manager-smoke-") as tmp:
        visible=Path(tmp).resolve()
        assert visible.parent==(ROOT/"build").resolve() and visible.name.startswith("p9-device-manager-smoke-")
        drop=prepare(visible)
        sys.path.insert(0,str(drop/PKG))
        from amadeus.p9_device_manager import DeviceWindow
        from amadeus.p9_device_manager_backend import Manager, Refused, SERVICE
        from p9_manager_pins import PINS
        home=visible/"native-private"
        backend=Manager(drop,PINS,home,OPENSSL)
        dialogs=Dialogs()
        window=tk.Tk()
        window.withdraw()
        gui=DeviceWindow(window,backend,dialogs)
        def text(widget):
            return widget.get("1.0","end").strip()
        def put(**values):
            for k,v in values.items():
                gui.entries[k].set(v)
        def tap(name,expected=None):
            assert str(gui.buttons[name].cget("state"))!="disabled",(name,gui.note.get())
            gui.buttons[name].invoke()
            due=time.monotonic()+33
            while gui.future is not None and time.monotonic()<due:
                window.update()
                time.sleep(.015)
            assert gui.future is None, name
            window.update()
            if expected is not None:
                assert expected in gui.note.get(),(name,gui.note.get())
        def status():
            return backend.status(gui.trial)

        try:
            assert not home.exists() and str(gui.buttons["approve"].cget("state"))=="disabled"
            ordinary=visible/"untouched-normal-folder"
            ordinary.mkdir()
            sentinel=ordinary/"fake-record.txt"
            sentinel.write_text("ordinary synthetic sentinel",encoding="ascii")
            dialogs.choice=ordinary
            tap("open","未读取所选目录")
            assert sentinel.read_text("ascii")=="ordinary synthetic sentinel" and not home.exists()
            try:
                backend._invoke(SERVICE,"serve","--workspace",ordinary)
            except Refused as e:
                assert "可执行的离线操作" in str(e)
            else:
                raise AssertionError("The window must not have a serve path")
            put(address="10.77.80.2",port="47080",desktop="10.77.80.3",mobile="10.77.80.4")
            dialogs.allow=False
            tap("create")
            assert not home.exists()
            dialogs.allow=True
            tap("create","未启动服务")
            base=gui.trial
            assert status()["authority_generation"]==0 and base.directory.parent==home
            old,old_pin=identity(visible,"old-synthetic-request")
            new,new_pin=identity(visible,"replacement-synthetic-request")
            dialogs.pem=old
            tap("choose")
            tap("review","尚未签发")
            assert gui.review.request_pin==old_pin and old_pin in text(gui.preview)
            assert gui.entries["request_pin"].get()==gui.entries["server_pin"].get()==""
            assert status()["phone"]=="pending"
            put(request_pin="a"*64,server_pin=base.server_ca)
            tap("approve","未签发")
            assert status()["authority_generation"]==0
            put(request_pin=old_pin,server_pin=base.server_ca)
            dialogs.allow=False
            tap("approve")
            assert status()["authority_generation"]==0
            dialogs.allow=True
            tap("approve","尚未导出")
            active=status()
            assert active["phone"]=="active" and active["authority_generation"]==1
            assert old_pin in text(gui.preview) and base.server_ca in text(gui.preview)
            out_a,out_retry=visible/"public-old.json",visible/"public-old-recovered.json"
            dialogs.save=out_a
            tap("export","不会自动连接")
            dialogs.save=out_retry
            tap("export","不会自动连接")
            assert out_a.read_bytes()==out_retry.read_bytes()
            before=out_retry.read_bytes()
            assert old_pin in text(gui.preview) and sha256(before).hexdigest() in text(gui.preview)
            tap("export","不覆盖")
            assert out_retry.read_bytes()==before
            cached=next((base.directory/"public-replies").glob("*.json"))
            fixture=cached.read_bytes()
            cached.write_bytes(fixture+b"\n")
            dialogs.save=visible/"never-corrupt.json"
            tap("export","缓存已变化")
            assert not dialogs.save.exists()
            cached.write_bytes(fixture)

            # Re-select the same workspace; a previously active egress remains checked.
            dialogs.choice=base.directory
            tap("open","已离线核对")
            assert gui.trial==base and status()==active
            put(revoke_pin="b"*64)
            tap("revoke","未挂失")
            assert status()==active
            put(revoke_pin=active["phone_certificate_sha256"])
            dialogs.allow=False
            tap("revoke")
            assert status()==active
            dialogs.allow=True
            tap("revoke","旧回包不能重取")
            assert status()["phone"]=="revoked" and status()["authority_generation"]==2
            try:
                backend.export(base,visible/"never-old.json")
            except Refused:
                pass
            else:
                raise AssertionError("Revoked public response was made available")
            assert not (visible/"never-old.json").exists() and str(gui.buttons["export"].cget("state"))=="disabled"
            dialogs.pem=new
            tap("choose")
            put(replacement="10.77.80.3")
            tap("review","不能与桌面或服务地址相同")
            assert gui.review is None
            put(replacement="10.77.80.5")
            tap("review","尚未签发")
            assert gui.review.generation==2 and gui.review.request_pin==new_pin
            put(replacement="10.77.80.6")
            assert gui.review is None and str(gui.buttons["approve"].cget("state"))=="disabled"
            put(replacement="10.77.80.5")
            tap("review","尚未签发")
            put(request_pin=new_pin,server_pin=base.server_ca)
            tap("approve","尚未导出")
            after=status()
            assert (after["phone"],after["authority_generation"],after["phone_ip"])==("active",3,"10.77.80.5")
            dialogs.save=visible/"public-new.json"
            tap("export","不会自动连接")
            newdoc=json.loads(dialogs.save.read_bytes())
            assert newdoc["request_sha256"]==new_pin and b"PRIVATE KEY" not in dialogs.save.read_bytes()
            assert json.loads(newdoc["endpoint_profile"])==json.loads(json.loads(out_a.read_bytes())["endpoint_profile"])
            assert sum("批准手机" in title for title,_ in dialogs.prompts)==3
            assert sum("挂失现役手机" in title for title,_ in dialogs.prompts)==2
            print("Packaged Windows real Tk widgets: isolated trial, cancel/wrong pins, explicit approval, identical "
                  "public re-export, wrong-role refusal, retire/replacement, stale review refused; no server started.",flush=True)
        finally:
            gui.close()


if __name__=="__main__":
    main()


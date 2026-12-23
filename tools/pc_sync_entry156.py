"""Explicit owner's paired-PC launcher; no discovery, automatic model pull, public bind or provider."""
import argparse
from contextlib import closing
import getpass
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from threading import Event,Thread
import time
import zipfile

REPO=Path(__file__).resolve().parents[1]
SHA="1aa4dd21f2be66954c2ff55e8fc4c50633e7d16590c49d056861d52aac7e1344"
PRODUCTS={"149":(SHA,"slot",False),"162":("031ac0b65ca8a585ab82faf8c520c0750e5c7c68d8859a5b0e1635ce0be2d83c","slot162-r2",True)}  # Explicitly frozen releases only; no auto-upgrade.


def need(condition,code):
    if not condition:raise ValueError(code)


def regular(path):
    need(path.is_file() and not path.is_symlink() and path.resolve()==path,"missing_local_pair_file")
    return path


def production_root():
    need(os.name=="nt","windows_only")
    root=(Path(os.environ["LOCALAPPDATA"])/"Amadeus-PC-Production149").resolve()
    need(root.is_dir(),"production_pair_not_prepared")
    return root


_PASSWORD_FILE="pc-password.dpapi"
_PASSWORD_PURPOSE=b"Amadeus-Independent-PC-Password-v1\0"


def _valid_password(password):
    need(type(password) is str and 16<=len(password)<=256 and password.strip() and password.isprintable(),"local_pc_password_required")
    return password


def _load_password(root):
    target=root/_PASSWORD_FILE
    if not target.exists() and not target.is_symlink():return None
    from amadeus.web_pc_bridge import _dpapi_unprotect
    try:
        need(0<regular(target).stat().st_size<=16384,"invalid_password_file")
        raw=_dpapi_unprotect(target.read_bytes())
        need(raw.startswith(_PASSWORD_PURPOSE),"wrong_password_purpose")
        return _valid_password(raw[len(_PASSWORD_PURPOSE):].decode("utf-8"))
    except (OSError,ValueError):
        raise ValueError("saved_password_unavailable_use_reconfigure") from None


def _save_password(root,password):
    from amadeus.web_pc_bridge import _dpapi_protect
    raw=_PASSWORD_PURPOSE+_valid_password(password).encode("utf-8")
    target=root/_PASSWORD_FILE
    if target.exists() or target.is_symlink():regular(target)
    cipher=_dpapi_protect(raw)
    fd,tmp=tempfile.mkstemp(prefix=".pc-password-",suffix=".tmp",dir=root)
    try:
        with os.fdopen(fd,"wb") as fp:
            fp.write(cipher);fp.flush();os.fsync(fp.fileno())
        os.replace(tmp,target)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)


def _clear_password(root):
    target=root/_PASSWORD_FILE
    if target.exists() or target.is_symlink():
        regular(target).unlink();return True
    return False


def _resolve_password(root,args,secret_fn=None):
    if not (args.reconfigure or args.no_saved):
        saved=_load_password(root)
        if saved is not None:return saved,False
    password=_valid_password((secret_fn or getpass.getpass)("请输入独立电脑入口的口令（至少16位）："))
    return password,not args.no_saved


def configuration(product_override=None):
    root=production_root()
    config=json.loads(regular(root/"pc-config.json").read_text(encoding="utf-8"))
    required={"host","sshUser","peerPort","browserPort","cloudPin","model"}
    need(type(config) is dict and set(config) in (required,required|{"product"}),"invalid_config")
    product=product_override or config.get("product","149")
    need(type(product) is str and product in PRODUCTS,"unreviewed_product")
    digest,slotname,shared=PRODUCTS[product]
    need(str(ipaddress.IPv4Address(config["host"]))==config["host"] and ipaddress.IPv4Address(config["host"]).is_global,"explicit_server_ipv4")
    need(config["sshUser"]=="amadeus-sync149" and config["peerPort"]==19855 and config["browserPort"]==8786,"unexpected_scope")
    need(type(config["cloudPin"]) is str and re.fullmatch(r"[a-f0-9]{64}",config["cloudPin"]),"invalid_cloud_pin")
    need(type(config["model"]) is str and re.fullmatch(r"[A-Za-z0-9_.:/-]{1,128}",config["model"]),"invalid_model")
    slot=root/slotname
    bundle=REPO/("build/product"+product)/digest[:16]/("Amadeus-Product"+product+"-Code.zip")
    need(hashlib.sha256(regular(bundle).read_bytes()).hexdigest()==digest,"frozen_archive_changed")
    with zipfile.ZipFile(bundle) as z:
        for n in z.namelist():
            need(regular(slot/n).read_bytes()==z.read(n),"installed_slot_changed")
    ssh=root/"ssh";node=root/"node-tls";browser=root/"browser-tls"
    for p in (ssh/"sync_ed25519",ssh/"known_hosts",node/"ca.pem",node/"pc.pem",node/"pc.key",browser/"server-ca.pem",browser/"server.pem",browser/"server.key"):
        regular(p)
    sys.path.insert(0,str(slot))
    from amadeus import web_live_replication as replica,web_private_tls as tls
    need(Path(replica.__file__).resolve().is_relative_to(slot),"wrong_runtime_slot")
    node_tls={"ca":node/"ca.pem","cert":node/"pc.pem","key":node/"pc.key","peer_sha256":config["cloudPin"]}
    tls._credentials(**node_tls,server=False)
    cmd=["ssh","-F","none","-o","BatchMode=yes","-o","StrictHostKeyChecking=yes","-o","UpdateHostKeys=no","-o","IdentitiesOnly=yes","-o","UserKnownHostsFile="+str(ssh/"known_hosts"),"-i",str(ssh/"sync_ed25519"),"-o","ExitOnForwardFailure=yes","-o","ConnectTimeout=8","-o","ServerAliveInterval=10","-o","ServerAliveCountMax=3","-T","-N","-L",f"127.0.0.1:{config['peerPort']}:127.0.0.1:{config['peerPort']}",config["sshUser"]+"@"+config["host"]]
    return root,config,replica,node_tls,cmd,product,shared


class _WindowsOwnedJob:
    """Kill only the owned SSH child if the launcher is closed abruptly."""
    def __init__(self):
        import ctypes
        from ctypes import wintypes
        class Basic(ctypes.Structure):
            _fields_=[("PerProcessUserTimeLimit",ctypes.c_int64),("PerJobUserTimeLimit",ctypes.c_int64),
                      ("LimitFlags",wintypes.DWORD),("MinimumWorkingSetSize",ctypes.c_size_t),
                      ("MaximumWorkingSetSize",ctypes.c_size_t),("ActiveProcessLimit",wintypes.DWORD),
                      ("Affinity",ctypes.c_size_t),("PriorityClass",wintypes.DWORD),("SchedulingClass",wintypes.DWORD)]
        class Io(ctypes.Structure):
            _fields_=[(n,ctypes.c_uint64) for n in ("ReadOperationCount","WriteOperationCount","OtherOperationCount","ReadTransferCount","WriteTransferCount","OtherTransferCount")]
        class Extended(ctypes.Structure):
            _fields_=[("BasicLimitInformation",Basic),("IoInfo",Io),("ProcessMemoryLimit",ctypes.c_size_t),
                      ("JobMemoryLimit",ctypes.c_size_t),("PeakProcessMemoryUsed",ctypes.c_size_t),("PeakJobMemoryUsed",ctypes.c_size_t)]
        k=ctypes.WinDLL("kernel32",use_last_error=True);k.CreateJobObjectW.argtypes=[wintypes.LPVOID,wintypes.LPCWSTR];k.CreateJobObjectW.restype=wintypes.HANDLE
        k.SetInformationJobObject.argtypes=[wintypes.HANDLE,ctypes.c_int,wintypes.LPVOID,wintypes.DWORD];k.SetInformationJobObject.restype=wintypes.BOOL
        k.AssignProcessToJobObject.argtypes=[wintypes.HANDLE,wintypes.HANDLE];k.AssignProcessToJobObject.restype=wintypes.BOOL
        k.CloseHandle.argtypes=[wintypes.HANDLE];k.CloseHandle.restype=wintypes.BOOL
        h=k.CreateJobObjectW(None,None)
        if not h:raise OSError(ctypes.get_last_error(),"owned_job_create")
        self.k,self.h,self.ctypes,self.HANDLE=k,h,ctypes,wintypes.HANDLE
        info=Extended();info.BasicLimitInformation.LimitFlags=0x2000 # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not k.SetInformationJobObject(h,9,ctypes.byref(info),ctypes.sizeof(info)):
            error=ctypes.get_last_error();self.close();raise OSError(error,"owned_job_limits")
    def attach(self,p):
        if not self.k.AssignProcessToJobObject(self.h,self.HANDLE(int(p._handle))):raise OSError(self.ctypes.get_last_error(),"owned_job_attach")
    def close(self):
        if self.h:self.k.CloseHandle(self.h);self.h=None


class Tunnel:
    """Only owns its own SSH process. Bounded backoff, no persistent background task."""
    def __init__(self,cmd):
        self.cmd=cmd;self.done=Event();self.worker=None
    def __enter__(self):
        self.worker=Thread(target=self._loop,daemon=True,name="amadeus-sync-tunnel");self.worker.start();return self
    def __exit__(self,*exc):
        self.done.set();self.worker.join(10);need(not self.worker.is_alive(),"tube_shutdown_timeout")
    def _loop(self):
        delay=1
        while not self.done.is_set():
            p=None;job=None;started=time.monotonic()
            try:
                job=_WindowsOwnedJob()
                p=subprocess.Popen(self.cmd,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
                job.attach(p)
                while p.poll() is None and not self.done.wait(.5):pass
            except OSError:pass
            finally:
                if p is not None and p.poll() is None:
                    p.terminate()
                    try:p.wait(3)
                    except subprocess.TimeoutExpired:p.kill();p.wait(3)
                if job is not None:job.close()
            if time.monotonic()-started>15:delay=1
            if self.done.wait(delay):break
            delay=min(delay*2,30)


def main():
    p=argparse.ArgumentParser(description="Amadeus 日用电脑副本：仅回环浏览器和单向 SSH 转发，云离线仍可独立使用。")
    p.add_argument("--check",action="store_true");p.add_argument("--sync-check",action="store_true")
    p.add_argument("--product",choices=tuple(PRODUCTS),help="显式选择已验代码槽；不写入实际配置")
    p.add_argument("--legacy-ui",action="store_true",help="在新槽保留原工程界面作为对照")
    p.add_argument("--voice",choices=("F1","F2","F3","F4","F5","off"),default="F1");p.add_argument("--local-asr",action="store_true")
    saved=p.add_mutually_exclusive_group()
    saved.add_argument("--reconfigure",action="store_true",help="重新输入并保存本机独立口令")
    saved.add_argument("--no-saved",action="store_true",help="本次忽略已保存的本机独立口令，不写入")
    saved.add_argument("--clear-saved",action="store_true",help="只清除已保存的本机独立口令并退出")
    args=p.parse_args()
    try:
        if args.clear_saved:
            _clear_password(production_root())
            print("已清除本机保存的独立口令；下次启动需重新输入。",flush=True);return
        root,cfg,replica,tls,cmd,product,shared=configuration(args.product)
        if args.check:print("#"+product+" 固定槽与专用身份检查通过。",flush=True);return
        if args.sync_check:
            with Tunnel(cmd),replica._pc_pair(root/"state",cfg["peerPort"],tls) as pair:
                until=time.monotonic()+35
                while time.monotonic()<until:
                    try:
                        status=pair.sync_once()
                        if status["status"]=="synced":
                            print(json.dumps({"status":"synced","received":pair.store.received(),"local_head":pair.store.head(),"pending":status["pending"]}));return
                    except (OSError,ValueError,RuntimeError):pass
                    time.sleep(.5)
                raise ValueError("sync_unavailable")
        password,save_password=_resolve_password(root,args)
        if not save_password and not args.no_saved:
            print("已读取本机加密口令（--reconfigure 修改，--clear-saved 清除）。",flush=True)
        browser=root/"browser-tls";voices=() if args.voice=="off" else (args.voice,)
        ui={"frontend":"legacy" if args.legacy_ui else "shared"} if shared else {}
        with Tunnel(cmd),replica.open_pc(root/"state",password,browser/"server.pem",browser/"server.key",port=cfg["browserPort"],peer_port=cfg["peerPort"],tls=tls,ollama_models=(cfg["model"],),tts_voices=voices,local_asr=args.local_asr,resource_root=REPO if voices or args.local_asr else None,**ui) as server:
            if save_password:
                _save_password(root,password)
                print("已使用 Windows DPAPI 当前用户加密保存独立口令。",flush=True)
            print("Amadeus 本机日用入口："+server.origin+"/",flush=True)
            print("独立库已启用；网络不可用时可继续本机操作。仅显示已加载的 Ollama 模型。Ctrl+C 停止。",flush=True)
            try:server.serve_forever()
            except KeyboardInterrupt:pass
    except (OSError,ValueError,RuntimeError) as e:
        code=e.args[0] if isinstance(e,ValueError) and e.args and isinstance(e.args[0],str) and e.args[0].isidentifier() else type(e).__name__
        p.exit(2,"未启动或未完成："+code+"。请保留当前状态目录，不要重建已有配对。\n")

if __name__=="__main__":main()

#!/usr/bin/env python3
"""Linux local supervisor for the approved synthetic P9 pilot; no system service."""
import argparse
from contextlib import contextmanager
import ctypes as c
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import select
import signal
import stat
import subprocess
import sys
from time import monotonic, sleep
from uuid import uuid4

PKG = Path(__file__).absolute().parent
BUNDLE = "Amadeus-P9-Pilot.pyz"
FILES = {"pilotctl.py", BUNDLE, "README.md"}
APPROVED = "ab4652671f3d4d738961b7753cfcc80b1c855ae07d9d293b110658ae8e91008a"
KIND = "p9-pilot-ops-linux"
MARKER = ".p9-pilot-ops.json"
LOCK = ".pilot-owner.lock"
FIFO = "pilot-stop.fifo"
READY = "pilot-ready.json"
READY_TEMP = ".pilot-ready-stage.json"
LOG = "service.jsonl"
DIRECTORIES = {"server", "state", "backups", "inspection"}
SAFE_FS = {"ext4", "ext3", "xfs", "btrfs", "tmpfs", "overlay", "zfs"}
IDENT = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
HEX = re.compile(r"[a-f0-9]{64}")
EVENTS = {"start", "stop", "failed-start", "child-exit"}
MODE = "p9-synthetic-tls-loopback"


class Refused(RuntimeError):
    pass


def safe_environment():
    removed = {"SSLKEYLOGFILE","PYTHONPATH","PYTHONHOME","PYTHONSTARTUP",
               "HTTP_PROXY","HTTPS_PROXY","ALL_PROXY","NO_PROXY"}
    return {k:v for k,v in os.environ.items() if k.upper() not in removed}


def plain(path, *types, own=False, private=False):
    result = path.lstat()
    if not any(check(result.st_mode) for check in types):
        raise Refused("文件或目录类型不符合隔离要求，不接受链接。")
    if own and result.st_uid != os.geteuid():
        raise Refused("仅允许当前普通用户拥有的运行文件。")
    if private and result.st_mode & 0o077:
        raise Refused("试点工作区必须由本账号私有（0700）。")
    if stat.S_ISREG(result.st_mode) and result.st_nlink != 1:
        raise Refused("不接受额外链接的试点文件。")
    return result


def safe_parent(path):
    for ancestor in reversed(path.parents):
        plain(ancestor, stat.S_ISDIR)


def bounded_json(raw, maximum):
    def unique(pairs):
        result={}
        for key,value in pairs:
            if key in result:
                raise ValueError("duplicate")
            result[key]=value
        return result
    if not 0<len(raw)<=maximum:
        raise Refused("记录大小无效。")
    try:
        output=json.loads(raw.decode("utf-8"),object_pairs_hook=unique)
    except (UnicodeError,ValueError,RecursionError):
        raise Refused("记录格式无效。") from None
    if type(output) is not dict:
        raise Refused("记录须为对象。")
    return output


def read_json(path, size, *, own=False):
    plain(path,stat.S_ISREG,own=own)
    with path.open("rb") as stream:
        return bounded_json(stream.read(size+1),size)


def digest(path):
    data=plain(path,stat.S_ISREG)
    if not 0<data.st_size<=1024*1024:
        raise Refused("文件超过试点交付上限。")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream,"sha256").hexdigest()


def verify_package():
    safe_parent(PKG)
    plain(PKG,stat.S_ISDIR,own=True)
    meta=read_json(PKG/"manifest.json",8192)
    entries=meta.get("files")
    if (set(meta)!={"schema","kind","files"} or type(meta["schema"]) is not int
            or meta["schema"]!=1 or meta["kind"]!=KIND
            or type(entries) is not dict or set(entries)!=FILES or entries[BUNDLE]!=APPROVED):
        raise Refused("没有与 #54 对齐的完整运维包；不会启动。")
    for name,expected in entries.items():
        if not isinstance(expected,str) or not HEX.fullmatch(expected) or digest(PKG/name)!=expected:
            raise Refused("运维包的一项身份不匹配；不会运行。")


def mounted_filesystem(path):
    mount=None
    for row in Path("/proc/self/mountinfo").read_text(encoding="utf-8").splitlines():
        first,_,rest=row.partition(" - ")
        parts, detail=first.split(),rest.split()
        if len(parts)<5 or not detail:
            continue
        decoded=re.sub(r"\\([0-7]{3})",lambda m:chr(int(m.group(1),8)),parts[4])
        point=Path(decoded)
        if path.is_relative_to(point) and (mount is None or len(point.parts)>=mount[0]):
            mount=(len(point.parts),detail[0])
    return mount[1] if mount else None


def root_path(raw):
    path=Path(raw)
    if not path.is_absolute() or ".." in path.parts or path==Path("/") or len(path.parts)<3:
        raise Refused("必须指定独立的 Linux 本机绝对工作区。")
    safe_parent(path)
    if mounted_filesystem(path.parent) not in SAFE_FS:
        raise Refused("工作状态必须在 Linux 原生文件系统，不可放 /mnt 挂载或共享盘。")
    if path.exists() or path.is_symlink():
        plain(path,stat.S_ISDIR,own=True,private=True)
        if mounted_filesystem(path) not in SAFE_FS:
            raise Refused("现有工作区不在受支持的本机文件系统。")
    return path


def inspect(root):
    plain(root,stat.S_ISDIR,own=True,private=True)
    names={path.name for path in root.iterdir()}
    necessary=DIRECTORIES|{MARKER}
    if not necessary<=names<=necessary|{LOCK,FIFO,READY,READY_TEMP,LOG}:
        raise Refused("该目录没有完整试点标记或含其它文件。")
    for name in DIRECTORIES:
        plain(root/name,stat.S_ISDIR,own=True,private=True)
    for name in (LOCK,LOG,MARKER,READY,READY_TEMP):
        if name in names:
            plain(root/name,stat.S_ISREG,own=True,private=True)
    if FIFO in names:
        plain(root/FIFO,stat.S_ISFIFO,own=True,private=True)
    marker=read_json(root/MARKER,512,own=True)
    if marker!={"schema":1,"kind":KIND,"pilot":APPROVED}:
        raise Refused("工作区不属于当前候选版。")


def bundle_args(*args):
    return [sys.executable,"-I","-B","-X","utf8",str(PKG/BUNDLE),*map(str,args)]


def bundle(root,*args):
    completed=subprocess.run(bundle_args(*args),cwd=root,env=safe_environment(),
                             stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,timeout=12)
    value=bounded_json(completed.stdout,4096)
    if completed.returncode or value.get("production_ready") is not False:
        raise Refused("试点工件拒绝操作；核对合成配置、工作区使用情况或快照代次。")
    return value


def initialize(root):
    try:
        root.mkdir(mode=0o700)
    except FileExistsError:
        pass
    plain(root,stat.S_ISDIR,own=True,private=True)
    if any(root.iterdir()):
        raise Refused("init 仅接受全新空目录，不会接管已有档案。")
    for name in ("server","backups","inspection"):
        (root/name).mkdir(mode=0o700)
    bundle(root,"init","--state",root/"state")
    with (root/MARKER).open("x",encoding="utf-8") as stream:
        json.dump({"schema":1,"kind":KIND,"pilot":APPROVED},stream)


@contextmanager
def lease(root, *, supervisor=False):
    descriptor=os.open(root/LOCK,os.O_NOFOLLOW|os.O_CLOEXEC|os.O_CREAT|os.O_RDWR,0o600)
    try:
        info=os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode) or info.st_uid!=os.geteuid() or info.st_nlink!=1 or info.st_mode&0o077:
            raise Refused("试点锁文件属性异常。")
        try:
            fcntl.flock(descriptor,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            yield None
        else:
            os.ftruncate(descriptor,0)
            if not supervisor:
                os.write(descriptor,b"offline-operation")
            yield descriptor
    finally:
        os.close(descriptor)


def check(root):
    return bundle(root,"preflight","--config",root/"server"/"pilot.json","--state",root/"state")


def event(root,event_name):
    if event_name not in EVENTS:
        raise ValueError("event")
    log=root/LOG
    if log.exists():
        if plain(log,stat.S_ISREG,own=True,private=True).st_size>=32768:
            return
    fd=os.open(log,os.O_WRONLY|os.O_CREAT|os.O_APPEND|os.O_NOFOLLOW|os.O_CLOEXEC,0o600)
    with os.fdopen(fd,"a",encoding="ascii") as record:
        record.write(json.dumps({"event":event_name},separators=(",",":"))+"\n")


def one_line(reader, timeout):
    if not select.select([reader],[],[],timeout)[0]:
        raise Refused("试点没有在时限内回报就绪。")
    return bounded_json(reader.readline(1025),1024)


def payload(running, **extra):
    return {"ok":True,"running":running,"port":None,"production_ready":False,**extra}


def emit(data):
    print(json.dumps(data,ensure_ascii=True,separators=(",",":")),flush=True)


def read_active(root):
    with lease(root) as acquired:
        if acquired is not None:
            return None
    plain(root/FIFO,stat.S_ISFIFO,own=True,private=True)
    ready=read_json(root/READY,512,own=True)
    nonce=ready.get("lease")
    port=ready.get("port")
    if (set(ready)!={"lease","port"} or not isinstance(nonce,str)
            or not re.fullmatch("[0-9a-f]{32}",nonce)
            or type(port) is not int or not 1024<=port<65536):
        raise Refused("监督状态还不可核验。")
    plain(root/LOCK,stat.S_ISREG,own=True,private=True)
    with (root/LOCK).open("rb") as marker:
        if marker.read(50)!=nonce.encode("ascii"):
            raise Refused("运行代次已切换或正在启动。")
    return ready


def cleanup_control(root):
    for name, check in ((FIFO,stat.S_ISFIFO),(READY,stat.S_ISREG),(READY_TEMP,stat.S_ISREG)):
        path=root/name
        try:
            plain(path,check,own=True,private=True)
        except FileNotFoundError:
            continue
        path.unlink()


def owned_stop(process, seconds=4):
    if process.poll() is None:
        process.terminate()
    try:
        process.wait(timeout=seconds)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=3)


def supervise(root):
    stopping=False
    def request_stop(_sig,_frame):
        nonlocal stopping
        stopping=True

    signal.signal(signal.SIGTERM,request_stop)
    signal.signal(signal.SIGINT,request_stop)
    with lease(root,supervisor=True) as owner:
        if owner is None:
            raise Refused("同一工作区已有控制进程。")
        check(root)
        # An exclusive lease authorizes cleaning only own ephemeral IPC.
        cleanup_control(root)
        child=None
        control=None
        nonce=uuid4().hex
        try:
            os.mkfifo(root/FIFO,0o600)
            control=os.open(root/FIFO,os.O_RDWR|os.O_CLOEXEC|os.O_NONBLOCK|os.O_NOFOLLOW)
            if stopping:
                return
            child=subprocess.Popen([sys.executable,"-I","-B",str(PKG/"pilotctl.py"),
                                    "--workspace",str(root),"_backend","--parent",str(os.getpid())],
                                   cwd=root,env=safe_environment(),stdin=subprocess.DEVNULL,
                                   stdout=subprocess.PIPE,stderr=subprocess.DEVNULL)
            ready=one_line(child.stdout,8)
            port=ready.get("port")
            if (ready.get("ready")!="loopback-tls-pilot" or ready.get("host")!="127.0.0.1"
                    or ready.get("mode")!=MODE or ready.get("production_ready") is not False
                    or type(port) is not int or not 1024<=port<65536 or child.poll() is not None):
                raise Refused("工件没有回报有效回环端点。")
            os.write(owner,nonce.encode("ascii"))
            with (root/READY_TEMP).open("x",encoding="ascii") as output:
                json.dump({"lease":nonce,"port":port},output)
            (root/READY_TEMP).replace(root/READY)
            emit(payload(True,host="127.0.0.1",port=port))
            event(root,"start")
            while not stopping and child.poll() is None:
                if select.select([control],[],[],.18)[0]:
                    # Bytes originate only in a 0600 FIFO in a 0700 workspace.
                    # A tiny atomic record pins the stop to this lease instance.
                    if nonce.encode("ascii") in os.read(control,4096).splitlines():
                        stopping=True
            event(root,"stop" if stopping else "child-exit")
        except (Refused,OSError,subprocess.SubprocessError):
            event(root,"failed-start")
            raise
        finally:
            if child is not None:
                try:
                    owned_stop(child)
                finally:
                    child.stdout.close()
            if control is not None:
                os.close(control)
            cleanup_control(root)


def backend(root,parent):
    # Kernel-owned lifecycle: a supervisor crash must not leave a listener.
    # Install the signal before exec and close the race if the parent already died.
    if parent<=1 or os.getppid()!=parent:
        raise Refused("后端只能由本轮监督进程启动。")
    kernel=c.CDLL(None,use_errno=True)
    kernel.prctl.argtypes=(c.c_int,c.c_ulong,c.c_ulong,c.c_ulong,c.c_ulong)
    kernel.prctl.restype=c.c_int
    if kernel.prctl(1,signal.SIGTERM,0,0,0)!=0 or os.getppid()!=parent:  # PR_SET_PDEATHSIG
        raise Refused("无法绑定后端进程的生命周期。")
    args=bundle_args("serve","--config",root/"server"/"pilot.json","--state",root/"state")
    os.execve(args[0],args,safe_environment())


def start(root):
    process=subprocess.Popen([sys.executable,"-I","-B",str(PKG/"pilotctl.py"),
                              "--workspace",str(root),"_supervise"],
                             cwd=root,env=safe_environment(),stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL,start_new_session=True)
    try:
        answer=one_line(process.stdout,24)
        if not answer.get("ok") or not answer.get("running"):
            raise Refused("不能启动该工作区，先运行 preflight；已运行时用 status。")
        return answer
    except BaseException:
        owned_stop(process,seconds=14)
        raise
    finally:
        process.stdout.close()


def status(root):
    current=read_active(root)
    if current is None:
        return payload(False)
    return payload(True,host="127.0.0.1",port=current["port"])


def stop(root):
    current=read_active(root)
    if current is None:
        return payload(False)
    fd=os.open(root/FIFO,os.O_WRONLY|os.O_CLOEXEC|os.O_NONBLOCK|os.O_NOFOLLOW)
    try:
        info=os.fstat(fd)
        if not stat.S_ISFIFO(info.st_mode) or info.st_uid!=os.geteuid() or info.st_mode&0o077:
            raise Refused("控制管道不是本工作区的私有文件。")
        os.write(fd,current["lease"].encode("ascii")+b"\n")
    finally:
        os.close(fd)
    end=monotonic()+10
    while monotonic()<end:
        with lease(root) as acquired:
            if acquired is not None:
                return payload(False)
        sleep(.08)
    raise Refused("停止尚未完成，不终止未知进程。")


def logs(root):
    path=root/LOG
    if not path.exists():
        return []
    plain(path,stat.S_ISREG,own=True,private=True)
    with path.open("rb") as stream:
        data=stream.read(33281)
    if len(data)>33280:
        raise Refused("日志超出边界，不读取源内容。")
    output=[]
    for line in data.splitlines()[-20:]:
        item=bounded_json(line,256)
        if set(item)!={"event"} or item["event"] not in EVENTS:
            raise Refused("未知日志内容，不回显数据。")
        output.append(item)
    return output


def safe_name(value):
    if not IDENT.fullmatch(value):
        raise Refused("快照及检查副本只接受短小写名称。")
    return value


def main(argv=None):
    parser=argparse.ArgumentParser(description="仅本机 Linux 普通用户的 P9 合成试点运维。")
    parser.add_argument("--workspace",required=True,type=Path)
    sub=parser.add_subparsers(dest="action",required=True)
    for name in ("init","preflight","start","status","logs","stop","_supervise"):
        sub.add_parser(name)
    internal=sub.add_parser("_backend",help=argparse.SUPPRESS)
    internal.add_argument("--parent",type=int,required=True)
    for name in ("backup","verify-backup","rebuild"):
        command=sub.add_parser(name)
        command.add_argument("name")
        if name=="rebuild":
            command.add_argument("inspection")
    args=parser.parse_args(argv)
    try:
        if sys.platform!="linux" or os.geteuid()==0 or sys.version_info<(3,13):
            raise Refused("请用 Linux 普通用户和 Python 3.13+；不运行系统服务。")
        os.umask(0o077)
        verify_package()
        root=root_path(args.workspace)
        if args.action=="init":
            initialize(root)
        inspect(root)
        if args.action=="_backend":
            backend(root,args.parent)
            return 0
        if args.action=="_supervise":
            supervise(root)
            return 0
        if args.action=="start":
            emit(start(root))
        elif args.action=="status":
            emit(status(root))
        elif args.action=="stop":
            emit(stop(root))
        elif args.action=="logs":
            emit({"ok":True,"events":logs(root),"production_ready":False})
        elif args.action in ("preflight","backup","verify-backup","rebuild"):
            with lease(root) as acquired:
                if acquired is None:
                    raise Refused("工作区正在运行；先停服务，再预检状态或做备份复建。")
                if args.action=="preflight":
                    result=check(root)
                elif args.action=="backup":
                    result=bundle(root,"backup","--state",root/"state","--output",root/"backups"/safe_name(args.name))
                elif args.action=="verify-backup":
                    result=bundle(root,"verify-backup","--state",root/"state","--backup",root/"backups"/safe_name(args.name))
                else:
                    result=bundle(root,"rebuild","--state",root/"state","--backup",root/"backups"/safe_name(args.name),
                                  "--output",root/"inspection"/safe_name(args.inspection))
                emit(payload(False,result=result))
        else:
            emit(payload(False,initialized=True))
        return 0
    except Refused as error:
        emit({"ok":False,"error":str(error),"production_ready":False})
    except (ValueError,OSError,subprocess.SubprocessError):
        emit({"ok":False,"error":"本机试点状态不明或路径无效；未开放网络端。","production_ready":False})
    return 3


if __name__=="__main__":
    raise SystemExit(main())


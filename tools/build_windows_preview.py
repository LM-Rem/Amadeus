"""Build a deterministic, code-only preview package from the current checkout."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import stat
import sys
from tempfile import NamedTemporaryFile
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).absolute().parents[1]
sys.path.insert(0,str(ROOT))
from amadeus.windows_release_policy import ALLOWED, REQUIRED, valid_version

MAX_MEMBER = 2 * 1024 * 1024


def _plain(path, directory):
    st = path.lstat()
    if (stat.S_ISLNK(st.st_mode) or getattr(st,"st_file_attributes",0) & 0x400
            or not (stat.S_ISDIR(st.st_mode) if directory else stat.S_ISREG(st.st_mode))):
        raise ValueError("联接、符号链接或特殊文件不可进入发行包。")


def _walk(path, directory):
    for parent in reversed(path.parents):
        _plain(parent,True)
    _plain(path,directory)


def _read_member(path):
    if os.name == "nt":
        return _windows_read(path)
    _walk(path,False)
    with path.open("rb") as source:
        return source.read(MAX_MEMBER+1)


def _windows_read(path, limit=MAX_MEMBER):
    import ctypes
    import msvcrt
    from ctypes import wintypes as w

    kernel=ctypes.WinDLL("kernel32",use_last_error=True)
    def load(name, args, result):
        fn=getattr(kernel,name)
        fn.argtypes,fn.restype=args,result
        return fn
    drive=load("GetDriveTypeW",[w.LPCWSTR],w.UINT)
    create=load("CreateFileW",[w.LPCWSTR,w.DWORD,w.DWORD,w.LPVOID,w.DWORD,w.DWORD,w.HANDLE],w.HANDLE)
    info=load("GetFileInformationByHandleEx",[w.HANDLE,ctypes.c_int,w.LPVOID,w.DWORD],w.BOOL)
    final=load("GetFinalPathNameByHandleW",[w.HANDLE,w.LPWSTR,w.DWORD,w.DWORD],w.DWORD)
    close=load("CloseHandle",[w.HANDLE],w.BOOL)
    if drive(path.anchor)!=3:
        raise ValueError("只从本机固定盘读取发行材料。")
    handles=[]
    try:
        for node in (*reversed(path.parents),path):
            leaf=node==path
            h=create(str(node),0x80000000 if leaf else 0x80,1,None,3,
                     0x00200000 | (0 if leaf else 0x02000000),None)
            if h in (None,ctypes.c_void_p(-1).value):
                if ctypes.get_last_error() in (2,3):
                    raise FileNotFoundError(str(node))
                raise ValueError("无法安全锁定发行材料。")
            handles.append(h)
            tag=(w.DWORD*2)()
            actual=ctypes.create_unicode_buffer(32768)
            n=final(h,actual,len(actual),0)
            if (not n or n>=len(actual) or actual.value.casefold()!=("\\\\?\\"+str(node)).casefold()
                    or not info(h,9,tag,ctypes.sizeof(tag)) or tag[0] & (0x400|0x1000|0x40000|0x400000)
                    or bool(tag[0]&0x10)==leaf):
                raise ValueError("发行材料路径不是核对过的本机普通文件或目录。")
        fd=msvcrt.open_osfhandle(handles[-1],os.O_RDONLY|os.O_BINARY)
        handles.pop()
        with os.fdopen(fd,"rb") as source:
            return source.read(limit+1)
    finally:
        for h in reversed(handles):
            close(h)


def _zip_entry(z, name, raw):
    entry=ZipInfo(name,(1980,1,1,0,0,0))
    entry.compress_type=ZIP_DEFLATED
    entry.create_system=3
    entry.external_attr=0o100644 << 16
    z.writestr(entry,raw)


def build(root, version):
    if not valid_version(version):
        raise ValueError("版本须形如 0.1.0-preview.1。")
    root=Path(root).absolute()
    _walk(root,True)
    entries=[]
    if len(ALLOWED)!=len({n.casefold() for n in ALLOWED}):
        raise ValueError("白名单含大小写冲突。")
    for key in sorted(ALLOWED):
        path=root.joinpath(*key.split("/"))
        try:
            raw=_read_member(path)
        except FileNotFoundError:
            if key in REQUIRED:
                raise ValueError("缺少必需的发行材料："+key) from None
            continue
        if len(raw)>MAX_MEMBER:
            raise ValueError("发行材料超过限制："+key)
        entries.append((key,raw))
    manifest={"schema":1,"version":version,"files":[
        {"path":name,"size":len(raw),"sha256":sha256(raw).hexdigest()} for name,raw in entries]}
    directory=root/"build"
    directory.mkdir(exist_ok=True)
    _walk(directory,True)
    directory=directory/"windows-preview"
    directory.mkdir(exist_ok=True)
    _walk(directory,True)
    output=directory/f"Amadeus-{version}.zip"
    if output.exists() or output.is_symlink():
        raise FileExistsError("发行包已存在，未覆盖。请使用新版本号。")
    with NamedTemporaryFile(dir=directory,suffix=".partial",delete=False) as stream:
        temporary=Path(stream.name)
    try:
        with ZipFile(temporary,"w",compression=ZIP_DEFLATED) as z:
            _zip_entry(z,"manifest.json",(json.dumps(manifest,ensure_ascii=False,separators=(",",":"))+"\n").encode("utf-8"))
            for name,raw in entries:
                _zip_entry(z,name,raw)
        if os.name=="nt":
            temporary.rename(output)  # Windows rename fails if the target exists.
        else:
            os.link(temporary,output)
    finally:
        temporary.unlink(missing_ok=True)
    return output,manifest


def build_manager(root,version):
    """A separate, copyable manager for a PC without an existing checkout."""
    if not valid_version(version):
        raise ValueError("版本须形如 0.1.0-preview.1。")
    root=Path(root).absolute()
    _walk(root,True)
    directory=root/"build"
    directory.mkdir(exist_ok=True)
    _walk(directory,True)
    directory=directory/"windows-preview"
    directory.mkdir(exist_ok=True)
    _walk(directory,True)
    output=directory/f"Amadeus-Manager-{version}.pyz"
    entries={"__main__.py":b"from amadeus.windows_release import main\nraise SystemExit(main())\n"}
    for name in ("amadeus/__init__.py","amadeus/windows_release.py","amadeus/windows_release_policy.py"):
        raw=_read_member(root/name)
        if len(raw)>MAX_MEMBER:
            raise ValueError("管理器源文件超限。")
        entries[name]=raw
    with NamedTemporaryFile(dir=directory,suffix=".partial",delete=False) as stream:
        temporary=Path(stream.name)
    try:
        with ZipFile(temporary,"w",compression=ZIP_DEFLATED) as z:
            for name,raw in sorted(entries.items()):
                _zip_entry(z,name,raw)
        if os.name=="nt":
            temporary.rename(output)
        else:
            os.link(temporary,output)
    finally:
        temporary.unlink(missing_ok=True)
    return output


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version",required=True)
    parser.add_argument("--manager",action="store_true",help="build only the portable offline preview manager")
    args=parser.parse_args()
    try:
        if args.manager:
            print(build_manager(ROOT,args.version).relative_to(ROOT))
            return
        output,report=build(ROOT,args.version)
    except (OSError,ValueError) as exc:
        parser.exit(2,str(exc)+"\n")
    print(f"{output.relative_to(ROOT)} | {len(report['files'])} files")


if __name__=="__main__":
    main()


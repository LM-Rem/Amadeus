"""Verify and run locally built Windows previews; never upgrades the main data store."""
import argparse
from contextlib import closing, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
import sys
import time
from tempfile import NamedTemporaryFile, TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZIP_STORED, BadZipFile, ZipFile

from .windows_release_policy import REQUIRED, allowed_member, valid_version

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ROOT = (ROOT.parent/"installed-preview" if ROOT.suffix.casefold()==".pyz" else
                ROOT/"build/windows-preview/installed")
INDEX = "manifest.json"
MAX_INDEX = 256*1024
MAX_FILE = 16*1024*1024
MAX_TOTAL = 96*1024*1024
MAX_MEMBERS = 750
MARKER = ".amadeus-preview-root"
MARKER_BYTES = b"Amadeus local preview root v1\n"
MODEL_STORE_CONFIG = "model-store.local.json"
MAX_MODEL_STORE_CONFIG = 4096
_MODEL_STORE_CAPABILITY = b"MODEL_STORE_LAUNCH_API = 1"
_ASR_ROOT_CAPABILITY = b"ASR_ROOT_LAUNCH_API = 1"
HEX = re.compile(r"[0-9a-f]{64}")
REPARSE_POINT = getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0x400)


class ReleaseError(ValueError):
    pass


def _is_reparse(path):
    s=path.lstat()
    return stat.S_ISLNK(s.st_mode) or bool(getattr(s,"st_file_attributes",0)&REPARSE_POINT)


def _chain(path):
    for node in (path,*path.parents):
        if node.exists() or node.is_symlink():
            if _is_reparse(node):
                raise ReleaseError("不接受符号链接或目录联接。")


def _version(value):
    if not valid_version(value):
        raise ReleaseError("版本格式须为 0.1.0-preview.1。")
    return value


def _json(data):
    def unique(seq):
        result={}
        for k,v in seq:
            if k in result:
                raise ReleaseError("清单字段重复。")
            result[k]=v
        return result
    try:
        return json.loads(data.decode("utf-8"),object_pairs_hook=unique)
    except (UnicodeError, ValueError, RecursionError) as exc:
        raise ReleaseError("清单 JSON 无法读取。") from exc


def _manifest(raw):
    if len(raw)>MAX_INDEX:
        raise ReleaseError("清单过大。")
    parsed=_json(raw)
    if type(parsed) is not dict or set(parsed)!={"schema","version","files"} or type(parsed["schema"]) is not int or parsed["schema"]!=1:
        raise ReleaseError("不支持该清单。")
    version=_version(parsed["version"])
    if type(parsed["files"]) is not list or not 1<=len(parsed["files"])<=MAX_MEMBERS:
        raise ReleaseError("清单条目数超限。")
    rows, normalized={},set()
    size=0
    for row in parsed["files"]:
        if type(row) is not dict or set(row)!={"path","size","sha256"}:
            raise ReleaseError("清单条目格式错误。")
        member, length, digest=(row[k] for k in ("path","size","sha256"))
        if type(member) is not str or not allowed_member(member) or member.casefold() in normalized:
            raise ReleaseError("包包含未允许或重名文件。")
        if type(length) is not int or not 0<=length<=MAX_FILE or type(digest) is not str or not HEX.fullmatch(digest):
            raise ReleaseError("清单摘要或长度无效。")
        normalized.add(member.casefold())
        rows[member]=(length,digest)
        size+=length
    required=REQUIRED|{"amadeus/startup_check.py","amadeus/windows_release.py","amadeus/windows_release_policy.py"}
    if size>MAX_TOTAL or not required<=rows.keys():
        raise ReleaseError("包超出预算或缺少启动文件。")
    return version,rows


def _verify_file(source,length,digest, target=None):
    h,total=sha256(),0
    while data:=source.read(65536):
        total+=len(data)
        if total>length:
            raise ReleaseError("文件超出清单长度。")
        h.update(data)
        if target is not None:
            target.write(data)
    if total!=length or h.hexdigest()!=digest:
        raise ReleaseError("文件与清单摘要不符。")


def validate_bundle(bundle, destination=None):
    """Read the exact allowlist corpus. Optional destination is a fresh staging folder."""
    bundle=Path(bundle).absolute()
    _chain(bundle)
    if not bundle.is_file() or bundle.stat().st_size>MAX_TOTAL+MAX_INDEX:
        raise ReleaseError("发行 ZIP 不是普通文件或超出大小限制。")
    try:
        with ZipFile(bundle) as z:
            files={}
            seen=set()
            for info in z.infolist():
                name=info.filename
                mode=stat.S_IFMT((info.external_attr>>16)&0xffff)
                if (len(seen)>MAX_MEMBERS or name.casefold() in seen
                        or (name!=INDEX and not allowed_member(name))
                        or mode not in (0,stat.S_IFREG)
                        or info.compress_type not in (ZIP_STORED,ZIP_DEFLATED)
                        or info.file_size > (MAX_INDEX if name==INDEX else MAX_FILE)):
                    raise ReleaseError("包中含越界、未允许或重复文件。")
                seen.add(name.casefold())
                files[name]=info
            if INDEX not in files:
                raise ReleaseError("缺少清单。")
            with z.open(files.pop(INDEX)) as source:
                index=source.read(MAX_INDEX+1)
            version, rows=_manifest(index)
            if set(rows)!=set(files):
                raise ReleaseError("清单和实际文件列表不符。")
            for name,(length,digest) in rows.items():
                if files[name].file_size!=length:
                    raise ReleaseError("ZIP 文件长度不符。")
                with z.open(files[name]) as source:
                    if destination is None:
                        _verify_file(source,length,digest)
                    else:
                        path=destination/name
                        path.parent.mkdir(parents=True,exist_ok=True)
                        with path.open("xb") as target:
                            _verify_file(source,length,digest,target)
            if destination is not None:
                with (destination/INDEX).open("xb") as target:
                    target.write(index)
            return version
    except (BadZipFile,NotImplementedError,RuntimeError) as exc:
        raise ReleaseError("ZIP 无法读取；只接受本机构建的预览包。") from exc


def _verify_installed(install, version):
    _chain(install/INDEX)
    with (install/INDEX).open("rb") as source:
        declared,rows=_manifest(source.read(MAX_INDEX+1))
    if declared!=version:
        raise ReleaseError("已安装目录与清单版本不一致。")
    expected=set(rows)|{INDEX}
    actual=set()
    # Walk explicitly and check reparse before descending.
    def walk(folder):
        for item in folder.iterdir():
            if _is_reparse(item):
                raise ReleaseError("已安装版本含链接或目录联接。")
            if item.is_dir():
                part=item.relative_to(install).as_posix()+"/"
                if not any(name.startswith(part) for name in expected):
                    raise ReleaseError("已安装版本含非清单目录。")
                walk(item)
            else:
                name=item.relative_to(install).as_posix()
                if name not in expected:
                    raise ReleaseError("已安装版本含非清单文件。")
                actual.add(name)
    walk(install)
    if actual!=expected:
        raise ReleaseError("已安装版本缺少文件。")
    for name,(length,digest) in rows.items():
        path=install/name
        with path.open("rb") as source:
            _verify_file(source,length,digest)


def _root(root):
    location=Path(root).absolute()
    _chain(location)
    real_home=os.environ.get("LOCALAPPDATA")
    if real_home:
        main=(Path(real_home)/"Amadeus").absolute()
        if location==main or main in location.parents:
            raise ReleaseError("预览管理不接受原应用的数据目录。")
    return location


def _owned_root(root,create=False):
    marker=root/MARKER
    _chain(marker)
    if not marker.exists():
        if not create:
            raise ReleaseError("该目录不是此管理器创建的预览目录。")
        root.mkdir(parents=True,exist_ok=True)
        if any(root.iterdir()):
            raise ReleaseError("预览安装只能初始化新目录或空目录。")
        try:
            with marker.open("xb") as file:
                file.write(MARKER_BYTES)
        except FileExistsError:
            pass
    with marker.open("rb") as file:
        if file.read(len(MARKER_BYTES)+1)!=MARKER_BYTES:
            raise ReleaseError("预览根目录标记不匹配。")


@contextmanager
def _lock(root, create=False):
    _owned_root(root,create)
    hold=root/".release-lock.sqlite3"
    _chain(hold)
    with closing(sqlite3.connect(hold,timeout=1)) as connection:
        try:
            connection.execute("BEGIN IMMEDIATE")
        except sqlite3.Error as exc:
            raise ReleaseError("另一个预览管理操作正在进行。") from exc
        try:
            yield
        finally:
            connection.rollback()


# A Windows filter or ordinary open file may briefly deny the *directory*
# rename. Keep the budget below the existing manager lock timeout. Nothing
# else in extraction, verification, activation or cleanup is retried here.
_PUBLISH_DELAYS = (0.05, 0.10, 0.20, 0.40) if os.name == "nt" else ()


def _publish_stage(stage,dest):
    for attempt in range(len(_PUBLISH_DELAYS)+1):
        # Keep checking both chains under the original install lock. lstat
        # distinguishes a missing name from an inaccessible/occupied target.
        _chain(stage)
        _chain(dest)
        try:
            dest.lstat()
        except FileNotFoundError:
            pass
        else:
            raise ReleaseError("已安装该版本；不会覆盖。")
        try:
            stage.rename(dest)  # non-replacing on Windows; no copy fallback
            return
        except PermissionError as exc:
            if getattr(exc,"winerror",None)!=5 or attempt==len(_PUBLISH_DELAYS):
                raise
            time.sleep(_PUBLISH_DELAYS[attempt])


def install(root,bundle):
    root=_root(root)
    with _lock(root,create=True):
        versions=root/"versions"
        _chain(versions)
        versions.mkdir(exist_ok=True)
        # The only recursive cleanup is TemporaryDirectory of this known,
        # newly created stage under the verified versions directory.
        with TemporaryDirectory(prefix=".p11-stage-",dir=versions) as tmp:
            stage=Path(tmp)/"payload"
            stage.mkdir()
            version=validate_bundle(bundle,stage)
            dest=versions/version
            _publish_stage(stage,dest)
    return version


def activate(root,version):
    root=_root(root)
    version=_version(version)
    with _lock(root):
        _verify_installed(root/"versions"/version,version)
        marker=root/"active.json"
        _chain(marker)
        with NamedTemporaryFile(dir=root,prefix=".p11-active-",delete=False) as temporary:
            tmp=Path(temporary.name)
            temporary.write(json.dumps({"active":version},ensure_ascii=True).encode("ascii"))
            temporary.flush()
            os.fsync(temporary.fileno())
        try:
            os.replace(tmp,marker)
        finally:
            tmp.unlink(missing_ok=True)
    return version


def status(root):
    root=_root(root)
    if not root.exists():
        return {"active":None,"installed":[]}
    _owned_root(root)
    marker=root/"active.json"
    versions=root/"versions"
    _chain(marker)
    _chain(versions)
    active=None
    if marker.exists():
        with marker.open("rb") as source:
            data=_json(source.read(257))
        if type(data) is not dict or set(data)!={"active"}:
            raise ReleaseError("当前版本指针不规范。")
        active=_version(data["active"])
    names=[]
    if versions.exists():
        names=sorted(p.name for p in versions.iterdir()
                     if valid_version(p.name) and p.is_dir() and not _is_reparse(p))
    return {"active":active,"installed":names}


MODES = {
    "check":("amadeus.startup_check",),
    "smoke":("amadeus.windows_release","_smoke"),
    "mock":("amadeus.desktop",),
    "gemma":("amadeus.desktop","--local","--model","gemma4:12b-it-q4_K_M"),
}


def fixed_material_location(location):
    # Reject remote drives before any filesystem probing on the supplied path.
    if os.name != "nt" or len(location.drive) != 2 or location.drive[1] != ":":
        raise ReleaseError("素材必须在 Windows 本机固定磁盘。")
    import ctypes
    from ctypes import wintypes
    drive=ctypes.WinDLL("kernel32").GetDriveTypeW
    drive.argtypes,drive.restype=[wintypes.LPCWSTR],wintypes.UINT
    if drive(location.anchor)!=3:
        raise ReleaseError("素材必须在 Windows 本机固定磁盘。")


def model_store_location(value, forbidden=()):
    supplied = Path(value)
    if not supplied.is_absolute() or ".." in supplied.parts:
        raise ReleaseError("模型仓须为不含上级跳转的本机绝对目录。")
    fixed_material_location(supplied)
    for profile in forbidden:
        profile = Path(profile).absolute()
        if supplied == profile or supplied.is_relative_to(profile) or profile.is_relative_to(supplied):
            raise ReleaseError("模型仓不能和安装或应用资料目录重叠。")
    _chain(supplied)
    if not supplied.is_dir():
        raise ReleaseError("模型仓须为已存在的普通目录。")
    return supplied


def _checked_model_store(root,value):
    raw=os.fspath(value)
    if not isinstance(raw,str) or not 0 < len(raw) <= 1024 or any(ord(c) < 32 for c in raw):
        raise ReleaseError("模型仓目录格式无效。")
    ordinary = tuple(Path(os.environ[k])/"Amadeus" for k in ("APPDATA","LOCALAPPDATA") if os.environ.get(k))
    return model_store_location(raw,(root,*ordinary))


def _saved_model_store(root):
    config=root/MODEL_STORE_CONFIG
    try:
        _chain(config)
        if not config.exists():
            return None
        if not config.is_file():
            raise ReleaseError("路径不是普通文件。")
        with config.open("rb") as stream:
            raw=stream.read(MAX_MODEL_STORE_CONFIG+1)
        if len(raw)>MAX_MODEL_STORE_CONFIG:
            raise ReleaseError("设置超出大小限制。")
        data=_json(raw)
        if (type(data) is not dict or set(data)!={"schema","model_store"}
                or type(data["schema"]) is not int or data["schema"]!=1
                or not isinstance(data["model_store"],str)):
            raise ReleaseError("设置格式无效。")
        return _checked_model_store(root,data["model_store"])
    except (OSError,ValueError) as exc:
        raise ReleaseError("该安装的已保存模型仓不可用；请用 model-store set 重新选择或用 clear 清除。") from exc


def model_store_setting(root,action,value=None,*,expected_version=None):
    """Explicit root metadata only, separate from both manifests and app profiles."""
    root=_root(root)
    _owned_root(root)
    if action=="show":
        selected=_saved_model_store(root)
        return {"model_store":str(selected) if selected is not None else None}
    with _lock(root):
        if expected_version is not None:
            _model_store_selection_version(root,expected=expected_version)
        config=root/MODEL_STORE_CONFIG
        _chain(config)
        if action=="clear":
            config.unlink(missing_ok=True)
            return {"model_store":None}
        if action!="set" or value is None:
            raise ReleaseError("模型仓设置须明确指定 set、show 或 clear。")
        selected=_checked_model_store(root,value)
        data=json.dumps({"schema":1,"model_store":str(selected)},ensure_ascii=True).encode("ascii")
        if len(data)>MAX_MODEL_STORE_CONFIG:
            raise ReleaseError("模型仓设置超出大小限制。")
        tmp=None
        try:
            with NamedTemporaryFile(dir=root,prefix=".p11-model-store-",delete=False) as temporary:
                tmp=Path(temporary.name)
                temporary.write(data)
                temporary.flush()
                os.fsync(temporary.fileno())
            os.replace(tmp,config)
        finally:
            if tmp is not None:
                tmp.unlink(missing_ok=True)
    return {"model_store":str(selected)}


def _installed_capability(folder, marker):
    # Only called after verifying the installation. Don't import the child.
    with_path=folder/"amadeus/windows_material.py"
    try:
        with with_path.open("rb") as stream:
            return marker in stream.read(4096).splitlines()
    except FileNotFoundError:
        return False


def _installed_supports_model_store(folder):
    return _installed_capability(folder,_MODEL_STORE_CAPABILITY)


def _model_store_selection_version(root,*,expected=None):
    version=status(root)["active"]
    if version is None:
        raise ReleaseError("请先激活一个支持模型仓设置的预览版本。")
    if expected is not None and version!=expected:
        raise ReleaseError("活动版本已变化，未保存新的模型仓；请重新选择。")
    folder=root/"versions"/version
    _verify_installed(folder,version)
    if not _installed_supports_model_store(folder):
        raise ReleaseError("当前安装版本不支持此选择，请先激活支持模型仓设置的预览。")
    return version


def choose_model_store(root):
    """File dialog and separate confirmation; never probe a model or change the OS."""
    root=_root(root)
    _owned_root(root)
    expected=_model_store_selection_version(root)
    fallback="无法打开本机目录选择窗口；可手动用 model-store set，原设置未改。"
    try:
        import tkinter as tk
        from tkinter import filedialog, messagebox
    except ImportError as exc:
        raise ReleaseError(fallback) from exc
    try:
        window=tk.Tk()
        try:
            window.withdraw()
            path=filedialog.askdirectory(parent=window,title="选择已有的本机 Ollama 模型仓",mustexist=True)
            if not path:
                return {"changed":False,"reason":"cancelled"}
            chosen=_checked_model_store(root,path)
            if not messagebox.askyesno("保存这个模型仓？",
                    f"路径：{chosen}\n试用安装根：{root}\n\n只为此安装保存目录，不搬文件、不启动或验证模型。",
                    parent=window,default="no"):
                return {"changed":False,"reason":"cancelled"}
        finally:
            window.destroy()
    except tk.TclError as exc:
        raise ReleaseError(fallback) from exc
    result=model_store_setting(root,"set",chosen,expected_version=expected)
    return {**result,"changed":True}


def launch(root,mode,material_root=None,*,model_store=None,asr_root=None):
    if asr_root is not None and mode not in ("gemma","live2d"):
        raise ReleaseError("识别素材仅用于显式启动 Gemma 或 Live2D。")
    if model_store is not None and mode not in ("gemma","live2d"):
        raise ReleaseError("模型仓参数仅用于显式启动 Gemma 或 Live2D。")
    root=_root(root)
    version=status(root)["active"]
    if version is None:
        raise ReleaseError("请先显式激活一个预览版本。")
    folder=root/"versions"/version
    _verify_installed(folder,version)
    material_modes = ("check","live2d","live2d-smoke","live2d-verify")
    if material_root is None and mode in ("live2d","live2d-smoke","live2d-verify"):
        raise ReleaseError("角色预览必须明确指定 --material-root。")
    if material_root is not None:
        if mode not in material_modes:
            raise ReleaseError("本机素材仅用于角色预览与检查。")
        location=Path(material_root)
        if ".." in location.parts:
            raise ReleaseError("素材目录不得含上级跳转。")
        location=location.absolute()
        fixed_material_location(location)
        blocked=[root,*[Path(os.environ[k]).absolute() for k in ("LOCALAPPDATA","APPDATA") if os.environ.get(k)]]
        if any(location==p or location.is_relative_to(p) for p in blocked):
            raise ReleaseError("不能使用安装或普通应用数据目录作为素材根。")
        _chain(location)
    chosen = None
    if mode in ("gemma","live2d"):
        if _installed_supports_model_store(folder):
            chosen = (_saved_model_store(root) if model_store is None
                      else _checked_model_store(root,model_store))
        elif model_store is not None:
            raise ReleaseError("当前安装版本不支持显式模型仓；请先激活支持此入口的预览。")
    asr_capable = _installed_capability(folder,_ASR_ROOT_CAPABILITY)
    asr_args = ()
    if asr_root is not None:
        if not asr_capable:
            raise ReleaseError("当前安装版本不支持显式识别素材；仍可不带 --asr-root 启用文字。")
        try:
            # Same ordinary fixed-directory / install and private profile fence as model stores.
            checked_asr = _checked_model_store(root,asr_root)
        except (ReleaseError,OSError,ValueError):
            print("未启用本机转写：所选识别素材不是受支持的本机目录。文字输入仍可用。",file=sys.stderr)
        else:
            asr_args = ("--asr-root",str(checked_asr))
    profile=root/"profiles"/version
    _chain(profile)
    if mode!="smoke" and material_root is None:
        profile.mkdir(parents=True,exist_ok=True)
    # No package execution on inspect/install/activate. An explicit launch uses
    # its own profile, not the user's existing %LOCALAPPDATA%\Amadeus.
    clean={k:v for k,v in os.environ.items() if k.upper() not in (
        "LOCALAPPDATA","APPDATA","PYTHONPATH","PYTHONHOME","PYTHONSTARTUP","PYTHONUSERBASE")}
    def run(location_profile, command):
        env={**clean,"LOCALAPPDATA":str(location_profile),"APPDATA":str(location_profile)}
        return subprocess.run([sys.executable,"-I","-B","-X","utf8","-c",
            "import runpy,sys; sys.path.insert(0,'.'); name=sys.argv.pop(1); runpy.run_module(name,run_name='__main__')",
            *command],cwd=folder,env=env,check=False).returncode

    store_args = ("--model-store",str(chosen)) if chosen is not None else ()
    if material_root is not None:
        # Windows/browser helper libraries can create OS caches using APPDATA
        # even if Window never opens an application profile.
        with TemporaryDirectory(prefix="amadeus-preview-appdata-",ignore_cleanup_errors=True) as disposable:
            return run(disposable,("amadeus.windows_material",mode,"--material-root",str(location),*store_args,*asr_args))
    if chosen is not None or (asr_capable and mode in ("gemma","mock")):
        return run(profile,("amadeus.windows_material",mode,*store_args,*asr_args))
    return run(profile,MODES[mode])


def _smoke():
    """Actual installed Tk + Mock session, disposable, no device or actual profiles."""
    import tkinter as tk
    from .desktop import Window
    from .providers import Mock
    from .session import Session

    with TemporaryDirectory(prefix="amadeus-installed-smoke-") as tmp:
        root=tk.Tk()
        root.withdraw()
        session=Session(Path(tmp)/"synthetic.sqlite3",Mock())
        window=Window(root,session)
        result={"sent":False,"ok":False,"history_rows":0}

        def probe():
            if not window.busy and not result["sent"]:
                result["sent"]=True
                window.entry.insert(0,"为什么纸上能留下铅笔线？")
                window.send_btn.invoke()
            elif not window.busy and result["sent"]:
                with closing(sqlite3.connect(session.path)) as db:
                    result["history_rows"]=db.execute("SELECT count(*) FROM turns WHERE status='done'").fetchone()[0]
                result["ok"]=result["history_rows"]==1 and "AMADEUS" in window.log.get("1.0","end")
                window.close()
                return
            root.after(30,probe)
        root.after(70,probe)
        root.after(5000,window.close)
        try:
            root.mainloop()
        finally:
            window.speaker.close()
            session.worker.join(2)
        print(json.dumps({"synthetic_windows_tk":result["ok"],"history_rows":result["history_rows"]}))
        return 0 if result["ok"] else 2


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--root",type=Path,help="independent local preview installation root")
    s=p.add_subparsers(dest="command",required=True)
    for name in ("verify","install"):
        s.add_parser(name).add_argument("bundle",type=Path)
    s.add_parser("activate").add_argument("version")
    s.add_parser("status")
    settings=s.add_parser("model-store",help="explicit local settings for one preview install root")
    actions=settings.add_subparsers(dest="setting_action",required=True)
    actions.add_parser("set").add_argument("location",type=Path)
    actions.add_parser("choose",help="choose an existing directory and explicitly confirm saving it")
    actions.add_parser("show")
    actions.add_parser("clear")
    s.add_parser("_smoke",help=argparse.SUPPRESS)
    entry=s.add_parser("launch")
    entry.add_argument("mode",choices=(*MODES,"live2d","live2d-smoke","live2d-verify"))
    entry.add_argument("--material-root",type=Path)
    entry.add_argument("--model-store",type=Path,help="existing local Ollama store for this launch only")
    entry.add_argument("--asr-root",type=Path,help="reviewed local SenseVoice model/token directory for this launch only")
    args=p.parse_args(argv)
    root=args.root or DEFAULT_ROOT
    try:
        if args.command=="_smoke":
            return _smoke()
        if args.command=="verify":
            result={"verified":validate_bundle(args.bundle),"trust":"unsigned local preview"}
        elif args.command=="install":
            result={"installed":install(root,args.bundle),"activated":False}
        elif args.command=="activate":
            result={"active":activate(root,args.version)}
        elif args.command=="launch":
            if args.model_store is not None and args.root is None:
                raise ReleaseError("显式模型仓须和明确的预览 --root 一起指定。")
            if args.asr_root is not None and args.root is None:
                raise ReleaseError("显式识别素材须和明确的预览 --root 一起指定。")
            return launch(root,args.mode,args.material_root,model_store=args.model_store,asr_root=args.asr_root)
        elif args.command=="model-store":
            if args.root is None:
                raise ReleaseError("管理模型仓设置须明确指定预览 --root。")
            result=(choose_model_store(root) if args.setting_action=="choose" else
                    model_store_setting(root,args.setting_action,getattr(args,"location",None)))
        else:
            result=status(root)
    except (ReleaseError,OSError,sqlite3.Error) as exc:
        print("Windows 预览管理未完成："+str(exc),file=sys.stderr)
        return 2
    print(json.dumps(result,ensure_ascii=False))
    return 0


if __name__=="__main__":
    raise SystemExit(main())

"""Local, explicitly named single-writer workspace for the recoverable synthetic P9 lab."""
from contextlib import closing, contextmanager
from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
from time import monotonic, time

from .p9_ledger import DB_NAME, Ledger, LedgerError
from .p9_pairing import PairingError


AUTH_NAME = "p9-device-fixtures.sqlite3"
LEASE_NAME = "p9-workspace-owner.sqlite3"
MARK = ".amadeus-p9-fixture-v1.json"
FILES = {MARK, DB_NAME, AUTH_NAME, LEASE_NAME}
JOURNALS = {name + suffix for name in FILES - {MARK} for suffix in ("-journal", "-wal", "-shm")}
FILE_MARK = re.compile(r"[0-9a-f]{32}")
CLI_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")


class WorkspaceError(RuntimeError):
    pass


@dataclass(frozen=True)
class Workspace:
    ledger: Path
    controller: object


def named_workspace(project, name):
    if type(name) is not str or not CLI_NAME.fullmatch(name):
        raise WorkspaceError("请使用仅有小写英文、数字和短横线的独立试验名称。")
    return Path(project) / "build" / "p9-recoverable" / name


def _plain(path, *, directory):
    try:
        item = path.lstat()
    except FileNotFoundError:
        return False
    if (stat.S_ISLNK(item.st_mode) or
            getattr(item, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400) or
            not (stat.S_ISDIR(item.st_mode) if directory else stat.S_ISREG(item.st_mode))):
        raise WorkspaceError("试验工作区只接受本机普通目录与平面文件。")
    return True


def _root(raw):
    raw = Path(raw)
    if ".." in raw.parts:
        raise WorkspaceError("试验目录不能含父级跳转。")
    folder = raw.absolute()
    if os.name == "nt":
        if not re.fullmatch(r"[a-zA-Z]:", folder.drive):
            raise WorkspaceError("试验目录必须在本机固定盘。")
        from ctypes import WinDLL, wintypes
        drive = WinDLL("kernel32", use_last_error=True).GetDriveTypeW
        drive.argtypes, drive.restype = (wintypes.LPCWSTR,), wintypes.UINT
        if drive(folder.anchor) != 3:
            raise WorkspaceError("试验目录必须在本机固定盘。")
        if any(":" in item or item.rstrip(" .") != item for item in folder.parts[1:]):
            raise WorkspaceError("试验目录路径不规范。")
    for node in (*reversed(folder.parents), folder):
        if _plain(node, directory=True) and node != folder and (node / MARK).exists():
            raise WorkspaceError("不能在另一个试验工作区内建工作区。")
    return folder


def _layout(folder):
    items = tuple(folder.iterdir())
    names = {item.name for item in items}
    for path in items:
        if not _plain(path, directory=False):
            raise WorkspaceError("试验工作区在校验时变化。")
    if not names <= FILES | JOURNALS:
        raise WorkspaceError("目录已有非试验资料；未读取或覆盖。")
    return names


def _marker(epoch):
    if type(epoch) is not str or not FILE_MARK.fullmatch(epoch):
        raise WorkspaceError("试验标识无效。")
    return json.dumps({"mode": "p9-synthetic-recoverable", "epoch": epoch, "schema": 1},
                      separators=(",", ":")).encode("ascii")


def _read_marker(path):
    # Workspaces are service-owned, not an import path.
    with path.open("rb") as content:
        raw = content.read(257)
    try:
        payload = json.loads(raw)
        epoch = payload["epoch"]
        if raw == _marker(epoch):
            return epoch
    except (KeyError, ValueError, TypeError, UnicodeError):
        pass
    raise WorkspaceError("试验工作区标记缺失或不一致。")


@contextmanager
def open_workspace(raw, *, clock=monotonic, wall=time):
    from .p9_pairing_store import DurablePairingController

    folder = _root(raw)
    folder.mkdir(parents=True, exist_ok=True)
    _root(folder)
    names = _layout(folder)
    create = not names
    if not create and not FILES <= names:
        raise WorkspaceError("固定试验档案不齐全；不会用空白档案代替。")
    location = folder / LEASE_NAME
    if create:
        try:
            with location.open("xb"):
                pass
        except FileExistsError as exc:
            raise WorkspaceError("同一试验工作区正在初始化。") from exc
    with closing(sqlite3.connect(location.as_uri() + "?mode=rw", uri=True,
                                 isolation_level=None, timeout=.2)) as guard:
        try:
            guard.execute("BEGIN IMMEDIATE")
        except sqlite3.Error as exc:
            raise WorkspaceError("同一试验工作区正被使用或本机锁损坏。") from exc
        ctl = None
        try:
            if create and not {LEASE_NAME} <= _layout(folder) <= {LEASE_NAME, LEASE_NAME + "-journal"}:
                raise WorkspaceError("试验目录在初始化时变化，拒绝继续。")
            if not create:
                expected = _read_marker(folder / MARK)
                if not FILES <= _layout(folder):
                    raise WorkspaceError("固定试验档案不齐全；不会用空白档案代替。")
            with Ledger(folder / DB_NAME, require_existing=not create) as book:
                epoch = book.epoch
            if not create and expected != epoch:
                raise WorkspaceError("试验语料与设备授权的代次不同。")
            ctl = DurablePairingController(folder / AUTH_NAME, epoch=epoch, create=create,
                                           clock=clock, wall=wall)
            if create:
                with (folder / MARK).open("xb") as f:
                    f.write(_marker(epoch))
                    f.flush()
                    os.fsync(f.fileno())
            yield Workspace(folder / DB_NAME, ctl)
        except (OSError, sqlite3.Error, LedgerError, PairingError) as exc:
            raise WorkspaceError("无法安全开放此合成试验目录；未用新授权替代原状态。") from exc
        finally:
            if ctl is not None:
                ctl.close_store()
            guard.rollback()


@contextmanager
def running_recoverable_lab(path, *, port=0, clock=monotonic, wall=time):
    """Open or resume one explicit local-only fixture. The operator owns the root."""
    from .p9_lab import running_lab

    if type(port) is not int or not (port == 0 or 1024 < port < 65536):
        raise WorkspaceError("回环端口不在试验范围。")
    with open_workspace(path, clock=clock, wall=wall) as ws:
        with running_lab(clock=clock, pairing=ws.controller,
                         _ledger=ws.ledger, _port=port) as lab:
            yield lab

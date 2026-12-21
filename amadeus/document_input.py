"""Confirmed Windows disk reads for explicit selections, plus plain-text decoding."""
from dataclasses import dataclass
import ntpath
import os
from pathlib import PureWindowsPath
import unicodedata


MAX_BYTES = 4096
MAX_LINES = 160
FORMATS = {".txt": "txt", ".md": "markdown", ".markdown": "markdown"}


@dataclass(frozen=True)
class Document:
    lines: tuple[str, ...]
    kind: str = "txt"


def _selection(path, formats, format_error):
    value = os.fspath(path)
    if not isinstance(value, str) or not value:
        raise ValueError("请选择本机固定磁盘文件。")
    value = value.replace("/", "\\")
    p = PureWindowsPath(value)
    if (len(p.drive) != 2 or not p.drive[0].isascii() or not p.drive[0].isalpha()
            or p.drive[1] != ":" or not p.is_absolute() or len(p.parts) < 2):
        raise ValueError("请选择本机固定磁盘文件。")
    parts = value[3:].split("\\")
    for part in parts:
        if (not part or part in {".", ".."} or part.endswith((".", " "))
                or any(ord(ch) < 32 or ch in ':<>"|?*' for ch in part)
                or ntpath.isreserved(part)):
            raise ValueError("文件路径包含不支持的部分。")
    kind = formats.get(p.suffix.lower())
    if kind is None:
        raise ValueError(format_error)
    return p.anchor, tuple(parts), kind


def _fixed_file(root, parts, limit):
    # Do not resolve() a user path. Inspect and pin each ancestor in order,
    # disallowing shared write/delete and opening reparse points themselves.
    import ctypes
    from ctypes import wintypes as w
    import msvcrt

    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    def api(name, params, result):
        fn = getattr(kernel, name)
        fn.argtypes, fn.restype = params, result
        return fn

    drive = api("GetDriveTypeW", [w.LPCWSTR], w.UINT)
    create = api("CreateFileW", [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE], w.HANDLE)
    close = api("CloseHandle", [w.HANDLE], w.BOOL)
    info = api("GetFileInformationByHandleEx", [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD], w.BOOL)
    filetype = api("GetFileType", [w.HANDLE], w.DWORD)
    final = api("GetFinalPathNameByHandleW", [w.HANDLE, w.LPWSTR, w.DWORD, w.DWORD], w.DWORD)
    if drive(root) != 3:  # DRIVE_FIXED
        raise ValueError("不支持网络、映射或可移动磁盘。")
    pinned = []
    path = root
    try:
        # Include root as well so SUBST/root junction cannot hide ancestors.
        for index, part in enumerate(("", *parts)):
            if part:
                path = path + ("" if path.endswith("\\") else "\\") + part
            leaf = index == len(parts)
            handle = create(path, 0x80000000 if leaf else 0x80, 1, None, 3,
                            0x00200000 | (0 if leaf else 0x02000000), None)
            if handle in (None, ctypes.c_void_p(-1).value):
                raise ValueError("无法打开本机文件，请检查选择或关闭占用程序。")
            pinned.append(handle)
            attrs = (w.DWORD * 2)()
            if (not info(handle, 9, attrs, ctypes.sizeof(attrs)) or filetype(handle) != 1
                    or attrs[0] & (0x400 | 0x1000 | 0x40000 | 0x400000)
                    or bool(attrs[0] & 0x10) == leaf):
                raise ValueError("不支持链接、云占位或非普通本机文件。")
            # Compare a normalized path from the open handle, not an independent
            # lookup; DOS drive must also still be fixed. Fail closed on aliases.
            buf = ctypes.create_unicode_buffer(32768)
            size = final(handle, buf, len(buf), 0)
            expected = "\\\\?\\" + path
            if (not 0 < size < len(buf) or buf.value.casefold() != expected.casefold()
                    or drive(buf.value[4:7]) != 3):
                raise ValueError("无法确认文件实际位于选定的本机固定磁盘。")
        fd = msvcrt.open_osfhandle(pinned[-1], os.O_RDONLY | os.O_BINARY)
        pinned.pop()  # CRT owns the final handle from this point.
        try:
            data = bytearray()
            while len(data) <= limit:
                chunk = os.read(fd, limit + 1 - len(data))
                if not chunk:
                    break
                data.extend(chunk)
            return bytes(data)
        finally:
            os.close(fd)
    finally:
        for handle in reversed(pinned):
            close(handle)


def _decode(data, kind):
    if len(data) > MAX_BYTES:
        raise ValueError("文件最多 4096 字节。")
    try:
        body = data.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValueError("文件必须使用 UTF-8 编码。") from exc
    body = body.replace("\r\n", "\n").replace("\r", "\n")
    if any(c not in "\n\t" and (unicodedata.category(c)[0] == "C" or c in "\u2028\u2029")
           for c in body):
        raise ValueError("文件含有控制字符、空字符或方向标记。")
    # A single final newline terminates the last line rather than starting one.
    rows = tuple(body.removesuffix("\n").split("\n"))
    if len(rows) > MAX_LINES:
        raise ValueError("文件最多 160 行。")
    if not body.strip():
        raise ValueError("文件没有可读文本。")
    return Document(rows, kind)


def read_fixed_selection(path, *, formats, limit, format_error):
    """Read only a bounded snapshot from the selected, pinned Windows file."""
    try:
        root, parts, kind = _selection(path, formats, format_error)
        if os.name != "nt":
            raise ValueError("此固定磁盘选取入口只在 Windows 开放。")
        return _fixed_file(root, parts, limit), kind
    except (TypeError, OSError) as exc:
        raise ValueError("无法读取这份本机文件。") from exc


def read_document(path):
    """Read a selected local TXT/Markdown snapshot; never interpret markup."""
    raw, kind = read_fixed_selection(path, formats=FORMATS, limit=MAX_BYTES,
                                   format_error="仅接受 UTF-8 的 TXT 或 Markdown 文件。")
    return _decode(raw, kind)


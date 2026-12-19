"""One explicit, read-only Windows clipboard image acquisition."""
from io import BytesIO
import os
import struct

from .core import Refused
from .pictures import bounded_size, dimensions


CF_DIB, CF_DIBV5 = 8, 17
MAX_DIB = 32 * 1024 * 1024 + 4096


def decode_dib(raw):
    """Decode uncompressed 24/32-bit DIB RGB pixels, never a named file."""
    if not isinstance(raw, bytes) or not 40 <= len(raw) <= MAX_DIB:
        raise Refused("剪贴板图像过大或数据不完整。")
    size, width, signed_height, planes, bits, compression, length, _, _, used, _ = (
        struct.unpack_from("<IiiHHIIiiII", raw))
    if size not in {40, 108, 124} or len(raw) < size:
        raise Refused("不支持该剪贴板图像格式。")
    height = abs(signed_height)
    bounded_size(width, height)
    if planes != 1 or used or bits not in (24, 32) or compression not in (0, 3):
        raise Refused("只接受未压缩的 24/32 位剪贴板像素。")

    offset, mode = size, "BGR" if bits == 24 else "BGRX"
    if compression == 3:
        if bits != 32 or len(raw) < 52:
            raise Refused("不支持该剪贴板颜色布局。")
        masks = struct.unpack_from("<III", raw, 40)
        alpha = struct.unpack_from("<I", raw, 52)[0] if size >= 108 else 0
        if size == 40:
            offset += 12
        if alpha not in (0, 0xff000000) or masks not in (
            (0xff0000, 0xff00, 0xff), (0xff, 0xff00, 0xff0000),
        ):
            raise Refused("不支持该剪贴板颜色布局。")
        mode = (("BGRA" if alpha else "BGRX") if masks[0] == 0xff0000
                else ("RGBA" if alpha else "RGBX"))
    stride = ((width * bits + 31) // 32) * 4
    end = offset + stride * height
    if end > len(raw) or (length and (length != stride * height)):
        raise Refused("剪贴板图像像素不完整。")
    if size == 124:
        color_space = struct.unpack_from("<I", raw, 56)[0]
        profile, profile_size = struct.unpack_from("<II", raw, 112)
        # Packed DIB profiles may follow pixels. Never hand profiles to Pillow,
        # and refuse linked profiles and any ambiguous/overlapping layout.
        if (color_space == 0x4c494e4b or bool(profile) != bool(profile_size)
                or (profile and not end <= profile < profile + profile_size <= len(raw))):
            raise Refused("不支持该剪贴板颜色配置。")
    try:
        from PIL import Image
    except ImportError as exc:
        raise Refused("剪贴板图像需要可选 Pillow 依赖，也可手动选取 PNG。") from exc
    try:
        rgba = mode.endswith("A")
        image = Image.frombytes("RGBA" if rgba else "RGB", (width, height),
                                raw[offset:end], "raw", mode, stride, 1 if signed_height < 0 else -1)
        if rgba:
            rgb = Image.new("RGB", image.size, "white")
            rgb.paste(image, mask=image.getchannel("A"))
        else:
            rgb = image
        output = BytesIO()
        rgb.save(output, format="PNG")
        value = output.getvalue()
        dimensions(value)
        return value
    except (OSError, TypeError, ValueError, SyntaxError) as exc:
        raise Refused("无法解析剪贴板图像像素。") from exc


def _windows_clipboard():
    import ctypes
    from ctypes import wintypes as w

    if os.name != "nt":
        raise Refused("剪贴板图像仅支持 Windows。")
    user = ctypes.WinDLL("user32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)

    def setup(dll, name, args, result):
        fn = getattr(dll, name)
        fn.argtypes, fn.restype = args, result
        return fn

    opening = setup(user, "OpenClipboard", [w.HWND], w.BOOL)
    close = setup(user, "CloseClipboard", [], w.BOOL)
    enum = setup(user, "EnumClipboardFormats", [w.UINT], w.UINT)
    get = setup(user, "GetClipboardData", [w.UINT], w.HANDLE)
    size = setup(kernel, "GlobalSize", [w.HANDLE], ctypes.c_size_t)
    lock = setup(kernel, "GlobalLock", [w.HANDLE], ctypes.c_void_p)
    unlock = setup(kernel, "GlobalUnlock", [w.HANDLE], w.BOOL)
    return opening, close, enum, get, size, lock, unlock, ctypes.string_at


def _snapshot(api):
    opening, close, enum, get, size, lock, unlock, read = api
    if not opening(None):
        raise Refused("无法打开剪贴板，请稍后手动重试。")
    try:
        fmt = 0
        for _ in range(256):
            fmt = enum(fmt)
            # Never request a bitmap handle or clipboard text/files. Windows
            # may enumerate a DIB it already generated when the writer closed.
            if not fmt:
                break
            if fmt in (CF_DIB, CF_DIBV5):
                handle = get(fmt)
                if not handle:
                    raise Refused("无法读取剪贴板图像。")
                count = size(handle)
                if not 40 <= count <= MAX_DIB:
                    raise Refused("剪贴板图像过大或数据不完整。")
                pointer = lock(handle)
                if not pointer:
                    raise Refused("无法读取剪贴板图像。")
                try:
                    return read(pointer, count)
                finally:
                    unlock(handle)
        raise Refused("剪贴板内没有支持的 DIB 图像。")
    finally:
        close()


def read_png():
    """Return clean RGB bytes after explicitly copying one Windows DIB."""
    try:
        return decode_dib(_snapshot(_windows_clipboard()))
    except OSError as exc:
        raise Refused("无法读取剪贴板图像。") from exc


"""Bounded, manually selected local MP4 visual samples; never decodes audio."""
from contextlib import contextmanager
from dataclasses import dataclass
from fractions import Fraction
from io import BytesIO
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
from time import monotonic

from .core import Refused

MAX_BYTES = 48 * 1024 * 1024
MAX_SECONDS = 30
CELL = (240, 136)
VISUAL = frozenset(("h264", "hevc", "mpeg4", "av1", "vp9"))


@dataclass(frozen=True)
class VideoPreview:
    png: bytes
    times: tuple[float, ...]


def _stamp(path):
    if not path.is_absolute() or (os.name == "nt" and (
            len(path.drive) != 2 or not path.drive.endswith(":")
            or any(":" in part or part.rstrip(" .") != part for part in path.parts[1:]))):
        raise Refused("只接受手动选取的本机 MP4 文件。")
    if os.name == "nt":
        from ctypes import WinDLL
        if WinDLL("kernel32").GetDriveTypeW(path.anchor) != 3:
            raise Refused("只接受本机固定磁盘上的 MP4。")
    for item in (*reversed(path.parents), path):
        info = item.lstat()
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & 0x400:
            raise Refused("不读取重定向路径或媒体文件。")
    if not stat.S_ISREG(info.st_mode) or not 16 <= info.st_size <= MAX_BYTES:
        raise Refused("仅支持 48 MiB 以内的本机 MP4。")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _run(command, deadline, cancelled):
    if cancelled():
        raise KeyboardInterrupt()
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)) as child:
        try:
            while True:
                if cancelled():
                    raise KeyboardInterrupt()
                remaining = deadline - monotonic()
                if remaining <= 0:
                    raise Refused("读取本机视频超时。")
                try:
                    data, _ = child.communicate(timeout=min(.15, remaining))
                    break
                except subprocess.TimeoutExpired:
                    continue
        finally:
            if child.poll() is None:
                child.kill()
                child.communicate()
        if child.returncode:
            raise Refused("无法解码此 MP4 的画面。")
        return data


@contextmanager
def _pin(path):
    if os.name != "nt":
        yield
        return
    from ctypes import WinDLL, get_last_error, wintypes
    api = WinDLL("kernel32", use_last_error=True)
    open_file = api.CreateFileW
    open_file.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, wintypes.LPVOID,
                          wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
    open_file.restype = wintypes.HANDLE
    close_file = api.CloseHandle
    close_file.argtypes = (wintypes.HANDLE,)
    close_file.restype = wintypes.BOOL
    # Open existing, share only reads, and do not follow a final reparse point.
    handle = open_file(str(path), 0x80000000, 1, None, 3, 0x00200000, None)
    if handle is None or handle == wintypes.HANDLE(-1).value:
        raise OSError(get_last_error(), "Cannot pin local MP4")
    try:
        yield
    finally:
        close_file(handle)


def read_video(path, cancelled=lambda: False):
    """Return only the frozen contact sheet and approximate sample offsets."""
    path = Path(path)
    try:
        _stamp(path)
        with _pin(path):
            return _read_pinned(path, cancelled)
    except OSError:
        raise Refused("无法读取此本机 MP4；未发送任何视频内容。") from None


def _read_pinned(path, cancelled):
    try:
        from PIL import Image, ImageDraw
        path = Path(path)
        if path.suffix.lower() != ".mp4":
            raise Refused("只支持 MP4 本机短视频。")
        stamp = _stamp(path)
        with path.open("rb") as stream:
            if stream.read(12)[4:8] != b"ftyp":
                raise Refused("文件不是支持的 MP4。")
        probe, ffmpeg = shutil.which("ffprobe"), shutil.which("ffmpeg")
        if not probe or not ffmpeg:
            raise Refused("没有找到本机 FFmpeg / ffprobe。")
        # Force the MOV reader; disable external data references and all non-file
        # protocols. Never parse a playlist or pass an input-derived command.
        inp = ["-protocol_whitelist", "file", "-f", "mov", "-enable_drefs", "0",
               "-use_absolute_path", "0", "-max_alloc", "67108864"]
        target = "file:" + str(path)
        deadline = monotonic() + 18
        raw = _run([probe, "-v", "error", *inp, "-select_streams", "V:0",
                    "-show_entries", "stream=index,codec_name,width,height,avg_frame_rate,duration",
                    "-of", "json", target], deadline, cancelled)
        rows = json.loads(raw)["streams"]
        row, = rows
        length = float(row["duration"])
        fps = float(Fraction(row["avg_frame_rate"]))
        if not (row["codec_name"] in VISUAL and 0 < row["width"] <= 1920 and
                0 < row["height"] <= 1080 and .75 <= length <= MAX_SECONDS and 2 <= fps <= 60):
            raise Refused("只支持 0.75–30 秒、最高 1080p / 60 fps 的普通 MP4 视频轨。")
        times = tuple(round(length * f, 2) for f in (.15, .5, .82))
        sheet = Image.new("RGB", (CELL[0]*3, CELL[1]+24), "#15181b")
        label = ImageDraw.Draw(sheet)
        for i, when in enumerate(times):
            if _stamp(path) != stamp:
                raise Refused("读取期间视频文件发生变化。")
            image = _run([ffmpeg, "-v", "error", "-nostdin", *inp, "-ss", str(when),
                          "-threads", "1", "-noautorotate", "-i", target,
                          "-map", "0:" + str(int(row["index"])), "-an", "-sn", "-dn",
                          "-frames:v", "1", "-filter_threads", "1", "-vf",
                          f"scale={CELL[0]}:{CELL[1]}:force_original_aspect_ratio=decrease,pad={CELL[0]}:{CELL[1]}:(ow-iw)/2:(oh-ih)/2",
                          "-pix_fmt", "rgb24", "-threads", "1", "-f", "rawvideo", "pipe:1"],
                         deadline, cancelled)
            if len(image) != CELL[0]*CELL[1]*3:
                raise Refused("无法取得三个可用画面。")
            x, y = i * CELL[0], 0
            sheet.paste(Image.frombytes("RGB", CELL, image), (x,y))
            label.text((x+7,y+CELL[1]+4), f"Frame {i+1} / ~{when:.2f}s", fill="white")
        if cancelled():
            raise KeyboardInterrupt()
        if _stamp(path) != stamp:
            raise Refused("读取期间视频文件发生变化。")
        stream = BytesIO()
        sheet.save(stream, format="PNG")
        return VideoPreview(stream.getvalue(), times)
    except (OSError, ImportError, KeyError, TypeError, ValueError, ZeroDivisionError, OverflowError):
        raise Refused("无法读取此本机 MP4；未发送任何视频内容。") from None

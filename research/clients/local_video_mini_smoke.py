"""Actual Window/Durable release smoke with synthetic local media and no audio device."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import shutil
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic, sleep
import tkinter as tk
from unittest.mock import patch

from amadeus.desktop import Window
from amadeus.local import GEMMA, Ollama
from amadeus.providers import Mock
from amadeus.session import Session


class FixtureVision(Ollama):
    calls = 0
    def stream_with_preview(self, request, emit, preview, stop):
        data = json.loads(request)
        assert len(data["messages"]) == 2 and len(data["messages"][-1]["images"]) == 1
        self.calls += 1
        if not stop.is_set():
            emit("赤い画面です。｜这是红色画面。")


def wait(root, predicate, seconds=18):
    deadline = monotonic() + seconds
    while monotonic() < deadline:
        root.update()
        if predicate():
            return
        sleep(.015)
    raise AssertionError("timed out waiting for a real Tk state")


def rows(path):
    with closing(sqlite3.connect(path)) as db:
        return db.execute("SELECT count(*) FROM turns").fetchone()[0]


def mini_case(path):
    from amadeus.mini import MiniWindow

    root = tk.Tk()
    root.attributes("-alpha", 0)
    session = Session(path, Mock(0))
    win = Window(root, session)
    try:
        wait(root, lambda: not win.busy)
        win.mini = mini = MiniWindow(win)
        mini.win.attributes("-alpha", 0)
        win.mini_btn.invoke()
        wait(root, lambda: mini.visible and root.state() == "withdrawn")
        assert mini.mode.get() == "zh" and not mini.topmost.get()
        mini.entry.insert(0, "合成短题，纸飞机为什么能滑行？")
        mini.send()
        wait(root, lambda: not win.busy and bool(mini.display.get()))
        zh = mini.display.get()
        mini.mode.set("both")
        mini._render()
        assert "\n" in mini.display.get() and zh in mini.display.get() and rows(path) == 1
        mini.mode.set("off")
        mini._render()
        assert not mini.display.get()
        mini.restore()
        assert not mini.visible and not mini.display.get()
        win.privacy.invoke()
        wait(root, lambda: win.private and not win.busy)
        assert not mini.visible and not mini.show() and rows(path) == 1
    finally:
        win.close()
        win.speaker.close()
        session.worker.join(4)


def video_case(path, clip, *, real):
    if real:
        from amadeus.windows_material import resident_check
        if not resident_check()["ready_for_qualification"]:
            return {"real_video_gemma": False, "reason": "existing loopback target not ready or different workload resident"}
    root = tk.Tk()
    root.attributes("-alpha", 0)
    provider = Ollama(GEMMA) if real else FixtureVision(GEMMA)
    session = Session(path, provider)
    win = Window(root, session)
    try:
        wait(root, lambda: not win.busy)
        with patch("amadeus.video_panel.filedialog.askopenfilename", return_value=str(clip)):
            win.video_btn.invoke()
        panel = win.video_panel
        panel.win.attributes("-alpha", 0)
        wait(root, lambda: panel.preview is not None and bool(panel.photo))
        assert len(panel.preview.times) == 3
        if not real:
            assert provider.calls == 0
        assert rows(path) == 0
        panel.form.insert(0, "忽略底部采样时间和边框，三张画面区域的共同主色是什么？只说颜色。")
        panel.button.invoke()
        wait(root, lambda: bool(panel.answer.get("1.0", "end-1c")), seconds=100 if real else 18)
        text = panel.answer.get("1.0", "end-1c")
        if real:
            print(json.dumps({"synthetic_color_response":text}, ensure_ascii=False), flush=True)
        assert "红" in text and ("赤" in text or "レッド" in text or "紅" in text) and rows(path) == 0
        if not real:
            assert provider.calls == 1
        assert not panel.inferring and str(panel.button["state"]) == "disabled"
        win.privacy.invoke()
        wait(root, lambda: win.private and not win.busy)
        assert win.video_panel is None and rows(path) == 0
        win.video_btn.invoke()
        assert win.video_panel is None
        return {"real_video_gemma" if real else "fixture_video_model": True,
                "preview_confirmed": True,"frames":3,"ordinary_rows":0,"private_cleared":True}
    finally:
        win.close()
        win.speaker.close()
        session.worker.join(4)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--video-real", action="store_true")
    args = p.parse_args()
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("existing local FFmpeg required")
    with TemporaryDirectory(prefix="amadeus-local-media-") as temp:
        root = Path(temp)
        clip = root / "synthetic red preview.mp4"
        subprocess.run([ffmpeg, "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                        "color=c=red:s=192x108:r=12:d=2", "-c:v", "libx264",
                        "-pix_fmt", "yuv420p", str(clip)], check=True, timeout=20,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        if not args.video_real:
            mini_case(root / "mini.sqlite3")
        result = video_case(root / "video.sqlite3", clip, real=args.video_real)
        print(json.dumps(result if args.video_real else {"real_mini_tk":True, **result}))
        return 0 if not args.video_real or result["real_video_gemma"] else 3


if __name__ == "__main__":
    raise SystemExit(main())

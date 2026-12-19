"""Test the exact local audition page with an isolated, muted Edge renderer."""
from pathlib import Path
import os
import subprocess
from tempfile import TemporaryDirectory

from research.voice.kurisu_pilot import work_path

ROOT = Path(__file__).resolve().parents[2]


def main():
    item = work_path("listen/index.html")
    subprocess.run(["cmd.exe", "/d", "/c", "Amadeus-Kurisu-BlindListen.cmd", "--check"],
                   cwd=ROOT, check=True, timeout=5)
    edge = Path(os.environ["ProgramFiles(x86)"]) / "Microsoft/Edge/Application/msedge.exe"
    with TemporaryDirectory(prefix="amadeus-voice-audition-", ignore_cleanup_errors=True) as profile:
        browser = subprocess.Popen([
            str(edge), "--headless=new", "--disable-gpu", "--disable-background-networking",
            "--disable-extensions", "--no-default-browser-check", "--no-first-run", "--mute-audio",
            "--disable-renderer-backgrounding", "--disable-background-timer-throttling",
            "--autoplay-policy=no-user-gesture-required", "--remote-debugging-port=0",
            f"--user-data-dir={profile}", item.as_uri(),
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            subprocess.run(["node", str(Path(__file__).with_name("kurisu_pilot_probe.mjs")),
                            profile, item.as_uri()], check=True, timeout=36)
            browser.wait(timeout=6)
        finally:
            if browser.poll() is None:
                browser.terminate()
                browser.wait(3)


if __name__ == "__main__":
    main()


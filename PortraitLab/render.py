"""Optional offline export for the layered portrait. No image inputs at runtime."""
import argparse
import base64
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parent


def export(shot, seed, browser):
    target = ROOT / "output" / f"acting-v2-{shot}-{seed}"
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        target = Path(tempfile.mkdtemp(prefix=target.name+"-", dir=target.parent))
    else:
        target.mkdir()
    url = (ROOT / "render.html").as_uri() + f"?shot={shot}&seed={seed}"
    start = time.monotonic()
    with tempfile.TemporaryFile(dir=target) as output:
        subprocess.run([
            browser, "--headless", "--disable-gpu", "--disable-background-networking",
            "--no-first-run", f"--user-data-dir={ROOT / 'output' / 'chrome-render'}",
            "--dump-dom", url], stdout=output, stderr=subprocess.DEVNULL,
            check=True, timeout=150)
        output.seek(0)
        dom = output.read()
    lines = dom.split(b"<pre>", 1)[1].split(b"</pre>", 1)[0].splitlines()
    count = 721 if shot == "scene" else 97
    if len(lines) != count:
        raise ValueError(f"Expected {count} frames, got {len(lines)}")
    rows, stream = [], bytearray()
    for i, line in enumerate(lines):
        row = json.loads(line)
        if row["frame"]["frame"] != i:
            raise ValueError("Frame sequence broken")
        stream.extend(base64.b64decode(row.pop("png"), validate=True))
        rows.append(row)
    elapsed = time.monotonic() - start
    video = target / f"{shot}.mp4"
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-n",
                    "-f", "image2pipe", "-framerate", "24", "-c:v", "png", "-i", "-",
                    "-an", "-c:v", "libx264", "-crf", "15", "-pix_fmt", "yuv420p",
                    "-movflags", "+faststart", str(video)], input=stream, check=True, timeout=120)
    probe = json.loads(subprocess.check_output([
        "ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,nb_read_frames,r_frame_rate",
        "-of", "json", str(video)]))["streams"][0]
    if (probe["width"], probe["height"], probe["nb_read_frames"], probe["r_frame_rate"]) != (512, 512, str(count), "24/1"):
        raise ValueError(probe)
    issues = [i for i, row in enumerate(rows) if row["unexpected"]]
    report = dict(version=2, shot=shot, seed=seed, source="manual", render_seconds=elapsed,
                  total_seconds=time.monotonic()-start, video=probe, unexpected_frames=issues,
                  max_changed_pixels=max(row["changes"] for row in rows), frames=rows)
    (target / "report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(video, count, round(elapsed, 2), "s", len(issues), "outliers", report["max_changed_pixels"])
    if issues or not report["max_changed_pixels"]:
        raise ValueError("Check motion regions in report.json")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("shot", choices=["listen", "doubt", "scene"])
    parser.add_argument("--seed", type=int, choices=[17, 29], default=17)
    parser.add_argument("--browser", default=shutil.which("chrome") or
                        r"C:\Program Files\Google\Chrome\Application\chrome.exe")
    args = parser.parse_args()
    export(args.shot, args.seed, args.browser)

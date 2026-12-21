"""Prepare an isolated LTX-Video I2V trial. Never runs a model or downloads files."""
import argparse
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent
CONFIG = "ltxv-2b-0.9.8-distilled.yaml"
SHOTS = {
    "listen": "Her gaze shifts from just off camera to the viewer. A small head turn follows. She holds attentive eye contact. Her fringe settles gently.",
    "doubt": "She briefly raises one eyebrow, narrows her eyes slightly, then pauses with a faint questioning expression. Her head remains still.",
}
STYLE = ("Locked camera, single continuous anime close-up. Preserve the opening "
         "frame's face, eye color, hair silhouette, line weight and lighting. "
         "Closed lips, still shoulders, plain background.")


def plan(root, shot, seed):
    source = root / "private" / "LTX-Video"
    frame = root / "private" / "anchor.png"
    target = root / "output" / f"{shot}-{seed}"
    config = source / "configs" / CONFIG
    required = [frame, source / "inference.py", config]
    missing = [str(p.relative_to(root)) for p in required if not p.is_file()]
    args = ["inference.py", "--pipeline_config", str(target / CONFIG),
            "--conditioning_media_paths", str(frame), "--conditioning_start_frames", "0",
            "--height", "512", "--width", "512", "--num_frames", "97",
            "--frame_rate", "24", "--seed", str(seed), "--offload_to_cpu", "True",
            "--output_path", str(target), "--prompt", STYLE + " " + SHOTS[shot]]
    return {"cwd": str(source), "args": args, "missing": missing,
            "env": {"HF_HUB_OFFLINE": "1", "TRANSFORMERS_OFFLINE": "1"}}


def prepare(job):
    if job["missing"]:
        raise ValueError("缺少素材或源码，未写入")
    config = Path(job["cwd"]) / "configs" / CONFIG
    data, count = re.subn(r"(?m)^prompt_enhancement_words_threshold: *[0-9]+ *$",
                          "prompt_enhancement_words_threshold: 0",
                          config.read_text(encoding="utf-8"))
    if count != 1:
        raise ValueError("上游配置已变化，请复核提示词增强设置")
    dest = Path(job["args"][2])
    dest.parent.mkdir(parents=True, exist_ok=False)
    dest.write_text(data, encoding="utf-8")
    dest.with_name("job.json").write_text(json.dumps(job, indent=2), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--shot", choices=SHOTS, default="listen")
    parser.add_argument("--seed", type=int, choices=(17, 29), default=17)
    parser.add_argument("--prepare", action="store_true")
    options = parser.parse_args()
    job = plan(ROOT, options.shot, options.seed)
    print(json.dumps(job, indent=2))
    if options.prepare:
        try:
            prepare(job)
        except (OSError, ValueError) as error:
            parser.error(str(error))

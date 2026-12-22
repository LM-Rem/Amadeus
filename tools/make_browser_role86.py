"""Privately combine the fixed existing role profile for a single local browser selection; never upload."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
from struct import pack

ROOT = Path(__file__).resolve().parents[1]
MAGIC = b"AMR86V1!"


def make(model, runtime, out):
    pins = json.loads((ROOT / "clients/avatar86/pins.json").read_bytes())
    parts = []
    for kind, root in (("model", model), ("runtime", runtime)):
        for path, digest in sorted(pins[kind].items()):
            with (root / path).open("rb") as f:
                data = f.read(2 * 1024 * 1024 + 1)
            if not 0 < len(data) <= 2 * 1024 * 1024 or sha256(data).hexdigest() != digest:
                raise ValueError("local_profile_mismatch")
            parts.append(data)
    with out.open("xb") as f:
        f.write(MAGIC + pack("<I", len(parts)))
        for data in parts:
            f.write(pack("<I", len(data)) + data)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description="仅在本机写入一个私有角色选材文件，绝不上传，不会覆盖已有文件。")
    p.add_argument("--output", type=Path, required=True, help="本机私用文件路径，建议放入已忽略的 assets/live2d，不能分享此文件")
    a = p.parse_args()
    if a.output.suffix != ".av86":
        p.error("输出文件需要 .av86 扩展名")
    try:
        make(ROOT / "assets/live2d/kurisu-new", ROOT / "assets/live2d/runtime", a.output)
    except (OSError, ValueError):
        p.exit(2, "未创建：请核对本机角色与运行时是否完整、输出路径是否已存在。\n")

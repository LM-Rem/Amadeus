"""Check local links, requirement coverage and embedded JSON without web access."""
import json
import re
from collections import Counter
from pathlib import Path

root = Path(__file__).resolve().parents[1]
paths = [root / "README.md", root / "AGENTS.md"]
for folder in ("doc", "research"):
    paths.extend(sorted((root / folder).rglob("*.md")))
errors = []
links = set()
for path in paths:
    if not path.is_file():
        errors.append(str(path))
        continue
    doc = path.read_text(encoding="utf-8-sig")
    if doc.count("```") % 2:
        errors.append(f"unclosed block in {path}")
    for chunk in re.findall(r"```json\n(.*?)\n```", doc, re.S):
        try:
            json.loads(chunk)
        except ValueError as e:
            errors.append(f"{path}: {e}")
    for dest in re.findall(r"\]\(([^)]+)\)", doc):
        if dest.startswith(("https://", "http://")):
            links.add(dest)
        elif not (path.parent / dest.split("#")[0]).exists():
            errors.append(f"{path}: missing {dest}")
spec = (root / "doc/需求规格说明书.md").read_text(encoding="utf-8-sig")
ids = Counter(map(int, re.findall(r"^\|Q(\d+)\|", spec, re.M)))
if ids != Counter(range(1, 67)):
    errors.append("missing or duplicate decision rows")

# A handoff must be discoverable even when its files are still untracked.
current = root / "doc" / "handoff"
archive = root / "doc" / "archive" / "handoff"
records = []
for folder in (current, archive):
    index = (folder / "README.md").read_text(encoding="utf-8-sig")
    listed = Counter(re.findall(r"^\|\[[^\]]+\]\(([^)]+\.md)\)\|", index, re.M))
    found = [p for p in folder.glob("*.md") if p.name not in ("README.md", "TEMPLATE.md")]
    expected = Counter(p.name for p in found)
    for name in (listed.keys() | expected.keys()):
        if listed[name] != expected[name]:
            errors.append(f"{folder} 交接索引与实际记录不符：{name}")
    records.extend(found)
for name, count in Counter(p.name for p in records).items():
    if count > 1:
        errors.append(f"当前与归档交接重名：{name}")
for record in records:
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}-(?:\d{2}|[1-9]\d{2,})-[a-z0-9]+(?:-[a-z0-9]+)*\.md", record.name):
        errors.append(f"交接文件名不合规范：{record.name}")
    body = record.read_text(encoding="utf-8-sig")
    states = re.findall(r"^状态：(.+)$", body, re.M)
    if record.parent == archive and states != ["已完成"]:
        errors.append(f"未完成交接不能归档：{record.name}")
    if len(states) != 1 or states[0] not in ("进行中", "已完成", "待接手", "待用户", "受阻"):
        errors.append(f"交接状态缺失或无效：{record.name}")
    sections = re.split(r"^## (.+)$", body, flags=re.M)
    for title in ("任务与基线", "改动与决定", "验证与限制", "断点与下一步"):
        values = [text.strip() for name, text in zip(sections[1::2], sections[2::2]) if name == title]
        if len(values) != 1 or not values[0]:
            errors.append(f"{record.name} 应有一个非空章节「{title}」")
    if states != ["进行中"] and re.search(r"^(?:# |- )【", body, re.M):
        errors.append(f"交接仍含模板占位符：{record.name}")
if errors:
    raise SystemExit("\n".join(errors))
print(f"{len(paths)} documents, 66 unique decisions, local links and JSON OK. {len(links)} web URLs counted, not fetched.")

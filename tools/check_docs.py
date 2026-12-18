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
if errors:
    raise SystemExit("\n".join(errors))
print(f"{len(paths)} documents, 66 unique decisions, local links and JSON OK. {len(links)} web URLs counted, not fetched.")

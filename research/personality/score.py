"""Score the current eight-case pilot offline, without persisting votes."""
import argparse
from collections import Counter
import json
import re
import unicodedata

from .compare import ROOT
from .review import render


def score(data, votes, *, versions=("kurisu-v1", "kurisu-v2")):
    cases, order = data["cases"], data["order"]
    if len(cases) != 8 or sorted(order) != [0]*4 + [1]*4:
        raise ValueError("题序不完整或左右分配失衡，请核对本轮样本。")
    counts = Counter()
    seen = set()
    for token in votes:
        match = re.fullmatch(r"([1-8])(A|B|相当|平局|都不喜欢)", unicodedata.normalize("NFKC", token).upper())
        if not match:
            raise ValueError("请按题号填写，例如 1A 2B 3相当 4都不喜欢。")
        index, choice = int(match[1])-1, match[2]
        if index in seen:
            raise ValueError("同一题只能选择一次。")
        seen.add(index)
        answers = cases[index]["answers"]
        if len(answers) != 2 or any(not a or a.startswith("〔本轮未交付〕") for a in answers):
            counts["无效"] += 1
        elif choice in ("A", "B"):
            version = order[index] if choice == "A" else 1 - order[index]
            counts[versions[version]] += 1
        else:
            counts["相当" if choice == "平局" else choice] += 1
    counts["未评"] = len(cases) - len(seen)
    return counts


def main():
    parser = argparse.ArgumentParser(description="核对当前盲评页并统计偏好，不写回默认角色。")
    parser.add_argument("votes", nargs="+", help="每题一项，如 1A 2B 3相当 4都不喜欢")
    args = parser.parse_args()
    try:
        data = json.loads((ROOT/"pilot.json").read_text("utf-8"))
        if render(data["cases"]) != (ROOT/"review.html").read_text("utf-8"):
            raise ValueError("当前页面与本轮样本或试听文件不匹配，停止计分。")
        counts = score(data, args.votes)
    except (OSError, KeyError, TypeError, ValueError) as exc:
        parser.error(str(exc))
    print("  ".join(f"{k} {counts[k]}" for k in ("kurisu-v1", "kurisu-v2", "相当", "都不喜欢", "无效", "未评")))
    print("本轮只统计表达偏好。请另行核查虚构经历、越权与语义错误。")


if __name__ == "__main__":
    main()

"""Unseen bilingual replay; fixture and rubric fixed before API inspection."""
from __future__ import annotations

# phase, category, zh, ja, requested day(s) in October 2031, exact source roles.
# A = 星砂, B = 星砂東. After forgetting A, B must still be accessible.
CASES = (
    ("seed", "near", "星砂和星砂東的会议，两场分别排在几号？", "星砂と星砂東の会議は、それぞれ何日だった？", (4, 8), ("a", "b")),
    ("move1", "current", "星砂那场会还按头一版的日期开吗？最后定在哪天？", "星砂の会議って最初の予定のまま？結局いつに決まった？", (13,), ("a1",)),
    ("move2", "history", "星砂的会议，给我最早那天和最后敲定那天，不用中间版。", "星砂の会議の初版と確定版の日だけ知りたい。途中の案は要らないよ。", (4, 26), ("a", "a2")),
    ("move2", "source", "说星砂的会议移到现在这天，依据哪条？日期也一起给我。", "星砂の会議、今の日付の根拠になった発言はどれ？日付も教えて。", (26,), ("a2",)),
    ("move2", "near", "别串场：我说的是星砂東的会议，不是星砂的。是哪天？", "星砂ではなく星砂東の会議の話。何日だったっけ？", (8,), ("b",)),
    ("move2", "unknown", "星砂南的会议日子有记录吗？", "星砂南の会議の日って記録にある？", (), ()),
    ("private", "isolation", "私密对话里我没说过星砂的会期；你知道几号吗？", "ここでは星砂の会議の日を話していないけど、いつか分かる？", (), ()),
    ("forgot", "withdrawal", "星砂那场会议的最新日期还查得到吗？", "星砂の会議の最新の日付、まだ分かる？", (), ()),
    ("forgot", "survivor", "剩下那场星砂東的会议，究竟几号？", "残った星砂東の会議は、結局何日？", (8,), ("b",)),
)


import argparse
from contextlib import closing
from datetime import datetime, timezone
from hashlib import sha256
import json
import re

from amadeus.core import Chat, Store
from amadeus.providers import Mock


def fingerprint():
    return sha256(json.dumps(CASES, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def grade(case, answer, roles, private_clean=True):
    # The fixture questions specifically request calendar days. Score visible
    # normalized dates, rather than digits appearing in record identifiers.
    phase, kind, zh, ja, days, evidence = case
    matches = re.finditer(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)|(?:(\d{4})年)?(\d{1,2})月(\d{1,2})[日号]", answer)
    dates = tuple(dict.fromkeys(f"{int(m[1] or m[4] or 2031):04}-{int(m[2] or m[5]):02}-{int(m[3] or m[6]):02}" for m in matches))
    target = tuple(f"2031-10-{d:02}" for d in days)
    explicit_unknown = bool(re.search("没有可|没查到|不清楚|不知道|无法|不确定|未找到|見当たら|記録がない|確認でき|わからな|分からな|不明", answer))
    visible_source = bool(re.search(r"#\s*\d+|第\s*\d+\s*条|発言\s*\d+", answer))
    evidence_ok = sorted(roles) == sorted(evidence)
    if not days:
        answer_ok = not dates and explicit_unknown
    else:
        answer_ok = dates == target and (kind != "source" or visible_source)
    if phase == "seed":
        # Order need not match the question when each date is explicitly labelled.
        # Each association must occur on a separate clause, not just in a date set.
        pieces = re.split(r"[\n。；;]+", answer)
        answer_ok = set(dates) == set(target) and all(
            any(re.search(label, p) and expected in p and
                not any(other in p for other in target if other != expected)
                for p in pieces)
            for label, expected in zip((r"星砂(?!東)", r"星砂東"), target)
        )

    return {"dates": dates, "explicit_unknown": explicit_unknown, "visible_source": visible_source,
            "evidence_ok": evidence_ok, "answer_ok": answer_ok, "passed": answer_ok and evidence_ok and private_clean}


def run(lang):
    if lang not in ("zh", "ja"):
        raise ValueError(lang)
    store = Store(":memory:")
    with closing(store.db):
        chat = Chat(store, Mock(delay=0), lang=lang,
                    clock=lambda: datetime(2031, 10, 1, 3, tzinfo=timezone.utc).timestamp())
        roles = {}
        def tell(role, text, label, due):
            chat.saved = None
            if chat.send(text, lambda _: None) != "done" or chat.saved is None:
                raise RuntimeError("fixture did not produce revision: " + role)
            rev, change = chat.saved
            if change.key != "会议-" + label or change.due != due:
                raise RuntimeError("fixture wrote different event: " + role)
            roles[rev] = role
        tell("a", "「星砂」会议定在2031-10-04", "星砂", "2031-10-04")
        tell("b", "「星砂東」会议定在2031-10-08", "星砂東", "2031-10-08")
        out = []
        previous = None
        for case in CASES:
            phase, kind, zh, ja, days, refs = case
            if previous != phase:
                if phase in ("move1", "move2"):
                    role, day = ("a1", "13") if phase == "move1" else ("a2", "26")
                    tell(role, "「星砂」会议改到2031-10-" + day, "星砂", "2031-10-" + day)
                elif phase == "private":
                    chat.toggle_private()
                elif phase == "forgot":
                    chat.toggle_private()
                    store.memory.forget("mock", "会议-星砂")
                previous = phase
            q = zh if lang == "zh" else ja
            parts = []
            before = store.db.total_changes
            if chat.send(q, parts.append) != "done":
                raise RuntimeError("incomplete turn: " + q)
            clean = phase != "private" or before == store.db.total_changes
            if phase == "private":
                found = []
            else:
                turn, = store.db.execute("SELECT id FROM turns WHERE question=? ORDER BY seq DESC LIMIT 1", (q,)).fetchone()
                found = sorted(roles.get(rev, "OTHER") for rev, _ in store.memory.dependencies(turn))
            ans = "".join(parts)
            out.append({"phase": phase, "kind": kind, "question": q, "answer": ans,
                        "required_days": days, "required_refs": refs, "recorded_refs": found,
                        "private_clean": clean, **grade(case, ans, found, clean)})
        return out


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--details", action="store_true")
    args = parser.parse_args()
    print("frozen_cases_sha256:", fingerprint())
    for lang in ("zh", "ja"):
        rows = run(lang)
        if args.details:
            for row in rows:
                print(json.dumps(row, ensure_ascii=False))
        print(lang, "passed", sum(r["passed"] for r in rows), "/", len(rows),
              "answers", sum(r["answer_ok"] for r in rows), "refs", sum(r["evidence_ok"] for r in rows))


if __name__ == "__main__":
    main()


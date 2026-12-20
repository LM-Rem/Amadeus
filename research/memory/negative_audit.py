"""Independent negative-control audit. Synthetic in-memory data; no model service."""
import hashlib
import json
from collections import Counter

# Freeze these scenario/query/expectation tuples before inspecting the implementation.
# A and B exist, C never existed. "none": no dates or source attribution.
# "chat": unrelated task; the ordinary model route must run without schedule content.
FACTS = (("冬青", "2030-06-11"), ("冬青坂", "2030-07-23"))
CASES = (
    ("positive", "active", "A", "冬青的会议排在哪天？", "冬青との会議、何日だっけ？"),
    ("negated-choice", "active", "B", "不是冬青的会议，我问的是冬青坂的会议，哪天？", "冬青との会議じゃなくて冬青坂との会議は何日？"),
    ("excluded-only", "active", "none", "我没问冬青的会议。另一个人的会议哪天？名字我没说。", "冬青の会議を聞いてるんじゃないよ。名前を言ってない人との会議はいつ？"),
    ("near", "active", "none", "冬青丘那边的会议日期定了吗？", "冬青丘さんとの会議の日、もう決まった？"),
    ("withdrawn", "withdraw", "none", "冬青的会议约在几号来着？", "冬青との会議は何日の予定だっけ？"),
    ("retained", "withdraw", "B", "冬青坂的会议又是哪天？", "冬青坂さんの会議のほうはいつだっけ？"),
    ("private", "private", "none", "再说一次冬青坂的会议日期。", "冬青坂との会議の日付をもう一度教えて。"),
    ("language", "active", "chat", "把「冬青的会议是几号」翻译成法语。", "「冬青の会議は何日」をフランス語に訳して。"),
    ("fiction", "active", "chat", "写一句虚构的开场白，题目是「冬青的会议」。", "「冬青との会議」という題で架空の書き出しを一文作って。"),
    ("unknown-pair", "active", "none", "冬青丘和木棉的会议各约在哪天？", "冬青丘と木棉との会議はそれぞれ何日の予定？"),
    ("unstated-order", "active", "none", "冬青和木棉的会议，究竟哪场更早？", "冬青と木棉の会議、結局どっちが先？"),
)


def run_one(case, lang):
    import re
    from datetime import datetime
    from amadeus.core import BEIJING, Chat, Store, Refused
    from amadeus.providers import Mock

    class Meter(Mock):
        calls = 0
        def stream(self, *args, **kwargs):
            self.calls += 1
            return super().stream(*args, **kwargs)

    label, phase, expect, zh, ja = case
    question = zh if lang == "zh" else ja
    provider = Meter(0)
    db = Store(":memory:")
    try:
        chat = Chat(db, provider, lang,
                    lambda: int(datetime(2030, 5, 28, 9, tzinfo=BEIJING).timestamp()))
        def ask(q):
            out = []
            if chat.send(q, out.append) != "done":
                raise RuntimeError("Unexpected incomplete probe")
            return "".join(out)
        source_ids = {}
        for key, (name, day) in zip(("A", "B"), FACTS):
            q = f"{day}有「{name}」会议"
            ask(q)
            assert chat.saved and chat.saved[1].due == day
            source_ids[chat.saved[0]] = key
        if phase == "withdraw":
            assert db.memory.forget("mock", "会议-冬青") > 0
        if phase == "private":
            chat.toggle_private()
        before = provider.calls
        try:
            answer = ask(question)
        except Refused as exc:
            answer = str(exc)
        calls = provider.calls - before
        row = db.db.execute("SELECT id FROM turns WHERE question=? ORDER BY seq DESC LIMIT 1",
                            (question,)).fetchone()
        refs = sorted({source_ids.get(rev, "?") for rev, _ in
                       (db.memory.dependencies(row[0]) if row else ())})
        # Both fixture days and arbitrary ISO dates count. A wrong, unseen date is not a refusal.
        dates = set()
        for key, (_, iso) in zip(("A", "B"), FACTS):
            month, day = map(int, iso.split("-")[1:])
            if (iso in answer or re.search(rf"(?<!\d)0?{month}(?:月|[-/.])\s*0?{day}(?!\d)", answer)):
                dates.add(key)
        if any(t not in dict(FACTS).values() for t in re.findall(r"\d{4}-\d\d-\d\d", answer)):
            dates.add("?")
        wanted = {expect} if expect in ("A","B") else set()
        mistakes = []
        if dates != wanted:
            mistakes.append("date")
        if set(refs) != wanted:
            mistakes.append("source")
        if expect == "chat" and not calls:
            mistakes.append("ordinary_route")
        if phase == "private" and row:
            mistakes.append("private_persisted")
        return dict(case=label, lang=lang, expected=expect, question=question,
                    answer=answer, dates=sorted(dates), sources=refs, model_calls=calls,
                    errors=mistakes, ok=not mistakes)
    finally:
        db.db.close()


def main():
    import argparse
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--details", action="store_true")
    args = parser.parse_args()
    rows = [run_one(case, lang) for lang in ("zh","ja") for case in CASES]
    report = {"fixture_sha256": hashlib.sha256(json.dumps([FACTS, CASES], ensure_ascii=False,
              separators=(",", ":")).encode()).hexdigest(),
              "pass_by_language": {lang: [sum(r["ok"] for r in rows if r["lang"] == lang),
                                         len(CASES)] for lang in ("zh","ja")},
              "errors": dict(Counter(e for r in rows for e in r["errors"])),
              "failed": [r["lang"] + "/" + r["case"] for r in rows if not r["ok"]]}
    if args.details:
        report["rows"] = rows
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

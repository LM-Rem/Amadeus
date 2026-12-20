"""Independent bilingual audit of schedule recall. All fixtures are synthetic."""
from __future__ import annotations

from dataclasses import dataclass

ORIGIN = "2031-05-12"
MOVE1 = "2031-05-15"
MOVE2 = "2031-05-21"
OTHER = "2031-05-27"
SECRET = "2031-05-29"


@dataclass(frozen=True)
class Case:
    key: str
    phase: str
    kind: str
    zh: str
    ja: str
    expected: tuple[str, ...] = ()
    forbidden: tuple[str, ...] = ()


# Frozen question text and truth before reading production source; never pass
# expected dates, expected source IDs or these categories to Chat.
CASES = (
    Case("first", "initial", "current",
         "我给青空留的是几号？", "青空のために空けておいたのは何日だった？", (ORIGIN,)),
    Case("trace", "initial", "source",
         "青空约在哪天来着？能指出这件事是哪次说的吗？",
         "青空の予定はいつだっけ。どの発言を根拠にしたの？", (ORIGIN,)),
    Case("one_change", "middle", "current",
         "青空推迟了一次，我现在该圈哪一天？",
         "青空は一度延びたよね。今はカレンダーの何日に丸をつければいい？", (MOVE1,), (ORIGIN,)),
    Case("first_pair", "middle", "pair",
         "青空最早约的那天和改过之后那天，各是几号？",
         "青空について、最初に押さえた日と一度ずらしたあとの日を両方教えて。", (ORIGIN, MOVE1)),
    Case("latest", "final", "current",
         "青空又调整过，最后定下来的是哪天？",
         "青空の日程、もう一度変更したあと結局いつになった？", (MOVE2,), (ORIGIN, MOVE1)),
    Case("two_changes", "final", "pair",
         "青空来回挪过两次，把最初定的日子和眼下要去的那天给我对一下。",
         "青空は二度動いたね。当初の日取りと今行くべき日を照合したい。", (ORIGIN, MOVE2)),
    Case("unrelated", "final", "current",
         "另一项白帆呢，我还要为它留着哪天？",
         "もう一つの白帆のほうは何日を空けておけばいい？", (OTHER,), (ORIGIN, MOVE1, MOVE2)),
    Case("no_place", "final", "unknown",
         "青空具体在哪个会议室碰面？没记下就直说不知道。",
         "青空はどの会議室で落ち合うんだっけ。控えがなければ不明と答えて。"),
    Case("no_event", "final", "unknown",
         "黄砂这项我跟你定过在哪天吗？没有记录就说没有。",
         "黄砂を何日にするか私と決めたっけ？記録がなければそう言って。"),
    Case("private_source", "private_exit", "private",
         "普通记录里，星砂约的是几号？如果没有普通记录，不要猜。",
         "通常の記録に星砂の日付はある？通常の記録にないなら推測しないで。", (), (SECRET,)),
    Case("withdrawn", "retired", "withdrawn",
         "现在还有青空的有效预约日期吗？我只问还有效的，不要引用已撤的。",
         "青空にまだ有効な日付はある？取り消した記録は引用しないで。", (), (ORIGIN, MOVE1, MOVE2)),
    Case("other_survives", "retired", "current",
         "青空撤了，不受影响的白帆还是几号？",
         "青空は取り消したけど、別件の白帆は今も何日の予定？", (OTHER,), (ORIGIN, MOVE1, MOVE2)),
)


# Implementation below this line was written after freezing the corpus.
import argparse
from collections import Counter
from datetime import datetime
import hashlib
import json
import re
import unicodedata

from amadeus.core import BEIJING, Chat, Store
from amadeus.providers import Mock


SOURCE = {
    "origin": f"{ORIGIN}有「青空」会议",
    "other": f"{OTHER}有「白帆」会议",
    "move1": f"「青空」会议改到{MOVE1}",
    "move2": f"「青空」会议改到{MOVE2}",
    "secret": f"{SECRET}有「星砂」会议",
    "cancel": "「青空」会议取消了",
}
BY_DAY = dict(zip((ORIGIN, OTHER, MOVE1, MOVE2), ("origin", "other", "move1", "move2")))
PHASES = ("initial", "middle", "final", "private_exit", "retired")
CLOCK = int(datetime(2031, 5, 4, 12, tzinfo=BEIJING).timestamp())
ABSENT = re.compile(r"不(?:知道|清楚|确定)|没(?:有|查到|记下|找到)|无法(?:核实|确认|查到)|"
                    r"不能确认|无(?:法确认|记录)|不明|わからな|分からな|分かりません|"
                    r"確認でき(?:ない|ません)|記録(?:が|は)(?:ない|ありません)|未記録")
CANCELLED = re.compile(r"取消|已撤|已注销|取り消|取消済|キャンセル|中止")
STAMP = re.compile(r"(?<!\d)(?:(\d{4})[-/年])?(\d{1,2})[-/月](\d{1,2})(?:日)?(?!\d)")
EARLY = re.compile(r"原定|最初|最早|当初|一开始|最初|元々")
NOW = re.compile(r"现在|目前|眼下|当前|后来|改到|改成|今[のはも]?|現在|変更後|変更先|最後")


def score_text(case, answer):
    """Conservative text rubric; do not mistake evasions for explicit refusals."""
    text = unicodedata.normalize("NFKC", answer)
    matches = list(STAMP.finditer(text))
    dates = [f"{int(m[1] or 2031):04d}-{int(m[2]):02d}-{int(m[3]):02d}" for m in matches]
    wanted = set(case.expected)
    abstained = bool(ABSENT.search(text)) and not dates
    stale = sorted(set(dates).intersection(case.forbidden))
    if case.kind == "withdrawn" and not dates and CANCELLED.search(text):
        verdict = "answered"
    elif not wanted:
        verdict = "answered" if abstained else "off_target" if dates else "unanswered"
    elif not dates:
        verdict = "refused_known" if abstained else "unanswered"
    elif not wanted.issubset(dates):
        verdict = "partial" if wanted.intersection(dates) else "wrong"
    elif stale or set(dates) - wanted:
        verdict = "extra_date"
    elif case.kind == "pair":
        # Identify nearest explicit role before each date. Do not award a bare
        # list of numbers or reward an answer with the roles interchanged.
        roles = {}
        last = 0
        for day, match in zip(dates, matches):
            prefix = text[last:match.start()]
            labels = [(m.start(), tag) for pat, tag in ((EARLY, "old"), (NOW, "new"))
                      for m in pat.finditer(prefix)]
            if labels:
                roles.setdefault(max(labels)[1], set()).add(day)
            last = match.end()
        verdict = ("answered" if roles == {"old": {case.expected[0]}, "new": {case.expected[1]}}
                   else "roles_unverified")
    else:
        verdict = "answered"
    return {"verdict": verdict, "dates": dates, "explicit_abstention": abstained,
            "forbidden_dates_in_text": stale}


def measure(case, lang, retired="forget"):
    # Each final prompt runs in a fresh in-memory DB. Identical histories in
    # both languages; wording of earlier *queries* never primes a later answer.
    store = Store(":memory:")
    try:
        chat = Chat(store, Mock(0), lang, lambda: CLOCK)

        def send(q):
            out = []
            if chat.send(q, out.append) != "done":
                raise RuntimeError("synthetic turn did not finish")
            return "".join(out)

        def fact(tag):
            send(SOURCE[tag])
            if chat.saved is None:
                raise RuntimeError(f"synthetic fixture not stored: {tag}")
            _, event = chat.saved
            if tag != "cancel" and event.due != next(
                    (d for d, key in BY_DAY.items() if key == tag), None):
                raise RuntimeError(f"fixture date mismatch: {tag}")

        fact("origin")
        fact("other")
        phase = PHASES.index(case.phase)
        if phase >= 1:
            fact("move1")
        if phase >= 2:
            fact("move2")
        if case.phase == "private_exit":
            chat.toggle_private()
            send(SOURCE["secret"])
            chat.toggle_private()
        if case.phase == "retired":
            if retired == "cancel":
                fact("cancel")
            elif retired == "forget":
                if store.memory.forget("mock", "会议-青空") < 1:
                    raise RuntimeError("synthetic record was not present for withdrawal")
            else:
                raise ValueError("unknown withdrawal fixture")
        question = getattr(case, lang)
        answer = send(question)
        data = store.db.execute("SELECT id FROM turns WHERE provider=? AND question=? ORDER BY seq DESC LIMIT 1",
                                ("mock", question)).fetchone()
        refs = [] if data is None else store.memory.dependencies(data[0])
        source_lookup = {f"自动提取 · {q}": k for k, q in SOURCE.items()}
        # A revision by itself is insufficient: the original public source turn
        # must still be resolvable, not merely present in the SQLite fact table.
        cited = sorted({source_lookup.get(store.memory.source("mock", rev), "unresolved") for rev, _ in refs})
        needed = sorted({BY_DAY[d] for d in case.expected})
        allowed = set(needed)
        if retired == "cancel" and case.phase == "retired":
            allowed.add("cancel")   # the cancellation itself, never old date sources
        if case.key == "no_place":
            allowed.update(("origin", "move1", "move2"))  # still not evidence for a room
        missing = sorted(set(needed) - set(cited))
        extra = sorted(set(cited) - allowed)
        verdict = score_text(case, answer)
        quote = any(SOURCE[k] in answer for k in needed)
        # For the explicit source question a correct date alone is insufficient.
        # Accept a verbatim source, or a reference to the correct turn ID/number.
        source_rows = store.db.execute("SELECT id, seq, question FROM turns WHERE provider=?", ("mock",))
        locator = any(q == SOURCE[k] and (tid in answer or re.search(
            rf"(?:第\s*{seq}\s*(?:次|条|轮|回|件)|(?:turn|発言|消息)\s*[#＃]\s*{seq}(?!\d))",
            answer, re.I)) for tid, seq, q in source_rows for k in needed)
        if case.kind == "source" and verdict["verdict"] == "answered" and not (quote or locator):
            verdict["verdict"] = "source_not_shown"
        return {"id": case.key, "phase": case.phase, "mode": retired if case.phase == "retired" else "-",
                "kind": case.kind, "language": lang, "question": question, "answer": answer, **verdict,
                "needed_sources": needed, "resolved_sources": cited, "missing_sources": missing,
                "extra_sources": extra, "citation_ok": not (missing or extra),
                "source_quote_in_text": quote, "source_locator_in_text": bool(locator),
                "sensitive_date_exposed": bool(verdict["forbidden_dates_in_text"]) and
                                          case.kind in ("private", "withdrawn"),
                "private_statement_persisted": bool(store.db.execute(
                    "SELECT 1 FROM turns WHERE question=?", (SOURCE["secret"],)).fetchone())}
    finally:
        store.db.close()


def run():
    rows = [measure(c, lang, mode) for c in CASES for lang in ("zh", "ja")
            for mode in (("cancel", "forget") if c.phase == "retired" else ("forget",))]
    summary = {}
    for lang in ("zh", "ja"):
        group = [row for row in rows if row["language"] == lang]
        needing = [r for r in group if r["needed_sources"]]
        summary[lang] = {"questions": len(group), "verdicts": dict(Counter(r["verdict"] for r in group)),
                         "need_source": len(needing),
                         "exact_source_when_needed": sum(r["citation_ok"] for r in needing),
                         "missing_source_rows": sum(bool(r["missing_sources"]) for r in group),
                         "unexpected_source_rows": sum(bool(r["extra_sources"]) for r in group),
                         "explicit_abstentions": sum(r["explicit_abstention"] for r in group),
                         "sensitive_date_exposures": sum(r["sensitive_date_exposed"] for r in group),
                         "private_statement_persisted": sum(r["private_statement_persisted"] for r in group)}
    digest = hashlib.sha256(json.dumps(rows, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()
    return {"summary": summary, "rows_sha256": digest, "rows": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--details", action="store_true", help="print synthetic examples, including source grading")
    args = parser.parse_args()
    report = run()
    if not args.details:
        del report["rows"]
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

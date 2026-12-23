"""Ordinary, explicitly reviewed, source-bound diary drafts for the daily Web entry.

This module performs NO model calls, persistence, external access, notifications or changes to
the underlying events. A date window is an index selection, not an assertion of causality.
"""
from datetime import date, timedelta
import hashlib
import json
import re

from . import episodes, self_view, web_live_context as memory
from .web_store import _uuid

_DAYS = 7
_PER_DAY = 8
_SCAN = 128  # admitted logical chats examined per day, bounded even in a redacted history
_SELECT = 8
_DAY_MS = 86_400_000
_BJT_MS = 8 * 3_600_000
_EPOCH = date(1970, 1, 1)
_QUERY = """SELECT e.node,e.op_id,e.modified_ms,e.counter,e.body FROM events e
 WHERE """ + memory._CHAT_VISIBLE + """
 AND e.modified_ms>=? AND e.modified_ms<?
 ORDER BY e.modified_ms DESC,e.counter DESC,e.node DESC,e.op_id DESC LIMIT ?"""


def _day(value):
    if type(value) is not str or re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value) is None:
        raise ValueError("invalid_payload")
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise ValueError("invalid_payload") from None
    if not 1970 <= parsed.year <= 9998:
        raise ValueError("invalid_payload")
    return parsed


def _kind(turn):
    question = turn["user_text"]
    try:
        entry = episodes.parse(question)
    except ValueError:
        entry = None  # malformed user syntax is ordinary chat, not a labelled fact
    if isinstance(entry, episodes.Note):
        return ("更正陈述" if entry.correction else "经历陈述", entry.label, None)
    if isinstance(entry, episodes.Relation):
        return ("关联陈述", entry.left + " / " + entry.right, (entry.left, entry.right))
    try:
        request = self_view.parse(question)
    except ValueError:
        request = None
    labels = {"观点": "观点询问", "兴趣": "兴趣询问", "承诺": "承诺询问（未安排）"}
    if request and request.kind in labels:
        return labels[request.kind], request.label, None
    # A desktop-only "复议 ... #seq" cannot identify a Web operation; don't invent a link.
    return "普通对话", "", None


def _collect(db, start, span):
    days, items, current_refs = [], [], {}
    for offset in range(span):
        day = start + timedelta(days=offset)
        begin = (day - _EPOCH).days * _DAY_MS - _BJT_MS
        rows, partial = [], False
        for i, row in enumerate(db.execute(_QUERY, (begin, begin + _DAY_MS, _SCAN + 1))):
            if i >= _SCAN:
                partial = True
                break
            turn = memory._live_turn(db, row, current_refs)
            if turn is None:
                continue
            if len(rows) == _PER_DAY:
                partial = True
                break
            kind, label, relation = _kind(turn)
            source = {**memory._public_turn(turn), "kind": kind, "label": label, "reason": ""}
            rows.append({
                "source": source, "turn": turn, "day": day.isoformat(), "relation": relation,
                "version": memory._version_key(row),
            })
        rows.reverse()
        items.extend(rows)
        days.append({"day": day.isoformat(), "partial": partial, "sources": [r["source"] for r in rows]})
    return days, items


def _links(rows):
    """Return paired/grouped observations only where the selected text itself supplies evidence."""
    bases, previous_question, output = {}, {}, []
    for row in rows:
        src, t = row["source"], row["turn"]
        kind, label, oid = src["kind"], src["label"], src["op_id"]
        if kind == "经历陈述":
            bases[label] = row
        elif kind == "更正陈述" and label in bases:
            base = bases[label]
            output.append(("更正", f"两条用户原话同标「{label}」，后一条明确标为更正；以两条原文核对，不推定事实。",
                           [base["source"]["op_id"], oid]))
        elif kind == "关联陈述":
            left, right = row["relation"]
            if left in bases and right in bases:
                output.append(("关联", f"用户明确把「{left}」与「{right}」关联；关系说明只取自所选原文。",
                               [bases[left]["source"]["op_id"], bases[right]["source"]["op_id"], oid]))
        question = t["user_text"]
        if kind in ("观点询问", "兴趣询问", "承诺询问（未安排）") or question.endswith(("？", "?")):
            old = previous_question.get(question)   # exact FULL question, not a shared title/truncated excerpt
            if old is not None and old["day"] != row["day"]:
                same = (old["turn"]["assistant_zh"], old["turn"]["assistant_ja"]) == (
                    t["assistant_zh"], t["assistant_ja"])
                desc = "两次记录的答复措辞相同。" if same else "两次记录的答复措辞不同，不据此断言立场发生变化。"
                output.append(("同问", "跨日提出了完全相同的问题；" + desc, [old["source"]["op_id"], oid]))
            previous_question[question] = row
    return output


def _recommend(rows):
    """A maximum of eight editable suggestions; don't preassign emotions, beliefs or commitments."""
    indexed = {r["source"]["op_id"]: r for r in rows}
    picked = {}
    def offer(keys, reason):
        missing = [key for key in keys if key not in picked]
        if len(missing) + len(picked) <= _SELECT:
            for key in missing:
                picked[key] = reason
    for kind, _, keys in reversed(_links(rows)):
        offer(keys, {"更正": "同标签经历与显式更正", "关联": "用户明确标注的关联",
                     "同问": "跨日同问，可对照原答"}[kind])
    signals = {
        "更正陈述": "用户显式标为更正", "承诺询问（未安排）": "明确询问承诺，尚非实际安排",
        "观点询问": "用户明确询问观点", "兴趣询问": "用户明确询问兴趣",
        "关联陈述": "用户显式描述关联", "经历陈述": "用户显式记录经历",
    }
    def priority(row):
        src = row["source"]
        if src["kind"] in signals:
            return (8 - list(signals).index(src["kind"]), signals[src["kind"]])
        if any(a != op for a, _, op in row["turn"]["input_versions"]):
            return (1, "当时输入含已修订日程，不代表模型实际采用")
        return (0, "该日最近一轮有效原文（按时间取样）")
    # Cover each day if the mandatory source groups leave room. Within a day prefer
    # explicit annotations; ties go to the latest turn. Do not fill with unrelated chatter.
    seen_days = {indexed[key]["day"] for key in picked}
    by_day = {}
    for row in rows:
        score, reason = priority(row)
        if row["day"] not in by_day or score >= by_day[row["day"]][0]:
            by_day[row["day"]] = (score, row, reason)
    for day, (_, row, reason) in reversed(by_day.items()):
        if day not in seen_days:
            offer([row["source"]["op_id"]], reason)
    for row in sorted(rows, key=lambda r: (priority(r)[0], r["version"]), reverse=True):
        score, reason = priority(row)
        if score:
            offer([row["source"]["op_id"]], reason)
    for key, reason in picked.items():
        indexed[key]["source"]["reason"] = reason
    return [r["source"]["op_id"] for r in rows if r["source"]["op_id"] in picked]


def _draft(rows):
    ids = [r["source"]["op_id"] for r in rows]
    numbers = {key: n for n, key in enumerate(ids, 1)}
    evidence = _links(rows)
    observations = [{"text": text, "source_ids": keys} for _, text, keys in evidence]
    questions = []
    for kind, _, keys in evidence:
        if kind == "更正":
            questions.append({"text": "对照这次更正，还需要你澄清哪一处？", "source_ids": keys})
        elif kind == "同问":
            questions.append({"text": "两次答复中，哪些措辞值得保留或重新说明？", "source_ids": keys})
    if not observations and len({r["day"] for r in rows}) > 1:
        observations.append({"text": "以下来源跨日保留；没有选到足以断定彼此因果或观点变化的依据。",
                             "source_ids": [ids[0], ids[-1]]})
    compared = {key for kind, _, keys in evidence if kind == "更正" for key in keys}
    orphan = next((r["source"]["op_id"] for r in reversed(rows)
                   if r["source"]["kind"] == "更正陈述" and r["source"]["op_id"] not in compared), None)
    if orphan:
        questions.append({"text": "这条被标为更正；要不要补选同标签的更早原话，再核对具体改了什么？",
                          "source_ids": [orphan]})
    if not questions:
        pick = next((r for r in reversed(rows) if r["source"]["kind"] == "承诺询问（未安排）"), None)
        if pick:
            questions.append({"text": "当时的答复是提议、拒绝还是需要另行确认？此处没有安排任务。",
                              "source_ids": [pick["source"]["op_id"]]})
    lines = ["共同回顾草稿（按所选记录整理，未保存）"]
    last = None
    for row in rows:
        src = row["source"]
        if last != row["day"]:
            lines.extend(["", row["day"]])
            last = row["day"]
        idx = numbers[src["op_id"]]
        lines.append(f"[{idx}] {src['kind']} · 你：“{src['user_text']}”")
        lines.append(f"    当时的答复：“{src['assistant_zh']}”")
    for heading, group in (("从原文可以对照", observations), ("留给你核对的问题", questions)):
        if group:
            lines.extend(["", heading])
            for item in group:
                refs = " ".join(f"[{numbers[k]}]" for k in item["source_ids"])
                lines.append(f"{refs} {item['text']}")
    return {"text": "\n".join(lines), "observations": observations, "questions": questions, "source_ids": ids}


def _stamp(meta, start, end, content_id):
    # Opaque view identity, NOT an authorization token.  Bind the visible-content
    # identity to immutable node/range and mutable revision/replica watermarks.
    # A visible-page probe can check the second part without fetching any rows;
    # opening source or drafting ALWAYS recalculates the first part from actual rows.
    raw = json.dumps(["reflection127-v2", meta["identity"], meta["node"], meta["head"],
                      meta["received"], meta["revision"], start, end, content_id],
                     ensure_ascii=True, separators=(",", ":")).encode("ascii")
    return content_id + hashlib.sha256(raw).hexdigest()[:32]


def handle(pair, data):
    """Authenticated caller only. An ordinary explicit review or in-memory draft; no side effects."""
    if type(data) is not dict or data.get("action") not in ("review", "draft", "source", "validate") or data.get("mode") not in ("normal", "private"):
        raise ValueError("invalid_payload")
    draft = data["action"] == "draft"
    source = data["action"] == "source"
    validate = data["action"] == "validate"
    guarded = draft or source or validate
    keys = {"action", "mode", "start", "end"}
    if guarded:
        keys |= {"revision", "view"}
    if source or draft:
        keys.add("op_id" if source else "selected")
    if data.keys() != keys:
        raise ValueError("invalid_payload")
    start, end = _day(data["start"]), _day(data["end"])
    span = (end - start).days + 1
    if not 1 <= span <= _DAYS:
        raise ValueError("invalid_payload")
    out = {"mode": data["mode"], "start": start.isoformat(), "end": end.isoformat(),
           "days": [], "view": None, "revision": None, "draft": None, "source": None, "recommended": []}
    if data["mode"] == "private":
        if validate:
            return {"mode": "private", "revision": None, "view": None}
        return out  # No opened DB, credential, cached content, clock or ledger lookup.
    if guarded and (type(data["revision"]) is not int or data["revision"] < 0 or type(data["view"]) is not str
                    or re.fullmatch("[0-9a-f]{64}", data["view"]) is None):
        raise ValueError("invalid_payload")
    if draft or source:
        selected = data["selected"] if draft else [data["op_id"]]
        if (type(selected) is not list or not 1 <= len(selected) <= _SELECT
                or any(type(key) is not str or _uuid(key, "invalid_payload") != key for key in selected)
                or len(set(selected)) != len(selected)):
            raise ValueError("invalid_payload")

    def read(db, meta):
        if guarded and (data["revision"] != meta["revision"] or
                        _stamp(meta, out["start"], out["end"], data["view"][:32]) != data["view"]):
            raise ValueError("stale_reflection")
        if validate:
            return {"mode": "normal", "revision": meta["revision"], "view": data["view"]}
        days, rows = _collect(db, start, span)
        # Not a credential: binds the displayed review to this business DB, date range,
        # version and exact visible source versions/contents. Never send it to a model.
        material = json.dumps([(r["version"], r["turn"]["user_text"], r["turn"]["assistant_ja"],
                                r["turn"]["assistant_zh"]) for r in rows], ensure_ascii=True, separators=(",", ":"))
        view = _stamp(meta, out["start"], out["end"], hashlib.sha256(material.encode("ascii")).hexdigest()[:32])
        rec = _recommend(rows)
        prepared, original = None, None
        if draft or source:
            wanted = set(selected)
            chosen = [r for r in rows if r["source"]["op_id"] in wanted]
            if data["view"] != view or len(chosen) != len(wanted):
                raise ValueError("stale_reflection")
            if draft:
                prepared = _draft(chosen)
            else:
                src = chosen[0]["source"]
                raw, = db.execute("SELECT body FROM events WHERE node=? AND op_id=? AND action='chat' AND held=0",
                                  (src["origin"], src["op_id"])).fetchone()
                body = json.loads(raw)
                original = {**{k: src[k] for k in ("id", "op_id", "origin", "modified_ms")},
                            "user_text": body["text"], "answer": body["answer"]}
        return {**out, "revision": meta["revision"], "view": view, "days": days,
                "recommended": rec, "draft": prepared, "source": original}

    return memory._verify_and_read(pair, read)

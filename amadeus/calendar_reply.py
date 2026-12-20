"""Deterministic rendering of a date already resolved by the local calendar."""
import re
from datetime import date
import unicodedata
from .extraction import EVENT, day_at, event_key, event_parts, match_rank

JA = {"面试":"面接", "会议":"会議", "答辩":"口頭試問", "考试":"試験", "演讲":"スピーチ"}
JA_KEYS = {v:k for k,v in JA.items()}


def localized(ja, zh, lang):
    return {"zh":zh, "ja":ja, "dual":ja+"｜"+zh}[lang]


def normalize_query(question):
    text = unicodedata.normalize("NFKC", question).strip().rstrip("?。!")
    jp = re.fullmatch(rf"(?:(「\w{{1,20}}」)の?)?({'|'.join(JA_KEYS)})は(.+)", text)
    if jp:
        topic = (jp[1] or "") + JA_KEYS[jp[2]]
        for pattern, suffix in (
            ("何回(?:変更された|延期された|日程が変わった)", "改了几次"),
            ("(?:どのように|どう)変更された", "改期过程"),
            ("(?:変更の理由はそれぞれ何|なぜ変更を繰り返した)", "每次为什么改期"),
            ("(?:元々|もともと|当初|最初は?)いつ", "原定哪天"),
            ("変更前は?いつ", "改期前是哪天"),
            ("(?:今は?)?いつ|何日", "是哪天"),
            ("(?:なぜ|どうして)(?:延期|変更)された", "为什么改期"),
            ("(?:なぜ|どうして)(?:キャンセルされた|中止になった)", "为什么取消"),
        ):
            if re.fullmatch(rf"(?:{pattern})(?:の|ですか|でしたか)?", jp[3]):
                return topic + suffix
    return text


def current_reply(memory, scope, key, now, lang):
    kind, label = event_parts(key)
    hidden = memory.hidden(scope)
    candidates = memory.versions(scope, key)[:1] if label else memory.versions(scope)
    replies, evidence = [], []
    for fact in candidates:
        if fact.key in hidden or event_parts(fact.key)[0] != kind:
            continue
        if fact.due and fact.due < day_at(now).isoformat():
            continue
        if fact.origin == "manual":
            reply = localized(f"手動メモ「{fact.key}」は「{fact.value}」です。",
                              f"手动记录「{fact.key}」为「{fact.value}」。", lang)
        else:
            if not memory.plan_history(scope, fact.key):
                continue
            reply = render_items([fact], False, lang)
        replies.append(reply)
        evidence.append(fact.revision)
        if len(replies) > 5:
            return localized("どの予定ですか？", "有多项同类安排，请带上「标签」再问。", lang), ()
    if not replies:
        return localized("確認できる日程がありません。", "没有可核实的日程记录。", lang), ()
    return "\n".join(replies), tuple(evidence)


def change_summary(rows, memory, scope, now, lang, reasons):
    """Collapse adjacent equal dates, retaining the latest evidence for each date."""
    dates = []
    for row in rows:
        if row.due and (not dates or dates[-1].due != row.due):
            dates.append(row)
    count = max(0, len(dates) - 1)
    lines = [localized(f"確認できる日程変更は{count}回です。", f"能核实的改期有{count}次。", lang)]
    if dates:
        first = dates[-1].due
        if count:
            lines.append(localized(f"最初の記録は{first}です。", f"最早记录是{first}。", lang))
        if count > 4:
            lines.append(localized("直近の4回を示します。", "这里只列最近4次。", lang))
        for index in reversed(range(min(count, 4))):
            day = dates[index].due
            number = count - index
            ja, zh = f"{number}回目は{day}に変更。", f"第{number}次改到{day}。"
            if reasons:
                reason = memory.plan_reason(scope, dates[index].revision)
                if reason:
                    ja += f"理由は「{reason}」。"
                    zh += f"当时记录的原因是「{reason}」。"
                else:
                    ja += "理由は確認できません。"
                    zh += "这次没有可核实的原因。"
            lines.append(localized(ja, zh, lang))
    current = rows[0].due
    if not current:
        lines.append(localized("今はキャンセルされています。", "这项安排已取消。", lang))
    elif current < day_at(now).isoformat():
        lines.append(localized(f"最後の予定日{current}は過ぎています。", f"最后记录的日期是{current}，已过期。", lang))
    else:
        lines.append(localized(f"今の予定は{current}です。", f"现在定在{current}。", lang))
    return "\n".join(lines), tuple(row.revision for row in rows)


def history_reply(question, memory, scope, now, lang):
    """Return a local answer and its evidence, never prompt the model with old dates."""
    text = normalize_query(question)
    period = r"(?:原定|原来|最初|上一次|上次|改期前|之前|最早)"
    match = re.fullmatch(
        rf"(?:我的)?(?:({period})的?({EVENT})|({EVENT})({period}))(?:是)?(?:定在|在|安排在|改到)?"
        r"(?:哪天|哪一天|几号|什么时候)(?:的|了|来着)?(?:[,?]?现在呢)?", text)
    why = re.fullmatch(
        rf"(?:我的)?(?:({EVENT})(?:上次)?(?:为什么|为何|怎么)(?:会)?(改期|推迟|取消)了?"
        rf"|(?:为什么|为何)({EVENT})(?:会)?(改期|推迟|取消)了?"
        rf"|({EVENT})(改期|推迟|取消)的原因(?:是什么)?)", text)
    current_date = re.fullmatch(
        rf"(?:我的)?({EVENT})(?:现在)?(?:是|定在|在|改到|改在|改成|推迟到)?"
        r"(?:哪天|哪一天|几号|什么时候|何时)(?:了|来着)?", text)
    summary = re.fullmatch(
        rf"(?:我的)?({EVENT})(?:一共|总共|前后|都)?((?:改(?:期)?了?几次|改过几次)"
        r"(?:,?分别(?:为什么|是什么原因))?|(?:的)?改期过程|是怎么改期的|"
        r"每次为什么改期|每次改期的原因(?:是什么)?|历次改期原因)", text)
    if not match and not why and not current_date and not summary:
        return None, ()
    if summary:
        key = event_key(summary[1])
    elif why:
        key = event_key(why[1] or why[3] or why[5])
        cancellation = (why[2] or why[4] or why[6]) == "取消"
    elif match:
        key = event_key(match[2] or match[3])
        previous = (match[1] or match[4]) in ("上一次", "上次", "改期前", "之前")
    else:
        key = event_key(current_date[1])
    kind, label = event_parts(key)
    unknown = localized("確認できる日程がありません。", "没有可核实的日程记录。", lang)
    if memory is None:
        return unknown, ()
    if current_date and not (why or match):
        return current_reply(memory, scope, key, now, lang)
    hidden = memory.hidden(scope)
    if not label:
        candidates = [f for f in memory.versions(scope) if f.key not in hidden
                      and event_parts(f.key)[0] == kind and f.origin == "auto"]
        if len(candidates) > 1:
            return localized("どの予定ですか？", "有多项同类安排，请带上「标签」再问。", lang), ()
        if not candidates:
            return unknown, ()
        key = candidates[0].key
    if key in hidden:
        return unknown, ()
    rows = memory.plan_history(scope, key)
    if not rows:
        return unknown, ()
    if summary:
        return change_summary(rows, memory, scope, now, lang, "为什么" in summary[2] or "原因" in summary[2])
    current = rows[0]
    if why:
        reason = memory.plan_reason(scope, current.revision) if cancellation == (current.due is None) else None
        if not reason:
            return localized("直近の記録からは、その理由を確認できません。",
                             "最近一版记录里没有可核实的对应原因。", lang), (current.revision,)
        return localized(f"あなたが挙げた理由は「{reason}」です。",
                         f"你当时说的原因是「{reason}」。", lang), (current.revision,)
    earlier = [row for row in rows[1:] if row.due != current.due]
    old = next(iter(earlier), current) if previous else rows[-1]
    if not earlier:
        old = current
    lines = []
    if old != current:
        prefix = ("変更前", "变更前") if previous else ("最初の記録", "最早记录")
        lines.append(localized(f"{prefix[0]}は{old.due}です。", f"{prefix[1]}是{old.value}。", lang))
    else:
        lines.append(localized("それ以前の日程は確認できません。", "没有更早的日期记录。", lang))
    if not current.due:
        lines.append(localized("予定はキャンセルされました。", "这项安排已取消。", lang))
    elif current.due < day_at(now).isoformat():
        lines.append(localized(f"最後の予定日{current.due}は過ぎています。",
                               f"最后记录的日期是{current.value}，已过期。", lang))
    else:
        lines.append(localized(f"今の予定は{current.due}です。", f"现在定在{current.value}。", lang))
    return "\n".join(lines), (old.revision, current.revision)


def render(question, change, facts, lang):
    if change:
        if not change.due and change.value != "已取消":
            return None
        items = [change]
    elif re.search("哪天|哪一天|几号|日期|何时|什么时候|いつ|何日|日付", question):
        items = [f for f in facts if (f.due or f.value == "已取消")
                 and match_rank(f.key,question) and event_parts(f.key)[0] in JA]
    else:
        return None
    return render_items(items, change, lang)


def render_items(items, change, lang):
    lines = []
    for item in items:
        kind,label = event_parts(item.key)
        title = (f"「{label}」の" if label else "") + JA[kind]
        if item.due:
            weekday = "月火水木金土日"[date.fromisoformat(item.due).weekday()]
            ending = "ですね。" if change else "です。"
            ja = f"{title}は{item.due}（{weekday}）{ending}"
            zh = f"{item.key}的日期是{item.value}。"
        else:
            ja, zh = f"{title}はキャンセルですね。", f"{item.key}已取消。"
        lines.append(localized(ja, zh, lang))
    return "\n".join(lines) or None

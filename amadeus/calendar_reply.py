"""Deterministic rendering of a date already resolved by the local calendar."""
import re
from datetime import date
import unicodedata
from .extraction import EVENT, day_at, event_key, event_parts, match_rank

JA = {"面试":"面接", "会议":"会議", "答辩":"口頭試問", "考试":"試験", "演讲":"スピーチ"}
JA_KEYS = {v:k for k,v in JA.items()}


def localized(ja, zh, lang):
    return {"zh":zh, "ja":ja, "dual":ja+"｜"+zh}[lang]


def _comparison_query(text):
    # A comparison requests both endpoints of the same event's history.
    # Keep evidence selection, redaction and ambiguity checks in history_reply.
    compare = re.fullmatch(
        rf"(?:我的)?({EVENT})(?:最初|最早|原定|原来)(?:的?日期)?(?:和|与|跟|、)"
        r"(?:现在|目前|当前|最新)(?:的?日期)?(?:分别|各)?(?:是|在|定在|安排在)?"
        r"(?:哪天|哪一天|几号|什么时候|何时)", text)
    if compare:
        return compare[1] + "原定哪天"
    compare = re.fullmatch(
        rf"(?:(「\w{{1,20}}」)の?)?({'|'.join(JA_KEYS)})(?:の|は)?"
        r"(?:初回|最初|当初|元々)(?:の日程)?と(?:今|現在|最新)"
        r"(?:の日程|の日付)?(?:を(?:順に|それぞれ)?教えて(?:ください)?|"
        r"(?:で|は)?(?:それぞれ)?(?:いつ|何日)(?:ですか)?)", text)
    if compare:
        return (compare[1] or "") + JA_KEYS[compare[2]] + "原定哪天"
    return None


_COMPARISON_SOURCE = re.compile(
    r"(?:分别|各自)?(?:的?依据(?:是)?|根据)?哪(?:一|两|二)?条(?:消息|记录|原文)(?:能确认|可核实)?"
    r"|(?:それぞれ)?どの(?:記録|発言)(?:ですか|が根拠ですか)"
    r"|根拠(?:になった|の)(?:発言|記録)(?:も(?:教えて(?:ください)?)?)?")


def _comparison_source_query(question):
    # Only peel a short, separate evidence question from a fully matched
    # single-event comparison. Do not drop another fact request or event.
    text = unicodedata.normalize("NFKC", question).strip().rstrip("?。!")
    pair = re.fullmatch(r"([^?。!]+)[?。!]\s*(.+)", text)
    comparison = _comparison_query(pair[1].strip()) if pair else None
    if comparison:
        if _COMPARISON_SOURCE.fullmatch(pair[2]):
            return comparison, False
        if _COMPARISON_SOURCE.search(pair[2]):
            return None, True
    return None, False


def normalize_query(question):
    text = unicodedata.normalize("NFKC", question).strip().rstrip("?。!")
    comparison = _comparison_query(text)
    if comparison:
        return comparison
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


# Parse title slots from utterance syntax, not by substring search through memory.
# A missing/deleted title must remain a slot; otherwise a surviving sibling leaks.
_SPOKEN_KINDS = {**{k: k for k in JA}, **JA_KEYS, "会期": "会议", "会": "会议"}
_SPOKEN_KIND = re.compile("(?:" + "|".join(sorted(_SPOKEN_KINDS, key=len, reverse=True)) + ")")
_DATE_WORD = re.compile("几号|哪(?:一)?天|什么时候|何时|日期|日子|那天|哪日|会期|何日|いつ|日付|日取り|初版|確定版|の日")
_ASK = re.compile(r"[?？]|几号|哪(?:一)?天|何时|什么时候|いつ|何日|给我|告诉|教えて|知りたい|分かる|わかる|ある|吗|么|哪条|どれ|決ま(?:った|り)|決定した|確定した")
_SOURCE = re.compile(r"(?:依据|根据|来源|出自|哪条消息|哪条原文|哪次说|哪轮|どの(?:発言|記録)|根拠|出典)")
_FIRST = r"(?:最初|最早|原定|原来|初版|当初|元々|最初版|第一版)"
_LAST = r"(?:最后|最终|最新|当前|目前|现在|改后|后来|確定|最終|現在|今|変更後)"
_PAIR = re.compile(_FIRST + r"[^,。?!]{0,15}?(?:和|与|跟|以及|、|と)[^,。?!]{0,8}?" + _LAST)
_LEAD = re.compile(r"^(?:(?:我(?:说|问|指)的是|我想(?:查|问)|我问的是|请(?:查一下|查|告诉我)|(?:剩下|另外|之前)的?(?:那场|那次)?|关于|说|问|而是|是指|残った|残りの|ここでは|例の|聞きたいのは|残っている)\s*)+")
_JOIN = re.compile(r"(?:以及|还有|和|与|、|と)")
_NEG_JA = re.compile(r"(?:ではなく(?:て)?|じゃなく(?:て)?|でなく(?:て)?)")


# Schedule order is meaningful only between fully resolved, current dates.
_ORDER = re.compile(r"(?:哪(?:一)?(?:个|场|项|次)|哪个|谁)(?:比较|更|最|在)?(早|晚|先|后)|"
                    r"(?:どちら|どっち|どの予定)(?:が|の方が)?(先|後|早|遅)")
_LATER = re.compile(r"晚|后|後|遅")
_HONORIFIC = re.compile(r"(?:さん|さま|様|氏|君|先生|女士|同学)$")


def _slot_titles(prefix):
    """Read a coordinated noun phrase immediately left of its event noun."""
    prefix = re.split(r"[,。;:!?，；：！？]", prefix)[-1].strip()
    # Keep punctuation inside coordination (notably the Japanese enumeration 、).
    if prefix.startswith(("不是", "不要查", "别查")) and "而是" not in prefix:
        return [], True
    prefix = _NEG_JA.split(prefix)[-1]
    prefix = re.split(r"而是", prefix)[-1]
    prefix = _LEAD.sub("", prefix)
    prefix = re.sub(r"(?:との|的|の|那场|那次|这场|这次)$", "", prefix).strip()
    if not prefix:
        return [], False
    # Quoted titles are indivisible even if they contain a coordination particle.
    parts = re.split(r"(「\w{1,20}」)", prefix)
    normalized = []
    for part in parts:
        if re.fullmatch(r"「\w{1,20}」", part):
            normalized.append(part[1:-1])
        elif part:
            normalized.extend(x.strip() for x in _JOIN.split(part) if x.strip())
    if not normalized or not all(re.fullmatch(r"\w{1,20}", x) for x in normalized):
        return None, False
    return [x.casefold() for x in normalized], False


def _spoken_query(text, memory, scope, now, lang):
    confirm = re.search(r"(?:より(?:も)?(?:早い|遅い|先|後)(?:ですか)?|(?:更)?[早晚]吗)$", text)
    order = confirm or _ORDER.search(text)
    if not (order or _DATE_WORD.search(text) and _ASK.search(text)):
        return None, ()
    # Keep formatting, general knowledge and writing/translation requests out of
    # the personal calendar router. Existing handlers retain non-date questions.
    if re.search(r"日期格式|日付(?:の)?形式|翻译|翻訳|例文|造句|会议室|会議室", text):
        return None, ()
    anchor = re.compile(r"(?:的|の|那场|那次|这场|这次|」)(?P<kind>" + _SPOKEN_KIND.pattern + r")")
    matches = list(anchor.finditer(text))
    if not matches:
        return None, ()
    unknown = localized("記録から日程を確認できません。", "没有可核实的日程记录。", lang), ()
    narrow = localized("どの予定ですか？", "请指定一项安排和类型。", lang), ()
    if memory is None:
        return unknown
    keys, last_end = [], 0
    hidden = memory.hidden(scope)
    for match in matches:
        # Do not mistake the short colloquial 会 for the start of 会员 etc.
        if match["kind"] == "会" and not re.match(r"期|还|是|在|定|日|哪|几|[?。!, ]|$", text[match.end():]):
            continue
        left = text[last_end:match.start("kind")]
        # Strip an inter-clause connector before a second typed subject.
        if last_end:
            connector = r"^(?:の方が|は|比)" if confirm else r"^(?:以及|还有|和|与|及び|と|、)"
            left = re.sub(connector, "", left)
        labels, negative = _slot_titles(left)
        last_end = match.end()
        if negative or _NEG_JA.match(text[match.end():]):
            continue
        if labels is None:
            return unknown
        if not labels:
            return unknown
        for label in labels:
            prefix = _SPOKEN_KINDS[match["kind"]] + "-"
            key = prefix + label
            # An honorific can also be the final character of an actual name.
            # Never shorten quoted, explicitly hidden or already resolved titles.
            if (left.endswith("の") and "「" not in left and _HONORIFIC.search(label)
                    and key not in hidden and not memory.plan_history(scope, key)):
                key = prefix + _HONORIFIC.sub("", label)
            keys.append(key)
    if not last_end:
        return None, ()
    if not keys:
        return unknown
    # Decline incomplete multi-subject comparisons, including any trailing
    # quoted subject or an unbound second event kind. Never emit partial dates.
    tail = text[last_end:]
    if re.search(r"」|(?:和|与|还有|以及|と|や)(?:\w{0,15})(?:" + "|".join((*JA, *JA_KEYS)) + r")", tail):
        return narrow
    # A dangling coordination after a typed subject does not authorize returning
    # its date alone. Distinguish a paired date attribute from another subject.
    if re.match(r"\s*(?:和|与|跟|还有|以及|と|や)\s*(?!当前|现在|日期|日付|今|現在)", tail):
        return narrow
    keys = list(dict.fromkeys(keys))
    if len(keys) > 1 and not order and not re.search(r"分别|两场|各|都|每|それぞれ|両方|両者|各々", text):
        return narrow
    if len(keys) > 5:
        return narrow
    # Resolve all slots before disclosing the first date or evidence reference.
    if any(key in hidden or not memory.plan_history(scope, key) for key in keys):
        return unknown
    if order:
        if len(keys) < 2:
            return narrow
        if confirm and (len(keys) != 2 or len(matches) != 2 or tail != confirm[0]):
            return narrow
        # Comparisons use only latest, active, supported revisions. Do not rely
        # on insertion order or a shared ancestor; same-day is a real tie.
        latest = [(key, memory.plan_history(scope, key)[0]) for key in keys]
        if any(not r.due or r.due < day_at(now).isoformat() for _, r in latest):
            return unknown
        later = bool(_LATER.search(order[0]))
        day = (max if later else min)(row.due for _, row in latest)
        winners = "、".join("「"+event_parts(k)[1]+"」" for k, r in latest if r.due == day)
        refs = tuple(r.revision for _, r in latest)
        if confirm:
            if latest[0][1].due == latest[1][1].due:
                return localized(f"同じ日です（{day}）。", f"两项都在同一天（{day}）。", lang), refs
            yes = latest[0][1].due == day
            ja, zh = ("はい", "是的") if yes else ("いいえ", "不是")
            return localized(f"{ja}、{winners}の方が{'遅い' if later else '早い'}です（{day}）。",
                             f"{zh}，{winners}更{'晚' if later else '早'}（{day}）。", lang), refs
        edge_zh, edge_ja = ("最晚", "最も遅い") if later else ("最早", "最も早い")
        return localized(f"{edge_ja}のは{winners}（{day}）です。",
                         f"{edge_zh}的是{winners}（{day}）。", lang), refs
    first = re.search(_FIRST, text)
    last = re.search(_LAST + r"|結局|结局", text)
    # Single endpoint and paired endpoint requests have different evidence sets.
    # An ambiguous combination is not a license to emit the full history.
    origin_only = first and not last
    if origin_only and re.search(r"不要|别查|不必|ではなく|要らない", text):
        return narrow
    replies, evidence = [], []
    for key in keys:
        if _PAIR.search(text):
            reply, refs = history_reply(key + "原定哪天", memory, scope, now, lang)
        elif origin_only:
            oldest = memory.plan_history(scope, key)[-1]
            if not oldest.due:
                return unknown
            reply = localized(f"最初の記録は{oldest.due}です。", f"最早记录是{oldest.due}。", lang)
            refs = (oldest.revision,)
        else:
            reply, refs = current_reply(memory, scope, key, now, lang)
        if not refs:
            return unknown
        if _SOURCE.search(text):
            numbers = [memory.plan_source_number(scope, ref) for ref in dict.fromkeys(refs)]
            if any(n is None for n in numbers):
                return unknown
            ids = ", ".join(f"#{n}" for n in numbers)
            reply += "\n" + localized(f"根拠は発言 {ids} です。", f"依据是消息 {ids}。", lang)
        replies.append(reply)
        evidence.extend(refs)
    return "\n".join(replies), tuple(dict.fromkeys(evidence))


def named_query(text, memory, scope, now, lang):
    """Resolve a conversational date comparison only for a unique visible label."""
    if len(text) > 160:
        return None, ()
    parsed = _spoken_query(text, memory, scope, now, lang)
    if parsed[0] is not None:
        return parsed
    compare = (re.search("最初|最早|原定|当初|元々", text)
               and re.search("现在|目前|当前|眼下|改过|改后|后来|現在|今|変更後|ずらした", text)
               and re.search("日期|日子|日程|几号|哪天|哪一天|那天|日付|何日|日取り|た日|いつ", text))
    source = (re.search("哪次说|哪条消息|哪条原文|哪轮|どの発言|どの記録", text)
              and re.search("日期|日程|几号|哪天|哪一天|何日|いつ", text))
    guarded_date = (re.search("记录|記録|有效|有効", text)
                    and re.search("几号|哪天|日期|何日|日付", text)
                    and re.search("不[要必]猜|没有|已撤|推測しない|なければ|取り消", text))
    place = re.search("哪个会议室|哪间会议室|どの会議室", text) and re.search("不知|没记|记录|控え|不明", text)
    if not (compare or source or guarded_date or place):
        return None, ()
    unknown = localized("記録から日程を確認できません。", "没有可核实的日程记录。", lang)
    # The date words also appear in editing/formatting requests. Without
    # an appointment anchor or a matched label they do not select memory.
    quoted = {v.casefold() for v in re.findall(r"「([^「」]+)」", text)}
    outside = re.sub(r"「[^「」]*」", " ", text)
    aliases = {**{k:k for k in JA}, **JA_KEYS, "开会":"会议"}
    kinds = {kind for term, kind in aliases.items() if term in outside}
    domain = bool(kinds or quoted or re.search(
        "预约|安排|行程|日程|定过|约在|予定|約束|決めた|有効な日付", text))
    unspecified = localized("どの予定ですか？", "请指定一项安排和类型。", lang), ()
    if len(kinds) > 1 or len(quoted) > 1:
        return unspecified
    if memory is None:
        return (unknown, ()) if domain or guarded_date else (None, ())
    hidden = memory.hidden(scope)
    matches = []
    folded = text.casefold()
    near_title = False
    for fact in memory.versions(scope):
        _, label = event_parts(fact.key)
        if (not label or fact.key in hidden or fact.origin != "auto"
                or len(label) < 2 and "「"+label+"」" not in text):
            continue
        # Avoid treating a project-name prefix as a match for a longer title.
        near_title |= label in folded
        token = re.escape(label)
        if re.search(rf"(?:「{token}」|(?:^|[ ,、:]){token}(?=最初|最早|原定|原来|当初|元々|の|は|に|约在|约的|来回|改期|改到|推迟|具体|的|[ ,、:]|$))", folded):
            matches.append(fact.key)
    if not matches:
        # A fragment must not fall through to the looser generic fact retrieval.
        return (unknown, ()) if domain or guarded_date or near_title else (None, ())
    # A shared title is not proof of kind. Never borrow a differently
    # typed event's date, or treat one of two compared labels as the answer.
    if len({event_parts(key)[1] for key in matches} | quoted) > 1:
        return unspecified
    if kinds:
        matches = [key for key in matches if event_parts(key)[0] in kinds]
        if not matches:
            return unknown, ()
    if place and matches:
        return localized("日程の記録から会議室は確認できません。", "仅凭日程记录无法确认会议室。", lang), ()
    if guarded_date and not (source or compare):
        # Never disclose an unrelated schedule when checking a missing title.
        if len(matches) == 1:
            return current_reply(memory, scope, matches[0], now, lang)
    if len(matches) != 1:
        if matches:
            return localized("どの予定ですか？", "请指定一项安排和类型。", lang), ()
        return unknown, ()
    key, = matches
    if compare:
        return history_reply(key + "原定哪天", memory, scope, now, lang)
    reply, refs = current_reply(memory, scope, key, now, lang)
    if refs:
        number = memory.plan_source_number(scope, refs[0])
        if number is not None:
            reply += "\n" + localized(f"根拠は発言 #{number} です。", f"依据是消息 #{number}。", lang)
    return reply, refs


def history_reply(question, memory, scope, now, lang):
    """Return a local answer and its evidence, never prompt the model with old dates."""
    comparison_source, mixed = _comparison_source_query(question)
    if mixed:
        return localized("予定と根拠を一件ずつ確認してください。",
                         "请分别核对每一项日程及其来源。", lang), ()
    text = comparison_source or normalize_query(question)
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
        return named_query(text, memory, scope, now, lang)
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
    if comparison_source:
        current_number = memory.plan_source_number(scope, current.revision)
        first_number = memory.plan_source_number(scope, old.revision) if old != current else None
        if current_number is None or (old != current and first_number is None):
            return unknown, ()
        if first_number is None:
            lines.append(localized(f"現在の状態の根拠は発言 #{current_number} です。",
                                   f"当前状态依据是消息 #{current_number}。", lang))
        else:
            lines.append(localized(
                f"最初の根拠は発言 #{first_number}、現在の状態の根拠は発言 #{current_number} です。",
                f"原定记录依据是消息 #{first_number}，当前状态依据是消息 #{current_number}。", lang))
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

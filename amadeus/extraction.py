"""Conservative extraction of first-person preferences and dated plans."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import re
import unicodedata

ZONE = timezone(timedelta(hours=8))
WEEK = "一二三四五六日"
WHEN = r"(?:今天|明天|后天|(?:本|下)?(?:周|星期)[一二三四五六日天]|\d{4}-\d{2}-\d{2})"
KIND = r"(?:面试|考试|答辩|会议|开会|演讲)"
EVENT = rf"(?:「[\w]{{1,20}}」的?{KIND}|{KIND}(?:-[\w]{{1,20}})?)"
DRINK = r"(?:咖啡|红茶|绿茶|奶茶|牛奶|茶|可乐)"
ALIASES = {
    "面试": ("面接", "interview"), "会议": ("开会", "会議"),
    "考试": ("試験",), "咖啡": ("コーヒー", "珈琲", "coffee"),
    "红茶": ("紅茶",), "绿茶": ("緑茶",), "茶": ("お茶",),
    "牛奶": ("牛乳",), "称呼": ("怎么叫我", "怎么称呼我"),
}
PREVIOUS = ("上一句", "上句", "前の発言", "刚才说", "上次说")


@dataclass(frozen=True)
class Update:
    key: str
    value: str
    due: str | None = None
    modifies: bool = False
    reason: str | None = None


def event_parts(key):
    kind, _, label = key.partition("-")
    return (kind,label) if re.fullmatch(KIND,kind) else (None,None)


def event_key(raw):
    match = re.fullmatch(rf"「(\w+)」的?({KIND})", raw)
    if match:
        raw = match[2]+"-"+match[1]
    return re.sub("^开会","会议",raw).casefold()


def day_at(at):
    return datetime.fromtimestamp(at, ZONE).date()


def resolve(text, today):
    if text in ("今天", "明天", "后天"):
        return today + timedelta(days=("今天", "明天", "后天").index(text))
    if "-" in text:
        return date.fromisoformat(text)
    gap = WEEK.index(text[-1].replace("天", "日")) - today.weekday()
    if text.startswith("下"):
        gap += 7
    elif not text.startswith("本"):
        gap %= 7
    return today + timedelta(days=gap)


def split_reason(question):
    text = unicodedata.normalize("NFKC", question).strip().rstrip("。!.")
    cause = r"([\w -]{1,60})"
    before = re.fullmatch(rf"因为{cause},(?:所以)?(.+)", text)
    after = re.fullmatch(rf"(.+),因为{cause}", text)
    if before:
        reason, statement = before.groups()
    elif after:
        statement, reason = after.groups()
    else:
        return text, None
    if not reason.strip() or re.search("如果|假如|可能|也许|要是|是不是|不确定|好像|据说", reason):
        return text, None
    return statement.strip(), reason.strip()


def extract(question, at, previous=None):
    text, reason = split_reason(question)
    if reason and not re.search(rf"(?:(?:改到|改成|改在|推迟到){WHEN}了?|取消了)$", text):
        return None
    pref = re.fullmatch(rf"我(?:现在|已经)?(不再喜欢|不喜欢|喜欢)(?:喝)?({DRINK})(?:了)?", text)
    if pref:
        return Update(pref[2], "喜欢" if pref[1] == "喜欢" else "不喜欢")
    if re.fullmatch("我(?:已经)?戒(?:掉)?咖啡了", text):
        return Update("咖啡", "已戒咖啡")
    if re.fullmatch("我(?:现在)?不(?:再)?喝咖啡了", text):
        return Update("咖啡", "不再饮用")
    if previous and re.fullmatch(rf"(?:(?:改到|改成|改在|推迟到){WHEN}了?|取消了)", text):
        text = previous + text
    cancel = re.fullmatch(rf"(?:我的)?({EVENT})(?:已经)?取消了", text)
    if cancel:
        return Update(event_key(cancel[1]), "已取消", modifies=True, reason=reason)
    match = re.fullmatch(rf"(?:我)?({WHEN})(?:有|要|有一场|参加)({EVENT})", text)
    if match:
        when, topic = match.groups()
    else:
        match = re.fullmatch(rf"(?:我的)?({EVENT})(?:是在|在|改到|改成|改在|定在|推迟到)({WHEN})(?:了)?", text)
        if not match:
            return None
        topic, when = match.groups()
    try:
        due = resolve(when, day_at(at))
    except ValueError:
        return None
    if due < day_at(at):
        return None
    day = due.isoformat()
    modifies = bool(re.search(rf"(?:改到|改成|改在|推迟到){WHEN}了?$", text))
    return Update(event_key(topic), f"{day}（周{WEEK[due.weekday()]}）", day, modifies, reason)


def match_rank(key, question):
    text = unicodedata.normalize("NFKC", question).casefold()
    kind,label = event_parts(key)
    if label:
        if label in text:
            return 2
        return int(bool(match_rank(kind,text)))
    if key == "茶" and any(k in text for k in ("红茶", "奶茶", "绿茶", "紅茶", "緑茶")):
        return 0
    if key in text:
        return 2
    return int(any(alias in text for alias in ALIASES.get(key, ())))

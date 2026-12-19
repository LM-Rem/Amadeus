"""Inspect delivered statements as persona utterances, not facts or actions."""
from dataclasses import dataclass
import re

from .episodes import label_key, usable_body
from .timeline import Episode

PATTERN = re.compile(r"问(观点|兴趣|承诺)「([^」]+)」[：:] *(.*)")
PREFIXES = ("问观点「", "问兴趣「", "问承诺「")
ALLOWED = ("ollama", "mock")
HINTS = {
    "观点": "给出你在这个具体问题上的个人判断和理由。分开用户陈述、推断与你的立场；不把猜测当事实。",
    "兴趣": "描述这个话题中具体吸引你的地方，或坦诚不感兴趣。不要捏造身体感受、做过的事情或共同回忆。",
    "承诺": "只给出你愿在当前对话里做的事，或清楚标成建议。没有后台提醒、发送、浏览或其他工具；不答应将来自动执行，不声称已执行。",
}
PAGE = 12


@dataclass(frozen=True)
class Inquiry:
    kind: str
    label: str
    question: str


def reserved(question):
    return question.lstrip().startswith(PREFIXES)


def parse(question):
    if not reserved(question):
        return None
    match = PATTERN.fullmatch(question.strip())
    if not match:
        raise ValueError("格式：问观点「标签」：问题；也可用问兴趣或问承诺。")
    kind, label, body = match.groups()
    return Inquiry(kind, label_key(label), usable_body(body))


def safe_tag(question):
    try:
        record = parse(question)
    except ValueError:
        return None
    return record.label if record else None


@dataclass(frozen=True)
class Statement:
    source: Episode
    inquiry: Inquiry
    version: str
    lang: str


def statements(db, scope, version, label, before=None, *, limit=PAGE + 1):
    if scope not in ALLOWED:
        raise ValueError("自我记录只支持本机 Ollama 或普通离线模拟。")
    key = label_key(label)
    bound = before if before is not None else 9223372036854775807
    rows = db.execute("""
        SELECT t.seq, et.recorded, t.question, t.answer, t.status, t.card, t.lang
        FROM turns t JOIN episode_time et ON et.turn=t.id
        WHERE t.provider=? AND t.seq<? AND t.card=? AND t.status='done'
          AND t.answer<>'' AND self_topic(t.question)=?
          AND NOT EXISTS (SELECT 1 FROM pictures p WHERE p.turn=t.id)
        ORDER BY t.seq DESC LIMIT ?""", (scope, bound, version, key, limit))
    return [Statement(Episode(*r[:5]), parse(r[2]), r[5], r[6]) for r in rows]

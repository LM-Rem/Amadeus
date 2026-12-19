"""On-demand topic review from local user statements. No stored inferences."""
from dataclasses import dataclass
import re

from .extraction import day_at
from .self_view import ALLOWED
from .timeline import canonical

WINDOW = 500
TIME = r"(?:今天|昨天|前天|刚刚|刚才|明天|这周|上周|最近|上午|下午|晚上|终于|已经|又|正在)"
TOPIC = r"[\w-]{2,24}"
REPORT = re.compile(
    rf"(?P<revision>更正一下[，,：:]|我说错了[，,：:])?"
    rf"{TIME}*(?:我们|我)?{TIME}*"
    rf"(?:(?P<verb>还没完成|还没做完|准备做|打算做|计划做|开始做|开始了|完成了|做完了|提交了|取消了|放弃了|在做)"
    rf"(?P<object>{TOPIC})|(?P<subject>{TOPIC}?){TIME}*"
    r"(?P<state>还没完成|还没做完|做完了|完成了|通过了|失败了|取消了|暂停了|提交了|开始了))"
)
COMMENT = re.compile(rf"{TIME}*我(?P<kind>觉得|猜|估计|认为)(?P<topic>{TOPIC}?)(?:可能|应该|大概|很|太|挺|有点|不太).+")
UNSAFE = re.compile(r"如果|假如|假设|比如|例如|据说|听说|小说|故事|他说|她说|可能|也许|大概|应该|以为|希望|是否|并非|不是|不要|没有|别把|并没|想象|[？?吗呢吧]")
PENDING = {"还没完成", "还没做完", "准备做", "打算做", "计划做", "开始做", "开始了", "在做"}


@dataclass(frozen=True)
class Report:
    topic: str
    kind: str
    pending: bool | None


def detect(text):
    text = text.strip()
    if len(text) > 160 or not text.isprintable():
        return None
    clause = text.rstrip("。！!")
    if re.search(r"[？?。！!；;「」“”]", clause):
        return None
    comment = COMMENT.fullmatch(clause)
    if comment:
        kind = "推测" if comment["kind"] in ("猜", "估计") else "评价"
        return Report(canonical(comment["topic"]), kind, None)
    if UNSAFE.search(clause):
        return None
    # Preserve the reason verbatim. Never infer a cause from adjacent turns.
    if clause.startswith("因为"):
        reason, sep, clause = clause.partition("，所以")
        if not sep or len(reason) <= 2:
            return None
    match = REPORT.fullmatch(clause)
    if not match:
        return None
    topic = match["object"] or match["subject"]
    if re.search(r"没|不|说|想|猜|觉得|认为|估计|或|如果|等到|能否|会不会|计划做|完成了|还要", topic):
        return None
    verb = match["verb"] or match["state"]
    kind = "更正" if match["revision"] else "自述"
    return Report(canonical(topic), kind, verb in PENDING)


@dataclass(frozen=True)
class Evidence:
    seq: int
    stamp: int
    text: str
    report: Report


def review_threads(db, scope, now):
    if scope not in ALLOWED:
        raise ValueError("自然经历只支持普通本机模式。")
    rows = db.execute("""
        SELECT t.seq, et.recorded, t.question
        FROM turns t JOIN episode_time et ON et.turn=t.id
        WHERE t.provider=? AND t.status='done' AND et.recorded<=?
          AND NOT EXISTS (SELECT 1 FROM pictures p WHERE p.turn=t.id)
        ORDER BY t.seq DESC LIMIT ?""", (scope, now, WINDOW))
    groups = {}
    for seq, stamp, text in rows:
        report = detect(text)
        if report:
            groups.setdefault(report.topic, []).append(Evidence(seq, stamp, text, report))
    return groups


def format_threads(groups):
    lines = [f"最近 {WINDOW} 条已完成的本机文字记录 · 日期为记录日（北京时间）",
             "按同名主题归组，可能误判。仅供核对，未安排提醒。"]
    if not groups:
        lines.append("暂无匹配的经历。试试「我开始做北辰原型了」中的「我开始做北辰原型」。")
    for topic, items in groups.items():
        latest = next((i for i in items if i.report.pending is not None), None)
        lines.extend(("", f"「{topic}」"))
        if latest and latest.report.pending:
            lines.append(f"可跟进 · 现在有新进展吗？（依据 #{latest.seq}）")
        for item in items:
            lines.append(f"#{item.seq} · {day_at(item.stamp)} · {item.report.kind}  {item.text}")
    return "\n".join(lines)

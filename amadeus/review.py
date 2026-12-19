"""On-demand period summaries from scoped, source-backed revisions."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .extraction import ZONE, day_at, split_reason
from .self_view import ALLOWED
from .threads import CONTEXT_SECONDS, Evidence, paused, project_rows
from .timeline import canonical

PERIODS = {"day": "日", "week": "周", "month": "月", "year": "年"}


@dataclass(frozen=True)
class Change:
    revision: int
    value: str
    at: int
    latest: bool
    due: str | None
    reason: str | None

    def describe(self):
        cause = f"（当时说明「{self.reason}」）" if self.reason else ""
        return f"{day_at(self.at):%m-%d} #{self.revision} {self.value}{cause}"


@dataclass(frozen=True)
class Topic:
    key: str
    summary: str
    revisions: tuple[int, ...]


@dataclass(frozen=True)
class Project:
    key: str
    sources: tuple[Evidence, ...]

    @property
    def summary(self):
        def describe(item):
            r = item.report
            if r.part:
                label = f"「{r.part}」当时未完成"
            elif r.kind == "更正":
                label = f"更正 · {r.action}"
            else:
                label = r.action or r.kind
            return f"{item.event_day:%m-%d} #{item.seq} {label}"

        states = [item for item in self.sources if item.report.pending is not None]
        if not states:
            return f"{describe(self.sources[-1])} · 无明确状态"
        text = describe(states[0])
        if len(states) > 1:
            text += " → " + describe(states[-1])
        return f"{text}（共 {len(self.sources)} 条）"

    def details(self):
        lines = ["按自述日排列，原文日期为北京时间。邻近续句仅供核对。"]
        for item in self.sources:
            r = item.report
            link = f" · 可能续接 #{r.anchor}" if r.anchor else ""
            lines.append(f"#{item.seq} · {item.date_label()} · {r.kind}{link}\n{item.text}")
        return "\n\n".join(lines)


def projects(memory, scope, start, stop, now):
    if scope not in ALLOWED:
        return ()
    db = memory.db
    # Include a short lookback so a conversation crossing midnight keeps
    # its anchor. Do not display an out-of-period statement in the review.
    rows = db.execute("""
        SELECT t.seq, et.recorded, t.question
        FROM episode_time et CROSS JOIN visible_context t ON t.id=et.turn
        WHERE et.recorded>=? AND et.recorded<? AND et.recorded<=? AND t.provider=?
          AND NOT EXISTS (SELECT 1 FROM pictures p WHERE p.turn=t.id)
        ORDER BY t.seq""", (start - CONTEXT_SECONDS, stop, now, scope))
    hidden = {canonical(key) for key in memory.hidden(scope)}
    groups = project_rows(row for row in rows if not any(key in canonical(row[2]) for key in hidden))
    if not groups:
        return ()
    # Privacy instructions apply across periods. Retrieve only controls,
    # never bring subsequent project progress into an earlier summary.
    controls = project_rows(db.execute("""
        SELECT t.seq, et.recorded, t.question
        FROM turns t JOIN episode_time et ON et.turn=t.id
        WHERE t.provider=? AND t.status='done' AND et.recorded<=?
          AND (instr(t.question,'撤回关于') OR instr(t.question,'别再问')
            OR instr(t.question,'别再提') OR instr(t.question,'不要再问')
            OR instr(t.question,'不要再提') OR instr(t.question,'可以继续问'))
          AND NOT EXISTS (SELECT 1 FROM pictures p WHERE p.turn=t.id)
        ORDER BY t.seq""", (scope, now)))

    def suppressed(label, seq):
        events = controls.get(canonical(label), ())
        return paused(events) or any(i.report.kind == "撤回" and i.seq >= seq for i in events)

    result = []
    for topic, items in groups.items():
        kept = [i for i in items if start <= i.stamp < stop
                and i.report.kind not in ("撤回", "暂停跟进", "恢复跟进")
                and not suppressed(topic, i.report.anchor or i.seq)
                and not (i.report.part and suppressed(i.report.part, i.seq))]
        if kept:
            result.append(Project(topic, tuple(sorted(kept, key=lambda i: i.order))))
    return tuple(sorted(result, key=lambda p: p.sources[-1].order, reverse=True))


@dataclass(frozen=True)
class Review:
    period: str
    anchor: date
    start: date
    stop: date
    topics: tuple[Topic, ...]
    projects: tuple[Project, ...] = ()

    @property
    def title(self):
        return f"{PERIODS[self.period]}回顾 · {self.start} 至 {self.stop - timedelta(days=1)} · 北京时间"


def bounds(period, anchor):
    if period == "day":
        return anchor, anchor + timedelta(days=1)
    if period == "week":
        start = anchor - timedelta(days=anchor.weekday())
        return start, start + timedelta(days=7)
    if period == "month":
        start = anchor.replace(day=1)
        return start, (start + timedelta(days=32)).replace(day=1)
    if period == "year":
        return date(anchor.year, 1, 1), date(anchor.year + 1, 1, 1)
    raise ValueError("周期可选 day、week、month、year。")


def review(memory, scope, now, period="week", anchor=None):
    today = day_at(now)
    try:
        focus = date.fromisoformat(anchor) if anchor else today
        start, stop = bounds(period, focus)
    except (ValueError, OverflowError) as exc:
        raise ValueError("请输入 day、week、month 或 year，日期格式为 YYYY-MM-DD。") from exc

    def midnight(day):
        return int(datetime.combine(day, datetime.min.time(), ZONE).timestamp())

    # Pick the latest revision globally before checking its source. A broken
    # correction must not make a superseded value look current again.
    rows = memory.db.execute("""
        SELECT f.name, f.revision, f.value, f.recorded, f.revision = (
            SELECT max(v.revision) FROM facts v WHERE v.scope=f.scope AND v.name=f.name),
            x.due, t.question
        FROM facts f LEFT JOIN extraction x USING(revision)
        LEFT JOIN turns t ON t.id=x.source AND t.provider=f.scope AND t.status='done'
        WHERE f.scope=? AND f.recorded>=? AND f.recorded<? AND f.recorded<=?
          AND (x.revision IS NULL OR t.id IS NOT NULL)
          AND NOT EXISTS (SELECT 1 FROM quiet_topics q WHERE q.scope=f.scope AND q.name=f.name)
        ORDER BY f.revision DESC""", (scope, midnight(start), midnight(stop), now))
    groups = {}
    for key, rev, value, at, latest, due, question in rows:
        reason = split_reason(question)[1] if question and (due or value == "已取消") else None
        groups.setdefault(key, []).append(Change(rev, value, at, latest, due, reason))

    topics = []
    for key, changes in groups.items():
        last = changes[0]
        summary = last.describe()
        if len(changes) > 1:
            summary = f"{changes[-1].describe()} → {summary}（共 {len(changes)} 版）"
        if not last.latest:
            summary += " · 已有后续修订"
        elif last.due:
            summary += " · 已过期" if last.due < today.isoformat() else " · 待办"
        topics.append(Topic(key, summary, tuple(row.revision for row in reversed(changes))))
    return Review(period, focus, start, stop, tuple(topics),
                  projects(memory, scope, midnight(start), midnight(stop), now))

"""On-demand period summaries from scoped, source-backed revisions."""
from dataclasses import dataclass
from datetime import date, datetime, timedelta

from .extraction import ZONE, day_at, split_reason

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
class Review:
    period: str
    anchor: date
    start: date
    stop: date
    topics: tuple[Topic, ...]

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
    return Review(period, focus, start, stop, tuple(topics))

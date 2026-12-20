"""Prepare a local, non-sending draft for one verified agenda entry."""
from dataclasses import dataclass
from .core import Refused
from .threads import ALLOWED


@dataclass(frozen=True)
class Entry:
    key: str
    due: str
    revision: int
    source: str
    seq: int

    @property
    def token(self):
        return self.revision, self.source


def _ordinary(scope, private):
    if private or not isinstance(scope, str) or scope not in ALLOWED:
        raise Refused("会前简报仅适用于普通本机模式。")


def _entry(store, scope, fact):
    row = store.db.execute(
        """SELECT v.id,v.seq FROM extraction x JOIN visible_context v ON x.source=v.id
           WHERE x.revision=? AND v.provider=?""", (fact.revision, scope)).fetchone()
    if row:
        return Entry(fact.key, fact.due, fact.revision, *row)
    return None


def entries(store, scope, now, *, private=False):
    _ordinary(scope, private)
    for fact in store.memory.agenda(scope, now):
        entry = _entry(store, scope, fact)
        if entry is not None:
            yield entry


def recent(store, scope, now, *, private=False):
    from itertools import islice
    return tuple(islice(entries(store, scope, now, private=private), 3))


def current(store, scope, now, token, *, private=False):
    """Read-only revalidation for the exact source and active revision."""
    _ordinary(scope, private)
    if (type(token) is not tuple or len(token) != 2
            or type(token[0]) is not int or token[0] <= 0
            or type(token[1]) is not str or not 1 <= len(token[1]) <= 256
            or not token[1].isprintable() or type(now) is not int):
        raise Refused("简报来源无效，请刷新侧栏后重选。")
    try:
        agenda = store.memory.agenda(scope, now)
    except (OverflowError, OSError, ValueError) as exc:
        raise Refused("简报日期无效，请刷新侧栏后重选。") from exc
    # recent() is only the sidebar's projection, not an authority boundary.
    fact = next((candidate for candidate in agenda if candidate.revision == token[0]), None)
    entry = _entry(store, scope, fact) if fact is not None else None
    if entry is None or entry.token != token:
        raise Refused("这条安排已变化、暂停或撤回，请刷新侧栏后重选。")
    return entry


def render(store, scope, now, token, *, private=False):
    entry = current(store, scope, now, token, private=private)
    return (
        f"会前准备 · {entry.key}\n"
        f"日期：{entry.due}（北京时间）\n"
        f"来源：原文 #{entry.seq} · 修订 #{entry.revision}\n\n"
        "希望达成的目标：［填写］\n"
        "待带资料或链接：［填写］\n"
        "想确认的问题：［填写］\n"
        "会前最后一步：［填写］\n"
    )


def date_report(store, scope, now, token, *, private=False):
    """Show only the current continuous plan, with the user's actual dated statements."""
    entry = current(store, scope, now, token, private=private)
    versions = store.memory.plan_history(scope, entry.key)
    if not versions or versions[0].revision != entry.revision or versions[0].due != entry.due:
        raise Refused("无法核对这项安排，请刷新工作侧栏。")
    lines = [f"{entry.key} · 北京时间", f"当前日期  {entry.due}"]
    previous = next((row for row in versions[1:] if row.due != entry.due), None)
    if previous:
        lines.append(f"最早可核对日期  {versions[-1].due}")
        if previous.due != versions[-1].due:
            lines.append(f"上次变更前  {previous.due}")
    else:
        lines.append("没有可核对的其他日期。")
    lines.append("以下按修订从新到旧排列，旧日期不代表待办。")
    # Keep the earliest and previous distinct date even after many restatements.
    selected = list(versions[:8])
    for row in (previous, versions[-1]):
        if row and row not in selected:
            selected.append(row)
    last_index = -1
    for row in selected:
        index = versions.index(row)
        if index > last_index + 1:
            lines.append(f"\n中间省略 {index - last_index - 1} 条修订")
        last_index = index
        # visible_context intentionally drops superseded evidence. This explicit
        # history view still excludes paused topics and unfinished statements.
        source = store.db.execute(
            """SELECT v.id,v.seq,v.question FROM extraction x
               JOIN turns v ON v.id=x.source AND v.status='done'
               WHERE x.revision=? AND v.provider=? AND x.due=? AND NOT EXISTS (
                   SELECT 1 FROM evidence e JOIN facts f ON f.revision=e.revision
                   JOIN quiet_topics q ON q.scope=f.scope AND q.name=f.name
                   WHERE e.turn=v.id)""",
            (row.revision, scope, row.due)).fetchone()
        if not source or (index == 0 and source[0] != entry.source):
            raise Refused("安排来源已变化，请刷新工作侧栏。")
        reason = store.memory.plan_reason(scope, row.revision)
        lines.append(f"\n{row.due} · 修订 #{row.revision} · 原文 #{source[1]}")
        if reason:
            lines.append(f"记录的原因  {reason}")
        lines.append(source[2])
    return "\n".join(lines)

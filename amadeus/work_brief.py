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

"""An opt-in, read-on-open projection of eligible local follow-ups."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from .core import Refused
from .followup import Candidate, preview
from .extraction import ZONE, day_at
from .threads import ALLOWED, detect, paused, review_threads
from .timeline import canonical
from .work_brief import Entry, entries


@dataclass(frozen=True)
class Hold:
    entry: Entry
    until: int

    @property
    def token(self):
        return (*self.entry.token, self.until)


@dataclass(frozen=True)
class Inbox:
    enabled: bool
    candidate: Candidate | None
    reason: str
    token: tuple[str, ...] = ()
    agenda: Entry | None = None
    source_ids: tuple[str, ...] = ()
    valid_until: int | None = None
    holds: tuple[Hold, ...] = ()
    can_wait_hour: bool = False
    can_wait_day: bool = False

    @property
    def has_item(self):
        return self.candidate is not None or self.agenda is not None


@dataclass(frozen=True)
class Dismissal:
    """A fresh in-window undo receipt; no copies of the underlying content."""
    token: tuple[str, ...]
    sequences: tuple[int, ...]
    scope: str
    until: int
    stamp: int


def _local(scope, private):
    if private or scope not in ALLOWED:
        raise Refused("主动收件箱仅适用于普通本机模式。")


def _exists(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='work_inbox_preferences'").fetchone()


def _agenda_schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS work_inbox_agenda_dismissals(
               scope TEXT NOT NULL, revision INTEGER NOT NULL, source TEXT NOT NULL,
               PRIMARY KEY(scope,revision,source))""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS work_inbox_prune_agenda_source AFTER DELETE ON turns
               BEGIN DELETE FROM work_inbox_agenda_dismissals WHERE scope=old.provider AND source=old.id; END""")


def _schema(db):
    # Device-local controls: no transcript or model text, and not sync/backup payload.
    db.execute("CREATE TABLE IF NOT EXISTS work_inbox_preferences(scope TEXT PRIMARY KEY)")
    db.execute("""CREATE TABLE IF NOT EXISTS work_inbox_dismissals(
               source TEXT PRIMARY KEY, dismissed_at INTEGER NOT NULL)""")
    db.execute("""CREATE TRIGGER IF NOT EXISTS work_inbox_prune_source AFTER DELETE ON turns
               BEGIN DELETE FROM work_inbox_dismissals WHERE source=old.id; END""")


def set_enabled(store, scope, enabled, *, private=False):
    _local(scope, private)
    if type(enabled) is not bool:
        raise Refused("请明确选择开启或关闭。")
    db = store.db
    with db:
        if enabled:
            _schema(db)
            db.execute("INSERT OR IGNORE INTO work_inbox_preferences VALUES(?)", (scope,))
        elif _exists(db):
            db.execute("DELETE FROM work_inbox_preferences WHERE scope=?", (scope,))
            if _has_holds(db):
                db.execute("DELETE FROM work_inbox_holds WHERE scope=?", (scope,))


def _has_holds(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='work_inbox_holds'").fetchone()


def _midnight(day):
    return int(datetime.combine(day, time(), ZONE).timestamp())


def defer(store, scope, now, token, mode, *, private=False):
    """Revalidate the live card before changing a device-local visibility bound."""
    _local(scope, private)
    db = store.db
    with db:
        db.execute("BEGIN IMMEDIATE")
        view = inspect(store, scope, now)
        if mode == "undo":
            hold = next((h for h in view.holds if h.token == token), None)
            if not hold:
                return False
            db.execute("DELETE FROM work_inbox_holds WHERE scope=? AND revision=? AND source=? AND until=?",
                       (scope, *hold.token))
            return True
        if not view.agenda or token != view.token:
            return False
        if mode == "hour" and view.can_wait_hour:
            until = now + 3600
        elif mode == "day" and view.can_wait_day:
            until = _midnight(date.fromisoformat(view.agenda.due))
        else:
            return False
        db.execute("""CREATE TABLE IF NOT EXISTS work_inbox_holds(
                   scope TEXT NOT NULL, revision INTEGER NOT NULL, source TEXT NOT NULL, until INTEGER NOT NULL,
                   PRIMARY KEY(scope,revision,source))""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS work_inbox_prune_hold AFTER DELETE ON turns
                   BEGIN DELETE FROM work_inbox_holds WHERE scope=old.provider AND source=old.id; END""")
        db.execute("""CREATE TRIGGER IF NOT EXISTS work_inbox_replace_hold AFTER INSERT ON facts
                   BEGIN DELETE FROM work_inbox_holds WHERE scope=new.scope AND revision IN
                   (SELECT revision FROM facts WHERE scope=new.scope AND name=new.name AND revision<new.revision);
                   END""")
        db.execute("DELETE FROM work_inbox_holds WHERE scope=? AND until<=?", (scope, now))
        db.execute("INSERT OR REPLACE INTO work_inbox_holds VALUES(?,?,?,?)",
                   (scope, *view.agenda.token, until))
        return True


def _sources(db, scope, candidate):
    marks = ",".join("?" for _ in candidate.sources)
    found = dict(db.execute(
        f"SELECT seq,id FROM visible_context WHERE provider=? AND seq IN ({marks})",
        (scope, *candidate.sources)))
    return tuple(found[i] for i in candidate.sources) if len(found) == len(candidate.sources) else ()

def _agenda_hidden(db, scope, item, now):
    # A quiet topic is already filtered by work_brief.entries(). Respect the same
    # explicit spoken boundaries, and avoid resurfacing a recently discussed plan.
    source = db.execute("SELECT recorded FROM episode_time WHERE turn=?", (item.source,)).fetchone()
    if not source or now - source[0] < 3600:
        return True
    newer = db.execute("""SELECT v.question,e.recorded FROM visible_context v
                         JOIN episode_time e ON e.turn=v.id
                         WHERE v.provider=? AND v.seq>? AND e.recorded<=?
                         ORDER BY v.seq DESC LIMIT 501""", (scope,item.seq,now)).fetchall()
    if len(newer) > 500:
        return True
    key = canonical(item.key)
    boundary = None
    for question, stamp in newer:
        if key in canonical(question) and now-stamp < 3600:
            return True
        report = detect(question)
        if report and report.topic == key:
            if report.kind == "撤回":
                return True
            if boundary is None and report.kind in ("暂停跟进","恢复跟进"):
                boundary = report.kind
    return boundary == "暂停跟进"


def _agenda_dismissed(db, scope, item):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='work_inbox_agenda_dismissals'").fetchone():
        return False
    return db.execute("SELECT 1 FROM work_inbox_agenda_dismissals WHERE scope=? AND revision=? AND source=?",
                      (scope,item.revision,item.source)).fetchone() is not None


def inspect(store, scope, now, *, private=False):
    _local(scope, private)
    db = store.db
    if not _exists(db) or not db.execute(
            "SELECT 1 FROM work_inbox_preferences WHERE scope=?", (scope,)).fetchone():
        return Inbox(False, None, "主动建议未开启。")
    local = datetime.fromtimestamp(now)
    if not 8 <= local.hour < 22:
        return Inbox(True, None, "当前为本机静默时段。")
    pref = store.memory.versions(scope, "交流偏好")
    if pref and pref[0].value == "只倾听":
        return Inbox(True, None, "当前选择只倾听，暂不展示主动建议。")
    window = min(now + 15 * 60, int(datetime.combine(local.date(), time(22)).timestamp()))
    today = day_at(now)
    dates = {today.isoformat(), (today+timedelta(days=1)).isoformat()}
    holds = []
    waiting = {(r, s): t for r, s, t in db.execute(
        "SELECT revision,source,until FROM work_inbox_holds WHERE scope=? AND until>?",
        (scope, now))} if _has_holds(db) else {}
    selected = None
    groups = review_threads(db, scope, now)
    for agenda in entries(store, scope, now):
        if agenda.due not in dates:
            break
        if selected and not waiting:
            break
        if selected and agenda.token not in waiting:
            continue
        if (paused(groups.get(canonical(agenda.key), ())) or _agenda_dismissed(db, scope, agenda)
                or _agenda_hidden(db, scope, agenda, now)):
            continue
        if agenda.token in waiting:
            holds.append(Hold(agenda, waiting.pop(agenda.token)))
            continue
        selected = agenda
    held = tuple(holds)
    if selected:
        agenda = selected
        due = date.fromisoformat(agenda.due)
        expires = _midnight(due + timedelta(days=1))
        return Inbox(True, None, "今天有安排。" if due == today else "明天有安排，可以先做准备。",
                     ("agenda",str(agenda.revision),agenda.source), agenda=agenda, source_ids=(agenda.source,),
                     valid_until=min(window,expires), holds=held, can_wait_day=due > today,
                     can_wait_hour=now+3600 < expires and (due > today or local.hour < 21))
    # A fallback thread such as "面试资料" must not bypass a deferred,
    # dismissed or rescheduled "面试" through a different suggestion type.
    reserved = {canonical(f.key) for f in store.memory.agenda(scope, now, include_muted=True)}
    reserved.update(canonical(name) for name, in db.execute(
        """SELECT DISTINCT f.name FROM facts f JOIN extraction x USING(revision)
           WHERE f.scope=? AND f.recorded BETWEEN ? AND ? AND f.value='已取消'""",
        (scope, now-7*86400, now)))
    view = preview(store, scope, now, groups=groups, reserved=reserved)
    item = view.candidate
    if item is None or now - item.stamp < 3600:
        return Inbox(True, None, "建议已暂缓。" if held else view.reason, holds=held)
    token = _sources(db, scope, item)
    if not token or db.execute("SELECT 1 FROM work_inbox_dismissals WHERE source=?", (token[-1],)).fetchone():
        return Inbox(True, None, "当前没有新的建议。", holds=held)
    return Inbox(True, item, view.reason, token, source_ids=token,
                 valid_until=min(window,item.stamp+7*86400+1), holds=held)


def dismiss(store, scope, now, token, *, private=False):
    return dismiss_receipt(store, scope, now, token, private=private) is not None


def dismiss_receipt(store, scope, now, token, *, private=False):
    _local(scope, private)
    db = store.db
    with db:
        db.execute("BEGIN IMMEDIATE")
        current = inspect(store, scope, now)
        if not current.has_item or tuple(token or ()) != current.token:
            return None
        if current.agenda:
            _agenda_schema(db)
            db.execute("INSERT OR IGNORE INTO work_inbox_agenda_dismissals VALUES(?,?,?)",
                       (scope,current.agenda.revision,current.agenda.source))
            sequences = (current.agenda.seq,)
        else:
            key = current.source_ids[-1]
            db.execute("DELETE FROM work_inbox_dismissals WHERE dismissed_at<?", (now - 8 * 86400,))
            db.execute("INSERT OR IGNORE INTO work_inbox_dismissals VALUES(?,?)", (key, now))
            sequences = current.candidate.sources
        return Dismissal(current.token, sequences, scope, current.valid_until, now)


class _UndoRejected(Exception):
    """Roll back the tentative visibility change while the owner holds the DB."""


def undo_dismiss(store, scope, now, receipt, *, private=False, cancelled=None):
    _local(scope, private)
    if (not isinstance(receipt, Dismissal) or receipt.scope != scope
            or not receipt.stamp <= now < receipt.until
            or day_at(now) != day_at(receipt.stamp) or (cancelled and cancelled.is_set())):
        return False
    db = store.db
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            token = receipt.token
            if token[0] == "agenda":
                matched = db.execute(
                    "DELETE FROM work_inbox_agenda_dismissals WHERE scope=? AND revision=? AND source=?",
                    (scope, int(token[1]), token[2]))
            else:
                matched = db.execute(
                    """DELETE FROM work_inbox_dismissals WHERE source=? AND dismissed_at=?
                       AND EXISTS (SELECT 1 FROM turns WHERE provider=? AND id=?)""",
                    (token[-1],receipt.stamp,scope,token[-1]))
            # Do not expose a new revision, another source, quiet hours, a paused
            # topic or a deleted (even if display numbering has been reused) card.
            if (matched.rowcount != 1 or inspect(store,scope,now).token != token
                    or (cancelled and cancelled.is_set())):
                raise _UndoRejected()
    except _UndoRejected:
        return False
    return True

"""An opt-in, read-on-open projection of eligible local follow-ups."""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from .core import Refused
from .followup import Candidate, preview
from .extraction import ZONE, day_at
from .threads import ALLOWED, detect
from .timeline import canonical
from .work_brief import Entry, recent


@dataclass(frozen=True)
class Inbox:
    enabled: bool
    candidate: Candidate | None
    reason: str
    token: tuple[str, ...] = ()
    agenda: Entry | None = None
    source_ids: tuple[str, ...] = ()
    valid_until: int | None = None

    @property
    def has_item(self):
        return self.candidate is not None or self.agenda is not None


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


def _sources(db, scope, candidate):
    marks = ",".join("?" for _ in candidate.sources)
    found = dict(db.execute(
        f"SELECT seq,id FROM visible_context WHERE provider=? AND seq IN ({marks})",
        (scope, *candidate.sources)))
    return tuple(found[i] for i in candidate.sources) if len(found) == len(candidate.sources) else ()

def _agenda_hidden(db, scope, item, now):
    # A quiet topic is already filtered by work_brief.recent(). Respect the same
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
    for agenda in recent(store, scope, now):
        if agenda.due not in dates or _agenda_dismissed(db, scope, agenda) or _agenda_hidden(db, scope, agenda, now):
            continue
        expires = int(datetime.combine(date.fromisoformat(agenda.due)+timedelta(days=1), time(), ZONE).timestamp())
        return Inbox(True, None, "今天或明天有安排，可以先做准备。", ("agenda",str(agenda.revision),agenda.source),
                     agenda=agenda, source_ids=(agenda.source,), valid_until=min(window,expires))
    view = preview(store, scope, now)
    item = view.candidate
    if item is None or now - item.stamp < 3600:
        return Inbox(True, None, view.reason)
    token = _sources(db, scope, item)
    if not token or db.execute("SELECT 1 FROM work_inbox_dismissals WHERE source=?", (token[-1],)).fetchone():
        return Inbox(True, None, "当前没有新的建议。")
    return Inbox(True, item, view.reason, token, source_ids=token,
                 valid_until=min(window,item.stamp+7*86400+1))


def dismiss(store, scope, now, token, *, private=False):
    _local(scope, private)
    db = store.db
    with db:
        db.execute("BEGIN IMMEDIATE")
        current = inspect(store, scope, now)
        if not current.has_item or tuple(token or ()) != current.token:
            return False
        if current.agenda:
            _agenda_schema(db)
            db.execute("INSERT OR IGNORE INTO work_inbox_agenda_dismissals VALUES(?,?,?)",
                       (scope,current.agenda.revision,current.agenda.source))
            return True
        key = current.source_ids[-1]
        db.execute("DELETE FROM work_inbox_dismissals WHERE dismissed_at<?", (now - 8 * 86400,))
        db.execute("INSERT OR IGNORE INTO work_inbox_dismissals VALUES(?,?)", (key, now))
        return True


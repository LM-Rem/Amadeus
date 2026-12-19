"""Compare-and-set a user-confirmed mobile date; never call a model or scheduler."""
from dataclasses import dataclass
from datetime import date
from hashlib import sha256
import json
import re

from .calendar_reply import render
from .extraction import extract
from .pocket_import import unique


@dataclass(frozen=True)
class Proposal:
    topic: str
    revision: int
    original: str
    due: str
    source: str


def marker(turn_id):
    return sha256(turn_id.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class Probe:
    revision: int
    source: str
    binding: str
    operation: str


def parse_probe(text):
    if len(text.encode()) > 384:
        raise ValueError("Oversize agenda probe.")
    data = json.loads(text, object_pairs_hook=unique)
    if not isinstance(data, dict) or set(data) != {"revision", "source", "binding", "operation"}:
        raise ValueError("Invalid probe fields.")
    if type(data["revision"]) is not int or not 0 < data["revision"] < 2**63:
        raise ValueError("Invalid revision.")
    for key, length in (("binding", 64), ("source", 64), ("operation", 32)):
        value = data[key]
        if not isinstance(value, str) or len(value) != length or not re.fullmatch("[a-f0-9]+", value):
            raise ValueError("Invalid probe reference.")
    return Probe(**data)


def binding(generation, scope, revision, source):
    # A missing row is evidence of removal only in the original archive and scope.
    return marker(f"pocket-agenda-v1:{generation}:{scope}:{revision}:{source}")


def check(chat, probe):
    scope, store = chat.provider.name, chat.store
    if chat.private is not None or scope not in ("mock", "ollama"):
        return "locked"
    if not store.archive.active:
        return "backup"
    store.archive.check()
    generation, = store.db.execute("SELECT token FROM main.backup_anchor").fetchone()
    row = store.db.execute("""SELECT f.name, x.source FROM facts f
        JOIN extraction x USING(revision) JOIN turns t ON t.id=x.source
        WHERE f.scope=? AND f.revision=? AND t.provider=f.scope AND t.status='done'""",
        (scope, probe.revision)).fetchone()
    if not row or marker(row[1]) != probe.source:
        expected = binding(generation, scope, probe.revision, probe.source)
        return "retired" if expected == probe.binding else "unverified"
    topic, source = row
    if store.db.execute("""SELECT 1 FROM turns t JOIN quote_links q ON q.child=t.id
            WHERE t.id=? AND t.provider=? AND t.status='done' AND q.parent=?""",
            ("pocket-plan-" + probe.operation, scope, source)).fetchone():
        return "confirmed"
    if topic in store.memory.hidden(scope):
        return "paused"
    history = store.memory.plan_history(scope, topic)
    return "current" if history and history[0].revision == probe.revision else "changed"


def date_field(value):
    if not isinstance(value,str) or not re.fullmatch(r"\d{4}-\d\d-\d\d",value):
        raise ValueError("Date must be an absolute ISO calendar day.")
    parsed = date.fromisoformat(value)
    if not 2000 <= parsed.year <= 2099:
        raise ValueError("Date is outside the supported range.")
    return parsed.isoformat()


def parse(text):
    if len(text.encode()) > 512:
        raise ValueError("Oversize calendar action.")
    data = json.loads(text,object_pairs_hook=unique)
    if not isinstance(data,dict) or set(data) != {"key","revision","original","due","source"}:
        raise ValueError("Incomplete calendar action.")
    key, revision = data["key"], data["revision"]
    if (not isinstance(key,str) or not re.fullmatch(r"[\w-]{1,32}",key)
            or type(revision) is not int or not 0 < revision < 2**63):
        raise ValueError("Invalid calendar source.")
    original, due = date_field(data["original"]), date_field(data["due"])
    if original == due:
        raise ValueError("The proposed day is unchanged.")
    source = data["source"]
    if not isinstance(source,str) or not re.fullmatch(r"[0-9a-f]{64}",source):
        raise ValueError("Missing stable calendar source marker.")
    return Proposal(key,revision,original,due,source)


def apply(chat, request_id, draft):
    if chat.private is not None or chat.provider.name not in ("mock","ollama"):
        return "locked"
    if not chat.store.archive.active:
        return "backup"
    if not re.fullmatch("[a-f0-9]{32}",request_id) or not isinstance(draft,Proposal):
        return "invalid"
    now = int(chat.clock())
    scope, store = chat.provider.name, chat.store
    question = f"{draft.topic}改到{draft.due}"
    stored = f"{question}（手机离线改期，基于修订 #{draft.revision}，原为 {draft.original}）"
    turn = "pocket-plan-" + request_id
    with store.db:
        store.db.execute("BEGIN IMMEDIATE")
        prior = store.db.execute("""SELECT t.provider,t.question,q.parent FROM turns t
                                    LEFT JOIN quote_links q ON q.child=t.id WHERE t.id=?""",(turn,)).fetchone()
        if prior is not None:
            same = prior[:2] == (scope,stored) and prior[2] and marker(prior[2]) == draft.source
            return "duplicate" if same else "conflict"
        # Require the currently delivered, unmuted, same-scope original. Its due
        # may now be in the past if the person was offline; the new due may not.
        series = store.memory.plan_history(scope,draft.topic)
        if not series or not series[0].due:
            return "removed"
        current = series[0]
        if current.revision != draft.revision or current.due != draft.original:
            return "conflict"
        change = extract(question,now)
        if not change or change.key != draft.topic or change.due != draft.due:
            return "invalid"
        answer = render(question,change,(),chat.lang)
        if not answer:
            return "invalid"
        source, = store.db.execute("SELECT source FROM extraction WHERE revision=?",(current.revision,)).fetchone()
        if marker(source) != draft.source:
            return "conflict"
        store.db.execute("""INSERT INTO turns(id,provider,question,answer,status,card,lang)
                             VALUES(?,?,?,?,'done',?,?)""",(turn,scope,stored,answer,chat.card["version"],chat.lang))
        store.db.execute("INSERT INTO episode_time VALUES (?,?)",(turn,now))
        store.db.execute("INSERT INTO quote_links VALUES (?,?)",(turn,source))
        store.memory.consolidate(turn,change,now)
    chat.last_plan = None
    chat.project_focus = None
    return "applied"


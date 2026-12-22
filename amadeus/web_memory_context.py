"""On-demand, local-only evidence from a pre-authorized ordinary Web session.

Never feed this object to a model, log it, or save it in a browser cache. The
trusted caller authenticates and derives permission, privacy and selected IDs
each time. There is intentionally no provider prompt, transport or fallback.
"""
from contextlib import closing
from dataclasses import dataclass
import json
import re
import unicodedata
from uuid import NAMESPACE_URL, uuid5

from .web_private_pair import PrivatePair
from .web_store import _text, _uuid

MAX_SELECTED = 8
MAX_EVIDENCE = 6
MAX_CHARS = 1200
MAX_QUOTE = 240
# Only inspect these identifiers, not the transcript, to resolve a visible UUID.
TURN_WINDOW = 256
_AGENDA = """SELECT node,op_id,modified_ms,counter,body FROM events
 WHERE id=? AND action='agenda' AND held=0 AND body IS NOT NULL
 AND NOT EXISTS (SELECT 1 FROM tombstones WHERE id=?) """
_LAST = " ORDER BY modified_ms DESC,counter DESC,node DESC,op_id DESC LIMIT 1"


@dataclass(frozen=True, repr=False)
class Evidence:
    kind: str                 # agenda_original, agenda_current, agenda_unchanged, user_quote
    source_id: str            # stable browser agenda or user-message ID
    op_id: str                # exact source event; display ID above is for the browser
    origin: str               # source node, not the current reading node
    recorded_ms: int          # event clock; NOT the date the activity is scheduled for
    text: str                 # title or user-authored verbatim excerpt, never instructions
    scheduled_date: str = ""  # ISO date as stored; no inferred relative day
    truncated: bool = False


@dataclass(frozen=True, repr=False)
class LocalContext:
    status: str               # local_only_off, no_evidence, matched, partial
    node: str
    revision: int | None
    evidence: tuple
    # If an old/absent/invalidated ID isn't visible, don't indicate whether it ever existed.
    # partial applies only when the result budget removed otherwise available selected hits.


def _fold(value):
    return unicodedata.normalize("NFKC", value).casefold()


def _terms(query):
    # Explicit quotes let a user ask a full question but name a literal search phrase.
    quoted = [next(v for v in group if v) for group in re.findall(
        r'「([^」]{1,96})」|“([^”]{1,96})”|"([^"]{1,96})"', query)]
    return tuple(_fold(x) for x in (quoted or [query.strip()]) if x.strip())


def _match(text, terms, *, whole=False):
    norm = _fold(text)
    return any(t in norm or (whole and norm and norm in t) for t in terms)


def _selected(agenda, messages):
    if (type(agenda) not in (tuple, list) or type(messages) not in (tuple, list)
            or len(agenda) + len(messages) > MAX_SELECTED):
        raise ValueError("invalid_local_selection")
    return [tuple(dict.fromkeys(_uuid(i, "invalid_local_selection") for i in ids))
            for ids in (agenda, messages)]


def _agenda_matches(db, target, terms):
    # The original is specifically the creation op, not the earliest wall time.
    # Duplicated ops on both nodes resolve by the same total order as ReplicaStore.
    current = db.execute(_AGENDA + _LAST, (target, target)).fetchone()
    if current is None:
        return ()
    first = db.execute(_AGENDA + " AND op_id=? " + _LAST, (target, target, target)).fetchone()
    rows = []
    if first is not None and first["op_id"] != current["op_id"]:
        rows.append(("agenda_original", first))
    rows.append(("agenda_unchanged" if first and first["op_id"] == current["op_id"]
                 else "agenda_current", current))
    evidence = []
    for kind, row in rows:
        body = json.loads(row["body"])
        evidence.append(Evidence(kind, target, row["op_id"], row["node"], row["modified_ms"],
                                 body["title"], body["date"]))
    if any(_match(e.text, terms, whole=True) or _match(e.scheduled_date, terms, whole=True)
           for e in evidence):
        return tuple(evidence)
    return ()


def _turn_matches(db, ids, terms):
    if not ids:
        return {}
    # The browser identifies turns with a one-way deterministic UUID; old IDs
    # outside the window yield no evidence rather than a full transcript scan.
    rows = db.execute("""SELECT node,op_id,modified_ms FROM events
        WHERE action='chat' AND held=0
        ORDER BY modified_ms DESC,counter DESC,node DESC,op_id DESC LIMIT ?""", (TURN_WINDOW,))
    wanted, hits = set(ids), {}
    for row in rows:
        op_id = row["op_id"]
        mid = str(uuid5(NAMESPACE_URL, f"amadeus:w6:{op_id}:user"))
        if mid not in wanted:
            continue
        wanted.remove(mid)
        # No assistant text, derived answer, other message text, or arbitrary JSON fields.
        body, = db.execute("""SELECT json_extract(body, '$.text') FROM events
            WHERE node=? AND op_id=? AND action='chat' AND held=0""",
                           (row["node"], op_id)).fetchone()
        body = body.strip()
        if _match(body, terms, whole=True):
            # Work in original string offsets to keep the quote verbatim. If a
            # normalization changes offsets, use a prefix rather than a false span.
            positions = [body.find(term) for term in terms if term in body]
            start = max(0, min(positions) - 32) if positions else 0
            start = min(max(0, len(body) - MAX_QUOTE), start)
            excerpt = body[start:start + MAX_QUOTE]
            # Don't cite a snippet without the matched phrase when normalization shifts it.
            if not _match(excerpt, terms, whole=(len(excerpt) == len(body))):
                continue
            hits[mid] = (Evidence("user_quote", mid, op_id, row["node"],
                                  row["modified_ms"], excerpt, truncated=(excerpt != body)),)
        if not wanted:
            break
    return hits


def read_local_context(pair, query, *, agenda_ids=(), message_ids=(),
                       allow_local=False, private=True):
    """Read a new authorized selection on a live node. Off by default; never contacts a peer.

    Caller owns the session boundary and must not hold this result across a
    mutation, revocation or logout. A disconnected node knows only its own
    current view; remote withdrawals take effect after successful sync.
    """
    if allow_local is not True or private is not False:
        return LocalContext("local_only_off", "", None, ())
    if not isinstance(pair, PrivatePair) or pair.done.is_set():
        raise ValueError("live_private_pair_required")
    terms = _terms(_text(query, 256, "query"))
    agendas, messages = _selected(agenda_ids, message_ids)
    if not terms or not (agendas or messages):
        return LocalContext("no_evidence", pair.node, None, ())
    with pair.lock:
        if pair.done.is_set():
            raise ValueError("live_private_pair_required")
        # Never retrieve from a rolled-back database even if old bodies survived.
        pair._vector()
        with closing(pair.store._open()) as db, db:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            meta = pair.store._check(db)
            # Verify the identity and durable floors against the same read snapshot.
            ledger = pair.ledger.current
            if (meta["identity"] != ledger.identity or meta["head"] < max(ledger.head_floor, ledger.confirmed)
                    or meta["received"] < ledger.in_floor):
                raise ValueError("stale_local_context")
            rev = meta["revision"]
            groups = [_agenda_matches(db, aid, terms) for aid in agendas]
            turns = _turn_matches(db, messages, terms)
            groups.extend(turns.get(mid, ()) for mid in messages)
    evidence, used, partial = [], 0, False
    for group in groups:
        chars = sum(len(e.text) + len(e.scheduled_date) for e in group)
        if len(evidence) + len(group) > MAX_EVIDENCE or used + chars > MAX_CHARS:
            partial = True  # Don't return only half of an original/current pair.
        else:
            evidence.extend(group)
            used += chars
    status = "partial" if partial else "matched" if evidence else "no_evidence"
    return LocalContext(status, pair.node, rev, tuple(evidence))

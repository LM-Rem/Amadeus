"""User-labelled local experiences, projected from retained original turns."""
from dataclasses import dataclass
import re
import unicodedata

from .timeline import Episode

ACK = {"zh": "已记下这条经历。", "ja": "この出来事を記録したわ。",
       "dual": "この出来事を記録したわ。｜已记下这条经历。"}
COMMAND = re.compile(r"(经历|更正经历)「([^」]+)」[：:] *(.*)")
LINK_ACK = {"zh": "已记下两条经历之间的关联。", "ja": "ふたつの出来事の関連を記録したわ。",
            "dual": "ふたつの出来事の関連を記録したわ。｜已记下两条经历之间的关联。"}
LINK_COMMAND = re.compile(r"关联经历「([^」]+)」「([^」]+)」[：:] *(.*)")
PAGE = 12
LINK_LIMIT = 12
REVIEW_PREFIXES = ("回顾经历「", "回忆经历「", "振り返る「")
REVIEW_QUESTION = re.compile(
    r"(?:我(?:后来)?怎么更正(?:了)?「([^」]+)」的?|"
    r"「([^」]+)」(?:后来怎么更正的|后来有更正吗|の記録を振り返って|の記録はどう訂正した))[。？！?!]?")


def review_requested(question):
    return question.lstrip().startswith(REVIEW_PREFIXES) or bool(REVIEW_QUESTION.fullmatch(question.strip()))


def review_label(question):
    natural = REVIEW_QUESTION.fullmatch(question.strip())
    if natural:
        return label_key(natural[1] or natural[2])
    match = re.fullmatch(r"(?:回顾经历|回忆经历|振り返る)「([^」]+)」[。？！?!]?", question.strip())
    if not match:
        raise ValueError("请按 回顾经历「标签」 输入。")
    return label_key(match[1])


def label_key(text):
    name = unicodedata.normalize("NFKC", text.strip()).casefold()
    if not re.fullmatch(r"[\w-]{1,24}", name):
        raise ValueError("经历标签限 1–24 个文字、数字、下划线或短横线。")
    return name


@dataclass(frozen=True)
class Note:
    label: str
    body: str
    correction: bool


@dataclass(frozen=True)
class Relation:
    left: str
    right: str
    body: str

    def other(self, key):
        if key == self.left:
            return self.right
        if key == self.right:
            return self.left
        return None


def usable_body(body):
    body = body.strip()
    if not 1 <= len(body) <= 600 or not body.isprintable():
        raise ValueError("经历正文须为 1–600 个可打印字符。")
    return body


def parse(question):
    q = question.strip()
    if q.startswith("关联经历「"):
        match = LINK_COMMAND.fullmatch(q)
        if not match:
            raise ValueError("格式：关联经历「标签A」「标签B」：你的关联说明。")
        left, right, body = match.groups()
        left, right = label_key(left), label_key(right)
        if left == right:
            raise ValueError("请使用两个不同的经历标签。")
        return Relation(left, right, usable_body(body))
    if not q.startswith(("经历「", "更正经历「")):
        return None
    match = COMMAND.fullmatch(q)
    if not match:
        raise ValueError("格式：经历「标签」：正文；更正时用更正经历「标签」：更正内容。")
    kind, label, body = match.groups()
    label = label_key(label)
    return Note(label, usable_body(body), kind == "更正经历")


def tag(question, base=0):
    try:
        note = parse(question)
    except ValueError:
        return None
    return note.label if isinstance(note, Note) and not (base and note.correction) else None


def related(question, key):
    try:
        link = parse(question)
    except ValueError:
        return None
    return link.other(key) if isinstance(link, Relation) else None


def reserved(question):
    return question.lstrip().startswith(("经历「", "更正经历「", "关联经历「"))


@dataclass(frozen=True)
class Entry:
    original: Episode
    note: Note


def entries(db, scope, label, before=None, *, limit=PAGE + 1, base=False):
    key = label_key(label)
    # No copied prose, model calls, or additional backup records. The original
    # must have been completed by the note path, not a fuzzy/assistant match.
    bound = before if before is not None else 9223372036854775807
    # A surviving correction cannot establish its own history. A later
    # reuse of the same label must start after that orphaned correction.
    first = db.execute("""
        SELECT t.seq FROM note_candidates t CROSS JOIN episode_time et ON et.turn=t.id
        WHERE t.provider=? AND t.seq<? AND t.status='done'
          AND t.answer IN (?,?,?) AND t.label=? AND t.original
          AND NOT EXISTS (SELECT 1 FROM pictures p WHERE p.turn=t.id)
        ORDER BY t.seq LIMIT 1""", (scope,bound,*ACK.values(),key)).fetchone() if not base else None
    if not base and not first:
        return []
    rows = db.execute("""
        SELECT t.seq, et.recorded, t.question, t.answer, t.status
        FROM note_candidates t CROSS JOIN episode_time et ON et.turn=t.id
        WHERE t.provider=? AND t.seq<? AND t.seq>=? AND t.status='done'
          AND t.answer IN (?, ?, ?) AND t.label=? AND (NOT ? OR t.original)
          AND NOT EXISTS (SELECT 1 FROM pictures p WHERE p.turn=t.id)
        ORDER BY t.seq DESC LIMIT ?""", (scope, bound, first[0] if first else 0,
                                        *ACK.values(), key, base, limit))
    return [Entry(Episode(*row), parse(row[2])) for row in rows]


@dataclass(frozen=True)
class Connection:
    original: Episode
    other: str
    body: str
    left: str
    right: str


@dataclass(frozen=True)
class CatalogEntry:
    label: str
    first_seq: int
    latest_seq: int
    recorded: int
    records: int
    first_id: str
    latest_id: str


def catalog(db, scope, query, before=None, *, limit=PAGE + 1):
    """Group retained explicitly labelled turns before applying the page boundary."""
    needle = unicodedata.normalize("NFKC",query).casefold()
    rows = db.execute("""
        WITH retained AS MATERIALIZED (
            SELECT t.seq,t.label,t.original
            FROM note_candidates t CROSS JOIN episode_time et ON et.turn=t.id
            WHERE t.provider=? AND t.status='done' AND t.answer IN (?,?,?)
              AND NOT EXISTS(SELECT 1 FROM pictures p WHERE p.turn=t.id)
        ), anchors AS (
            SELECT label, min(seq) AS first_seq FROM retained
            WHERE original AND instr(label,?) > 0 GROUP BY label
        ), episodes AS MATERIALIZED (
            SELECT a.label, a.first_seq, max(r.seq) AS latest_seq, count(*) AS records
            FROM anchors a JOIN retained r ON r.label=a.label AND r.seq>=a.first_seq
            GROUP BY a.label
            HAVING max(r.seq)<? ORDER BY latest_seq DESC LIMIT ?
        )
        SELECT e.label,e.first_seq,e.latest_seq,et.recorded,e.records,first_turn.id,last_turn.id
        FROM episodes e
        JOIN turns first_turn ON first_turn.seq=e.first_seq
        JOIN turns last_turn ON last_turn.seq=e.latest_seq
        JOIN episode_time et ON et.turn=last_turn.id
        ORDER BY e.latest_seq DESC
        """, (scope,*ACK.values(),needle,before or 2**63-1,limit))
    return tuple(CatalogEntry(*row) for row in rows)


def connections(db, scope, label):
    key = label_key(label)
    rows = db.execute("""
        WITH candidates AS (
            SELECT t.seq, et.recorded, t.question, t.answer, t.status,
                   experience_other(t.question, ?) AS other
            FROM note_candidates t CROSS JOIN episode_time et ON et.turn=t.id
            WHERE t.provider=? AND t.label IS NULL AND t.answer IN (?, ?, ?)
              AND NOT EXISTS (SELECT 1 FROM pictures p WHERE p.turn=t.id))
        SELECT * FROM candidates c WHERE c.other IS NOT NULL AND
            EXISTS (SELECT 1 FROM note_candidates s CROSS JOIN episode_time st ON st.turn=s.id
                WHERE s.provider=? AND s.status='done' AND s.seq<c.seq
                  AND s.answer IN (?, ?, ?) AND s.original AND s.label=?
                  AND NOT EXISTS (SELECT 1 FROM pictures p WHERE p.turn=s.id)) AND
            EXISTS (SELECT 1 FROM note_candidates s CROSS JOIN episode_time st ON st.turn=s.id
                WHERE s.provider=? AND s.status='done' AND s.seq<c.seq
                  AND s.answer IN (?, ?, ?) AND s.original AND s.label=c.other
                  AND NOT EXISTS (SELECT 1 FROM pictures p WHERE p.turn=s.id))
        ORDER BY c.seq DESC LIMIT ?""",
        (key, scope, *LINK_ACK.values(), scope, *ACK.values(), key,
         scope, *ACK.values(), LINK_LIMIT))
    result = []
    for row in rows:
        link = parse(row[2])
        result.append(Connection(Episode(*row[:5]), row[5], link.body, link.left, link.right))
    return result

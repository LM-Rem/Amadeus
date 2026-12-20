"""Read-only replies to explicit questions about a named local project."""
from dataclasses import dataclass
import re
import unicodedata

from .calendar_reply import localized
from .episodes import ACK, parse, review_label, review_requested
from .extraction import EVENT, day_at
from .self_view import ALLOWED
from .threads import CONTEXT_TURNS, Evidence, control, paused, project_rows
from .timeline import canonical

NAME = r"(?:「([\w-]{2,24})」|([\w-]{2,24}?))"
QUERIES = (
    ("person", rf"(?:上次)?{NAME}(?:是我|我)?(?:和谁|跟谁)(?:一起)?(?:做的|完成的|做完的)"),
    ("place", rf"(?:上次)?{NAME}(?:是我|我)?在哪(?:里|儿)?(?:做的|完成的|做完的)"),
    ("reason", rf"(?:上次)?{NAME}(?:为什么|怎么会)(?P<outcome>取消了|没做完|暂停了|放弃了|失败了)"),
    ("person", rf"{NAME}は誰と(?:作った|やった)"),
    ("place", rf"{NAME}はどこで(?:作った|やった)"),
    ("reason", rf"{NAME}はなぜ(?P<outcome>中止した|やめた|失敗した)"),
    ("first", rf"(?:我)?(?:最初|一开始|最早)(?:提到的|说的)?{NAME}(?:是什么计划|是怎么计划的|是怎么打算的|是什么情况)"),
    ("first", rf"{NAME}(?:最初|一开始|最早)(?:是什么计划|是怎么计划的|是怎么打算的|是什么情况)"),
    ("first", rf"{NAME}の(?:最初の予定|当初の計画)は"),
    ("status", rf"(?:你还记得|还记得)?(?:上次|之前)?(?:我(?:的|做的)?)?{NAME}(?:上次|之前|现在|的)?"
               r"(?:做到哪(?:儿)?了|进展怎么样了|还有什么没做完|进展到哪了|做完了吗|还差什么|后来怎么样了)"),
    ("status", r"(?:你)?还记得(?:我(?:之前)?(?:做的|提过的|说的))?「([\w-]{2,24})」吗"),
    ("status", rf"{NAME}(?:はどこまで進んだ|の進捗は|はもう終わった)"),
)
MAX_HITS = 64
FOCUS_SECONDS = 600
FOLLOWUPS = (
    ("first", r"(?:那)?(?:最初|一开始|最早)呢|最初は"),
    ("status", r"(?:那)?(?:现在|后来|最近)呢|その後は|今は"),
    ("person", r"(?:那|当时)?(?:是)?(?:我)?(?:跟|和)谁(?:一起)?(?:完成|做|做完)的|誰と作った"),
    ("place", r"(?:那|当时)?(?:是)?(?:我)?在哪(?:儿|里)?(?:完成|做|做完)的|どこで作った"),
    ("recorded", r"(?:那|这)?(?:是)?(?:我)?(?:哪天|什么时候)(?:说的|提到的)|いつ話した"),
)


def followup_intent(question):
    q = unicodedata.normalize("NFKC", question).strip().rstrip("?。!")
    return next((intent for intent, pattern in FOLLOWUPS if re.fullmatch(pattern, q)), None)


@dataclass(frozen=True)
class Focus:
    scope: str
    topic: str
    first: bool
    stamp: int
    identifiers: tuple[tuple[int, str], ...]

    def valid(self, store, scope, now):
        if self.scope != scope or not 0 <= now - self.stamp <= FOCUS_SECONDS:
            return False
        return all(store.db.execute(
            "SELECT 1 FROM visible_context WHERE provider=? AND seq=? AND id=?",
            (scope, seq, key)).fetchone() for seq, key in self.identifiers)


def parse_query(question):
    if review_requested(question):
        return "notes", review_label(question)
    q = unicodedata.normalize("NFKC", question).strip().rstrip("?。!")
    if re.fullmatch(rf"(?:我的)?{EVENT}(?:上次)?(?:为什么|怎么会)取消了", q):
        return None  # Keep calendar history and its revision links authoritative.
    for intent, pattern in QUERIES:
        match = re.fullmatch(pattern, q)
        if match:
            if intent == "reason":
                intent += ":" + match["outcome"]
            return intent, canonical(next(s for s in match.groups() if s))
    return None


@dataclass(frozen=True)
class Recall:
    text: str
    sources: tuple[Evidence, ...]
    excerpts: tuple[str, ...] = ()

    def focus(self, store, scope, topic, first, now):
        if not self.sources:
            return None
        ids = []
        for item in self.sources:
            row = store.db.execute("SELECT id FROM turns WHERE provider=? AND seq=?", (scope, item.seq)).fetchone()
            if not row:
                return None
            ids.append((item.seq, row[0]))
        return Focus(scope, topic, first, now, tuple(ids))

    def notes(self):
        lines = ["本机回忆 · 本次查询不写入聊天记录"]
        lines.extend(self.excerpts)
        for source in self.sources:
            lines.append(f"#{source.seq} · {source.date_label()} · {source.report.kind}  {source.text}")
        return "\n".join(lines)


def named_items(store, scope, now, topic, *, dependency=None):
    """Locate anchors without indexing on read. Reconstruct their short continuations."""
    db = store.db
    hits = []
    for source, predicate, order, args in store.timeline.search_ranges(topic):
        hits.extend(db.execute(f"""
            SELECT t.seq FROM {source} JOIN episode_time et ON et.turn=t.id
            WHERE {predicate} AND t.provider=? AND t.status='done' AND et.recorded<=?
              AND instr(episode_normal(t.question),?)
              AND NOT EXISTS (SELECT 1 FROM pictures p WHERE p.turn=t.id)
            ORDER BY {order} DESC LIMIT ?""", (*args, scope, now, topic, MAX_HITS + 1-len(hits))))
        if len(hits) > MAX_HITS:
            return None
    rows = {}
    for seq, in hits:
        for row in db.execute("""
            SELECT t.seq, et.recorded, t.question FROM turns t JOIN episode_time et ON et.turn=t.id
            WHERE t.seq BETWEEN ? AND ? AND t.provider=? AND t.status='done' AND et.recorded<=?
              AND NOT EXISTS (SELECT 1 FROM pictures p WHERE p.turn=t.id)
            ORDER BY t.seq""", (seq, seq + CONTEXT_TURNS, scope, now)):
            rows[row[0]] = row
    group = project_rows(rows[k] for k in sorted(rows)).get(topic, [])
    if paused(group) or (dependency and any(
            i.report.kind == "撤回" and i.seq > dependency.seq for i in group)):
        return None
    return [i for i in group if i.report.kind not in ("撤回", "暂停跟进", "恢复跟进")]


def visible(store, scope, items):
    hidden = {canonical(s) for s in store.memory.hidden(scope)}
    if any(key in canonical(i.text) for i in items for key in hidden):
        return False
    return all(store.db.execute("SELECT 1 FROM visible_context WHERE provider=? AND seq=?",
                                (scope, i.seq)).fetchone() for i in items)


def status_of(report):
    if report.kind == "计划" or report.action in ("准备做", "打算做", "计划做"):
        return "計画していたところよ。", "你说过准备做这件事。"
    if report.action == "取消了":
        return "取りやめたって言ってたわ。", "你说已经取消了。"
    if report.action == "放弃了":
        return "諦めたって言ってたわ。", "你说已经放弃了。"
    if report.action == "暂停了":
        return "いったん中断したって言ってたわ。", "你说暂时停下来了。"
    if report.action == "失败了":
        return "うまくいかなかったって言ってたわ。", "你说那次没成功。"
    if report.action == "提交了":
        return "提出したって言ってたわ。", "你说已经提交了。"
    if report.action == "通过了":
        return "通ったって言ってたわ。", "你说已经通过了。"
    if report.action in ("定好了", "决定了", "确定了", "想好了", "选好了"):
        return "もう決めたって言ってたわ。", "你说已经定下来了。"
    if report.pending:
        return "まだ途中だったわ。", "当时还没做完。"
    return "終わったって言ってたわ。", "你说已经完成了。"


def note_review(store, scope, now, topic, lang):
    """Only the status is spoken. User-authored text stays in the local source panel."""
    unknown = Recall(localized("今の記録では確かめられないわ。",
                               "现有记录里没有足够的依据，我没法确认。", lang), ())
    db = store.db
    controls = db.execute("""
        SELECT t.seq,t.question FROM control_candidates t CROSS JOIN episode_time et ON et.turn=t.id
        WHERE t.provider=? AND et.recorded<=? AND instr(episode_normal(t.question),?)
          AND NOT EXISTS (SELECT 1 FROM pictures p WHERE p.turn=t.id)
        ORDER BY t.seq""", (scope,now,topic))
    after, stopped = 0, False
    for seq, text in controls:
        report = control(text.strip().rstrip("。！!"), r"[\w-]{1,24}")
        if not report or report.topic != topic:
            continue
        if report.kind == "撤回":
            after = seq
        elif report.kind in ("暂停跟进","恢复跟进"):
            stopped = report.kind == "暂停跟进"
    if stopped:
        return unknown
    rows = db.execute("""
        SELECT t.seq,et.recorded,t.question FROM note_candidates t CROSS JOIN episode_time et ON et.turn=t.id
        WHERE t.provider=? AND t.seq>? AND et.recorded<=?
          AND t.answer IN (?,?,?) AND t.label=?
          AND experience_tag(t.question,0)=?
          AND NOT EXISTS (SELECT 1 FROM pictures p WHERE p.turn=t.id)
        ORDER BY t.seq""", (scope,after,now,*ACK.values(),topic,topic))
    first = correction = latest = None
    for row in rows:
        if parse(row[2]).correction:
            if first is None:
                continue
            correction = row
        elif first is None:
            first = row
        latest = row
    if not latest:
        return unknown
    selected = sorted({r for r in (first,correction,latest) if r})
    hidden = {canonical(key) for key in store.memory.hidden(scope)}
    lines = [f"经历「{topic}」 · 按写入顺序摘录，未经核实"]
    for seq, stamp, question in selected:
        if any(key in canonical(question) for key in hidden) or not db.execute(
                "SELECT 1 FROM visible_context WHERE provider=? AND seq=?", (scope,seq)).fetchone():
            return unknown
        note = parse(question)
        kind = "更正" if note.correction else "记录"
        lines.append(f"#{seq} · {day_at(stamp)} · {kind}  {note.body}")
    if correction == latest:
        ja, zh = "最後の記録は訂正よ。前の記述と見比べて。", "最后一条是你的更正。可以对照一下之前的说法。"
    elif correction:
        ja, zh = "訂正の後にも記録があるわ。", "你更正过，之后又补过记录。"
    elif first != latest:
        ja, zh = "訂正の記録は見当たらないわ。", "目前没查到明确的更正。这里是最早和最后的记录。"
    else:
        ja, zh = "記録は一件で、訂正は見当たらないわ。", "目前能查到一条记录，没找到明确的更正。"
    return Recall(localized(ja, zh, lang), (), tuple(lines))


def recall(store, scope, now, query, lang, *, first=False):
    if scope not in ALLOWED:
        raise ValueError("只支持普通本机模式。")
    intent, topic = query
    if intent == "notes":
        return note_review(store, scope, now, topic, lang)

    def answer(ja, zh, sources=()):
        return Recall(localized(ja, zh, lang), tuple(sources))

    def unknown():
        return answer("今の記録では確かめられないわ。", "现有记录里没有足够的依据，我没法确认。")

    items = named_items(store, scope, now, topic)
    if items is None:
        return answer("記録を絞り込めないわ。", "这次无法可靠地定位记录，请在记忆管理里核对。")
    states = [i for i in items if i.report.pending is not None]
    if not states:
        return unknown()
    state = (min if first or intent == "first" else max)(states, key=lambda i: i.order)
    anchor = state.report.anchor or state.seq
    chain = [i for i in reversed(items) if anchor <= i.seq <= state.seq]
    if not visible(store, scope, chain):
        return unknown()
    sources = [chain[0]] if state.seq == anchor else [chain[0], state]
    ja = f"「{topic}」のことね。"
    zh = f"你说的是「{topic}」吧。"
    if intent == "recorded":
        day = day_at(state.stamp).isoformat()
        return answer(f"記録した日は{day}よ。", f"这条记录写于 {day}，按北京时间算。", sources)
    if intent in ("person", "place"):
        value = getattr(state.report, intent)
        if not value or state.report.action not in ("完成了", "做完了"):
            return unknown()
        if intent == "person":
            return answer(ja + f"「{value}」と一緒に作ったって言ってたわ。",
                          zh + f"你说是和「{value}」一起完成的。", sources)
        return answer(ja + f"「{value}」で作ったって言ってたわ。",
                      zh + f"你说是在「{value}」完成的。", sources)
    if intent.startswith("reason:"):
        requested = intent.split(":")[1]
        expected = {"中止した": "取消了", "やめた": "放弃了", "失敗した": "失败了",
                    "没做完": "还没做完"}.get(requested, requested)
        actual = state.report.action
        reason = state.report.reason
        if not reason or expected != ("还没做完" if actual == "还没完成" else actual):
            return unknown()
        return answer(ja + f"理由は「{reason}」だって言ってたわ。",
                      zh + f"你当时说的原因是「{reason}」。", sources)
    if intent == "first":
        ja += "確認できる最初の記録では、"
        zh += "最早能核对到的那次，"
    elif state.report.kind == "更正":
        ja += "訂正した内容では、"
        zh += "按你后来的更正，"
    else:
        ja += "前の話では、"
        zh += "按上次的记录，"
    if state.report.part:
        part = state.report.part
        related = named_items(store, scope, now, canonical(part), dependency=state)
        if related is None:
            return unknown()
        later = max((i for i in related if i.order > state.order and i.report.pending is not None),
                    key=lambda i: i.order, default=None)
        if later:
            if not visible(store, scope, [later]) or later.report.anchor:
                return unknown()
            sources.append(later)
            a, b = status_of(later.report)
            ja += f"「{part}」は{a}全体の完了までは確認できないわ。"
            zh += f"关于「{part}」，{b}整个项目是否完成，我还不能确认。"
        else:
            ja += f"「{part}」がまだ残っていたみたい。"
            zh += f"看起来还有「{part}」没解决。"
    else:
        a, b = status_of(state.report)
        ja += a
        zh += b
    if intent == "status":
        delay = next((i for i in items if i.seq > state.seq and i.report.kind.startswith("预计延期")), None)
        if delay and visible(store, scope, [delay]):
            sources.append(delay)
            ja += "延期の話も出たけど、確定ではないわ。"
            zh += "你还提到可能延期，具体时间没定。"
    return answer(ja, zh, sources)

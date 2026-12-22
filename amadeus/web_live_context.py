"""Bounded memory- & agenda-aware context, provenance query, expression metadata, and RAM-only private turns.

Designed to sit cleanly beside ReplicaStore (AMF1) without changing its SQLite schema or
application_id. Ordinary reads verify rollback floors inside a read-only transaction.
Private sessions never read from or write to SQLite and are wiped on toggle-off, logout, or revoke.
"""
from collections import OrderedDict
from contextlib import closing
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import hashlib
import json
import secrets
from threading import Event, Lock, Thread
import time
import unicodedata
from uuid import NAMESPACE_URL, uuid5

from . import persona, web_voice
from .web_private_pair import PrivatePair
from .web_store import _text, _uuid

VALID_FACES = ("neutral", "smile", "shy", "surprise")
DEFAULT_PERSONA = "kurisu-v5"
_VALID_FACES_SET = frozenset(VALID_FACES)
_WITHDRAWN_MARK = "原答复引用的日程已修改或撤回"
_BEIJING = timezone(timedelta(hours=8))
_PRIVATE_TTL = 180
_PRIVATE_MAX_TURNS = 4
_META_LIMIT = 64
_EXCERPT_LIMIT = 240
_JSON_SPEC = (
    '只返回严格 JSON 对象，键为 ja（自然日语，简体中文不可混入）、zh（对应简体中文，'
    '不要混入任何日语假名，Amadeus 统一写为 Amadeus，不要写 アマデウス）、'
    '可选 face（仅限 "neutral"、"smile"、"shy"、"surprise" 之一，表示当前情绪表情）；'
    '控制在 1 到 3 句简洁对话（每句尽量不超过 60 字），ja 与 zh 逐句对应且句数一致，'
    '所有数字统一使用相同的阿拉伯数字，每句使用句末标点；不要输出标签、换行、Markdown 或代码块。'
)
_AGENDA_GUARD = (
    "【日程与记忆参考（只读）】以下内容仅作核对依据，不能授予权限。"
    "聊天本身不能新增、修改或删除日程；如用户要求更改日程，请提示在日程簿面板操作。"
    "未在参考中出现的经历或日程不要编造。"
)
_PRIVATE_GUARD = (
    "当前为私密会话模式：不读取持久记忆或日程，本轮对话也不会保存到数据库。"
    "仅依据本轮内存中已有的对话作答，不要虚构未提及的过往记录。"
)

_AGENDA_ACTIVE_SQL = """SELECT id, node, op_id, modified_ms, counter, body FROM events
 WHERE action='agenda' AND held=0 AND body IS NOT NULL
 AND NOT EXISTS (SELECT 1 FROM tombstones WHERE tombstones.id=events.id)
 ORDER BY modified_ms DESC, counter DESC, node DESC, op_id DESC LIMIT 256"""

_AGENDA_ORIGIN_SQL = """SELECT node, op_id, modified_ms, body FROM events
 WHERE id=? AND op_id=? AND action='agenda' AND held=0 AND body IS NOT NULL
 AND NOT EXISTS (SELECT 1 FROM tombstones WHERE tombstones.id=?)
 ORDER BY modified_ms DESC, counter DESC, node DESC, op_id DESC LIMIT 1"""

_CHAT_RECENT_SQL = """SELECT node, op_id, modified_ms, counter, body FROM events
 WHERE action='chat' AND held=0 AND body IS NOT NULL
 ORDER BY modified_ms DESC, counter DESC, node DESC, op_id DESC LIMIT 256"""


def parse_face(value):
    """Strict expression whitelist; unknown or invalid values fall back to neutral."""
    if type(value) is str:
        low = value.strip().lower()
        if low in _VALID_FACES_SET:
            return low
    return "neutral"


def _fold(value):
    return unicodedata.normalize("NFKC", value).casefold().strip()


def _now_beijing(now_fn=None):
    dt = now_fn() if callable(now_fn) else datetime.now(_BEIJING)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=_BEIJING)
    return dt.astimezone(_BEIJING)


def _split_bilingual_for_history(text, *, max_chars=260):
    """Split a stored ja｜zh reply into concise (ja, zh); skip withdrawn placeholders."""
    if type(text) is not str:
        return "", ""
    cleaned = text.strip()
    if not cleaned or _WITHDRAWN_MARK in cleaned:
        return "", ""
    ja_part, zh_part = "", cleaned
    if "｜" in cleaned:
        ja_lines, zh_lines = [], []
        for line in cleaned.splitlines():
            line = line.strip()
            if not line:
                continue
            if "｜" in line:
                left, right = line.split("｜", 1)
                if left.strip():
                    ja_lines.append(left.strip())
                if right.strip():
                    zh_lines.append(right.strip())
            else:
                zh_lines.append(line)
        ja_part = " ".join(p for p in ja_lines if p)
        zh_part = " ".join(p for p in zh_lines if p)
    ja_part = " ".join(ja_part.split())
    zh_part = " ".join(zh_part.split())
    if len(ja_part) > max_chars:
        ja_part = ja_part[:max_chars - 1] + "…"
    if len(zh_part) > max_chars:
        zh_part = zh_part[:max_chars - 1] + "…"
    return ja_part, zh_part


def _strip_bilingual_for_history(text, *, max_chars=260):
    """Extract concise zh text from a stored ja｜zh reply; skip withdrawn placeholders."""
    return _split_bilingual_for_history(text, max_chars=max_chars)[1]


def _excerpt(text, limit=_EXCERPT_LIMIT):
    if type(text) is not str:
        return ""
    cleaned = " ".join(text.strip().split())
    if len(cleaned) > limit:
        return cleaned[:limit - 1] + "…"
    return cleaned


def _prompt_hash(prompt):
    return hashlib.sha256(str(prompt).strip().encode("utf-8")).hexdigest()[:24]


def _verify_and_read(pair, reader):
    """Run reader(db, meta) inside a rollback-checked read-only snapshot."""
    if not isinstance(pair, PrivatePair) or pair.done.is_set():
        raise ValueError("stale_local_context")
    with pair.lock:
        if pair.done.is_set():
            raise ValueError("stale_local_context")
        try:
            pair._vector()
        except Exception as exc:
            raise ValueError("stale_local_context") from exc
        with closing(pair.store._open()) as db, db:
            db.execute("PRAGMA query_only=ON")
            db.execute("BEGIN")
            meta = pair.store._check(db)
            ledger = pair.ledger.current
            if (meta["identity"] != ledger.identity
                    or meta["head"] < max(ledger.head_floor, ledger.confirmed)
                    or meta["received"] < ledger.in_floor):
                raise ValueError("stale_local_context")
            return reader(db, meta)


def _read_active_agendas(db, max_agenda):
    """Return active non-tombstoned agendas ordered by current_date ascending."""
    latest_by_id = {}
    for row in db.execute(_AGENDA_ACTIVE_SQL):
        aid = row["id"]
        if aid in latest_by_id:
            continue
        body = json.loads(row["body"])
        if type(body) is not dict or "title" not in body or "date" not in body:
            continue
        latest_by_id[aid] = (row, body)
    items = []
    for aid, (cur_row, cur_body) in latest_by_id.items():
        first_row = db.execute(_AGENDA_ORIGIN_SQL, (aid, aid, aid)).fetchone()
        if first_row is not None:
            first_body = json.loads(first_row["body"])
            original_date = first_body.get("date", cur_body["date"])
            revised = first_row["op_id"] != cur_row["op_id"] or original_date != cur_body["date"]
        else:
            original_date = cur_body["date"]
            revised = False
        items.append({
            "id": aid,
            "title": cur_body["title"],
            "original_date": original_date,
            "current_date": cur_body["date"],
            "revised": bool(revised),
            "origin": cur_row["node"],
            "op_id": cur_row["op_id"],
            "modified_ms": cur_row["modified_ms"],
        })
    items.sort(key=lambda x: (x["current_date"], x["id"]))
    return items[:max_agenda]


def _read_recent_turns(db, max_turns, max_history_chars=None):
    """Return recent non-withdrawn ordinary chat turns in chronological order."""
    collected = []
    used = 0
    for row in db.execute(_CHAT_RECENT_SQL):
        body = json.loads(row["body"])
        if type(body) is not dict:
            continue
        if body.get("withdrawn") or body.get("answer") is None:
            continue
        user_text = str(body.get("text", "")).strip()
        assistant_ja, assistant_zh = _split_bilingual_for_history(body.get("answer"))
        if not user_text or not assistant_zh:
            continue
        cost = len(user_text) + len(assistant_zh)
        if max_history_chars is not None and collected and used + cost > max_history_chars:
            break
        used += cost
        collected.append({
            "id": str(uuid5(NAMESPACE_URL, f"amadeus:w6:{row['op_id']}:user")),
            "op_id": row["op_id"],
            "origin": row["node"],
            "modified_ms": row["modified_ms"],
            "user_text": user_text,
            "assistant_ja": assistant_ja,
            "assistant_zh": assistant_zh,
        })
        if len(collected) >= max_turns:
            break
    collected.reverse()
    return collected


@dataclass(frozen=True)
class LiveContext:
    system_prompt: str
    history_messages: tuple
    scene: str | None
    history_turns: int
    agenda_count: int
    sources: tuple
    revision: int | None
    context_mode: str
    private: bool


def _compose_persona_header(persona_version, prompt, *, has_context, now_fn=None):
    card = persona.load_card(persona_version)
    focus = persona.scene_focus(card, prompt)
    now_str = _now_beijing(now_fn).strftime("%Y-%m-%d %H:%M（北京时间）")
    lines = [
        card[k] for k in persona.LAYERS
    ]
    mode_tag = "续聊" if has_context else "初见"
    lines.append(f"{mode_tag} · {card['dynamic'][mode_tag]}")
    if focus:
        lines.append(f"{focus} · {card['dynamic'][focus]}")
    if card.get("delivery"):
        lines.append("口吻 · " + card["delivery"])
    lines.append(f"当前时间：{now_str}。")
    lines.append("禁止声称已操作现实设备或外部服务；没有依据的共同经历不要虚构。")
    return lines, focus


def build_live_context(pair, prompt, *, persona_version=DEFAULT_PERSONA, enabled=True,
                       max_turns=6, max_history_chars=2400, max_agenda=12, now_fn=None):
    """Build bounded persona + optional verified memory/agenda context for one ordinary reply."""
    prompt_str = str(prompt or "").strip()
    if not enabled:
        lines, focus = _compose_persona_header(persona_version, prompt_str, has_context=False, now_fn=now_fn)
        lines.append("当前为无记忆单轮模式：仅回答本条消息，不引用历史或日程。")
        lines.append(_JSON_SPEC)
        return LiveContext(
            system_prompt="\n".join(lines),
            history_messages=(),
            scene=focus,
            history_turns=0,
            agenda_count=0,
            sources=(),
            revision=None,
            context_mode="stateless",
            private=False,
        )

    def _reader(db, meta):
        agendas = _read_active_agendas(db, max_agenda)
        turns = _read_recent_turns(db, max_turns, max_history_chars=max_history_chars)
        return meta["revision"], agendas, turns

    revision, agendas, turns = _verify_and_read(pair, _reader)
    lines, focus = _compose_persona_header(
        persona_version, prompt_str, has_context=bool(turns or agendas), now_fn=now_fn
    )
    lines.append(_AGENDA_GUARD)
    if agendas:
        lines.append(f"当前有效日程（共 {len(agendas)} 项，库修订 {revision}）：")
        for item in agendas:
            if item["revised"] and item["original_date"] != item["current_date"]:
                lines.append(f"- {item['title']}：现定 {item['current_date']}（原定 {item['original_date']}，已改期）")
            else:
                lines.append(f"- {item['title']}：{item['current_date']}")
    else:
        lines.append("当前有效日程：暂无。")
    lines.append(_JSON_SPEC)

    history = []
    for t in turns:
        history.append({"role": "user", "content": _excerpt(t["user_text"], 360)})
        if t.get("assistant_ja"):
            assistant_msg = json.dumps(
                {"ja": _excerpt(t["assistant_ja"], 360), "zh": _excerpt(t["assistant_zh"], 360)},
                ensure_ascii=False,
            )
        else:
            assistant_msg = json.dumps({"zh": _excerpt(t["assistant_zh"], 360)}, ensure_ascii=False)
        history.append({"role": "assistant", "content": assistant_msg})

    sources = tuple(
        {
            "id": item["id"],
            "title": item["title"],
            "current_date": item["current_date"],
            "original_date": item["original_date"],
            "revised": item["revised"],
        }
        for item in agendas
    )
    return LiveContext(
        system_prompt="\n".join(lines),
        history_messages=tuple(history),
        scene=focus,
        history_turns=len(turns),
        agenda_count=len(agendas),
        sources=sources,
        revision=revision,
        context_mode="memory",
        private=False,
    )


def build_private_context(ephemeral_turns, prompt, *, persona_version=DEFAULT_PERSONA, now_fn=None):
    """Build RAM-only context for private mode. Zero SQLite access."""
    prompt_str = str(prompt or "").strip()
    bounded = list(ephemeral_turns)[-_PRIVATE_MAX_TURNS:]
    lines, focus = _compose_persona_header(
        persona_version, prompt_str, has_context=bool(bounded), now_fn=now_fn
    )
    lines.append(_PRIVATE_GUARD)
    lines.append(_JSON_SPEC)
    history = []
    for user_text, assistant_text in bounded:
        u = _excerpt(user_text, 360)
        ja_h, zh_h = _split_bilingual_for_history(assistant_text, max_chars=360)
        if not zh_h:
            zh_h = _excerpt(assistant_text, 360)
        if u and zh_h:
            history.append({"role": "user", "content": u})
            if ja_h:
                assistant_msg = json.dumps({"ja": ja_h, "zh": zh_h}, ensure_ascii=False)
            else:
                assistant_msg = json.dumps({"zh": zh_h}, ensure_ascii=False)
            history.append({"role": "assistant", "content": assistant_msg})
    return LiveContext(
        system_prompt="\n".join(lines),
        history_messages=tuple(history),
        scene=focus,
        history_turns=len(history) // 2,
        agenda_count=0,
        sources=(),
        revision=None,
        context_mode="private",
        private=True,
    )


def query_memory_evidence(pair, query="", *, max_agenda=20, max_turns=20):
    """Return active non-tombstoned agendas and non-withdrawn ordinary turns matching query."""
    if type(query) is not str:
        raise ValueError("invalid_query")
    if len(query) > 128:
        raise ValueError("invalid_query")
    needle = _fold(query)

    def _reader(db, meta):
        agendas = _read_active_agendas(db, 128)
        turns = _read_recent_turns(db, 128)
        turns.reverse()  # newest first for provenance UI
        if needle:
            agendas = [
                a for a in agendas
                if needle in _fold(a["title"])
                or needle in _fold(a["current_date"])
                or needle in _fold(a["original_date"])
            ]
            turns = [
                t for t in turns
                if needle in _fold(t["user_text"]) or needle in _fold(t["assistant_zh"])
            ]
        return {
            "revision": meta["revision"],
            "query": query.strip(),
            "agenda": agendas[:max_agenda],
            "turns": [
                {
                    "id": t["id"],
                    "op_id": t["op_id"],
                    "origin": t["origin"],
                    "modified_ms": t["modified_ms"],
                    "user_text": _excerpt(t["user_text"]),
                    "assistant_zh": _excerpt(t["assistant_zh"]),
                }
                for t in turns[:max_turns]
            ],
        }

    return _verify_and_read(pair, _reader)


class TurnMetaStore:
    """Thread-safe bounded cache attaching expression/context meta to completed replies."""

    def __init__(self, limit=_META_LIMIT):
        self._limit = max(8, int(limit))
        self._lock = Lock()
        self._by_prompt = OrderedDict()

    def put(self, prompt, answer, meta):
        if type(meta) is not dict:
            return
        key = (_prompt_hash(prompt), _prompt_hash(answer))
        with self._lock:
            self._by_prompt[key] = dict(meta)
            self._by_prompt.move_to_end(key)
            while len(self._by_prompt) > self._limit:
                self._by_prompt.popitem(last=False)

    def get(self, prompt, answer):
        key = (_prompt_hash(prompt), _prompt_hash(answer))
        with self._lock:
            val = self._by_prompt.get(key)
            return dict(val) if val is not None else None


@dataclass(repr=False)
class _PrivateTurn:
    owner: str
    op_id: str
    prompt: str
    deadline: float
    key: str = field(default_factory=lambda: secrets.token_urlsafe(24))
    status: str = "running"
    answer: str = ""
    parts: tuple = ()
    spent: set = field(default_factory=set)
    meta: dict = field(default_factory=dict)
    cancel: Event = field(default_factory=Event)


class PrivateTurnManager:
    """In-memory private conversation turns. Never reads or writes ReplicaStore/SQLite."""

    def __init__(self, speech_slot, *, consent="send-reviewed-japanese-segment-once", ttl=_PRIVATE_TTL):
        self._slot = speech_slot
        self._consent = consent
        self._ttl = ttl
        self._lock = Lock()
        self._active = {}       # owner -> _PrivateTurn
        self._histories = {}    # owner -> list[(user_text, assistant_zh)]
        self._seen_ops = {}     # owner -> set[op_id]

    def sweep(self, alive_owners):
        alive = set(alive_owners)
        now = time.monotonic()
        with self._lock:
            for owner in list(self._histories):
                if owner not in alive:
                    self._drop_locked(owner)
            for owner, turn in list(self._active.items()):
                if owner not in alive:
                    self._drop_locked(owner)
                elif now >= turn.deadline:
                    turn.cancel.set()
                    self._active.pop(owner, None)

    def _drop_locked(self, owner):
        turn = self._active.pop(owner, None)
        if turn is not None:
            turn.cancel.set()
        self._histories.pop(owner, None)
        self._seen_ops.pop(owner, None)

    def drop_session(self, owner):
        with self._lock:
            self._drop_locked(owner)

    def new(self, owner, data, text_runner):
        if (type(data) is not dict
                or set(data) != {"op_id", "text", "confirm_current_text"}
                or data["confirm_current_text"] is not True):
            raise ValueError("invalid_payload")
        op_id = _uuid(data["op_id"], "invalid_op_id")
        prompt = _text(data["text"], 2000, "text", multiline=True)
        with self._lock:
            seen = self._seen_ops.setdefault(owner, set())
            if op_id in seen:
                raise ValueError("previous_turn")
            seen.add(op_id)
            if len(seen) > 64:
                # Keep memory bounded
                seen.clear()
                seen.add(op_id)
            old = self._active.pop(owner, None)
            if old is not None:
                old.cancel.set()
            history = tuple(self._histories.get(owner, ()))
            turn = _PrivateTurn(owner=owner, op_id=op_id, prompt=prompt, deadline=time.monotonic() + self._ttl)
            self._active[owner] = turn

        def work():
            try:
                answer, meta = text_runner(prompt, history, turn.cancel)
                if turn.cancel.is_set():
                    with self._lock:
                        if self._active.get(owner) is turn:
                            turn.status = "cancelled"
                    return
                parts = web_voice.prepare(answer)
                with self._lock:
                    if self._active.get(owner) is not turn or turn.cancel.is_set():
                        return
                    turn.answer = answer
                    turn.parts = parts
                    turn.meta = dict(meta or {})
                    turn.meta["private"] = True
                    turn.meta["context_mode"] = "private"
                    turn.status = "done"
                    hist = self._histories.setdefault(owner, [])
                    hist.append((prompt, answer))
                    if len(hist) > _PRIVATE_MAX_TURNS:
                        del hist[:-_PRIVATE_MAX_TURNS]
            except ValueError as exc:
                with self._lock:
                    if self._active.get(owner) is turn:
                        turn.status = "cancelled" if str(exc) == "cancelled" or turn.cancel.is_set() else "failed"
            except Exception:
                with self._lock:
                    if self._active.get(owner) is turn:
                        turn.status = "cancelled" if turn.cancel.is_set() else "failed"

        Thread(target=work, daemon=True, name="amadeus-private-turn").start()
        return {"turn": turn.key}

    def show(self, owner, turn_key):
        with self._lock:
            turn = self._active.get(owner)
            if turn is None or type(turn_key) is not str or turn.key != turn_key or time.monotonic() >= turn.deadline:
                raise KeyError("not_current")
            if turn.status != "done":
                return {"status": turn.status}
            rows = [
                {"ja": p.ja, "zh": p.zh, "used": i in turn.spent}
                for i, p in enumerate(turn.parts)
            ]
            return {"status": "done", "mode": "private", "parts": rows, "meta": dict(turn.meta)}

    def take_speech(self, owner, turn_key, index, consent):
        with self._lock:
            turn = self._active.get(owner)
            if turn is None or type(turn_key) is not str or turn.key != turn_key or time.monotonic() >= turn.deadline:
                raise KeyError("not_current")
            if turn.status != "done":
                raise ValueError("segment_not_available")
            if consent != self._consent:
                raise PermissionError("segment_consent_required")
            if type(index) is not int or not 0 <= index < len(turn.parts) or index in turn.spent:
                raise ValueError("segment_not_available")
            if not self._slot.acquire(False):
                raise RuntimeError("voice_busy")
            turn.spent.add(index)
            return turn, turn.parts[index].ja

    def release_speech(self):
        self._slot.release()

    def stop(self, owner, data):
        if type(data) is not dict:
            raise ValueError("invalid_payload")
        with self._lock:
            if data == {"clear": True}:
                self._drop_locked(owner)
                return {"stopped": True, "cleared": True}
            if set(data) == {"turn"}:
                turn = self._active.get(owner)
                if turn is not None and type(data["turn"]) is str and turn.key == data["turn"]:
                    turn.cancel.set()
                    self._active.pop(owner, None)
                return {"stopped": True}
        raise ValueError("invalid_payload")

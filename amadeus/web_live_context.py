"""Bounded memory- & agenda-aware context, provenance query, expression metadata, and RAM-only private turns.

Designed to sit cleanly beside ReplicaStore (AMF1) without changing its SQLite schema or
application_id. Ordinary reads verify rollback floors inside a read-only transaction.
Private sessions never read from or write to SQLite and are wiped on toggle-off, logout, or revoke.
"""
from collections import OrderedDict
from contextlib import closing
from contextvars import ContextVar
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
import hashlib
import json
import secrets
from threading import Event, Lock, Thread
import time
import unicodedata
from uuid import NAMESPACE_URL, uuid5

from . import persona, web_voice, web_memory_window as window
from .web_private_pair import PrivatePair
from .web_store import _text, _uuid

_MODEL_EMOTES = ("anger", "joy", "neutral", "sadness", "shy", "shy2", "smile1", "smile2", "surprise", "unhappy")
VALID_FACES = (*_MODEL_EMOTES, "smile")    # legacy label accepted without rewriting stored metadata
VALID_MOTIONS = (*_MODEL_EMOTES, *(f"random{i}" for i in range(1, 6)), "none")
_VALID_MOTIONS_SET = frozenset(VALID_MOTIONS)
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
    '可选 face（持续表情：anger、joy、neutral、sadness、shy、shy2、smile1、smile2、surprise、unhappy）；'
    '可选 motion（独立的一次动作：以上十名、random1 到 random5 或 none）。按语境选择，'
    '无必要选 none，不要每次都动作，不重复上一轮动作；'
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

def parse_face(value):
    """Strict expression whitelist; unknown or invalid values fall back to neutral."""
    if type(value) is str:
        low = value.strip().lower()
        if low in _VALID_FACES_SET:
            return low
    return "neutral"


def parse_motion(value):
    """Optional one-shot motion. Invalid, missing or legacy face-only replies stay still."""
    if type(value) is str:
        low = value.strip().lower()
        if low in _VALID_MOTIONS_SET:
            return low
    return "none"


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



# All user-visible chronology is derived from the same verified AMF1 snapshot; no new store.
_QUERY_SCAN = 256
_TIMELINE_LIMIT = 8
_LINK_LIMIT = 3
_CURRENT_AGENDA = """SELECT node,op_id,modified_ms,counter,body FROM events
 WHERE id=? AND action='agenda' AND held=0 AND body IS NOT NULL
 AND NOT EXISTS (SELECT 1 FROM tombstones WHERE id=events.id)
 ORDER BY modified_ms DESC,counter DESC,node DESC,op_id DESC LIMIT 1"""
# A logical request can be present on both nodes. The newest eligible copy is authoritative,
# just as in ReplicaStore._messages(); never substitute an older copy if that winner is stale.
_CHAT_VISIBLE = """e.action='chat' AND e.held=0 AND e.body IS NOT NULL
 AND NOT EXISTS (SELECT 1 FROM tombstones t WHERE t.id=e.id)
 AND NOT EXISTS (SELECT 1 FROM events sibling
 WHERE sibling.node=CASE e.node WHEN 'pc' THEN 'cloud' ELSE 'pc' END
 AND sibling.op_id=e.op_id AND sibling.action='chat' AND sibling.held=0
 AND (sibling.modified_ms,sibling.counter,sibling.node)>(e.modified_ms,e.counter,e.node))"""


def _version_key(row):
    return row["modified_ms"], row["counter"], row["node"], row["op_id"]


def _read_active_agendas(db, max_agenda, *, needle="", focus=""):
    """Limit distinct current items, not raw revisions. Resolve the original record in the same snapshot."""
    if max_agenda <= 0:
        return []
    # The indexed subqueries choose the same winner and original as the replica, including
    # simultaneous writes on both peers. Match *after* resolving current state, before LIMIT.
    db.create_function("live_contains", 2, lambda value, key: int(bool(key) and _fold(key) in _fold(value or "")))
    sql = """SELECT a.id,a.node,a.op_id,a.modified_ms,a.body,o.body AS original
 FROM events a LEFT JOIN events o ON o.rowid=(SELECT v.rowid FROM events v
   WHERE v.id=a.id AND v.op_id=a.id AND v.action='agenda' AND v.held=0 AND v.body IS NOT NULL
   ORDER BY v.modified_ms DESC,v.counter DESC,v.node DESC,v.op_id DESC LIMIT 1)
 WHERE a.action='agenda' AND a.held=0 AND a.body IS NOT NULL
 AND NOT EXISTS (SELECT 1 FROM tombstones t WHERE t.id=a.id)
 AND a.rowid=(SELECT v.rowid FROM events v WHERE v.id=a.id AND v.action='agenda'
   AND v.held=0 AND v.body IS NOT NULL
   ORDER BY v.modified_ms DESC,v.counter DESC,v.node DESC,v.op_id DESC LIMIT 1)
 AND (?='' OR live_contains(json_extract(a.body,'$.title'),?) OR live_contains(json_extract(a.body,'$.date'),?)
   OR live_contains(json_extract(o.body,'$.title'),?) OR live_contains(json_extract(o.body,'$.date'),?))
 ORDER BY CASE WHEN ? <> '' AND (live_contains(?,json_extract(a.body,'$.title'))
   OR live_contains(?,json_extract(a.body,'$.date'))) THEN 0 ELSE 1 END,
   json_extract(a.body,'$.date'),a.id LIMIT ?"""
    items = []
    for row in db.execute(sql, (needle, needle, needle, needle, needle, focus, focus, focus, max_agenda)):
        current = json.loads(row["body"])
        original = json.loads(row["original"]) if row["original"] is not None else None
        items.append({
            "id": row["id"], "title": current["title"],
            "original_date": original["date"] if original else current["date"],
            "origin_recorded": original is not None, "current_date": current["date"],
            "revised": original is not None and row["id"] != row["op_id"],
            "origin": row["node"], "op_id": row["op_id"], "modified_ms": row["modified_ms"],
        })
    return items


def _live_turn(db, row, latest):
    body = json.loads(row["body"])
    if body.get("withdrawn") or body.get("answer") is None:
        return None
    for target, _, op_id in body["sources"]:
        if target not in latest:
            current = db.execute(_CURRENT_AGENDA, (target,)).fetchone()
            latest[target] = current["op_id"] if current is not None else None
        if op_id != latest[target]:
            # A reschedule invalidates the earlier answer even before deletion/redaction.
            # A missing/held source after partial synchronization is not evidence either.
            return None
    user_text = body["text"].strip()
    ja, zh = _split_bilingual_for_history(body["answer"], max_chars=3000)
    if not user_text or not zh:
        return None
    op = row["op_id"]
    return {
        "id": str(uuid5(NAMESPACE_URL, f"amadeus:w6:{op}:user")), "op_id": op,
        "origin": row["node"], "modified_ms": row["modified_ms"], "user_text": user_text,
        "assistant_ja": ja, "assistant_zh": zh,
        "input_versions": tuple(tuple(src) for src in body["sources"]),
    }


def _chat_rows(db, limit, *, anchor=None, source=None):
    where, args = [_CHAT_VISIBLE], []
    table = "events e"
    if source is not None:
        # Start with the subject's explicit source references, not keyword co-occurrence.
        table = "source_refs r JOIN events e ON e.node=r.node AND e.seq=r.seq"
        where.append("r.source_id=?")
        args.append(source)
    if anchor is not None:
        where.append("(e.modified_ms,e.counter,e.node,e.op_id)<(?,?,?,?)")
        args.extend(anchor)
    return db.execute("SELECT e.node,e.op_id,e.modified_ms,e.counter,e.body FROM " + table
                      + " WHERE " + " AND ".join(where) + " ORDER BY e.modified_ms DESC,"
                      "e.counter DESC,e.node DESC,e.op_id DESC LIMIT ?", (*args, limit))


def _read_recent_turns(db, max_turns, max_history_chars=None, *, complete=False):
    """Bounded prompt history remains recent only; do not feed explicit historical searches to a model."""
    collected, used, latest = [], 0, {}
    if max_turns <= 0:
        return []
    for row in _chat_rows(db, _QUERY_SCAN):
        turn = _live_turn(db, row, latest)
        if turn is None:
            continue
        if not complete:
            for k in ("assistant_ja", "assistant_zh"):
                turn[k] = _excerpt(turn[k], 260)
        cost = len(turn["user_text"]) + len(turn["assistant_zh"])
        if max_history_chars is not None and collected and used + cost > max_history_chars:
            break
        used += cost
        collected.append(turn)
        if len(collected) >= max_turns:
            break
    collected.reverse()
    return collected


def _evidence_excerpt(text, needle):
    value = " ".join(text.split())
    if not needle or len(value) <= _EXCERPT_LIMIT or needle not in _fold(value):
        return _excerpt(value)
    if needle in _fold(value[:_EXCERPT_LIMIT - 1]):
        return _excerpt(value)
    # Coordinates are always computed against the original, not folded text. This keeps
    # fullwidth/ligature matches legible without misaligning the original quote.
    width = _EXCERPT_LIMIT - 2
    for start in range(0, len(value), 64):
        part = value[start:start + width]
        if needle in _fold(part):
            return ("…" if start else "") + part + ("…" if start + width < len(value) else "")
    return _excerpt(value)


def _public_turn(turn, needle=""):
    return {**{k: turn[k] for k in ("id", "op_id", "origin", "modified_ms")},
            "user_text": _evidence_excerpt(turn["user_text"], needle),
            "assistant_zh": _evidence_excerpt(turn["assistant_zh"], needle)}


def _timeline(db, aid):
    rows = list(db.execute("""SELECT e.node,e.op_id,e.modified_ms,e.counter,e.body FROM events e
      WHERE e.id=? AND e.action='agenda' AND e.held=0 AND e.body IS NOT NULL
      AND NOT EXISTS (SELECT 1 FROM events sibling
        WHERE sibling.node=CASE e.node WHEN 'pc' THEN 'cloud' ELSE 'pc' END
        AND sibling.op_id=e.op_id AND sibling.action='agenda' AND sibling.held=0
        AND (sibling.modified_ms,sibling.counter,sibling.node)>(e.modified_ms,e.counter,e.node))
      ORDER BY e.modified_ms DESC,e.counter DESC,e.node DESC,e.op_id DESC LIMIT ?""",
                           (aid, _TIMELINE_LIMIT + 1)))
    truncated = len(rows) > _TIMELINE_LIMIT
    rows = rows[:_TIMELINE_LIMIT]
    if truncated and all(row["op_id"] != aid for row in rows):
        origin = db.execute("""SELECT node,op_id,modified_ms,counter,body FROM events
          WHERE id=? AND op_id=? AND action='agenda' AND held=0 AND body IS NOT NULL
          ORDER BY modified_ms DESC,counter DESC,node DESC,op_id DESC LIMIT 1""", (aid, aid)).fetchone()
        if origin is not None:
            rows[-1] = origin
    current_op = rows[0]["op_id"] if rows else None
    return [{"op_id": row["op_id"], "origin": row["node"], "modified_ms": row["modified_ms"],
             "kind": "created" if row["op_id"] == aid else "revision", "current": row["op_id"] == current_op,
             **json.loads(row["body"])} for row in reversed(rows)], truncated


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
    input_versions: tuple = ()    # Internal input dependencies, never a claim that the model cited them.
    input_turns: tuple = ()       # Ordinary turn IDs actually serialized, not model attribution.
    persona_revision: int | None = None
    memory_plan_augmented: bool = False
    history_tokens: int = 0               # history only; excludes system/user/reserve
    history_token_mode: str = "legacy"   # no usage/billing claims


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
                       max_turns=None, max_history_chars=2400, max_agenda=12, now_fn=None):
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

    scope = window.current()
    cap = (window.MAX_TURNS if scope else 6) if max_turns is None else max_turns
    if type(cap) is not int or cap < 0:
        raise ValueError("invalid_history_limit")
    cap = min(cap, window.MAX_TURNS if scope else 6)
    def _reader(db, meta):
        agendas = _read_active_agendas(db, min(max_agenda, 8), focus=prompt_str)
        turns = _read_recent_turns(db, cap, None if scope else max_history_chars, complete=bool(scope))
        # AMF1 permits eight dependencies. Never include a turn if its inherited references
        # cannot all be represented. Prefer recent history within the remaining allowance.
        versions = {a["id"]: (a["id"], a["origin"], a["op_id"]) for a in agendas}
        kept = []
        for t in reversed(turns):
            extra = dict(versions)
            for target, _src_node, op in t["input_versions"]:
                if target not in extra:
                    winner = db.execute(_CURRENT_AGENDA, (target,)).fetchone()
                    if winner is None or op != winner["op_id"]:
                        break
                    extra[target] = (target, winner["node"], op)
            else:
                if len(extra) <= 8:
                    versions = extra
                    kept.append(t)
        return meta["revision"], agendas, list(reversed(kept)), tuple(versions.values())

    revision, agendas, turns, versions = _verify_and_read(pair, _reader)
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

    history_tokens, token_mode = 0, "legacy"
    if scope:
        budget, extra = scope
        history, history_tokens = window.select(
            ((t["user_text"], t["assistant_ja"], t["assistant_zh"]) for t in reversed(turns)),
            system="\n".join(lines), prompt=prompt_str, budget=budget, extra_system=extra)
        turns = turns[-(len(history)//2):] if history else []
        used = {a["id"] for a in agendas} | {v[0] for t in turns for v in t["input_versions"]}
        versions = tuple(v for v in versions if v[0] in used)
        token_mode = budget.mode
    else:
        history = []
    for t in (() if scope else turns):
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
        private=False, input_versions=versions, input_turns=tuple(t["op_id"] for t in turns),
        history_tokens=history_tokens, history_token_mode=token_mode,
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
    scope = window.current()
    history_tokens, token_mode = 0, "legacy"
    if scope:
        budget, extra = scope
        items = []
        for user, reply in reversed(bounded):
            ja, zh = _split_bilingual_for_history(reply, max_chars=3000)
            if user and zh:items.append((user,ja,zh))
        history, history_tokens = window.select(items,system="\n".join(lines),prompt=prompt_str,
                                                budget=budget,extra_system=extra)
        token_mode = budget.mode
    else:
        history = []
    for user_text, assistant_text in (() if scope else bounded):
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
        private=True, history_tokens=history_tokens, history_token_mode=token_mode,
    )


def fit_local_history(ctx, prompt, scope):
    """Recheck the final serialized local prompt (owner persona and verified RAG may have grown).
    If late evidence trims more turns, frozen source refs intentionally stay conservative.
    """
    if not scope or ctx is None or getattr(ctx,"history_token_mode","legacy") == "legacy":return ctx
    budget, extra = scope
    remaining=budget.headroom(({"role":"system","content":ctx.system_prompt+extra},
                               {"role":"user","content":prompt}))
    if remaining<0:
        raise ValueError("memory_input_over_budget")  # never silently truncate mandatory input
    saved=ctx.history_messages; start=len(saved); used=0
    while start>=2:
        cost=sum(budget.message_cost(m["role"],m["content"]) for m in saved[start-2:start])
        if used+cost>remaining:break
        start-=2;used+=cost
    return replace(ctx,history_messages=saved[start:],history_turns=(len(saved)-start)//2,
                   input_turns=ctx.input_turns[start//2:],history_tokens=used,history_token_mode=budget.mode)


def query_memory_evidence(pair, query="", *, max_agenda=20, max_turns=20, cursor=None, details=True):
    """Search ordinary evidence locally. Cursors select a stable, bounded page in one revision.

    Search results/annotations never become new facts or provider context. A changed revision
    invalidates pagination (including mutations unrelated to this query).
    """
    if type(query) is not str or len(query) > 128:
        raise ValueError("invalid_query")
    if any(type(v) is not int or not 0 <= v <= 128 for v in (max_agenda, max_turns)):
        raise ValueError("invalid_limit")
    needle = _fold(query)
    if cursor is not None:
        if (type(cursor) is not dict or set(cursor) != {"revision", "origin", "op_id", "scope"}
                or type(cursor["revision"]) is not int or cursor["revision"] < 0
                or cursor["origin"] not in ("cloud", "pc") or type(cursor["scope"]) is not str
                or len(cursor["scope"]) != 24):
            raise ValueError("invalid_query")
        _uuid(cursor["op_id"], "invalid_query")

    def _reader(db, meta):
        scope = _prompt_hash(json.dumps([meta["identity"], needle], ensure_ascii=False))
        revision = meta["revision"]
        anchor = None
        if cursor is not None:
            if cursor["revision"] != revision or cursor["scope"] != scope:
                raise ValueError("stale_memory_cursor")
            saved = db.execute("""SELECT modified_ms,counter,node,op_id FROM events
                     WHERE node=? AND op_id=? AND action='chat' AND held=0""",
                               (cursor["origin"], cursor["op_id"])).fetchone()
            if saved is None:
                raise ValueError("stale_memory_cursor")
            anchor = _version_key(saved)

        agendas = [] if cursor is not None else _read_active_agendas(db, max_agenda, needle=needle)
        latest = {item["id"]: item["op_id"] for item in agendas}
        if details:
            for item in agendas:
                item["timeline"], item["timeline_truncated"] = _timeline(db, item["id"])
                linked = []
                for row in _chat_rows(db, _QUERY_SCAN, source=item["id"]):
                    turn = _live_turn(db, row, latest)
                    if turn is not None:
                        linked.append(_public_turn(turn))
                        if len(linked) == _LINK_LIMIT:
                            break
                item["linked_turns"] = linked

        turns, last, nxt = [], None, None
        if max_turns:
            for i, row in enumerate(_chat_rows(db, _QUERY_SCAN + 1, anchor=anchor)):
                if i == _QUERY_SCAN or len(turns) == max_turns:
                    nxt = {"revision": revision, "scope": scope,
                           "origin": last["node"], "op_id": last["op_id"]}
                    break
                last = row
                turn = _live_turn(db, row, latest)
                if (turn is not None and (not needle or needle in _fold(turn["user_text"])
                                          or needle in _fold(turn["assistant_zh"]))):
                    turns.append(_public_turn(turn, needle))
        return {"revision": revision, "query": query.strip(), "agenda": agendas,
                "turns": turns, "next_cursor": nxt}

    return _verify_and_read(pair, _reader)


class FrozenInputJobs:
    """Internal single-generation receipts. No transcript, model-chosen sources or persistent sidecar.

    The input actually serialized by the backend supplies its versions; never reread later to
    guess them. Only the local worker and routing possess the internal job ID, which is distinct
    from a browser op, prompt or response. Private generation does not go through this object.
    """

    def __init__(self, provider):
        if not callable(provider):
            raise ValueError("context_provider_required")
        self._provider = provider
        self._persona_check = None
        self._scope = ContextVar("amadeus_frozen_input", default=None)
        self._lock = Lock()
        self._receipts = OrderedDict()

    @staticmethod
    def _fingerprint(model, prompt, answer):
        data = json.dumps([model, prompt.strip(), answer.strip()], ensure_ascii=True, separators=(",", ":"))
        return hashlib.sha256(data.encode("ascii")).digest()

    def context_for(self, prompt):
        ctx = self._provider(prompt)
        active = self._scope.get()
        if active is not None:
            if (active["versions"] is not None or active["prompt"] != prompt.strip()
                    or not isinstance(ctx, LiveContext) or ctx.private
                    or ctx.context_mode not in ("memory", "stateless")):
                raise ValueError("invalid_frozen_context")
            active["versions"] = ctx.input_versions
            active["persona_revision"] = ctx.persona_revision
        return ctx

    def extend_context(self,previous,updated,guard):
        """Internal local planner may add only validated exact AMF1 agenda dependencies."""
        active=self._scope.get()
        if (active is None or not isinstance(previous,LiveContext) or not isinstance(updated,LiveContext)
                or previous.private or updated.private or active["versions"]!=previous.input_versions
                or previous.revision!=updated.revision or previous.persona_revision!=updated.persona_revision
                or not callable(guard) or not updated.memory_plan_augmented
                or len(updated.input_versions)>8 or not set(previous.input_versions).issubset(updated.input_versions)):
            raise ValueError("invalid_frozen_context")
        active["versions"]=updated.input_versions
        active["memory_guard"]=guard

    def generate(self, job, model, prompt, cancel, runner):
        if cancel.is_set():
            raise ValueError("cancelled")
        active = {"prompt": prompt.strip(), "versions": None, "persona_revision": None, "memory_guard": None}
        previous = self._scope.set(active)
        try:
            answer = runner(model, prompt, cancel)
        finally:
            self._scope.reset(previous)
        if cancel.is_set():
            raise ValueError("cancelled")
        if active["versions"] is None:
            raise ValueError("missing_frozen_context")
        rev=active["persona_revision"]
        if rev is not None and (self._persona_check is None or not self._persona_check(rev)):
            raise ValueError("persona_revision_conflict")
        guard=active["memory_guard"]
        if guard is not None and guard() is not True:raise ValueError("memory_plan_stale")
        receipt = self._fingerprint(model, prompt, answer)
        with self._lock:
            self._prune()
            self._receipts[job] = (time.monotonic() + 180, receipt, active["versions"], rev, guard)
            while len(self._receipts) > 256:
                self._receipts.popitem(last=False)
        return answer

    def _prune(self):
        now = time.monotonic()
        for key in list(self._receipts):
            if self._receipts[key][0] <= now:
                del self._receipts[key]

    def take(self, job, model, prompt, answer):
        with self._lock:
            self._prune()
            saved = self._receipts.pop(job, None)
        if saved is None or self._fingerprint(model, prompt, answer) != saved[1]:
            raise ValueError("missing_frozen_context")
        if saved[3] is not None and (self._persona_check is None or not self._persona_check(saved[3])):
            raise ValueError("persona_revision_conflict")
        if saved[4] is not None and saved[4]() is not True:raise ValueError("memory_plan_stale")
        return saved[2]


class TurnMetaStore:
    """Thread-safe bounded cache attaching expression/context meta to completed replies."""

    def __init__(self, limit=_META_LIMIT):
        self._limit = max(8, int(limit))
        self._lock = Lock()
        self._by_prompt = OrderedDict()
        self._by_job = OrderedDict()
        self._by_completed = OrderedDict()

    def put(self, prompt, answer, meta):
        if type(meta) is not dict:
            return
        key = (_prompt_hash(prompt), _prompt_hash(answer))
        with self._lock:
            self._by_prompt[key] = dict(meta)
            self._by_prompt.move_to_end(key)
            while len(self._by_prompt) > self._limit:
                self._by_prompt.popitem(last=False)

    def put_job(self, job, answer, meta):
        if type(job) is not str or type(meta) is not dict:
            return
        key = (job, _prompt_hash(answer))
        with self._lock:
            self._by_job[key] = dict(meta)
            self._by_job.move_to_end(key)
            while len(self._by_job) > self._limit:
                self._by_job.popitem(last=False)

    def promote_job(self, job, op_id, answer):
        # Only the successful, source-checked ordinary write owns this op ID.
        digest = _prompt_hash(answer)
        with self._lock:
            val = self._by_job.pop((job, digest), None)
            if val is None:
                return
            self._by_completed[(op_id, digest)] = val
            self._by_completed.move_to_end((op_id, digest))
            while len(self._by_completed) > self._limit:
                self._by_completed.popitem(last=False)

    def get_completed(self, op_id, answer):
        with self._lock:
            val = self._by_completed.get((op_id, _prompt_hash(answer)))
            return dict(val) if val is not None else None

    def get_job(self, job, answer):
        with self._lock:
            val = self._by_job.get((job, _prompt_hash(answer)))
            return dict(val) if val is not None else None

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

    def private_present(self):
        """Body-free signal to suppress unsolicited delivery during private use."""
        with self._lock:
            return bool(self._active or self._histories)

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

    def new(self, owner, data, text_runner, *, vision=None):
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
                if vision is not None:
                    vision.cancel_op(owner, old.op_id, lane="private")
            history = tuple(self._histories.get(owner, ()))
            turn = _PrivateTurn(owner=owner, op_id=op_id, prompt=prompt, deadline=time.monotonic() + self._ttl)
            self._active[owner] = turn
            if vision is not None:
                vision.bind_private(owner, op_id, turn.key)

        def work():
            try:
                if vision is None:
                    answer, meta = text_runner(prompt, history, turn.cancel)
                else:
                    answer, meta = text_runner(prompt, history, turn.cancel, image_bytes=vision.take_private(owner, turn.key))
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

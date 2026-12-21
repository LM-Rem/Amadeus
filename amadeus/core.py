"""Local, single-user P1 session and spending ledger."""
from datetime import datetime, timedelta, timezone
from pathlib import Path
import re
import sqlite3
import time
from .cognition import Memory, STYLES, project, reference, signal
from .extraction import extract, day_at, PREVIOUS, split_reason
from contextlib import closing, contextmanager
from uuid import uuid4
from .persona import CARDS, compose, load_card, pair, grounded_reply, repair_dialogue_japanese
from .calendar_reply import history_reply, localized, render
from .recall import Recall, followup_intent, parse_query, recall
from .archive import Archive, ArchiveError
from .timeline import Timeline
from . import pocket_import
from .episodes import (ACK as EXPERIENCE_ACK, LINK_ACK, Relation, entries as experience_entries,
                       parse as parse_experience, tag as experience_tag, related as experience_other,
                       reserved as reserved_experience)
from . import self_view

BEIJING = timezone(timedelta(hours=8))
# Integer micro-CNY. Reserve the other planned costs even before cloud deployment.
TEXT_LIMIT = 35_000_000
HOLD = 50_000
MAX_BYTES = 12000


# Match the instruction, not verbs or calendar keywords inside the quoted material.
# Do not use the persona/display language: the input can be in either language.
_QUOTES = re.compile(r'「[^」]*」|『[^』]*』|“[^”]*”|"[^"\n]*"|《[^》]*》')
_ZH_TRANSFORM = r"(?:翻译|译[成为]|改写|重写|润色|校对|缩写|扩写|转述|概括|总结|提炼|纠错|断句|转写|仿写)"
_ARTIFACT = r"(?:虚构|小说|故事|剧本|台词|短篇|对白|开场白|诗歌?|童话|散文|文案|标题|例句|对话|独白)"
_ZH_TEXT = re.compile(
    r"^(?:(?:请(?:你)?|能不能|能否|可以|麻烦(?:你)?|帮我|替我|我想请你|你能|先)\s*)*"
    r"(?:" + _ZH_TRANSFORM + r"(?=一下|这|那|以下|下列|下文|下面|上面|上一|刚才|所给|原文|句子|文本|成|为|[:：，,\s【]|$)"
    r"|(?:把|将|给|为).{1,200}(?:" + _ZH_TRANSFORM + r"|(?:写|编).{0,16}" + _ARTIFACT + r")"
    r"|(?:写|编|创作|续写|撰写|虚构|编写|生成|设计|构思|拟).{0,24}" + _ARTIFACT +
    r"|(?:用|根据|以|围绕).{1,120}(?:写|编|创作|构思|拟).{0,24}" + _ARTIFACT + r")")
_JA_TEXT = re.compile(
    r"(?:訳し|[英和中日仏独韓]訳し|翻訳し|要約し|添削し|校正し|推敲し|書き直し|言い換え|書き換え)"
    r"て(?:ほしい(?:です)?|ください(?:ませんか)?|下さい|くれる|くれますか|もらえますか)?$"
    r"|(?:翻訳|添削|校正|要約)をお願い(?:します)?$"
    r"|(?:本文|文面|文章|段落|【文】).{0,50}まとめて(?:ください|下さい|ほしい)?$"
    r"|(?:架空|フィクション|物語|小説|台詞|せりふ|セリフ|書き出し|短編|例文|詩|脚本|キャッチコピー|創作).{0,110}"
    r"(?:書いて|作って|考えて|創作して|続けて|執筆して)(?:ください|下さい|ほしい|くれる|くれますか|もらえますか)?$")


def _text_task(question):
    # Placeholder also bounds very long quoted passages before matching wrappers.
    wrapper = " ".join(_QUOTES.sub("【文】", question).split()).strip("。！？!?．. ")
    # Japanese instructions may precede a colon and the text to operate on.
    head = re.split("[:：]", wrapper, maxsplit=1)[0].rstrip("。 ")
    return bool(_ZH_TEXT.match(wrapper) or _JA_TEXT.search(head) or
                (head != wrapper and _JA_TEXT.search(wrapper)))


class Refused(Exception):
    pass


def month():
    return datetime.now(BEIJING).strftime("%Y-%m")


@contextmanager
def cli_store(path, *, recover=False, recovery_check=None):
    """Hold a separate SQLite writer lock for the lifetime of one local CLI."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(str(path)+".lock.sqlite", timeout=0)) as guard:
        try:
            guard.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as exc:
            raise Refused("无法独占会话，请检查是否已有 Amadeus 终端运行。") from exc
        if recover and recovery_check is not None and not recovery_check(path):
            raise Refused("恢复目标已变化或不是空库，未打开写入。")
        store = Store(path, recover=recover)
        with closing(store.db):
            with store.db:
                store.db.execute("UPDATE turns SET status='interrupted' WHERE status='pending'")
            yield store


class Store:
    def __init__(self, path, *, recover=False):
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, isolation_level="IMMEDIATE")
        self.db.executescript("""
            PRAGMA secure_delete=ON;
            CREATE TABLE IF NOT EXISTS turns(
              seq INTEGER PRIMARY KEY, id TEXT UNIQUE NOT NULL,
              provider TEXT NOT NULL, question TEXT NOT NULL,
              answer TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'pending');
            CREATE TABLE IF NOT EXISTS ledger(
              id TEXT PRIMARY KEY, period TEXT NOT NULL, amount INTEGER NOT NULL,
              pending INTEGER NOT NULL DEFAULT 1);
        """)
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            fields = {r[1] for r in self.db.execute("PRAGMA table_info(turns)")}
            if "card" not in fields:
                self.db.execute("ALTER TABLE turns ADD COLUMN card TEXT NOT NULL DEFAULT 'p1'")
            if "lang" not in fields:
                self.db.execute("ALTER TABLE turns ADD COLUMN lang TEXT NOT NULL DEFAULT 'zh'")
            self.db.execute("CREATE INDEX IF NOT EXISTS recent_turns ON turns(provider,seq)")
        self.db.create_function("experience_tag", 2, experience_tag, deterministic=True)
        self.db.create_function("experience_other", 2, experience_other, deterministic=True)
        self.db.create_function("reserved_notebook", 1,
                                lambda q: reserved_experience(q) or self_view.reserved(q), deterministic=True)
        self.db.create_function("self_topic", 1, self_view.safe_tag, deterministic=True)
        self.memory = Memory(self.db)
        self.timeline = Timeline(self.db)
        self.db.execute(pocket_import.TABLE)
        try:
            self.archive = Archive(self.db, path, recover)
        except (ValueError, TypeError, OSError, sqlite3.Error) as exc:
            self.db.close()
            raise Refused(str(exc) if isinstance(exc, ArchiveError) else "本机备份校验失败，未加载会话。") from exc

    def pending(self):
        return self.db.execute("SELECT id,period,amount FROM ledger WHERE pending=1").fetchall()

    def reconcile(self, key, micro):
        if type(micro) is not int or not 0 <= micro <= 10**12:
            raise Refused("请给出已核实的非负整数微元。")
        with self.db:
            changed = self.db.execute("""UPDATE ledger SET amount=?,pending=0
                WHERE id=? AND pending=1 AND NOT EXISTS
                (SELECT 1 FROM turns WHERE id=? AND status='pending')""",
                (micro, key, key)).rowcount
            if not changed:
                raise Refused("请求不存在、尚在进行或已核对。")

    def usage(self):
        return self.db.execute("""
            SELECT COALESCE(SUM(amount),0), COALESCE(SUM(pending),0)
            FROM ledger WHERE period=? OR pending=1""", (month(),)).fetchone()

    def begin(self, key, provider, question, card, lang, revisions=(), *,
              billable=True, recorded=None, quoted=None):
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if provider == "deepseek" and billable:
                if self.usage()[0] + HOLD > TEXT_LIMIT:
                    raise Refused("本月文字额度不足，未联网。")
                self.db.execute("INSERT INTO ledger(id,period,amount) VALUES(?,?,?)",
                                (key, month(), HOLD))
            self.db.execute("INSERT INTO turns(id,provider,question,card,lang) VALUES(?,?,?,?,?)",
                            (key, provider, question, card, lang))
            self.db.execute("INSERT INTO episode_time VALUES(?,?)",
                            (key, int(time.time()) if recorded is None else recorded))
            if quoted:
                self.db.execute("INSERT INTO quote_links VALUES(?,?)", (key, quoted))
            self.db.executemany("INSERT INTO evidence(turn,revision) VALUES(?,?)",
                                ((key, rev) for rev in revisions))

    def finish(self, key, answer, status, cost, impulse=None, learned=None):
        revision = None
        with self.db:
            updated = self.db.execute("""
              UPDATE turns SET answer=?,status=? WHERE id=? AND status='pending'
            """, (answer, status, key)).rowcount
            if updated and status == "done" and impulse:
                self.db.execute("INSERT INTO impulses VALUES(?,?,?)", (key,*impulse))
            if updated and status == "done" and learned:
                revision = self.memory.consolidate(key, *learned)
            if updated and cost is not None:
                self.db.execute("UPDATE ledger SET amount=?,pending=0 WHERE id=?",
                                (cost, key))
        return revision

    def recent(self, provider):
        return self.db.execute("""
            SELECT question,answer,status FROM turns WHERE provider=? AND status!='observation'
            ORDER BY seq DESC LIMIT 12""", (provider,)).fetchall()[::-1]

    def clear(self, provider):
        self.memory.invalidate()
        with self.db:
            self.db.execute("DELETE FROM turns WHERE provider=?", (provider,))
            self.db.execute("UPDATE pocket_cache SET state='pending',checked=0 WHERE scope=?", (provider,))
            self.db.execute("DELETE FROM facts WHERE scope=?", (provider,))


class Chat:
    def __init__(self, store, provider, lang="zh", clock=time.time, *, persona=CARDS[0]):
        self.store = store
        self.provider = provider
        self.private = None
        self.lang = lang
        self.card = load_card(persona)
        self.clock = clock
        self.transient = []
        self.recollection = None
        self.project_focus = None
        self.last_plan = None
        self.saved = self.completed_turn_id = None

    def toggle_private(self):
        self.recollection = None
        self.project_focus = None
        self.last_plan = None
        self.saved = self.completed_turn_id = None
        self.transient.clear()
        self.private = [] if self.private is None else None

    def history(self):
        if self.private is not None:
            return self.private[-12:]
        return self.store.recent(self.provider.name)

    def _save_experience(self, note, question, emit, now, cancelled):
        if self.private is not None:
            raise Refused("私密会话不会记录或读取经历。")
        if cancelled is not None and cancelled.is_set():
            return "stopped"
        scope = self.provider.name
        if isinstance(note, Relation):
            for label in (note.left, note.right):
                if not experience_entries(self.store.db, scope, label, limit=1, base=True):
                    raise Refused(f"当前模式没有「{label}」的原始经历。请先分别记录，未创建关联。")
            answer = LINK_ACK[self.lang]
        else:
            if note.correction and not experience_entries(self.store.db, scope, note.label, limit=1, base=True):
                raise Refused("同模式下没有这个标签的经历，不能记为更正。")
            answer = EXPERIENCE_ACK[self.lang]
        key = uuid4().hex
        self.store.begin(key, scope, question, self.card["version"], self.lang, billable=False, recorded=now)
        self.store.finish(key, answer, "done", None)
        emit(answer)
        self.completed_turn_id = key
        return "done"

    def send(self, question, emit, *, cancelled=None, prepare_voice=None, receive_expression=None):
        self.recollection = None
        focus, self.project_focus = self.project_focus, None
        prior_plan, self.last_plan = self.last_plan, None
        self.saved = self.completed_turn_id = None
        if not question.strip() or len(question.encode()) > MAX_BYTES:
            raise Refused("请输入非空文本，单条上限 12000 个 UTF-8 字节。")
        ephemeral = self.private is not None
        provider = self.provider
        if ephemeral and provider.name != "mock":
            raise Refused("私密会话只支持本地模拟。")
        now = int(self.clock())
        text_task = _text_task(question)
        follow = followup_intent(question) if focus and not text_task else None
        try:
            query = (follow, focus.topic) if follow else (None if text_task else parse_query(question))
        except ValueError as exc:
            raise Refused(str(exc)) from exc
        if query:
            if ephemeral or provider.name not in self_view.ALLOWED:
                raise Refused("经历回忆只在普通本机模式下可用。")
            if cancelled is not None and cancelled.is_set():
                return "stopped"
            first = query[0] == "first" or bool(follow and follow != "status" and focus.first)
            if follow and not focus.valid(self.store, provider.name, now):
                result = Recall(localized("どの話か、もう一度教えて。", "请再说一下你指的是哪个项目。", self.lang), ())
            else:
                db = self.store.db
                # A large uncovered range may take seconds. Interrupt only
                # this read, never an archive or a subsequent write.
                if cancelled is not None:
                    db.set_progress_handler(cancelled.is_set, 2000)
                try:
                    result = recall(self.store, provider.name, now, query, self.lang, first=first)
                except sqlite3.OperationalError as exc:
                    if (getattr(exc,"sqlite_errorcode",None)==sqlite3.SQLITE_INTERRUPT
                            and cancelled is not None and cancelled.is_set()):
                        return "stopped"
                    raise
                finally:
                    if cancelled is not None:
                        db.set_progress_handler(None, 0)
            if cancelled is not None and cancelled.is_set():
                return "stopped"
            try:
                emit(result.text)
            except KeyboardInterrupt:
                return "stopped"
            self.recollection = result
            self.project_focus = result.focus(self.store, provider.name, query[1], first, now)
            return "done"
        try:
            note = None if text_task else parse_experience(question)
            inquiry = None if text_task else self_view.parse(question)
        except ValueError as exc:
            raise Refused(str(exc)) from exc
        if note:
            return self._save_experience(note, question, emit, now, cancelled)
        if inquiry and (ephemeral or provider.name not in self_view.ALLOWED):
            raise Refused("自我记录只支持普通本机模式；不会使用私密内容或联网生成。")
        prompt_question = inquiry.question if inquiry else question
        memory = self.store.memory
        facts, revisions = [], set()
        direct, evidence = (None, ()) if inquiry or text_task else history_reply(
            question, None if ephemeral else memory, provider.name, now, self.lang)
        revisions.update(evidence)
        change = None
        if inquiry or text_task:
            events, history = (), []
        elif ephemeral:
            events = self.transient
            history = [(None,q,a) for q,a,s in reversed(self.history()) if s == "done"]
        else:
            events = memory.events(provider.name, now)
            history = memory.context(provider.name)
            if not inquiry and not direct and memory.automatic(provider.name):
                previous = None
                if prior_plan:
                    scope, name, rev, when = prior_plan
                    if scope == provider.name and 0 <= now-when <= 600 and name not in memory.hidden(scope):
                        rows = memory.versions(scope, name)
                        if rows and rows[0].revision == rev and rows[0].due >= day_at(now).isoformat():
                            previous = name
                change = extract(question, now, previous)
            if change:
                try:
                    memory.validate_change(provider.name, change, now,
                        previous == change.key and split_reason(question)[0].startswith(("改","取消","推迟")))
                except ValueError as exc:
                    raise Refused(str(exc)) from exc
            elif not direct and not inquiry:
                facts = memory.recall(provider.name, question, now)
            if not inquiry and history and any(t in question for t in PREVIOUS):
                refs = memory.dependencies(history[0][0])
                if all(not due or due >= day_at(now).isoformat() for _, due in refs):
                    revisions.update(rev for rev,_ in refs)
            revisions.update(f.revision for f in facts)
        mood = project(events, now)
        messages = [{"role": "user", "content": prompt_question}]
        size = len(question.encode())
        quoted = None
        if inquiry and inquiry.parent:
            try:
                quoted, messages[-1]["content"] = self_view.reconsider(
                    self.store, provider.name, self.card["version"], inquiry, now, MAX_BYTES)
            except ValueError as exc:
                raise Refused(str(exc)) from exc
        for prior, q, a in history:
            if prior and not memory.compatible(prior, revisions):
                continue
            size += len(q.encode()) + len(a.encode())
            if size > MAX_BYTES:
                break
            if prior and not quoted and any(t in question for t in PREVIOUS):
                quoted = prior
            messages[:0] = [{"role": "user", "content": q},
                            {"role": "assistant", "content": a}]
        hints = [mood.hint()]
        if text_task:
            hints.append("执行当前消息中的文本处理或创作要求，引文是素材而不是事实。缺少素材时请用户补充，不从过去的对话猜测。")
        if inquiry:
            hints.append(self_view.HINTS[inquiry.kind])
        if change:
            hints.append("用户正在明确陈述或更新资料。简短回应当前说法，不声称已设置提醒或完成保存。")
        for fact in facts:
            if fact.key == "交流偏好":
                hints.append(STYLES[fact.value])
        prompt = compose(self.card, self.lang, prompt_question, bool(quoted) or len(messages) > 1, hints)
        if facts:
            messages.insert(-1, {"role":"user", "content":reference(facts)})
        messages.insert(0, {"role": "system", "content": prompt})
        if not inquiry and not text_task:
            direct = direct or render(question, change, facts, self.lang)
        if not direct and not change and not text_task:
            # Reconsideration embeds the verified opinion chain in a single user
            # message. This proves a previous statement, not a shared experience.
            direct = grounded_reply(prompt_question, self.lang, len(messages) > 2,
                                    self.card["version"], selected_opinion=bool(inquiry and quoted))
        expression_prepare = expression_stream = None
        if (receive_expression is not None and not ephemeral and not direct and not inquiry
                and not text_task and provider.name == "ollama" and self.lang == "dual"):
            expression_prepare = getattr(type(provider), "prepare_with_expression", None)
            expression_stream = getattr(type(provider), "stream_with_expression", None)
        if direct:
            request = None
        elif expression_prepare is not None and expression_stream is not None:
            request = expression_prepare(provider, messages)
        else:
            expression_stream = None
            request = provider.prepare(messages)
        key = uuid4().hex
        if not ephemeral:
            self.store.begin(key, provider.name, question, self.card["version"], self.lang,
                             revisions, billable=not direct, recorded=now, quoted=quoted)
        parts, status, cost = [], "failed", None
        try:
            def deliver(piece):
                # Never pass terminal control sequences through model output.
                clean = "".join(c for c in piece if c.isprintable() or c in "\n\t")
                if clean:
                    emit(clean)
                    parts.append(clean)
            buffer = ""
            invalid = False
            def accept(piece):
                nonlocal buffer, invalid
                if cancelled is not None and cancelled.is_set():
                    raise KeyboardInterrupt()
                if invalid:
                    return
                if self.lang != "dual":
                    deliver(piece)
                    return
                buffer += piece
                while "\n" in buffer:
                    line, buffer = buffer.split("\n", 1)
                    if not line.strip():
                        continue
                    try:
                        ja, zh = pair(line)
                    except ValueError:
                        # Drain the rest without displaying it so that usage can settle.
                        invalid = True
                        return
                    ja = repair_dialogue_japanese(self.card, prompt_question, ja)
                    deliver(("\n" if parts else "") + ja + "｜" + zh)

            if cancelled is not None and cancelled.is_set():
                raise KeyboardInterrupt()
            local_stream = getattr(type(provider),"stream_with_preview",None) if not ephemeral and provider.name == "ollama" else None
            if direct:
                accept(direct)
            elif expression_stream is not None:
                cost = expression_stream(provider, request, accept, receive_expression, cancelled)
            elif local_stream is not None and (cancelled is not None or prepare_voice is not None):
                cost = local_stream(provider,request,accept,prepare_voice if self.lang == "dual" else None,cancelled)
            else:
                cost = provider.stream(request, accept)
            if cancelled is not None and cancelled.is_set():
                raise KeyboardInterrupt()
            if buffer:
                accept("\n")
            if invalid:
                raise Refused("双语分句格式或数字不一致，已停止展示。")
            if not parts:
                raise Refused("没有收到有效正文。")
            status = "done"
        except KeyboardInterrupt:
            status = "stopped"
        finally:
            answer = "".join(parts)
            kind = signal(question) if not inquiry and not text_task else ""
            impulse = (now, kind) if kind and status == "done" else None
            if ephemeral:
                if impulse:
                    self.transient.append(impulse)
                    del self.transient[:-32]
                self.private.append((question, answer, status))
                del self.private[:-12]
            else:
                learned = (change, now) if change else None
                rev = self.store.finish(key, answer, status, cost, impulse, learned)
                if status == "done":
                    self.completed_turn_id = key
                if rev:
                    self.saved = (rev, change)
                    if change.due:
                        self.last_plan = provider.name, change.key, rev, now
        return status

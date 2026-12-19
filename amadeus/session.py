"""Serialize desktop commands on the SQLite owner thread."""
from queue import Queue
from threading import Thread, Event

from .core import Chat, Refused, cli_store
from .providers import Mock
from .speech import Transcriber
from .extraction import event_parts
from .capture import recognize
from .cognition import project
from .review import review
from .episodes import connections, entries as experience_entries
from .persona import CARDS
from .pictures import ask
from .self_view import statements
from .reflection import diary, generate
from .threads import review_threads
from . import followup, management


class Session:
    def __init__(self, path, provider, *, motion=False, persona=CARDS[0]):
        self.path, self.provider = path, provider
        self.persona = persona
        self.motion = motion
        self.link = None
        self.commands, self.events = Queue(), Queue()
        self.worker = Thread(target=self._run, daemon=True)
        self.worker.start()

    def request(self, action, value=None):
        if self.link and action in ("private", "exit", "erase", "forget"):
            self.link.suspend()
        stop = Event()
        self.commands.put((action, value, stop))
        return stop

    def _run(self):
        try:
            with cli_store(self.path) as store:
                self._serve(store)
        except Refused as exc:
            self.events.put(("fatal", str(exc)))
        except Exception:
            self.events.put(("fatal", "无法继续本地会话，请检查数据库和文件权限。"))
        finally:
            if self.link:
                self.link.suspend()

    def _serve(self, store):
        chat = Chat(store, self.provider, "dual", persona=self.persona)
        decoder = None
        memory, scope = store.memory, self.provider.name
        def reflect():
            if self.motion:
                now = int(chat.clock())
                events = chat.transient if chat.private is not None else memory.events(scope, now)
                self.events.put(("affect", project(events,now)))
        reflect()
        self.events.put(("history", chat.history()))
        self.events.put(("ready", None))
        last_opening = None
        while True:
            action, value, stop = self.commands.get()
            if action not in ("send", "phone", "link"):
                chat.project_focus = None
            previous, last_opening = last_opening, None
            if action == "exit":
                return
            if action == "phone":
                try:
                    self.link.execute(chat, value, stop)
                except Exception:
                    self.events.put(("phone_error", None))
                continue
            if action == "link":
                self.link.publish(chat)
                continue
            try:
                if action == "send":
                    def display(piece):
                        if stop.is_set():
                            raise KeyboardInterrupt()
                        self.events.put(("line", piece))
                    if not stop.is_set():
                        state = chat.send(value, display, cancelled=stop)
                        if state == "done" and chat.recollection and not stop.is_set():
                            self.events.put(("recall_sources", chat.recollection.notes()))
                            chat.recollection = None
                        if state == "done" and chat.saved:
                            self.events.put(("saved", chat.saved[1].key))
                elif action == "private":
                    chat.toggle_private()
                    chat.provider = self.provider if chat.private is None else Mock()
                    self.events.put(("private", chat.private is not None))
                    self.events.put(("history", chat.history()))
                elif chat.private is not None:
                    raise Refused("私密模式不可用。")
                elif action == "center":
                    try:
                        snapshot = management.page(store,scope,chat.card["version"],*(value or ()))
                    except ValueError as exc:
                        raise Refused(str(exc)) from exc
                    self.events.put(("center",snapshot))
                elif action == "maintenance":
                    if value == "BACKUP":
                        path = store.archive.export()
                        result = f"已导出并验证同机加密快照。\n{path}\n请同时保留原位置的增量记录和独立恢复凭据。"
                    elif value == "verify" and store.archive.active:
                        count = store.archive.verify()
                        result = f"内存恢复演练通过。已核对 {count} 条增量和当前库摘要。"
                    elif value == "index":
                        store.timeline.build()
                        result = "已从保留的原文重建全文索引。"
                    else:
                        raise Refused("请先启用备份或确认操作。")
                    self.events.put(("maintained", result))
                elif action == "picture":
                    answer = ask(chat, *value, stop)
                    if answer:
                        self.events.put(("line", answer))
                elif action == "view_picture":
                    try:
                        data = store.timeline.picture(scope, value)
                    except ValueError as exc:
                        raise Refused(str(exc)) from exc
                    self.events.put(("picture_data", (value, data)))
                elif action in ("transcribe", "pcm"):
                    if not stop.is_set():
                        if decoder is None:
                            decoder = Transcriber()
                        if not stop.is_set():
                            draft = decoder.file(value) if action == "transcribe" else recognize(decoder, value)
                            if not stop.is_set():
                                self.events.put(("draft", draft))
                elif action == "memory":
                    self.events.put(("memory", memory.versions(scope)))
                elif action == "agenda":
                    plans = memory.agenda(scope, int(chat.clock()), include_muted=True)
                    self.events.put(("agenda", (plans, memory.hidden(scope))))
                elif action == "review":
                    try:
                        result = review(memory, scope, int(chat.clock()), *value)
                    except ValueError as exc:
                        raise Refused(str(exc)) from exc
                    self.events.put(("review", result))
                elif action == "experiences":
                    label, before = value
                    try:
                        rows = experience_entries(store.db, scope, label, before)
                        links = connections(store.db, scope, label) if before is None else []
                    except ValueError as exc:
                        raise Refused(str(exc)) from exc
                    self.events.put(("experiences", (label, rows, links)))
                elif action in ("followup", "draft_followup", "rehearse_followup"):
                    def current():
                        try:
                            return followup.preview(store, scope, int(chat.clock()))
                        except ValueError as exc:
                            raise Refused(str(exc)) from exc
                    result = current()
                    wording = None
                    if action != "followup":
                        expected, argument = value
                        if not result.candidate or result.candidate != expected:
                            raise Refused("跟进来源已变化，请重新预览。")
                        if action == "draft_followup":
                            wording = followup.draft(self.provider, result.candidate, argument, stop)
                        else:
                            if not previous or previous[0] != expected:
                                raise Refused("开场已失效，请重新起草。")
                            wording = followup.rehearse(self.provider, expected, previous[1], argument, stop)
                        if wording and not stop.is_set():
                            result = current()
                            if result.candidate != expected:
                                raise Refused("跟进来源已变化，已丢弃草稿。")
                    if not stop.is_set() and (action == "followup" or wording):
                        if action == "draft_followup":
                            last_opening = (result.candidate, wording)
                        self.events.put(("followup", (result, wording)))
                elif action == "threads":
                    try:
                        result = review_threads(store.db, scope, int(chat.clock()))
                    except ValueError as exc:
                        raise Refused(str(exc)) from exc
                    self.events.put(("threads", result))
                elif action == "diary":
                    try:
                        result = diary(store.db, scope, chat.card["version"], int(chat.clock()), value)
                    except ValueError as exc:
                        raise Refused(str(exc)) from exc
                    self.events.put(("diary", result))
                elif action == "draft_reflection":
                    try:
                        result = diary(store.db, scope, chat.card["version"], int(chat.clock()), value)
                        draft = generate(result, self.provider, stop)
                    except ValueError as exc:
                        raise Refused(str(exc)) from exc
                    if draft and not stop.is_set():
                        self.events.put(("reflection_draft", draft))
                elif action == "self_view":
                    label, before = value
                    try:
                        rows = statements(store.db, scope, chat.card["version"], label, before)
                    except ValueError as exc:
                        raise Refused(str(exc)) from exc
                    self.events.put(("self_view", (label, rows)))
                elif action == "find":
                    fragment, before = value
                    try:
                        rows = store.timeline.find(scope, fragment, before, 11)
                    except ValueError as exc:
                        raise Refused(str(exc)) from exc
                    self.events.put(("matches", (fragment, rows)))
                elif action in ("preview", "erase"):
                    try:
                        if action == "preview":
                            self.events.put(("confirm_erase", store.timeline.preview(scope, value)))
                        else:
                            store.timeline.erase(scope, value)
                            chat.last_plan = None
                            self.events.put(("history", chat.history()))
                            self.events.put(("erased", len(value.ids)))
                    except ValueError as exc:
                        raise Refused(str(exc)) from exc
                elif action == "detail":
                    rows = memory.versions(scope, value)
                    details = [(f, memory.source(scope, f.revision)) for f in rows]
                    self.events.put(("detail", (value, details, memory.impact(scope, value),
                                                 value in memory.hidden(scope), store.archive.active)))
                elif action == "mute":
                    key, enabled = value
                    memory.mute(scope, key, enabled)
                    chat.last_plan = None
                    self.events.put(("muted", enabled))
                elif action == "correct":
                    key, updated = value
                    if event_parts(key)[0]:
                        raise Refused("请在对话中明确改期或取消日程。")
                    try:
                        memory.put(scope, key, updated, int(chat.clock()))
                    except ValueError as exc:
                        raise Refused(str(exc)) from exc
                    chat.last_plan = None
                    self.events.put(("memory", memory.versions(scope)))
                elif action == "forget":
                    if isinstance(value,tuple):
                        value, expected, count = value
                        current = tuple(f.revision for f in memory.versions(scope,value))
                        if expected != current or memory.impact(scope,value) != count:
                            raise Refused("修订或关联对话已变化，请重新核对后删除。")
                    memory.forget(scope, value)
                    chat.last_plan = None
                    self.events.put(("history", chat.history()))
                    self.events.put(("memory", memory.versions(scope)))
                else:
                    raise Refused("未知操作。")
                if action in ("send","private","correct","mute","forget","erase"):
                    reflect()
            except Refused as exc:
                self.events.put(("error", str(exc)))
            except Exception:
                self.events.put(("error", "操作失败，请检查本地文件、模型或依赖。"))
            finally:
                if self.link and action in ("send", "picture", "private", "erase", "forget", "correct", "mute"):
                    self.link.publish(chat)
                    if action in ("private", "erase", "forget") and chat.private is None:
                        self.link.disabled.clear()
                if action in ("followup", "draft_followup", "rehearse_followup"):
                    value = argument = wording = expected = result = None
                previous = None
                if action == "pcm" and isinstance(value, bytearray):
                    value.clear()
                if action == "picture":
                    value = None
                if action == "view_picture":
                    data = None
            self.events.put(("ready", None))

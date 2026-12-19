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
from .persona import CARDS
from .pictures import ask


class Session:
    def __init__(self, path, provider, *, motion=False, persona=CARDS[0]):
        self.path, self.provider = path, provider
        self.persona = persona
        self.motion = motion
        self.commands, self.events = Queue(), Queue()
        self.worker = Thread(target=self._run, daemon=True)
        self.worker.start()

    def request(self, action, value=None):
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
        while True:
            action, value, stop = self.commands.get()
            if action == "exit":
                return
            try:
                if action == "send":
                    def display(piece):
                        if stop.is_set():
                            raise KeyboardInterrupt()
                        self.events.put(("line", piece))
                    if not stop.is_set():
                        state = chat.send(value, display, cancelled=stop)
                        if state == "done" and chat.saved:
                            self.events.put(("saved", chat.saved[1].key))
                elif action == "private":
                    chat.toggle_private()
                    chat.provider = self.provider if chat.private is None else Mock()
                    self.events.put(("private", chat.private is not None))
                    self.events.put(("history", chat.history()))
                elif chat.private is not None:
                    raise Refused("私密模式不可用。")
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
                elif action == "review":
                    try:
                        result = review(memory, scope, int(chat.clock()), *value)
                    except ValueError as exc:
                        raise Refused(str(exc)) from exc
                    self.events.put(("review", result))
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
                if action == "pcm" and isinstance(value, bytearray):
                    value.clear()
                if action == "picture":
                    value = None
                if action == "view_picture":
                    data = None
            self.events.put(("ready", None))

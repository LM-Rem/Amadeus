"""Serialize desktop commands on the SQLite owner thread."""
from queue import Queue
import sqlite3
from threading import Thread, Event
from time import monotonic

from .core import Chat, Refused, cli_store
from .providers import Mock
from .local import BilingualReplyRejected, GEMMA, Ollama
from .speech import Transcriber
from .extraction import event_parts
from .capture import DecoderWarmup, recognize
from .cognition import project
from .review import review
from .episodes import connections, entries as experience_entries
from .persona import CARDS
from .pictures import ask, observe, observations
from .self_view import statements
from .reflection import diary, diary_source, generate, mark_reply_lifetime, resolve_mark
from .threads import review_threads
from . import followup, management, pocket_import, work_brief, work_inbox


def work_deadline(state, now):
    return monotonic() + max(0,state.valid_until-now) if state.has_item and state.valid_until is not None else None


SOURCE_ASR = object()
ASR_DISABLED = "此试用未启用本机转写，可以直接键入。"


class Session:
    def __init__(self, path, provider, *, motion=False, persona=CARDS[0], idle_index=False, asr_root=SOURCE_ASR):
        self.path, self.provider = path, provider
        self.model_trace = getattr(provider, "model_trace", None)
        self.persona = persona
        self.motion = motion
        self.idle_index = idle_index
        self.notify_speech_complete = False
        self.link = None
        self.asr_root = asr_root
        self.asr_preview = asr_root is not SOURCE_ASR
        self.asr_enabled = asr_root is not None
        self.capture_warmup = DecoderWarmup(self._transcriber)
        self.commands, self.events = Queue(), Queue()
        self.worker = Thread(target=self._run, daemon=True)
        self.worker.start()

    def _transcriber(self):
        if not self.asr_enabled:
            raise Refused(ASR_DISABLED)
        return Transcriber() if not self.asr_preview else Transcriber(model_dir=self.asr_root)

    def prepare_capture(self):
        if self.asr_enabled:
            self.capture_warmup.start()

    def request(self, action, value=None, *, prepare_voice=None, avatar_expression=False):
        if self.link and action in ("private", "exit", "erase", "forget"):
            self.link.suspend(revoke_pocket=action in ("private","exit"))
        stop = Event()
        if action == "send" and self.model_trace is not None and self.link is None:
            self.model_trace.arm(stop)
        self.commands.put((action, value, stop, prepare_voice, avatar_expression is True))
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
        decoder = work_undo = None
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
        checked_at = -1
        preparing = failed = False
        next_update = 0
        while True:
            # Yield to foreground commands between bounded transactions.
            if self.idle_index and not failed and chat.private is None and self.commands.empty():
                try:
                    if not preparing and checked_at != store.db.total_changes:
                        preparing = store.timeline.needs_preparation()
                        checked_at = store.db.total_changes
                    if preparing:
                        state, done = store.timeline.prepare_batch()
                        preparing = state == "running"
                        if not preparing or monotonic() >= next_update:
                            self.events.put(("index_progress",(state,done)))
                            next_update = monotonic() + .5
                        continue
                except (sqlite3.Error,ValueError):
                    failed = True
                    self.events.put(("index_progress",("failed",0)))
            action, value, stop, prepare_voice, avatar_expression = self.commands.get()
            # Foreground projections/copy checks must not reset conversation
            # focus, operate the speaker, or emit the normal command-ready event.
            if action in ("work_surface", "work_copy_check"):
                if stop.is_set():
                    continue
                now = int(chat.clock())
                if action == "work_copy_check":
                    request_id, token = value
                    allowed = False
                    if chat.private is None:
                        try:
                            work_brief.current(store,scope,now,token)
                            allowed = True
                        except (Refused,ValueError):
                            pass
                    if not stop.is_set():
                        self.events.put(("work_copy_checked",(request_id,allowed)))
                    continue
                generation, detail, draft_token = value
                view, agenda, deadline, draft_ok = None,(),None,False
                if chat.private is None:
                    # A closed rail receives only a generic visible cue.
                    try:
                        state = work_inbox.inspect(store,scope,now)
                        deadline = work_deadline(state,now)
                        if detail:
                            view = state
                            agenda = work_brief.recent(store,scope,now)
                        if detail and draft_token:
                            work_brief.current(store,scope,now,draft_token)
                            draft_ok = True
                    except (Refused,ValueError):
                        pass
                if not stop.is_set():
                    self.events.put(("work_surface",(generation,deadline,view,agenda,draft_token,draft_ok)))
                continue
            if action not in ("work_peek","work_source","work_dates","work_brief","work_undo_dismiss"):
                work_undo = None
            if action == "work_clear_undo":
                continue  # Invalidate the current permit without touching the DB or conversation.
            if action == "phone_pocket":
                if self.link:
                    self.link.pocket.apply(self.link,chat,value)
                continue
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
            desktop_done = False if action == "send" else None
            try:
                if action == "send":
                    if self.model_trace is not None and (chat.private is not None or self.link is not None):
                        self.model_trace.clear()
                    def display(piece):
                        if stop.is_set():
                            raise KeyboardInterrupt()
                        self.events.put(("line", piece))
                    if not stop.is_set():
                        options = {"prepare_voice":prepare_voice} if prepare_voice is not None and chat.private is None else {}
                        hints = []
                        if (avatar_expression and not options and self.link is None and chat.private is None
                                and isinstance(chat.provider, Ollama) and chat.provider.model == GEMMA):
                            options["receive_expression"] = hints.append
                        state = chat.send(value, display, cancelled=stop, **options)
                        desktop_done = (state == "done" and chat.private is None
                                        and chat.recollection is None and not stop.is_set())
                        if desktop_done and hints:
                            self.events.put(("avatar_expression", (stop, hints[0])))
                        if self.notify_speech_complete and desktop_done:
                            self.events.put(("speech_complete", None))
                            if chat.completed_turn_id and chat.provider.name in ("mock", "ollama"):
                                self.events.put(("speech_delivery", (stop, chat.completed_turn_id)))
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
                elif action == "work_dates":
                    text = work_brief.date_report(store, scope, int(chat.clock()), value)
                    self.events.put(("work_dates", text))
                elif action == "work_brief":
                    text = work_brief.render(store, scope, int(chat.clock()), value)
                    self.events.put(("work_brief", (value,text)))
                elif action in ("work_peek","work_enable","work_dismiss","work_source","work_defer","work_undo_dismiss"):
                    try:
                        now = int(chat.clock())
                        if action == "work_enable":
                            work_inbox.set_enabled(store, scope, value)
                        elif action == "work_defer":
                            mode, token = value
                            if not work_inbox.defer(store, scope, now, token, mode):
                                raise ValueError("安排或暂缓时间已变化，请刷新。")
                        elif action == "work_dismiss":
                            if not stop.is_set():
                                receipt = work_inbox.dismiss_receipt(store,scope,now,value)
                                if receipt is None:
                                    raise ValueError("建议已变化，请刷新。")
                                if not stop.is_set():
                                    permit = object()
                                    work_undo = permit, receipt
                                    deadline = monotonic() + max(0,receipt.until-chat.clock())
                                    self.events.put(("work_dismissed",(stop,permit,receipt.sequences,deadline)))
                        elif action == "work_undo_dismiss":
                            if stop.is_set():
                                work_undo = None
                            elif work_undo is not None and value is work_undo[0]:
                                _, receipt = work_undo
                                work_undo = None
                                recovered = work_inbox.undo_dismiss(store,scope,now,receipt,cancelled=stop)
                                note = "已撤销本次忽略。" if recovered else "原建议已变化或不再可展示，未恢复。"
                                self.events.put(("work_undo_note",(stop,note)))
                            else:
                                self.events.put(("work_undo_note",(stop,"撤销已失效，请刷新建议。")))
                        view = work_inbox.inspect(store, scope, now)
                        if action == "work_source":
                            if not view.token or value != view.token:
                                raise ValueError("原文已变化，请刷新建议。")
                            rows = [store.db.execute("SELECT seq,question,answer FROM visible_context WHERE provider=? AND id=?",
                                                    (scope, key)).fetchone() for key in view.source_ids]
                            if not all(rows):
                                raise ValueError("原文已变化，请刷新建议。")
                            if not stop.is_set():
                                deadline = work_deadline(view,chat.clock())
                                text = "\n\n".join(f"#{n}\n你：{q}\nAmadeus：{a}" for n,q,a in rows)
                                self.events.put(("work_source",(stop,deadline,text)))
                        else:
                            self.events.put(("work_inbox",(view,work_brief.recent(store,scope,now),work_deadline(view,now))))
                    except ValueError as exc:
                        raise Refused(str(exc)) from exc
                elif action in ("pocket_read","pocket_apply"):
                    try:
                        if action == "pocket_read":
                            plan = pocket_import.prepare(store,pocket_import.read(value))
                            self.events.put(("pocket_plan",(plan,store.archive.active)))
                        else:
                            self.events.put(("pocket_merged",pocket_import.apply(store,value)))
                    except (ValueError, OSError) as exc:
                        raise Refused(str(exc) if isinstance(exc,ValueError) else "无法读取本机交接文件。") from exc
                elif action == "center_source":
                    try:
                        text = management.source_text(store, scope, value)
                    except ValueError as exc:
                        raise Refused(str(exc)) from exc
                    self.events.put(("center_source", text))
                elif action in ("center", "favorite"):
                    try:
                        if action == "favorite":
                            turn_id, enabled, value = value
                            store.timeline.set_favorite(scope, turn_id, enabled)
                        snapshot = management.page(store,scope,chat.card["version"],*(value or ()))
                    except ValueError as exc:
                        raise Refused(str(exc)) from exc
                    self.events.put(("center",snapshot))
                    if snapshot.section=="system":
                        progress = ("failed",0) if failed else store.timeline.preparation()
                        self.events.put(("index_progress",progress))
                elif action == "index_control":
                    if value not in ("resume","pause"):
                        raise Refused("请选择暂停或继续准备索引。")
                    try:
                        store.timeline.set_paused(value=="pause")
                    except (sqlite3.Error,ValueError) as exc:
                        raise Refused("无法准备本机索引，请检查可用空间与 SQLite 版本。") from exc
                    self.idle_index = True
                    preparing = failed = False
                    checked_at = -1
                    self.events.put(("index_progress",store.timeline.preparation()))
                elif action == "maintenance":
                    if value == "BACKUP":
                        path = store.archive.export()
                        result = f"已导出并验证同机加密快照。\n{path}\n请同时保留原位置的增量记录和独立恢复凭据。"
                    elif value == "verify" and store.archive.active:
                        count = store.archive.verify()
                        result = f"内存恢复演练通过。已核对 {count} 条增量和当前库摘要。"
                    elif value == "index":
                        store.timeline.build()
                        preparing = failed = False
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
                    self.events.put(("picture_data", (stop, value, data, observations(store, scope, value))))
                elif action == "picture_observe":
                    if observe(chat, *value, stop):
                        self.events.put(("picture_observed", None))
                elif action in ("transcribe", "pcm"):
                    if not stop.is_set():
                        if not self.asr_enabled:
                            raise Refused(ASR_DISABLED)
                        if chat.private is not None:
                            raise Refused("私密模式不启用本机语音转写。")
                        if decoder is None:
                            decoder = self.capture_warmup.take(stop)
                            if decoder is None and not stop.is_set():
                                decoder = self._transcriber()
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
                elif action == "diary_mark":
                    intent, selected = value
                    if intent not in ("preview","confirm","inspect"):
                        raise Refused("请选择一个本窗标记操作。")
                    if not stop.is_set():
                        now = chat.clock()
                        deadline = monotonic() + mark_reply_lifetime(now)
                        proof = resolve_mark(store,scope,chat.card["version"],int(now),selected)
                        if not stop.is_set():
                            self.events.put(("diary_mark",(stop,(intent,proof,deadline))))
                elif action == "diary_source":
                    try:
                        text = diary_source(store, scope, chat.card["version"], int(chat.clock()), *value)
                    except ValueError as exc:
                        raise Refused(str(exc)) from exc
                    if not stop.is_set():
                        self.events.put(("diary_source", (stop,text)))
                elif action == "diary":
                    try:
                        result = diary(store.db, scope, chat.card["version"], int(chat.clock()), value)
                    except ValueError as exc:
                        raise Refused(str(exc)) from exc
                    self.events.put(("diary", (stop,result)))
                elif action == "draft_reflection":
                    try:
                        result = diary(store.db, scope, chat.card["version"], int(chat.clock()), value)
                        draft = generate(result, self.provider, stop)
                    except ValueError as exc:
                        raise Refused(str(exc)) from exc
                    if draft and not stop.is_set():
                        self.events.put(("reflection_draft", (stop,draft)))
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
                elif action in ("preview", "erase", "pocket_remove"):
                    try:
                        if action == "preview":
                            self.events.put(("confirm_erase", store.timeline.preview(scope, value)))
                        elif action == "pocket_remove":
                            plan = store.timeline.preview(pocket_import.SCOPE,value)
                            self.events.put(("confirm_erase",plan))
                        else:
                            if value.scope == pocket_import.SCOPE:
                                pocket_import.erase(store,value)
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
            except BilingualReplyRejected as exc:
                if not stop.is_set():
                    if (action == "send" and chat.private is None and self.link is None
                            and isinstance(chat.provider, Ollama)):
                        self.events.put(("local_bilingual_rejected", stop))
                    else:
                        self.events.put(("error", str(exc)))
            except Refused as exc:
                self.events.put(("error", str(exc)))
            except Exception:
                self.events.put(("error", "操作失败，请检查本地文件、模型或依赖。"))
            finally:
                if action == "send" and self.model_trace is not None:
                    self.model_trace.finish(stop)
                if self.link and action in ("send", "picture", "private", "erase", "forget", "correct", "mute", "maintenance"):
                    self.link.publish(chat, desktop_done=desktop_done)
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
            # Attach this command's token for opt-in desktop handoff. Startup ready has no token.
            self.events.put(("ready", stop))

"""Opt-in USB companion. Only a paired loopback client may use the live Session."""
from hashlib import sha256
import json
import re
import secrets
from socketserver import StreamRequestHandler, ThreadingTCPServer
from struct import pack
from threading import Event, Lock, RLock, Thread
from time import monotonic

from .handoff import Coordinator
from .episodes import Relation, parse as parse_experience, review_requested
from .persona import pair
from .phone_memory import OPS as POCKET_OPS, PocketChannel
from .self_view import safe_tag as self_topic
from .speech import JapaneseVoice

PORT = 38194
TTL = 4


def reply(status, version=0, text="", audio=b""):
    return f"{status}\t{version}\t{text}".encode(), audio


class Outputs:
    """The PC is the local authority. Remote audio requires a short renewable lease."""
    def __init__(self, speaker, clock=monotonic):
        self.speaker = speaker
        self.lock = RLock()
        self.core = Coordinator("usb", ("pc", "phone"), "pc", ttl=TTL, clock=clock)
        self.epoch = 1
        self.clock = clock
        self.deadline = clock() + TTL
        self.pc_active = True

    def check(self):
        """Runs independently of the server heartbeat, including during a stalled accept loop."""
        with self.lock:
            if self.pc_active and self.clock() >= self.deadline:
                self.speaker.cancel()
                self.pc_active = False

    def heartbeat(self):
        with self.lock:
            self.check()
            lease = self._current()
            if lease.device_id == "pc":
                lease = self.core.renew(lease)
                if lease:
                    self.pc_active = True
                    self.deadline = lease.expires

    def _current(self):
        lease = self.core.current()
        if lease is None:
            self.check()
            self.core.request("pc", self.epoch)
            lease = self.core.current()
            self.epoch = lease.epoch
        return lease

    def submit(self, ticket, index, text):
        with self.lock:
            self.check()
            return self.pc_active and self.speaker.submit(ticket, index, text)

    def take(self):
        with self.lock:
            old = self._current()
            if old.device_id != "pc":
                return None
            if not self.speaker.stop_and_wait(self.speaker.ticket, 1):
                return None
            old = self._current()
            if not self.core.request("phone", old.epoch):
                return None
            self.core.stopped("pc", old.epoch)
            lease = self.core.current()
            if not lease or lease.device_id != "phone":
                return None
            self.pc_active = False
            self.epoch = lease.epoch
            return lease.epoch

    def control(self, op, epoch):
        with self.lock:
            lease = self._current()
            if lease.device_id != "phone" or lease.epoch != epoch:
                return False
            if op == "beat":
                return self.core.renew(lease) is not None
            if not self.core.request("pc", epoch):
                return False
            self.core.stopped("phone", epoch)
            current = self.core.current()
            self.pc_active = True
            self.deadline = current.expires
            self.epoch = current.epoch
            return True


def _notebook_labels(question):
    """Only explicit notebook metadata, never word matching in normal chat."""
    try:
        note = parse_experience(question)
    except ValueError:
        return ()
    if isinstance(note, Relation):
        return (note.left, note.right)
    if note:
        return (note.label,)
    label = self_topic(question)
    return (label,) if label else ()


class Link:
    """One server lifetime, one paired handset. Never write phone credentials to disk."""
    def __init__(self, session, speaker, voice=JapaneseVoice):
        if session.provider.name not in ("mock", "ollama"):
            raise ValueError("手机连接仅允许本机对话")
        self.session = session
        self.outputs = Outputs(speaker)
        self.code = secrets.token_hex(8)
        self.pair_generation = 0
        self.revoked_remote_epoch = None
        self.lock = RLock()
        self.disabled = Event()
        self.voice_lock = Lock()
        self.voice_factory = voice
        self.voice = None
        self.pocket = PocketChannel()
        self.voice_version = None
        self.pc_pending = None
        self._reset_reading()
        self.pending = None
        self.seen = {}
        self.version = 0
        self.snapshot = self.reading = ""
        self.agenda_choices = "[]"
        self.private = True
        self.closed = False

    def _reset_reading(self):
        self.turn_id = None
        self.blocks = ()
        self.cursor = 0
        self.pc_ticket = None
        self.remote_epoch = None
        self.issued = None
        self.returning = None

    def _collect(self, receipts):
        while self.cursor < len(self.blocks) and self.cursor + 1 in receipts:
            self.cursor += 1

    def cancel_pc(self, *, starting=False, stop_remote=False):
        """Freeze local receipts before a new desktop ticket replaces them."""
        with self.lock:
            ticket, receipts = self.outputs.speaker.cancel_report(self.pc_ticket, include_stopped=True)
            self._collect(receipts or ())
            self.pc_ticket = None
            self.returning = None
            if starting:
                self.pc_pending = ticket
            if starting or stop_remote:
                self.voice_version = self.remote_epoch = None
            return ticket

    def request_return(self):
        """An explicit PC click revokes renewal, never the old lease's stop deadline."""
        with self.lock, self.outputs.lock:
            if (self.outputs.pc_active or self.private or self.disabled.is_set() or self.closed
                    or self.pc_pending or self.pending or not self.blocks):
                return None
            self.voice_version = self.remote_epoch = None
            self.returning = object()
            return self.returning

    def poll_return(self, claim):
        with self.lock, self.outputs.lock:
            if claim is None or claim is not self.returning:
                return None, ""
            if not self.outputs.pc_active:
                return None
            self.returning = None
            return self.resume_pc()

    def resume_pc(self):
        with self.lock, self.outputs.lock:
            if (self.private or self.closed or self.disabled.is_set() or self.pc_pending
                    or self.pending or not self.blocks):
                return None, "暂无可接续的普通双语回复"
            if not self.outputs.pc_active or self.outputs._current().device_id != "pc":
                return None, "请先在手机停止朗读，等待播放权归还"
            ticket = self.cancel_pc()
            if self.cursor == len(self.blocks):
                return None, "本轮已全部播完"
            self.pc_ticket = ticket
            for i in range(self.cursor, len(self.blocks)):
                if not self.outputs.submit(ticket, i + 1, self.blocks[i]):
                    self.cancel_pc()
                    return None, "未能接续，请检查电脑语音"
            return ticket, f"电脑接续 · 第 {self.cursor + 1} / {len(self.blocks)} 句"

    def _remote_valid(self, epoch):
        lease = self.outputs.core.current()
        return (self.remote_epoch == epoch and self.voice_version == self.version
                and lease is not None and lease.device_id == "phone" and lease.epoch == epoch)

    def suspend(self, *, revoke_pocket=True):
        self.disabled.set()
        with self.lock:
            self.cancel_pc(stop_remote=True)
            self.private = True
            self.version += 1
            self.snapshot = self.reading = ""
            self.agenda_choices = "[]"
            self._reset_reading()
            self.pc_pending = None
            self.voice_version = None
            self.pocket.reset(revoke=revoke_pocket)
            if self.pending:
                self.pending[1].set()

    def publish(self, chat, *, desktop_done=None):
        """Only the Session worker reads SQLite."""
        if chat.private is not None:
            self.suspend()
            return
        # Preserve the last twelve slots (including historical date revisions).
        # Filtering before LIMIT would expose older messages when a topic is paused.
        history = chat.store.db.execute("""
            SELECT t.id,t.question,t.answer,t.status,EXISTS(
                SELECT 1 FROM evidence e JOIN facts f USING(revision)
                JOIN quiet_topics q ON q.scope=f.scope AND q.name=f.name
                WHERE e.turn=t.id)
            FROM turns t WHERE t.provider=? AND t.status!='observation'
            ORDER BY t.seq DESC LIMIT 12""", (chat.provider.name,)).fetchall()[::-1]
        muted = chat.store.memory.hidden(chat.provider.name)
        if muted:
            # These explicit labels are not ordinary fact-evidence edges. Apply
            # their own binding within the same twelve slots and voice check.
            history = [
                (turn, question, answer, state,
                 paused or any(label in muted for label in _notebook_labels(question)))
                for turn, question, answer, state, paused in history
            ]
        lines = []
        for _, question, answer, state, paused in history:
            if paused:
                continue
            lines.append("你  ·  " + question)
            lines.append("Amadeus  ·  " + (answer if state == "done" else "本轮未完成"))
        plans = chat.store.memory.agenda(chat.provider.name, int(chat.clock()))
        source_revisions = tuple(p.revision for p in plans[:12])
        sources = (dict(chat.store.db.execute(
            "SELECT revision,source FROM extraction WHERE revision IN (" +
            ",".join("?" for _ in source_revisions) + ")", source_revisions
        )) if source_revisions else {})
        if plans:
            lines.append("近期安排 · 北京时间\n" + "\n".join(f"{p.due}  {p.key}" for p in plans[:20]))
        reading, blocks, turn_id = "", (), None
        if history and history[-1][3] == "done" and not history[-1][4]:
            try:
                lines_to_read = history[-1][2].splitlines()
                reading = pair(lines_to_read[0])[0]
                if len(lines_to_read) <= 8:
                    parsed = tuple(pair(line)[0] for line in lines_to_read)
                    if all(len(line) <= 240 for line in parsed):
                        turn_id = history[-1][0]
                        blocks = parsed
            except (ValueError, IndexError):
                pass
        generation = None
        if chat.store.archive.active:
            generation, = chat.store.db.execute("SELECT token FROM main.backup_anchor").fetchone()
        with self.lock:
            self.returning = None
            if desktop_done is False:
                reading, blocks, turn_id = "", (), None
            if self.turn_id != turn_id or self.blocks != blocks:
                if self.pc_ticket is not None:
                    self.cancel_pc()
                self._reset_reading()
                self.turn_id, self.blocks = turn_id, blocks
            if desktop_done is not None:
                if desktop_done and blocks:
                    self.pc_ticket = self.pc_pending
                self.pc_pending = None
            self.version += 1
            self.snapshot = "\n\n".join(lines)
            self.agenda_choices = json.dumps(
                [{"key": p.key, "due": p.due} for p in plans[:20]],
                ensure_ascii=False, separators=(",", ":"))
            self.pocket.refresh(generation,chat.provider.name,plans,sources)
            self.reading = reading
            self.private = False

    def execute(self, chat, request, stop):
        key, version, question = request
        result = "failed"
        try:
            with self.lock:
                if self.disabled.is_set() or self.private or version != self.version or stop.is_set():
                    result = "stale"
                    return
            parts = []
            if chat.send(question, parts.append, cancelled=stop) == "done":
                result = "done"
                if chat.recollection:
                    result = "readonly"
                self.session.events.put(("history", chat.history()))
        finally:
            self.publish(chat)
            with self.lock:
                if result == "readonly" and stop.is_set():
                    # A canceled ephemeral read must not appear in a fresh
                    # pairing's snapshot or seed its next contextual query.
                    result = "stale"
                    chat.recollection = chat.project_focus = None
                if result == "readonly" and not self.private and not self.disabled.is_set():
                    self.snapshot += "\n\n本次只读查询\n" + "".join(parts)
                    self.reading = ""
                    self._reset_reading()
                self.seen[key] = self.seen[key][0], result
                self.pending = None

    def replace_link_code(self):
        """Explicit desktop revocation; the independent Pocket channel is not affected."""
        with self.lock, self.outputs.lock:
            if self.disabled.is_set() or self.private or self.closed:
                return None
            code = secrets.token_hex(8)
            if self.code == code:
                return None
            self.code = code
            self.pair_generation += 1
            self.voice_version = self.remote_epoch = self.issued = self.returning = None
            lease = self.outputs.core.current()
            # Revocation is not a stop acknowledgement. Retain the old deadline
            # and refuse release of that epoch even from the newly paired client.
            self.revoked_remote_epoch = lease.epoch if lease and lease.device_id == "phone" else None
            if self.pending:
                self.pending[1].set()
            return code

    def authorize_pocket(self):
        with self.lock:
            return self.pocket.gate(not self.disabled.is_set() and not self.closed and not self.private and self.pocket.backup)

    def stop_pocket(self):
        with self.lock:
            self.pocket.revoke()

    def handle(self, data):
        code, op, raw, key, text = data.decode().split("\t", 4)
        if op in POCKET_OPS:
            with self.lock:
                return self.pocket.receive(self,reply,code,op,int(raw),key,text)
        with self.lock:
            if not secrets.compare_digest(self.code.encode(), code.encode()):
                return reply("denied")
            generation = self.pair_generation
            version = int(raw)
            if self.disabled.is_set() or self.private or self.closed:
                return reply("locked")
            if op == "sync":
                if version == self.version:
                    return reply("same", self.version)
                return reply("snapshot", self.version, self.snapshot)
            if op == "agenda":
                if key or text:
                    return reply("invalid")
                if version != self.version:
                    return reply("stale")
                return reply("agenda", version, self.agenda_choices)
            if op == "send":
                if review_requested(text):
                    return reply("invalid")
                if not re.fullmatch("[0-9a-f]{32}", key) or not text.strip() or len(text.encode()) > 12000:
                    return reply("invalid")
                digest = sha256(text.encode()).digest()
                if key in self.seen:
                    previous, state = self.seen[key]
                    return reply(state if digest == previous else "conflict", self.version)
                if version != self.version:
                    return reply("stale", self.version)
                if self.pending:
                    return reply("busy")
                self.seen[key] = digest, "pending"
                stop = self.session.request("phone", (key, version, text))
                self.pending = key, stop
                return reply("pending", self.version)
            if op == "result":
                return reply(self.seen[key][1] if key in self.seen else "unknown", self.version)
            if op == "release":
                return reply("ok" if version != self.revoked_remote_epoch and self.outputs.control(op, version)
                             else "stale")
            if op == "beat":
                if self.voice_version != self.version or not self.outputs.control(op, version):
                    return reply("stale")
                return reply("ok", version)
            if op in ("drain", "next_audio"):
                if (not self._remote_valid(version) or text or key != str(self.cursor + 1)
                        or self.cursor >= len(self.blocks)):
                    return reply("stale")
                if op == "drain":
                    if self.issued != (version, key):
                        return reply("stale")
                    self.issued = None
                    self.cursor += 1
                    return reply("finished" if self.cursor == len(self.blocks) else "next",
                                 version, str(self.cursor + 1))
                line = self.blocks[self.cursor]
            elif version != self.version:
                return reply("stale")
            elif op in ("take", "take_next"):
                if self.pc_pending or self.pending or self.returning:
                    return reply("busy")
                if op == "take_next" and not self.blocks:
                    return reply("unavailable")
                epoch = self.outputs.take()
                if epoch:
                    self._collect(self.outputs.speaker.drained_for(self.pc_ticket))
                    self.pc_ticket = self.issued = None
                    self.voice_version = version
                    if op == "take_next":
                        if self.cursor >= len(self.blocks):
                            self.outputs.control("release", epoch)
                            return reply("finished")
                        self.remote_epoch = epoch
                        return reply("ok", epoch, str(self.cursor + 1))
                    return reply("ok", epoch)
                return reply("busy")
            elif op == "audio" and 0 < len(self.reading) <= 240:
                line = self.reading
            else:
                return reply("unavailable")
        if not self.voice_lock.acquire(False):
            return reply("busy")
        try:
            if self.voice is None:
                self.voice = self.voice_factory()
            samples = self.voice.generate(line)
            if self.voice.rate != 44100 or not 0 < len(samples) <= 44100 * 45:
                return reply("unavailable")
            audio = (samples * 32767).astype("<i2").tobytes()
        except Exception:
            return reply("unavailable")
        finally:
            self.voice_lock.release()
        with self.lock:
            if generation != self.pair_generation or self.disabled.is_set() or self.closed or self.private:
                return reply("stale")
            if op == "next_audio":
                if not self._remote_valid(version) or key != str(self.cursor + 1):
                    return reply("stale")
                self.issued = (version, key)
            elif version != self.version:
                return reply("stale")
            return reply("audio", version, audio=audio)


class Handler(StreamRequestHandler):
    def handle(self):
        self.connection.settimeout(5)
        try:
            header = self.rfile.read(4)
            if len(header) != 4:
                return
            size = int.from_bytes(header, "big")
            if not 0 < size <= 12500:
                return
            data = self.rfile.read(size)
            if len(data) != size:
                return
            message, audio = self.server.link.handle(data)
            self.wfile.write(pack(">I", len(message)) + message + pack(">I", len(audio)) + audio)
        except (ValueError, OSError, EOFError):
            return


class Bridge(ThreadingTCPServer):
    daemon_threads = True

    def __init__(self, link, port=PORT):
        self.link = link
        super().__init__(("127.0.0.1", port), Handler)
        self.thread = Thread(target=self.serve_forever, args=(0.1,), daemon=True)
        self.done = Event()
        self.watch = Thread(target=self._watch, daemon=True)
        self.watch.start()
        self.thread.start()

    def service_actions(self):
        if self.link.session.worker.is_alive() and not self.link.closed:
            self.link.outputs.heartbeat()

    def _watch(self):
        while not self.done.wait(.05):
            self.link.outputs.check()

    def close(self):
        self.link.closed = True
        self.link.suspend()
        self.done.set()
        self.watch.join()
        self.link.outputs.speaker.cancel()
        self.shutdown()
        self.server_close()
        self.thread.join()

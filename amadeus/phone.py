"""Opt-in USB companion. Only a paired loopback client may use the live Session."""
from hashlib import sha256
import re
import secrets
from socketserver import StreamRequestHandler, ThreadingTCPServer
from struct import pack
from threading import Event, Lock, RLock, Thread
from time import monotonic

from .handoff import Coordinator
from .persona import pair
from .phone_memory import OPS as POCKET_OPS, PocketChannel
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


class Link:
    """One server lifetime, one paired handset. Never write phone credentials to disk."""
    def __init__(self, session, speaker, voice=JapaneseVoice):
        if session.provider.name not in ("mock", "ollama"):
            raise ValueError("手机连接仅允许本机对话")
        self.session = session
        self.outputs = Outputs(speaker)
        self.code = secrets.token_hex(8)
        self.lock = RLock()
        self.disabled = Event()
        self.voice_lock = Lock()
        self.voice_factory = voice
        self.voice = None
        self.pocket = PocketChannel()
        self.voice_version = None
        self.pending = None
        self.seen = {}
        self.version = 0
        self.snapshot = self.reading = ""
        self.private = True
        self.closed = False

    def suspend(self, *, revoke_pocket=True):
        self.disabled.set()
        with self.lock:
            self.private = True
            self.version += 1
            self.snapshot = self.reading = ""
            self.voice_version = None
            self.pocket.reset(revoke=revoke_pocket)
            if self.pending:
                self.pending[1].set()

    def publish(self, chat):
        """Only the Session worker reads SQLite."""
        if chat.private is not None:
            self.suspend()
            return
        history = chat.history()
        lines = []
        for question, answer, state in history:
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
        reading = ""
        if history and history[-1][2] == "done":
            try:
                reading = pair(history[-1][1].splitlines()[0])[0]
            except (ValueError, IndexError):
                pass
        with self.lock:
            self.version += 1
            self.snapshot = "\n\n".join(lines)
            self.pocket.refresh(chat.store.archive.active,plans,sources)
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
                if result == "readonly" and not self.private and not self.disabled.is_set():
                    self.snapshot += "\n\n本次只读查询\n" + "".join(parts)
                    self.reading = ""
                self.seen[key] = self.seen[key][0], result
                self.pending = None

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
        if not secrets.compare_digest(self.code.encode(), code.encode()):
            return reply("denied")
        version = int(raw)
        with self.lock:
            if self.disabled.is_set() or self.private or self.closed:
                return reply("locked")
            if op == "sync":
                if version == self.version:
                    return reply("same", self.version)
                return reply("snapshot", self.version, self.snapshot)
            if op == "send":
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
                return reply("ok" if self.outputs.control(op, version) else "stale")
            if op == "beat":
                if self.voice_version != self.version or not self.outputs.control(op, version):
                    return reply("stale")
                return reply("ok", version)
            if version != self.version:
                return reply("stale")
            if op == "take":
                epoch = self.outputs.take()
                if epoch:
                    self.voice_version = version
                    return reply("ok", epoch)
                return reply("busy")
            if op != "audio" or not 0 < len(self.reading) <= 240:
                return reply("unavailable")
            line = self.reading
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
            if self.disabled.is_set() or self.closed or self.private or version != self.version:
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

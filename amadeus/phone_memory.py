"""Explicit foreground Pocket sync over the already trusted USB loopback."""
from collections import OrderedDict
from hashlib import sha256
import json
import re
import secrets
from threading import Event

from . import mobile_agenda, pocket_import

OPS = frozenset(("pocket_view","pocket_put","pocket_plan","pocket_result","pocket_check"))


class PocketChannel:
    """Caller holds the Link lock. Credentials and UI projection are never persisted."""
    def __init__(self):
        self.code = None
        self.backup = False
        self.version = 0
        self.state = ""
        self.pending = None
        self.seen = OrderedDict()

    def gate(self, allowed):
        if not allowed:
            self.revoke()
            return None
        self.revoke()
        self.code = secrets.token_hex(8)
        return self.code

    def revoke(self):
        if self.pending:
            self.pending[1].set()
        self.code = None
        self.pending = None
        self.seen.clear()

    def reset(self, revoke=True):
        if revoke:
            self.revoke()
        elif self.pending:
            key, ticket = self.pending
            ticket.set()
            self.seen[key] = self.seen[key][0],"revoked"
            self.pending = None
        self.state = ""
        self.version += 1
        self.backup = False

    def refresh(self, generation, scope, agenda, sources):
        self.backup = bool(generation)
        # Limited read-only projection, not the ordinary conversation snapshot.
        filtered = []
        for p in agenda[:12]:
            if generation and sources.get(p.revision):
                source = mobile_agenda.marker(sources[p.revision])
                filtered.append({"due":p.due, "key":p.key, "revision":p.revision, "source":source,
                                 "binding":mobile_agenda.binding(generation, scope, p.revision, source)})
        state = json.dumps({"agenda":filtered},ensure_ascii=False,separators=(",",":"))
        if state != self.state:
            self.version += 1
            self.state = state

    def receive(self, link, respond, code, op, version, key, text):
        if not self.code or not secrets.compare_digest(self.code.encode(),code.encode()):
            return respond("denied")
        if link.disabled.is_set() or link.private or link.closed:
            return respond("busy" if not link.closed else "locked")
        if not self.backup:
            return respond("backup")
        if op == "pocket_view":
            if key or text or version < 0:
                return respond("invalid")
            if version and version == self.version:
                return respond("same",self.version)
            return respond("pocket_state",self.version,self.state)
        if version or not re.fullmatch("[0-9a-f]{32}",key):
            return respond("invalid")
        if op == "pocket_result":
            return respond("invalid" if text else self.seen.get(key,(None,"unknown"))[1])
        data = text.encode()
        if not data or len(data)>11000:
            return respond("invalid")
        digest = sha256(op.encode()+b"\x00"+data).digest()
        previous = self.seen.get(key)
        if previous:
            return respond(previous[1] if digest==previous[0] else "conflict")
        if self.pending:
            return respond("busy")
        try:
            if op == "pocket_check":
                turns = mobile_agenda.parse_probe(text)
            elif op == "pocket_plan":
                turns = mobile_agenda.parse(text)
            else:
                turns = pocket_import.parse(b'{"format":"amadeus-pocket-history-v1","turns":['+data+b']}')
                if len(turns) != 1:
                    return respond("invalid")
        except (ValueError,RecursionError):
            return respond("invalid")
        if len(self.seen)>=64:
            self.seen.popitem(last=False)
        self.seen[key] = (digest,"pending")
        ticket = Event()
        self.pending = key,ticket
        link.session.request("phone_pocket",(key,ticket,turns))
        return respond("pending")

    def apply(self, link, chat, request):
        key,ticket,turns = request
        # The same lock is used for the consent control and the transaction gate.
        # The UI's synchronous privacy barrier sets disabled before queueing a switch.
        with link.lock:
            if not self.pending or self.pending != (key,ticket):
                return
            outcome = "failed"
            try:
                if ticket.is_set() or link.disabled.is_set() or link.closed or link.private or not self.code:
                    outcome = "revoked"
                elif chat.private is not None:
                    outcome = "locked"
                elif not chat.store.archive.active:
                    outcome = "backup"
                elif isinstance(turns,mobile_agenda.Probe):
                    outcome = mobile_agenda.check(chat, turns)
                elif isinstance(turns,mobile_agenda.Proposal):
                    outcome = mobile_agenda.apply(chat,key,turns)
                else:
                    plan = pocket_import.prepare(chat.store,turns)
                    outcome = plan.entries[0].state
                    if outcome == "new":
                        pocket_import.apply(chat.store,plan)
            except Exception:
                outcome = "failed"
            finally:
                self.seen[key] = self.seen[key][0],outcome
                self.pending = None
        if outcome == "applied":
            link.publish(chat)
            self_event = link.session.events
            self_event.put(("history",chat.history()))
            self_event.put(("phone_plan", "已接续一条手机改期；未设提醒"))


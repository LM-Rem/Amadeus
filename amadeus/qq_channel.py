"""Single-owner QQ channel composition; explicit adapters, no implicit network.

Only temporary delivery state lives here. Ordinary dialogue and provenance are
owned by QQConversation and the existing Amadeus ledger. In particular, claim
before generation and never automatically replay a claimed/uncertain message.
"""
from __future__ import annotations

from contextlib import closing
from hashlib import sha256
from pathlib import Path
from datetime import datetime
import os
import stat
import sqlite3
import time
from threading import Event, Thread


class ChannelError(ValueError):
    pass


def _token(value, maximum=256):
    if (not isinstance(value, str) or not 1 <= len(value) <= maximum
            or not value.isascii() or any(c.isspace() or not c.isprintable() for c in value)):
        raise ChannelError("invalid_channel_identifier")
    return value


def _digest(owner, message_id):
    return sha256((owner + "\0" + message_id).encode("ascii")).hexdigest()


class QQInbox:
    """Durable bounded inbox, scoped to one explicitly initialized QQ identity.

    No automatic reopen of an absent/deleted store, no copy of generated text.
    A claim permanently consumes queued text, even if processing crashes. The
    receiver can report unknown delivery; it must not regenerate or resend it.
    """
    APP_ID = 0x41514931
    MAX_PENDING = 32
    MAX_TEXT = 2000
    MAX_AGE = 240
    KEEP_AGE = 7 * 24 * 60 * 60
    MAX_ROWS = 16384

    @classmethod
    def initialize(cls, path, owner_id):
        owner_id = _token(owner_id)
        path = Path(path)
        if path.exists() or path.is_symlink() or path.parent.resolve() != path.parent.absolute():
            raise ChannelError("inbox_exists_or_unsafe")
        # The operator supplies an already-created account-only directory.
        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
        os.close(fd)
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(f"PRAGMA application_id={cls.APP_ID}")
            db.execute("CREATE TABLE identity(owner TEXT NOT NULL)")
            db.execute("INSERT INTO identity VALUES(?)", (owner_id,))
            db.execute("""CREATE TABLE inbox(
                       digest TEXT PRIMARY KEY, received REAL NOT NULL,
                       message_id TEXT, sender TEXT, timestamp TEXT, text TEXT,
                       state TEXT NOT NULL CHECK(state IN ('pending','claimed','done','uncertain','expired')),
                       receipt TEXT)""")
        return cls(path, owner_id)

    def __init__(self, path, owner_id, *, clock=time.time):
        self.path = Path(path).absolute()
        self.owner = _token(owner_id)
        self.clock = clock
        with closing(self._connect()):
            pass

    def _connect(self):
        info=self.path.lstat()
        if (self.path.is_symlink() or not stat.S_ISREG(info.st_mode) or info.st_nlink!=1
                or self.path.resolve()!=self.path or (os.name=="posix" and info.st_mode&0o077)
                or getattr(info,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0)):
            raise ChannelError("inbox_missing_or_unsafe")
        db = sqlite3.connect(self.path.as_uri() + "?mode=rw", uri=True, timeout=5)
        try:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA secure_delete=ON")
            db.execute("PRAGMA synchronous=FULL")
            if (db.execute("PRAGMA application_id").fetchone() != (self.APP_ID,)
                    or db.execute("SELECT owner FROM identity").fetchall() != [(self.owner,)]):
                raise ChannelError("inbox_owner_mismatch")
            return db
        except BaseException:
            db.close()
            raise

    def put(self, inbound):
        if inbound.sender_id != self.owner:
            return "unbound"
        message_id = _token(inbound.message_id, 512)
        stamp = inbound.timestamp
        if not isinstance(stamp, str) or len(stamp) > 64 or not stamp.isascii():
            raise ChannelError("invalid_timestamp")
        text = inbound.text
        if (not isinstance(text, str) or not text.strip() or len(text) > self.MAX_TEXT
                or any(not (c.isprintable() or c in "\n\t") for c in text)):
            return "unsupported_text"
        # Media input is not part of this text-first channel; don't process a
        # partial message while pretending its attachments were understood.
        if getattr(inbound, "attachments", ()):
            return "unsupported_attachment"
        now = self.clock()
        try:
            dt=datetime.fromisoformat(stamp.replace("Z","+00:00"))
            if dt.tzinfo is None or not -30<=now-dt.timestamp()<self.MAX_AGE:return "stale"
        except (ValueError,OverflowError,OSError):return "invalid_timestamp"
        digest = _digest(self.owner, message_id)
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE inbox SET state='expired',text=NULL,message_id=NULL,sender=NULL,timestamp=NULL WHERE state='pending' AND received<?", (now-self.MAX_AGE,))
            db.execute("DELETE FROM inbox WHERE state IN ('done','expired') AND received<?", (now-self.KEEP_AGE,))
            if db.execute("SELECT 1 FROM inbox WHERE digest=?",(digest,)).fetchone():
                return "duplicate"
            if (db.execute("SELECT count(*) FROM inbox WHERE state='pending'").fetchone()[0]>=self.MAX_PENDING
                    or db.execute("SELECT count(*) FROM inbox").fetchone()[0]>=self.MAX_ROWS):
                # Don't acknowledge a dropped event as if accepted. Gateway can
                # reconnect; a product operator can clear pressure explicitly.
                raise ChannelError("inbox_capacity")
            db.execute("INSERT INTO inbox VALUES(?,?,?,?,?,?,'pending',NULL)",
                       (digest,now,message_id,self.owner,stamp,text))
            return "accepted"

    def claim(self):
        with closing(self._connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE inbox SET state='expired',text=NULL,message_id=NULL,sender=NULL,timestamp=NULL WHERE state='pending' AND received<?", (self.clock()-self.MAX_AGE,))
            row=db.execute("SELECT digest,message_id,sender,timestamp,text FROM inbox WHERE state='pending' ORDER BY received,rowid LIMIT 1").fetchone()
            if not row:return None
            db.execute("UPDATE inbox SET state='claimed',text=NULL,message_id=NULL,sender=NULL,timestamp=NULL WHERE digest=?",(row[0],))
            return row

    def finish(self, digest, *, uncertain=False, receipt=None):
        if receipt is not None:
            receipt = sha256(_token(receipt, 512).encode("ascii")).hexdigest()
        with closing(self._connect()) as db, db:
            result=db.execute("UPDATE inbox SET state=?,receipt=? WHERE digest=? AND state='claimed'",("uncertain" if uncertain else "done",receipt,digest))
            if result.rowcount != 1:raise ChannelError("inbox_claim_not_owned")

    def cancel_pending(self):
        with closing(self._connect()) as db, db:
            db.execute("UPDATE inbox SET state='expired',text=NULL,message_id=NULL,sender=NULL,timestamp=NULL WHERE state='pending'")

    def counts(self):
        with closing(self._connect()) as db:
            return dict(db.execute("SELECT state,count(*) FROM inbox GROUP BY state"))


class QQChannel:
    """Composition over explicit transport, conversation, and optional media.

    Instances are opt-in. Avoid starting multiple workers for the same binding.
    All outgoing recipients are fixed to the verified owner, never model output.
    """
    def __init__(self, *, owner_id, inbox, transport, conversation, enabled=False,
                 compose_media=None, proactive=None, media_observer=None):
        self.owner=_token(owner_id)
        if inbox.owner != self.owner:raise ChannelError("inbox_owner_mismatch")
        self.inbox=inbox
        self.transport=transport
        self.conversation=conversation
        self.enabled=enabled is True
        if getattr(transport,"owner_openid",self.owner)!=self.owner:raise ChannelError("transport_owner_mismatch")
        self.compose_media=compose_media
        self.media_observer=media_observer
        self.proactive=proactive
        self.wake=Event()
        self.grant=lambda:True

    def _report_media(self,stage):
        if self.media_observer is not None:
            try:self.media_observer(stage)
            except Exception:pass

    def _allowed(self):
        try:return self.enabled and self.grant() is True
        except Exception:return False

    def on_message(self, inbound):
        if not self._allowed():return "disabled"
        status=self.inbox.put(inbound)
        if status=="accepted":
            if self.proactive is not None:
                self.proactive.note_activity(self.owner)
            self.wake.set()
        return status

    def process_once(self):
        if not self._allowed():return "disabled"
        row=self.inbox.claim()
        if row is None:return "empty"
        digest,message_id,sender,stamp,text=row
        uncertain=True
        receipt_id=None
        try:
            # Explicit voice command is a channel instruction, not a model tool.
            want_voice=text.startswith("/voice ") and bool(text[7:].strip())
            cloud=text.startswith("/cloud ") and bool(text[7:].strip())
            if want_voice or cloud:text=text[7:].strip()
            answer=self.conversation.handle(message_id,sender,text,stamp,cloud_requested=cloud)
            if not isinstance(answer,dict) or answer.get("status")!="reply":
                uncertain=False
                # Explicit status response, not a model answer or memory event.
                notice={"local_route_required":"电脑本地模型未就绪或未被选中，本次没有调用云端模型。",
                        "pc_offline":"电脑算力节点离线，本次没有自动切换云端。",
                        "cloud_not_authorized":"QQ 云端文字权限尚未开启，本次没有调用模型。",
                        "cloud_route_mismatch":"当前云端模型与授权不一致，本次没有调用模型。",
                        "cloud_quota_exhausted":"QQ 云端文字授权次数已用完，本次没有调用模型。",
                        "cloud_clock_rollback":"QQ 云端计时状态异常，本次没有调用模型。",
                        "cloud_budget_unavailable":"QQ 云端额度无法核验，本次没有调用模型。",
                        "cloud_request_already_spent":"本次请求已保留过云端额度，不重复调用。",
                        "memory_plan_stale":"记忆规划或来源已变化，本轮未保存。",
                        "persona_revision_conflict":"人格已更新，本轮旧版本回复未保存。"}.get(answer.get("status")) if isinstance(answer,dict) else None
                if notice and self._allowed():
                    receipt=self.transport.send(self.owner,reply_to=message_id,kind="text",content=notice,msg_seq=1)
                    uncertain=receipt.status=="unknown"
                    receipt_id=receipt.message_id if receipt.ok else None
                return "not_replied"
            if not self._allowed():return "disabled_after_generation"
            if not self.conversation.is_visible(answer.get("op_id")):
                uncertain=False;return "source_changed"
            reply_text=answer.get("zh")
            if not isinstance(reply_text,str) or not reply_text.strip() or len(reply_text)>4096:
                uncertain=False;return "invalid_reply"
            receipt=self.transport.send(self.owner,reply_to=message_id,kind="text",content=reply_text,msg_seq=1)
            if not receipt.ok:
                uncertain=receipt.status=="unknown"
                return "text_"+receipt.status
            receipt_id=receipt.message_id
            uncertain=False
            if self.compose_media is not None and self._allowed():
                # Text is already delivered; soft media failure must never cause
                # a duplicate text reply or unbounded provider retries.
                try:items=tuple(self.compose_media(answer,want_voice))[:2]
                except Exception:self._report_media("composition_failed");return "text_only_media_error"
                for seq,item in enumerate(items,2):
                    if not self._allowed() or item.kind not in ("image","voice"):break
                    if not self.conversation.is_visible(answer.get("op_id")):return "text_only_source_changed"
                    try:
                        self._report_media(item.kind+"_uploading")
                        upload=self.transport.upload(self.owner,kind=item.kind,data=item.data)
                        if not upload.ok:self._report_media(item.kind+"_upload_failed");return "text_only_upload_failed"
                        if not self._allowed():return "text_only_disabled"
                        if not self.conversation.is_visible(answer.get("op_id")):return "text_only_source_changed"
                        media=self.transport.send(self.owner,reply_to=message_id,kind=item.kind,content=upload.file_info,msg_seq=seq)
                        if not media.ok:self._report_media(item.kind+"_send_failed");return "text_only_media_"+media.status
                        self._report_media(item.kind+"_sent")
                    except Exception:self._report_media("media_transport_failed");return "text_only_media_error"
            return "sent"
        finally:
            self.inbox.finish(digest,uncertain=uncertain,receipt=receipt_id)

    def dispatch_proactive(self, *, resolve, permitted, decide=None):
        """A single explicit policy tick, never a timer or a default opt-in."""
        if not self._allowed() or self.proactive is None:return "disabled"
        def authorized(owner):
            return (self._allowed() and owner==self.owner and getattr(self.transport,"allow_proactive",False) is True
                    and permitted(owner) is True)
        def send(owner,text,intent_id):
            if not authorized(owner):raise ChannelError("proactive_permission_revoked")
            receipt=self.transport.send(self.owner,kind="text",content=text,reply_to=None)
            if not receipt.ok:raise ChannelError("proactive_delivery_unconfirmed")
            return receipt.message_id
        return self.proactive.dispatch(self.owner,resolve=resolve,permitted=authorized,send=send,decide=decide)

    def run(self, gateway, stop_event, *, max_reconnects=5):
        """Run only after explicit enable. Consecutive failures stop, no busy loop."""
        if not self._allowed():return "disabled"
        worker_stop=Event()
        def worker():
            while not (worker_stop.is_set() or stop_event.is_set()):
                self.wake.clear()
                try:status=self.process_once()
                except Exception:
                    # No exception body containing provider/user data is logged.
                    stop_event.set();return
                if status in ("disabled","empty"):self.wake.wait(.5)
        thread=Thread(target=worker,daemon=True,name="amadeus-qq-channel")
        thread.start()
        try:return gateway.run(self.on_message,stop_event,max_reconnects=max_reconnects)
        finally:
            self.enabled=False;worker_stop.set();self.wake.set()
            if hasattr(self.compose_media,"disable"):self.compose_media.disable()
            self.conversation.disable()
            thread.join(5)
            if thread.is_alive():
                # An interrupted claim remains consumed, never automatically retried.
                raise ChannelError("channel_worker_shutdown_pending")

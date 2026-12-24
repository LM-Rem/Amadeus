"""Isolated s5 ordinary QQ host: existing binding/inbox/admission, no network start.

Trusted host must supply the same authorized ComponentEvidenceReply as Web,
an existing owner-bound QQInbox and legacy receipt DB, a stable permission gate,
and a transport implementing the existing QQ transport send signature.
No cloud debit/fallback, new quota, pairing, migration, timer or media call.
"""
from contextlib import contextmanager
from threading import Event,Lock,RLock
from .qq_channel import QQInbox,ChannelError,_token,_digest
from .qq_core import QQConversation,_event_op,_fresh,_seconds
from .qq_transport import QQInbound,QQReceipt
from .qq_proactive import QQProactiveOutbox
from .web_amf2_runtime import LocalAccess
from .web_component_evidence_reply import ComponentEvidenceReply
from .web_component_capacity_gate import ComponentCapacityBlocked,BLOCKED
from .web_memory_source_graph import MAX_DIRECT
from .web_component_qq_proactive import ComponentQQSources
from .web_live_context import _split_bilingual_for_history

_NOTICE={
 "local_model_unavailable":"电脑本地模型未就绪，本次没有调用云端模型。",
 "cloud_not_authorized":"当前独立记忆通道只使用电脑本地模型，未调用云端 API。",
 "voice_unavailable":"当前独立记忆通道仅支持文字，暂未接入语音。请直接发送文字。",
 "stale_component_context":"记忆来源或设置已变化，本轮未发送。",
 "component_local_busy":"电脑正在处理另一段对话，本次未重复生成。请稍后再发一条消息。",
}

class ComponentQQDialogue:
    def __init__(self,*,owner_id,inbox,receipt_db,runtime,transport,guard,permission_stamp,
                 enabled=False,sources=None,proactive=None,resume_pending=None):
        self.owner=_token(owner_id)
        if (not isinstance(inbox,QQInbox) or inbox.owner!=self.owner or not isinstance(runtime,ComponentEvidenceReply)
            or getattr(transport,"owner_openid",None)!=self.owner or not callable(getattr(transport,"send",None))
            or not callable(guard) or not callable(permission_stamp) or type(enabled) is not bool
            or resume_pending is not None and not callable(resume_pending)):
            raise ChannelError("invalid_component_qq_binding")
        if sources is not None and (not isinstance(sources,ComponentQQSources) or sources.store is not runtime.store
                        or sources.authority!=runtime.store.node):
            raise ChannelError("component_qq_source_mismatch")
        if proactive is not None and (not isinstance(proactive,QQProactiveOutbox) or proactive.owner_id!=self.owner
                       or sources is not None and (proactive.policy!=sources.policy or proactive.clock is not sources.clock)):
            raise ChannelError("component_qq_outbox_mismatch")
        self.inbox=inbox;self.runtime=runtime;self.transport=transport;self.sources=sources;self.proactive=proactive
        # Use the exact legacy receipt schema and op derivation. The conversation
        # implementation is deliberately stopped and server=None, only its
        # verified reserve/mark functions are used; it cannot reach legacy AMF1 or API.
        self.receipts=QQConversation(None,receipt_db,owner_id=self.owner,enabled=False,cloud_enabled=False,clock=inbox.clock)
        self.guard=guard;self.permission_stamp=permission_stamp;self.resume_pending=resume_pending
        self._enabled=enabled;self._gate=RLock();self._slot=Lock();self._epoch=0;self._active=None;self._pending={}
        self.activity_ok=True

    def invalidate(self,*,disable=False):
        """Trusted host on revoked/changed route, privacy, logout or pairing.
        Cancels its own pending/active QQ jobs, not unrelated shared Web generation.
        """
        if type(disable) is not bool:raise ChannelError("invalid_qq_setting")
        with self._gate:
            self._epoch+=1
            if disable:self._enabled=False
            if self._active is not None:self._active.set()
            self._pending.clear()
            self.inbox.cancel_pending()
            maintenance=getattr(self.runtime,"semantic_maintenance",None)
            if maintenance is not None:maintenance.cancel_channel("qq")

    def configure(self,enabled):
        if type(enabled) is not bool:raise ChannelError("invalid_qq_setting")
        if not enabled:self.invalidate(disable=True)
        else:
            with self._gate:
                if not self._enabled:self._epoch+=1;self._enabled=True

    def _stamp(self):
        # None/False/empty means unavailable or ordinary permission revoked.
        value=self.permission_stamp(self.owner)
        if (type(value) not in (str,int) or type(value) is str and (not value or len(value)>128)
                or type(value) is int and value<0):
            raise ChannelError("component_qq_permission")
        return self._epoch,value

    @contextmanager
    def _authorized(self,expected=None,event=None):
        # Host uses same auth mutex as Web/private/route changes. Release during
        # model computation; runtime re-enters both preparation and commit gates.
        with self.guard(),self._gate:
            if not self._enabled or event is not None and event.is_set():raise ChannelError("component_qq_permission")
            stamp=self._stamp()
            if expected is not None and stamp!=expected:raise ChannelError("component_qq_permission")
            yield stamp

    def _access(self,stamp,event):
        return LocalAccess("qq",lambda:self._authorized(stamp,event))

    def on_message(self,inbound):
        if type(inbound) is not QQInbound:return "ignored"
        try:
            with self._authorized() as stamp:
                state=self.inbox.put(inbound)
                if state=="accepted":
                    key=_digest(self.owner,inbound.message_id);self._pending[key]=stamp
                    # Existing inbox bounds the number. No old accepted entry may
                    # silently receive a new session stamp after a restart.
                    if len(self._pending)>64:
                        for k in tuple(self._pending)[:-32]:self._pending.pop(k,None)
                    if self.proactive is not None:
                        try:self.proactive.note_activity(self.owner)
                        except Exception:
                            # Host's proactive permission callback must also require activity_ok.
                            # A failed activity update is not permission to contact proactively.
                            self.activity_ok=False
                return state
        except ChannelError as e:
            if str(e)=="component_qq_permission":return "disabled"
            raise

    @staticmethod
    def _accepted(result):
        return (type(result) is QQReceipt and result.ok is True and result.status=="sent"
                and type(result.message_id) is str and 0<len(result.message_id)<=512
                and result.message_id.isascii() and not any(c.isspace() or not c.isprintable() for c in result.message_id))

    def _send_notice(self,message_id,reason,stamp,event):
        text=_NOTICE.get(reason)
        if text is None:return "not_replied",None,False
        try:
            with self._authorized(stamp,event):
                r=self.transport.send(self.owner,reply_to=message_id,kind="text",content=text,msg_seq=1)
        except Exception:return "notice_uncertain",None,True
        if self._accepted(r):return "not_replied",r.message_id,False
        return "notice_uncertain",None,True

    def process_once(self):
        if not self._slot.acquire(False):return "busy"
        row=None;uncertain=True;receipt_id=None;reserved=False;marked=False;op=None;event=Event()
        try:
            try:
                with self._authorized() as stamp:
                    row=self.inbox.claim()
                    if row is None:return "empty"
                    digest,message_id,sender,sent,text=row
                    admitted=self._pending.pop(digest,None)
                    if admitted is None:
                        # Unclaimed queued text is durable in the old inbox. Only
                        # the host's verified same binding/grant recovery can resume
                        # it; a leftover queue across an uncertain cutover cannot.
                        if self.resume_pending is None or self.resume_pending(self.owner,stamp[1]) is not True:
                            return "old_session_held"
                    elif admitted!=stamp:return "old_session_held"
                    if sender!=self.owner or not _fresh(self.inbox.clock(),_seconds(sent)):return "stale_event"
                    self._active=event
            except ChannelError as e:
                if str(e)=="component_qq_permission":return "disabled"
                raise
            # Preserve existing identity and deterministic receipt across versions.
            op=_event_op(sender,message_id)
            try:admission=self.receipts._reserve(op)
            except Exception:return "receipt_unavailable"
            if admission!="new":
                uncertain=admission!="duplicate"
                return admission
            reserved=True
            access=self._access(stamp,event)
            # Never recreate a previously committed or withdrawn op even if the
            # old response DB was missing that receipt (e.g. candidate cutover).
            s=self.runtime.store
            with self._authorized(stamp,event),s._lock:
                with s._tx() as (db,_):
                    used=(db.execute("SELECT 1 FROM components WHERE op=? LIMIT 1",(op,)).fetchone()
                          or db.execute("SELECT 1 FROM dead WHERE op=? LIMIT 1",(op,)).fetchone())
                if used:return "component_op_held"
                try:self.runtime.capacity.preflight(allowed=True,events=3,refs=3,edges=MAX_DIRECT+1)
                except ComponentCapacityBlocked:
                    self.receipts._mark(op,"held");marked=True;uncertain=False
                    return BLOCKED
            reason=("cloud_not_authorized" if text.startswith("/cloud ") else
                    "voice_unavailable" if text.startswith("/voice ") else None)
            if reason:
                self.receipts._mark(op,"held");marked=True
                code,receipt_id,uncertain=self._send_notice(message_id,reason,stamp,event)
                return code
            try:
                committed=self.runtime.generate(access,op_id=op,prompt=text,cancel=event)
            except Exception as e:
                reason=str(e) if isinstance(e,ValueError) else ""
                self.receipts._mark(op,"held");marked=True
                if isinstance(e,ComponentCapacityBlocked):
                    uncertain=False;return BLOCKED
                if reason in _NOTICE:
                    code,receipt_id,uncertain=self._send_notice(message_id,reason,stamp,event)
                    return code
                return "generation_held"
            # Native commit is irreversible here; never turn optional annotation
            # or a notification failure into a second model call.
            self.receipts._mark(op,"done");marked=True
            if self.sources is not None:
                try:
                    with self._authorized(stamp,event):
                        self.sources.record_followup(committed["user"],committed_answer=committed["answer"])
                except Exception:pass
            a=committed["answer"];u=committed["user"]
            try:raw=self.runtime.answer(access,a)
            except (ValueError,ChannelError):
                uncertain=False;return "source_or_permission_changed"
            ja,zh=_split_bilingual_for_history(raw,max_chars=2000)
            if not ja or not zh:
                uncertain=False;return "invalid_reply"
            # Re-read raw source and authorization immediately before actual
            # transport invocation. No arbitrary model-selected destination.
            try:
                with self._authorized(stamp,event),s._lock:
                    if not _fresh(self.inbox.clock(),_seconds(sent)):uncertain=False;return "stale_event"
                    try:
                        if s.read(a,mode="normal")!=raw or u not in s.describe(a,mode="normal").parents:
                            uncertain=False;return "source_changed"
                    except ValueError:uncertain=False;return "source_changed"
                    try:self.runtime.capacity.preflight(allowed=True,events=1,refs=1,edges=1)
                    except ComponentCapacityBlocked:
                        uncertain=False;return BLOCKED
                    r=self.transport.send(self.owner,reply_to=message_id,kind="text",content=zh,msg_seq=1)
                    if not self._accepted(r):return "text_uncertain"
                    receipt_id=r.message_id;uncertain=False
                    if self.sources is not None:
                        try:self.sources.record_accepted_reply(a,r,media="text")
                        except Exception:pass
                    return "sent"
            except ChannelError:
                # If transport itself raised ChannelError it could have sent;
                # keep the conservative uncertain record.
                return "text_uncertain"
            except Exception:return "text_uncertain"
        finally:
            try:
                if reserved and not marked:
                    try:self.receipts._mark(op,"held")
                    except Exception:pass
                if row is not None:self.inbox.finish(row[0],uncertain=uncertain,receipt=receipt_id)
            finally:
                with self._gate:self._active=None
                self._slot.release()

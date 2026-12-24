"""Composed, fixture-only QQ lane inside the persistent s5 daily process.

Uses original durable inbox/receipt/outbox and Tencent protocol adapters.
No real QQ account, TLS/websocket dialer, provider credentials, scheduling,
automatic old-queue resume or deployment. This is deliberately synthetic-only.
"""
from __future__ import annotations

from contextlib import contextmanager
from pathlib import Path
from hashlib import sha256
from threading import Event
import json
import re
import time
from uuid import uuid4

from .qq_channel import QQInbox,ChannelError,_digest
from .qq_core import _event_op,_fresh,_seconds
from .qq_cloud_budget import DailyQQCloudBudget
from .qq_proactive import QQProactiveOutbox,Policy
from .qq_transport import QQGateway,QQTransport,QQReceipt
from .qq_media import ReplyPlan,build_media,StickerCatalog
from .qq_voice_synthesis import synthesize_bounded_voice
from .web_component_qq_dialogue import ComponentQQDialogue,_NOTICE
from .web_component_qq_media import QQMediaTurn,QQMediaReceipt
from .web_component_qq_proactive import ComponentQQSources,ComponentQQDispatch
from .web_component_current_cloud import ComponentCloudCurrent,CloudCurrentAccess
from .web_component_capacity_gate import ComponentCapacityBlocked,BLOCKED
from .web_memory_source_graph import MAX_DIRECT
from .web_component_persistent_host import WitnessBoundStore,_directory,_regular,_no_inspection,_separate
from .web_live_context import _split_bilingual_for_history

MARKER="SYNTHETIC_QQ_ONLY.json"


class _RoutedDialogue(ComponentQQDialogue):
    """Fixture extension of #235. Its old claim/receipt/permission gates remain;
    route choice is trusted host configuration, never a tool/model proposal.
    """
    def __init__(self,*args,cloud=None,pc_online=None,voice_fixture=None,silk_fixture=None,stickers=None,automatic_media=False,fixture_qq_reply=None,**kw):
        super().__init__(*args,**kw)
        if (cloud is not None and (type(cloud) is not ComponentCloudCurrent or
                                   cloud.store is not self.runtime.store or cloud.owner!=self.owner) or
            not callable(pc_online) or voice_fixture is not None and not callable(voice_fixture) or
            silk_fixture is not None and not callable(silk_fixture) or stickers is not None and not isinstance(stickers,StickerCatalog) or
            type(automatic_media) is not bool or fixture_qq_reply is not None and not callable(fixture_qq_reply)):
            raise ValueError("synthetic_qq_route_required")
        self.cloud=cloud;self.pc_online=pc_online
        self.voice_fixture=voice_fixture;self.silk_fixture=silk_fixture;self.stickers=stickers
        self.automatic_media=automatic_media;self.fixture_qq_reply=fixture_qq_reply

    def _media_permission(self,stamp,event):
        try:
            with self._authorized(stamp,event):return self.automatic_media is True
        except Exception:return False

    def _route(self,text):
        if text.startswith("/voice "):
            return "voice" if self.voice_fixture and self.silk_fixture else "voice_unavailable",None
        if text.startswith("/sticker "):
            parts=text.split(maxsplit=2)
            sid=parts[1] if len(parts)==3 else ""
            return ("sticker",sid) if self.stickers and sid in self.stickers.ids else ("sticker_unavailable",None)
        if text.startswith("/cloud "):
            return ("cloud","explicit") if self.cloud else ("cloud_not_authorized",None)
        if self.cloud is not None:
            try:offline=self.pc_online() is False
            except Exception:offline=False
            if offline:return "cloud","pc_offline"
        return "local",None

    def _cloud_access(self,stamp,event,reason):
        return CloudCurrentAccess(self.owner,"qq",reason,lambda:self._authorized(stamp,event),
                                  self.permission_stamp,self.pc_online)

    def _proof(self,a,u,raw,sent,stamp,event):
        """Use only the actual still-authorized committed ordinary source."""
        s=self.runtime.store
        try:
            with self._authorized(stamp,event),s._lock:
                return (_fresh(self.inbox.clock(),_seconds(sent)) and s.read(a,mode="normal")==raw
                        and u in s.describe(a,mode="normal").parents)
        except Exception:return False

    def _media(self,kind,extra,ja,zh,a,u,raw,sent,message_id,stamp,event,*,seq=2,decision=None):
        def current():
            return (self._proof(a,u,raw,sent,stamp,event) and
                    (decision is None or decision.source==a and decision.permits(kind,runtime=self.runtime,catalog=self.stickers)))
        if not current():return "media_withdrawn",False
        try:
            if kind=="voice":
                # Explicit synthetic local PCM fixture; no paid/real TTS or
                # voice identity inferred from model output. Bounded old QQ
                # voice segmentation and checked SILK envelope reused.
                wav=synthesize_bounded_voice(self.voice_fixture,ja,event,current=current)
                media=build_media(ReplyPlan(zh,ja),wav=wav,silk_encoder=self.silk_fixture,is_current=current)
            else:
                media=build_media(ReplyPlan(zh,sticker_id=extra),stickers=self.stickers,is_current=current)
            if len(media.items)!=1:return "media_unavailable",False
            item=media.items[0]
            if decision is not None and kind=="sticker" and sha256(item.data).hexdigest()!=decision.sticker_digest:
                return "media_withdrawn",False
        except Exception:return "media_unavailable",False
        s=self.runtime.store
        try:
            with self._authorized(stamp,event),s._lock:
                if not current():return "media_withdrawn",False
                if decision is not None:
                    try:self.runtime.capacity.preflight(allowed=True,events=1,refs=1,edges=1)
                    except ComponentCapacityBlocked:return BLOCKED,False
                # Upload never implies send. Source and permission checked
                # again after upload, before the separate fixed msg_seq=2.
                r=self.transport.upload(self.owner,kind=item.kind,data=item.data)
                if type(r) is not QQReceipt or r.ok is not True or r.status!="uploaded" or not r.file_info:
                    return "media_upload_failed",True
                if not current():return "media_withdrawn",False
                r=self.transport.send(self.owner,reply_to=message_id,kind=item.kind,content=r.file_info,msg_seq=seq)
                if not self._accepted(r):return "media_uncertain",True
                if self.sources is not None:
                    try:self.sources.record_accepted_reply(a,r,media=item.kind)
                    except Exception:pass
                return "sent_media",False
        except Exception:return "media_uncertain",True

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
                    # Candidate never resumes an old/cross-epoch unclaimed queue.
                    if admitted!=stamp:return "old_session_held"
                    if sender!=self.owner or not _fresh(self.inbox.clock(),_seconds(sent)):return "stale_event"
                    self._active=event
            except ChannelError as e:
                if str(e)=="component_qq_permission":return "disabled"
                raise
            # A newly authorized incoming interaction preempts optional
            # local idle compression, even if an explicit cloud route follows.
            self.runtime.preempt_idle()
            op=_event_op(sender,message_id)
            try:admission=self.receipts._reserve(op)
            except Exception:return "receipt_unavailable"
            if admission!="new":uncertain=admission!="duplicate";return admission
            reserved=True;access=self._access(stamp,event);s=self.runtime.store
            with self._authorized(stamp,event),s._lock:
                with s._tx() as (db,_):
                    used=(db.execute("SELECT 1 FROM components WHERE op=? LIMIT 1",(op,)).fetchone()
                          or db.execute("SELECT 1 FROM dead WHERE op=? LIMIT 1",(op,)).fetchone())
                if used:return "component_op_held"
                try:self.runtime.capacity.preflight(allowed=True,events=4,refs=4,edges=MAX_DIRECT+2)
                except ComponentCapacityBlocked:
                    self.receipts._mark(op,"held");marked=True;uncertain=False;return BLOCKED
                route,extra=self._route(text)
            if route in ("cloud_not_authorized","voice_unavailable","sticker_unavailable"):
                self.receipts._mark(op,"held");marked=True
                if route=="sticker_unavailable":uncertain=False;return route
                code,receipt_id,uncertain=self._send_notice(message_id,route,stamp,event);return code
            try:
                if route=="cloud":
                    # #239 prior QQ daily grant, debit + exact current-only
                    # payload; no persona database, history, planner or fallback.
                    committed=self.cloud.generate(self._cloud_access(stamp,event,extra),
                                                  op_id=op,prompt=text,cancel=event)
                else:
                    opts={}
                    if (route=="local" and self._media_permission(stamp,event) and
                            (self.voice_fixture and self.silk_fixture or self.stickers)):
                        turn=QQMediaTurn(operation=op,runtime=self.runtime,
                            allowed=lambda:self._media_permission(stamp,event),
                            allow_voice=bool(self.voice_fixture and self.silk_fixture),
                            catalog=self.stickers,fixture_reply=self.fixture_qq_reply)
                        if turn.options["allow_voice"] or turn.options["sticker_ids"]:opts["qq_media"]=turn
                    committed=self.runtime.generate(access,op_id=op,prompt=text,cancel=event,**opts)
            except Exception as e:
                reason=str(e) if isinstance(e,ValueError) else ""
                self.receipts._mark(op,"held");marked=True
                if isinstance(e,ComponentCapacityBlocked):uncertain=False;return BLOCKED
                if reason in _NOTICE:
                    code,receipt_id,uncertain=self._send_notice(message_id,reason,stamp,event);return code
                return "generation_held"
            self.receipts._mark(op,"done");marked=True
            if self.sources is not None and route!="cloud":
                try:
                    with self._authorized(stamp,event):
                        self.sources.record_followup(committed["user"],committed_answer=committed["answer"])
                except Exception:pass
            a=committed["answer"];u=committed["user"]
            try:raw=self.runtime.answer(access,a)
            except (ValueError,ChannelError):uncertain=False;return "source_or_permission_changed"
            ja,zh=_split_bilingual_for_history(raw,max_chars=2000)
            if not ja or not zh:uncertain=False;return "invalid_reply"
            try:
                with self._authorized(stamp,event),s._lock:
                    if not self._proof(a,u,raw,sent,stamp,event):uncertain=False;return "source_changed"
                    try:self.runtime.capacity.preflight(allowed=True,events=1,refs=1,edges=1)
                    except ComponentCapacityBlocked:uncertain=False;return BLOCKED
                    r=self.transport.send(self.owner,reply_to=message_id,kind="text",content=zh,msg_seq=1)
                    if not self._accepted(r):return "text_uncertain"
                    receipt_id=r.message_id;uncertain=False
                    if self.sources is not None:
                        try:self.sources.record_accepted_reply(a,r,media="text")
                        except Exception:pass
            except Exception:return "text_uncertain"
            if route in ("voice","sticker"):
                status,uncertain=self._media(route,extra,ja,zh,a,u,raw,sent,message_id,stamp,event)
                return status
            decision=committed.get("qqMediaReceipt")
            if route=="local" and type(decision) is QQMediaReceipt and decision.source==a:
                parts=[]
                if decision.voice:parts.append(("voice",None))
                if decision.sticker_id is not None:parts.append(("sticker",decision.sticker_id))
                for seq,(kind,extra) in enumerate(parts,2):
                    status,uncertain=self._media(kind,extra,ja,zh,a,u,raw,sent,message_id,stamp,event,seq=seq,decision=decision)
                    if status!="sent_media":return status
                if parts:return "sent_media"
            return "sent"
        finally:
            try:
                if reserved and not marked:
                    try:self.receipts._mark(op,"held")
                    except Exception:pass
                if row is not None:self.inbox.finish(row[0],uncertain=uncertain,receipt=receipt_id)
            finally:
                with self._gate:self._active=None
                self._slot.release()


class SyntheticPersistentQQ:
    """Only an explicit new synthetic fixture, not a production service.

    Already prepared account-scoped files under a dedicated fixture root.
    Same actual PersistentHost store, ComponentEvidenceReply and PersonaAdmin
    as Web. Provider and gateway are injected fake-wire callbacks only. No
    daemon, automatic start, real secrets, provider replacement or time reset.
    """
    def __init__(self,server,root,owner,*,transport,connect,cloud_provider=None,
                 pc_online=lambda:True,voice_fixture=None,silk_fixture=None,stickers=None,
                 clock=time.time,enabled=False,proactive=False,automatic_media=False,fixture_qq_reply=None):
        if (not getattr(getattr(server,"daily",None),"fixture",False) or
            not isinstance(server.daily.store,WitnessBoundStore) or
            server.server_address[0]!="127.0.0.1" or
            type(owner) is not str or not re.fullmatch("synthetic-[A-Za-z0-9_-]{1,70}",owner) or
            type(transport) is not QQTransport or transport.live or transport.owner_openid!=owner or
            not transport.app_id.startswith("synthetic-") or transport.allow_proactive!=proactive or
            not callable(connect) or not callable(clock) or not callable(pc_online) or
            type(enabled) is not bool or type(proactive) is not bool or type(automatic_media) is not bool or fixture_qq_reply is not None and not callable(fixture_qq_reply)):
            raise ValueError("synthetic_persistent_qq_required")
        root=_directory(root,protected=True);_no_inspection(root)
        _separate(root,server.daily.store.path.parent,server.daily.store.floor.parent,server.daily.store.external_witness.path.parent)
        marker=_regular(root/MARKER,protected=True)
        if marker.stat().st_size>1024 or json.loads(marker.read_text("utf8"))!={"pair":server.daily.store.pair,"node":server.daily.store.node,"owner":owner,"purpose":"synthetic-only"}:
            raise ValueError("synthetic_qq_marker")
        paths=[_regular(root/k,protected=True) for k in ("inbox","receipts","outbox","budget")]
        if len(set(paths))!=len(paths):raise ValueError("synthetic_qq_paths")
        if stickers is not None and (not isinstance(stickers,StickerCatalog) or stickers._root.parent!=root):
            raise ValueError("synthetic_sticker_scope")
        runtime=server.daily.run
        from .web_component_daily import Fixture
        if (automatic_media and type(runtime.backend) is Fixture and fixture_qq_reply is None or
                fixture_qq_reply is not None and type(runtime.backend) is not Fixture):
            raise ValueError("synthetic_qq_model_only")
        if (getattr(server,"component_admin",None) is None or
            runtime.persona_provider is not server.component_admin.persona):
            raise ValueError("shared_component_persona_required")
        self.server,self.owner,self.root=server,owner,root
        self._enabled=enabled;self._epoch=uuid4().hex;self._proactive=proactive
        self.clock=clock;self.runtime=runtime
        self.inbox=QQInbox(paths[0],owner,clock=clock)
        self.policy=Policy(daily_cap=16,quiet_start=None,quiet_end=None,cooldown_seconds=0)
        self.outbox=QQProactiveOutbox(paths[2],owner,clock=clock,policy=self.policy)
        self.budget=DailyQQCloudBudget(paths[3],owner,clock)
        if self.budget.status()["cap"]!=16:raise ValueError("existing_qq_budget_required")
        self.sources=ComponentQQSources(runtime.store,enabled=True,memory_enabled=proactive,
                                        allowed=lambda:self.permission(owner) is not None,
                                        private=self.private,authority_node=runtime.store.node,clock=clock,policy=self.policy)
        self.proactive=ComponentQQDispatch(self.sources,self.outbox)
        self.transport=transport;self.gateway=QQGateway(transport,connect=connect)
        self.cloud=(ComponentCloudCurrent(runtime.store,self.budget,owner_id=owner,provider=cloud_provider,enabled=enabled)
                    if cloud_provider is not None else None)
        self.dialogue=_RoutedDialogue(owner_id=owner,inbox=self.inbox,receipt_db=paths[1],runtime=runtime,
                                      transport=transport,guard=self.guard,permission_stamp=self.permission,
                                      enabled=enabled,sources=self.sources,
                                      proactive=self.outbox if proactive else None,resume_pending=None,
                                      cloud=self.cloud,pc_online=pc_online,
                                      voice_fixture=voice_fixture,silk_fixture=silk_fixture,stickers=stickers,
                                      automatic_media=automatic_media,fixture_qq_reply=fixture_qq_reply)

    def private(self):
        return any(x.get("private") for k,x in self.server.daily.sessions.items() if k in self.server.sessions)

    def permission(self,owner):
        if not self._enabled or self.private() or owner!=self.owner:return None
        return self._epoch

    @contextmanager
    def guard(self):
        with self.server.gate:
            self.runtime.store.assert_ingress_resolved()
            self.server.daily.check()
            yield

    def run_gateway(self,stop,*,max_reconnects=0):
        return self.gateway.run(self.dialogue.on_message,stop,max_reconnects=max_reconnects)

    def process_once(self):return self.dialogue.process_once()

    def dispatch_proactive(self):
        # Explicit fixture tick, never scheduling or automatic contact.
        if not self._proactive:raise ValueError("synthetic_proactive_disabled")
        with self.guard():self.proactive.offer_current(self.owner)
        def permitted(owner):
            return self.permission(owner) is not None and self.dialogue.activity_ok
        return self.proactive.dispatch(self.owner,permitted=permitted,guard=self.guard,
            transport=lambda owner,text,_:self.transport.send(owner,kind="text",content=text,msg_seq=1))

    def close(self):
        with self.server.gate:
            self._enabled=False;self._epoch=uuid4().hex
            self.dialogue.invalidate(disable=True)
            if self.cloud is not None:self.cloud.invalidate(disable=True)


"""Opt-in composition for an already-open Amadeus daily server, no public route."""
from datetime import datetime
from hashlib import sha256
import hmac
import os
from pathlib import Path
import re
import secrets
from threading import Event, Lock
import time

from .qq_channel import QQChannel, QQInbox, ChannelError
from .qq_core import QQConversation
from .qq_media import plan_reply, build_media, installed_silk_encoder
from .qq_voice_synthesis import synthesize_bounded_voice
from .qq_intent import parse_action
from .qq_proactive import QQProactiveOutbox, P8AgendaSources, Policy
from .qq_transport import QQTransport, QQInbound, QQReceipt, QQGateway


class PairingChallenge:
    """One-time owner confirmation from an authenticated gateway C2C event.

    Never examines/archives unrelated text beyond equality; identity is only
    returned after the operator sends an unpredictable code to their bot.
    """
    def __init__(self, *, clock=time.time, lifetime=180):
        if type(lifetime)is not int or not 30<=lifetime<=300:raise ChannelError("pairing_lifetime")
        self.code="AMDS-"+secrets.token_hex(12).upper()
        self._digest=sha256(self.code.encode("ascii")).digest()
        self._until=clock()+lifetime
        self._clock=clock
        self._lock=Lock()
        self._owner=None

    def inspect(self, event):
        if not isinstance(event,dict) or type(event.get("op")) is not int or event["op"]!=0 or event.get("t")!="C2C_MESSAGE_CREATE":return None
        d=event.get("d")
        if not isinstance(d,dict) or any(k in d for k in ("group_id","group_openid","guild_id","channel_id")):return None
        author=d.get("author")
        if not isinstance(author,dict) or author.get("bot"):return None
        owner=author.get("user_openid")
        text=d.get("content")
        if (not isinstance(owner,str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}",owner)
                or not isinstance(text,str) or not text.isascii() or len(text)!=len(self.code)
                or not hmac.compare_digest(sha256(text.encode("ascii")).digest(),self._digest)):
            return None
        try:
            stamp=d["timestamp"]
            dt=datetime.fromisoformat(stamp.replace("Z","+00:00"))
            if dt.tzinfo is None or not -30<=self._clock()-dt.timestamp()<180:return None
            mid=d["id"]
            if not isinstance(mid,str) or not mid.isascii() or not 0<len(mid)<=512 or not all(33<=ord(c)<=126 for c in mid):return None
        except (TypeError,ValueError,KeyError,AttributeError,OverflowError,OSError):return None
        with self._lock:
            if self._owner is not None or self._clock()>=self._until:return None
            self._owner=owner
            self.code="" # invalidate the public display string; digest retained only in memory
            return QQInbound(mid,owner,"",stamp,())


class PairingTransport(QQTransport):
    """Read-only pairing gateway. Cannot send text, media, or unsolicited messages."""
    def __init__(self, challenge, *, app_id, secret_source, request=None, live=False):
        super().__init__(owner_openid="pairing-unbound",app_id=app_id,secret_source=secret_source,request=request,live=live)
        self.challenge=challenge
    def accept(self,event):return self.challenge.inspect(event)
    def send(self,*args,**kwargs):return QQReceipt(False,"pairing_no_send")
    def upload(self,*args,**kwargs):return QQReceipt(False,"pairing_no_send")


def initialize_owner(state_dir, owner_id):
    """One explicit initial pairing, in a pre-created private directory."""
    state=Path(state_dir).absolute()
    if not state.is_dir() or state.resolve()!=state or (os.name=="posix" and state.stat().st_mode&0o077):raise ChannelError("unsafe_channel_directory")
    if any((state/n).exists() or (state/n).is_symlink() for n in ("qq_inbox.sqlite3","qq_dialogue.sqlite3","qq_proactive.sqlite3")):
        raise ChannelError("already_bound_no_reinitialize")
    QQInbox.initialize(state/"qq_inbox.sqlite3",owner_id)
    QQConversation.initialize(state/"qq_dialogue.sqlite3",owner_id=owner_id)
    QQProactiveOutbox(state/"qq_proactive.sqlite3",owner_id)


class MediaComposer:
    """Explicit media settings; default none, no codec means no TTS call."""
    def __init__(self,server,conversation,*,allow_voice=False,auto_media=False,stickers=None,face_to_sticker=None,silk_encoder=None,media_observer=None):
        self.server,self.conversation=server,conversation
        self.allow_voice=allow_voice is True
        self.auto_media=auto_media is True
        self.media_observer=media_observer
        self.stickers=stickers
        self.face_to_sticker=dict(face_to_sticker or {})
        if self.face_to_sticker and (stickers is None or any(v not in stickers.ids for v in self.face_to_sticker.values())):
            raise ChannelError("invalid_sticker_mapping")
        self.silk_encoder=silk_encoder if silk_encoder is not None else (installed_silk_encoder() if self.allow_voice else None)
        self.cancel=Event()
        self.grant=lambda:True
        self._last_sticker=None
        self._sticker_gap=3
        self._voice_gap=3

    def _report(self,stage):
        if self.media_observer is not None:
            try:self.media_observer(stage)
            except Exception:pass

    def __call__(self,answer,want_voice=False):
        def current():return not self.cancel.is_set() and self.grant() is True and self.conversation.is_visible(answer.get("op_id"))
        if not current():
            if want_voice:self._report("voice_source_changed")
            return ()
        # A model proposes media only on an explicitly enabled QQ turn.
        # Exact shape and owner-approved catalog, never a path or recipient.
        ids=() if self.stickers is None else self.stickers.ids
        action=parse_action(answer.get("qq"),{"allow_voice":self.allow_voice,"sticker_ids":list(ids)}) if self.auto_media else {"voice":False,"sticker_id":None}
        if self.auto_media:
            sid=action["sticker_id"]
        else:
            sid=self.face_to_sticker.get(answer.get("face"))
        if self._sticker_gap<3 or (sid==self._last_sticker and self._sticker_gap<6):sid=None
        self._sticker_gap+=1
        auto_voice=(self.auto_media and action["voice"] is True and self._voice_gap>=3)
        self._voice_gap+=1
        qq={"voice":want_voice is True or auto_voice,"sticker_id":sid}
        plan=plan_reply({**answer,"qq":qq},allow_voice=self.allow_voice,sticker_ids=() if self.stickers is None else self.stickers.ids)
        wav=None
        codec=self.silk_encoder
        if qq["voice"] and not plan.voice_text:self._report("voice_disabled")
        if plan.voice_text and codec is None:self._report("voice_codec_missing")
        if plan.voice_text and codec is not None and current():
            self._report("voice_synthesizing")
            try:
                wav=synthesize_bounded_voice(self.server.current76.speech.synthesize,plan.voice_text,self.cancel,current=current)
            except Exception as exc:
                code=str(exc) if type(exc) is ValueError else ""
                self._report("voice_tts_timeout" if isinstance(exc,TimeoutError) or code in ("TimeoutError","pc_timeout","qq_voice_deadline") else "voice_tts_failed")
                wav=None # leave sticker eligible; never fall back to paid TTS
        result=build_media(plan,wav=wav,silk_encoder=codec,stickers=self.stickers,is_current=current)
        if any(item.kind=="image" for item in result.items):
            self._last_sticker=sid;self._sticker_gap=0
        if any(item.kind=="voice" for item in result.items):self._voice_gap=0;self._report("voice_encoded")
        elif wav is not None:self._report("voice_encode_failed")
        if plan.sticker_id and not any(item.kind=="image" for item in result.items):self._report("sticker_unavailable")
        return result.items

    def disable(self):self.cancel.set()


def build_channel(server, state_dir, *, owner_id, app_id, secret_source, enabled=False, live=False,
                  allow_proactive=False, allow_voice=False, allow_cloud=False, cloud_grant=None, auto_media=False, stickers=None, face_to_sticker=None,
                  request=None, connect=None, silk_encoder=None, clock=time.time, media_observer=None,
                  daily_cloud_budget=None, proactive_policy=None):
    """Assemble over the SAME already-open server; no socket or call until run.

    Real operation requires explicit live=True plus enabled=True. No implicit
    cloud-provider route, Telegram/Hermes configuration or public HTTP handler.
    """
    if enabled is not True:raise ChannelError("channel_disabled")
    state=Path(state_dir).absolute()
    if not state.is_dir() or state.resolve()!=state or (os.name=="posix" and state.stat().st_mode&0o077):raise ChannelError("unsafe_channel_directory")
    options={"allow_voice":allow_voice is True,"sticker_ids":list(stickers.ids) if stickers is not None else []} if auto_media is True else None
    conversation=QQConversation(server,state/"qq_dialogue.sqlite3",owner_id=owner_id,enabled=True,cloud_enabled=allow_cloud,cloud_grant=cloud_grant,clock=clock,daily_cloud_budget=daily_cloud_budget,**({"qq_options":options} if options is not None else {}))
    inbox=QQInbox(state/"qq_inbox.sqlite3",owner_id,clock=clock)
    if not (state/"qq_proactive.sqlite3").is_file():raise ChannelError("proactive_state_missing")
    proactive=QQProactiveOutbox(state/"qq_proactive.sqlite3",owner_id,clock=clock,policy=proactive_policy if proactive_policy is not None else Policy())
    transport=QQTransport(owner_openid=owner_id,app_id=app_id,secret_source=secret_source,request=request,live=live,allow_proactive=allow_proactive)
    composer=MediaComposer(server,conversation,allow_voice=allow_voice,auto_media=auto_media,stickers=stickers,face_to_sticker=face_to_sticker,silk_encoder=silk_encoder,media_observer=media_observer)
    channel=QQChannel(owner_id=owner_id,inbox=inbox,transport=transport,conversation=conversation,enabled=True,compose_media=composer,proactive=proactive,media_observer=media_observer)
    return channel,QQGateway(transport,connect=connect)


def offer_agenda(channel, live_proactive, *, clock=time.time):
    """Explicit foreground/authorized polling step; no timer or generation."""
    source=P8AgendaSources(live_proactive,clock=clock,policy=channel.proactive.policy)
    for candidate in source.candidates():
        channel.proactive.offer(channel.owner,candidate)
    return source

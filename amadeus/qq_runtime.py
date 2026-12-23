"""Explicit daily-service QQ mount; no new listener, no default network.

A reviewed launcher may enter mount_qq(server, ...) around its existing serve_forever.
The caller must separately configure credentials, bind owner, and authorize live=True.
"""
from contextlib import contextmanager
from pathlib import Path
import json
from hashlib import sha256
import os
import re
import stat
import time
import tempfile
from threading import Event, Thread, Lock

from .qq_channel import ChannelError
from .qq_channel_service import build_channel, offer_agenda
from .qq_media import StickerCatalog
from .qq_proactive import PCProactiveDecision, Policy
from .qq_cloud_budget import DailyQQCloudBudget
from .qq_core import qq_cloud_route_needed
from .qq_proactive import Candidate


_ID=re.compile(r"[A-Za-z0-9_-]{1,128}\Z")
_KEYS={"version","owner_openid","app_id","enabled","allow_voice","allow_proactive","sticker_map"}


def _private_file(path, limit):
    path=Path(path).absolute()
    info=path.lstat()
    if (path.resolve()!=path or not stat.S_ISREG(info.st_mode) or info.st_nlink!=1
            or getattr(info,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0)
            or os.name=="posix" and info.st_mode&0o077 or not 0<info.st_size<=limit):
        raise ChannelError("unsafe_qq_config")
    return path.read_bytes()


def read_config(path):
    d=json.loads(_private_file(path,16384).decode("utf-8"))
    if (type(d) is not dict or not (_KEYS<=set(d)<=_KEYS|{"allow_cloud","proactive_ai","auto_media","proactive_memory","cloud_daily","proactive_extended"}) or type(d["version"]) is not int or d["version"]!=1
            or any(type(d[k]) is not bool for k in ("enabled","allow_voice","allow_proactive"))
            or any(type(d[k]) is not str or not _ID.fullmatch(d[k]) for k in ("owner_openid","app_id"))
            or type(d["sticker_map"]) is not dict or len(d["sticker_map"])>10
            or not all(type(k) is str and _ID.fullmatch(k) and type(v) is str and _ID.fullmatch(v) for k,v in d["sticker_map"].items())):
        raise ChannelError("invalid_qq_config")
    d.setdefault("allow_cloud",False)
    d.setdefault("proactive_ai",False)
    d.setdefault("auto_media",False)
    d.setdefault("proactive_memory",False)
    d.setdefault("cloud_daily",False)
    d.setdefault("proactive_extended",False)
    if any(type(d[k]) is not bool for k in ("allow_cloud","proactive_ai","auto_media","proactive_memory","cloud_daily","proactive_extended")) or (d["allow_cloud"] and d["cloud_daily"]):raise ChannelError("invalid_qq_config")
    return d


def secret_reader(path):
    def read():
        raw=_private_file(path,512).strip()
        if not 16<=len(raw)<=256 or not all(33<=b<=126 for b in raw):raise ChannelError("invalid_qq_secret")
        return raw.decode("ascii")
    return read


def _grant(config_path, bound):
    try:return read_config(config_path)==bound and bound["enabled"] is True
    except (OSError,ValueError):return False


def _write_health(state, stage, *, filename="qq-health.json"):
    if not isinstance(stage,str) or not re.fullmatch(r"[a-z_]{1,64}",stage):stage="unknown"
    name=None
    try:
        fd,name=tempfile.mkstemp(prefix=".qq-health-",dir=state)
        with os.fdopen(fd,"w",encoding="utf-8",newline="\n") as f:
            json.dump({"version":1,"status":stage,"updated":int(time.time())},f);f.write("\n");f.flush();os.fsync(f.fileno())
        os.replace(name,state/filename)
    except OSError:pass  # Health is observational, never a reason to lose a message.
    finally:
        if name is not None:
            try:os.unlink(name)
            except OSError:pass


def read_health(state, *, enabled=True, now=None, filename="qq-health.json", historical=False):
    if enabled is not True:return {"status":"disabled"}
    try:
        obj=json.loads(_private_file(Path(state)/filename,1024))
        if (type(obj) is not dict or set(obj)!={"version","status","updated"} or type(obj["version"]) is not int or obj["version"]!=1
            or type(obj["status"]) is not str or not re.fullmatch(r"[a-z_]{1,64}",obj["status"])
            or type(obj["updated"]) is not int):raise ValueError("invalid_health")
        age=int(time.time() if now is None else now)-obj["updated"]
        if age<0 or (age>90 and not historical):return {"status":"stale"}
        return {"status":obj["status"],"ageSeconds":age}
    except (OSError,ValueError):return {"status":"unknown"}


def _catalog_pin(state, config):
    if not config["auto_media"] and not config["sticker_map"]:return None
    path=state/"stickers.json"
    if not path.exists() and not path.is_symlink():return (False,"")
    return (True,sha256(_private_file(path,16384)).hexdigest())


def _stickers(state, config):
    path=state/"stickers.json"
    if not config["sticker_map"] and (not config["auto_media"] or not (path.exists() or path.is_symlink())):return None
    manifest=json.loads(_private_file(path,16384).decode("utf-8"))
    return StickerCatalog(state/"qq-stickers",manifest)


class AdaptiveProactiveDecision(PCProactiveDecision):
    """Local first; on explicit daily cloud grant and confirmed offline only, make one bounded verdict call."""
    def __init__(self, server, *, budget, cloud_granted, granted, cancel, resolve, clock=time.time):
        super().__init__(server,enabled=True,granted=granted,cancel=cancel)
        self._budget=budget
        self._cloud_granted=cloud_granted
        self._resolve=resolve
        self._clock=clock

    def _remote(self):
        try:
            return (not self._cancel.is_set() and self._granted() is True
                    and self._cloud_granted() is True and qq_cloud_route_needed(self._server))
        except Exception:
            return False

    def still_permitted(self):
        return super().still_permitted() or self._remote()

    def __call__(self,candidate):
        if super().still_permitted():
            return super().__call__(candidate)
        if not self._remote() or not isinstance(candidate,Candidate) or not candidate.eligible(int(self._clock())):
            return False
        key=sha256(json.dumps([candidate.kind,candidate.source_id,candidate.revision],separators=(",",":")).encode("utf-8")).hexdigest()
        def guard(model,host,path):
            if not self._remote() or self._resolve(candidate.kind,candidate.source_id)!=candidate or not candidate.eligible(int(self._clock())):
                raise ValueError("cloud_not_authorized")
            self._budget.debit("followup:"+key,model,host,path)
        try:
            messages=[{"role":"system","content":"仅判断是否发送已确认的普通候选。"},
                      {"role":"user","content":json.dumps({"kind":candidate.kind,"candidate":candidate.text},ensure_ascii=False)}]
            answer=self._server.live_text.qq_cloud_decision(messages,self._cancel,server_default_guard=guard)
            return answer=="｜".join(self._SEND) and self._remote()
        except Exception:
            return False


@contextmanager
def mount_qq(server, state_dir, credentials_dir, *, live=False, request=None, connect=None, silk_encoder=None):
    """Yield status without coupling Web uptime to QQ. No mount absent config.

    A change or removal of the owner config revokes all channel actions; a full
    controlled service restart is needed to reconfigure. No hot rebinding.
    """
    state=Path(state_dir).absolute();creds=Path(credentials_dir).absolute()
    path=creds/"qq-config.json"
    if not path.exists() and not path.is_symlink():yield {"status":"not_configured"};return
    try:cfg=read_config(path)
    except (OSError,ValueError):yield {"status":"configuration_refused"};return
    if not cfg["enabled"]:yield {"status":"disabled"};return
    if live is not True and (request is None or connect is None):yield {"status":"live_not_approved"};return
    try:
        pin=_catalog_pin(state,cfg)
        def still_granted():
            try:return _grant(path,cfg) and _catalog_pin(state,cfg)==pin
            except (OSError,ValueError):return False
        budget=DailyQQCloudBudget(state/"qq_cloud_daily.sqlite3",cfg["owner_openid"]) if cfg["cloud_daily"] else None
        policy=Policy(daily_cap=16,quiet_start=None,quiet_end=None,cooldown_seconds=0) if cfg["proactive_extended"] else Policy()
        channel,gateway=build_channel(server,state,owner_id=cfg["owner_openid"],app_id=cfg["app_id"],secret_source=secret_reader(creds/"qq-app-secret"),enabled=True,live=live,allow_voice=cfg["allow_voice"],allow_cloud=cfg["allow_cloud"],cloud_grant=lambda:still_granted() and (cfg["allow_cloud"] or cfg["cloud_daily"]),daily_cloud_budget=budget,proactive_policy=policy,allow_proactive=cfg["allow_proactive"],auto_media=cfg["auto_media"],stickers=_stickers(state,cfg),face_to_sticker=cfg["sticker_map"],request=request,connect=connect,silk_encoder=silk_encoder,media_observer=lambda stage:_write_health(state,stage,filename="qq-media-health.json"))
    except (OSError,ValueError):yield {"status":"configuration_refused"};return
    channel.grant=still_granted
    channel.compose_media.grant=channel.grant
    stop=Event(); status={"status":"starting"};health_lock=Lock()
    def publish(stage):
        with health_lock:status["status"]=stage;_write_health(state,stage)
    gateway.status_observer=publish
    publish("starting")
    def proactive_grant():
        # Suppress on any live private turn or history; never inspect its body.
        return (still_granted() and cfg["allow_proactive"] and status["status"]=="ready" and not stop.is_set()
                and not server.live_private.private_present())
    local_decision=PCProactiveDecision(server,enabled=True,granted=proactive_grant,cancel=stop) if cfg["proactive_ai"] else None
    def runner():
        try:publish(channel.run(gateway,stop))
        except Exception:publish("channel_failed")
        finally:stop.set()
    def monitor():
        # No always-on model. Only a local P8 source check every five minutes,
        # and only with both explicit config and initialized enabled policy.
        next_poll=time.monotonic()+300
        next_health=time.monotonic()+30
        while not stop.wait(5):
            if time.monotonic()>=next_health:
                with health_lock:_write_health(state,status["status"])
                next_health=time.monotonic()+30
            if not still_granted():
                stop.set()
                try:channel.inbox.cancel_pending()
                except Exception:pass
                return
            if not cfg["allow_proactive"] or time.monotonic()<next_poll:continue
            next_poll=time.monotonic()+300
            try:
                if not proactive_grant() or not channel.proactive.status(channel.owner)["enabled"]:continue
                if cfg["proactive_memory"] and cfg["proactive_ai"]:
                    from .qq_proactive_daily import QQDailySources
                    source=QQDailySources(server.live_proactive,memory_enabled=True,policy=channel.proactive.policy)
                    for candidate in source.candidates():channel.proactive.offer(channel.owner,candidate)
                else:source=offer_agenda(channel,server.live_proactive)
                decision=local_decision
                if cfg["proactive_ai"] and budget is not None:
                    decision=AdaptiveProactiveDecision(server,budget=budget,cloud_granted=lambda:still_granted() and cfg["cloud_daily"],granted=proactive_grant,cancel=stop,resolve=source.resolve)
                channel.dispatch_proactive(resolve=source.resolve,permitted=lambda o:proactive_grant() and o==channel.owner and (decision is None or decision.still_permitted()),decide=decision)
            except Exception:
                # Outbox records uncertainty; no implicit retry of that attempt.
                continue
    worker=Thread(target=runner,daemon=True,name="amadeus-qq-supervisor")
    ticker=Thread(target=monitor,daemon=True,name="amadeus-qq-policy")
    worker.start();ticker.start()
    try:yield status
    finally:
        stop.set();channel.enabled=False;channel.compose_media.disable();channel.conversation.disable()
        worker.join(15);ticker.join(2)
        if worker.is_alive() or ticker.is_alive():raise ChannelError("qq_shutdown_pending")

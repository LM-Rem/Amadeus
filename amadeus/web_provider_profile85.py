"""Reviewed local-only service admission. No dynamic URL, browser credential, consent default or networking."""
from dataclasses import dataclass
from datetime import date,datetime,timedelta,timezone
import ipaddress
import json
import os
from pathlib import Path
import re
import stat

from . import web_provider_service as gates

ZONE=timezone(timedelta(hours=8))
STRICT="strict-tts"
SOFT="soft-text"
BOTH="soft-text-tts"
MODES=(STRICT,SOFT,BOTH)
WORKSPACE=re.compile(r"(?:ws|llm)-[a-z0-9]+(?:-[a-z0-9]+)*")
RISK="provider-stop-delayed-not-a-bill-cap"
KEY_SCOPE="dedicated-credential-fixed-service-only"
CURRENT_TEXT="one-current-input-no-history"
CURRENT_AUDIO="one-reviewed-japanese-segment-maia"
CURRENT_BOTH="current-input-and-separately-reviewed-japanese-segment-maia"
FIXED_NSS=b"passwd: files\ngroup: files\nshadow: files\nhosts: files\nnetworks: files\nprotocols: files\nservices: files\n"
CONFIG_ROOT="/etc/amadeus-daily79"


@dataclass(frozen=True,repr=False)
class Profile:
    mode:str
    workspace:str
    address:str
    cap_fen:int
    end:date
    @property
    def host(self):return self.workspace+".cn-beijing.maas.aliyuncs.com"


def denied():
    raise ValueError("daily_provider_profile_not_authorized")


def _ip(text):
    if type(text) is not str:denied()
    try:ip=ipaddress.IPv4Address(text)
    except ValueError:denied()
    if (str(ip)!=text or not ip.is_global or ip.is_multicast or ip.is_reserved or ip.is_loopback
            or ip.is_private or ip.is_link_local or ip.is_unspecified):denied()
    return text


def parse(raw,*,today=None):
    today=today or datetime.now(ZONE).date()
    cfg=json.loads(raw,object_pairs_hook=gates.unique)
    if (type(cfg) is not dict or set(cfg)!={"version","mode","workspace","approvedIPv4","capFen","risk",
            "credentialScope","content","validUntil","ownerApproved","openingCostsReconciled","exclusiveEgress"}
            or type(cfg["version"]) is not int or cfg["version"]!=2 or cfg["mode"] not in MODES
            or cfg["ownerApproved"] is not True or cfg["openingCostsReconciled"] is not True or cfg["exclusiveEgress"] is not True
            or cfg["credentialScope"]!=KEY_SCOPE or cfg["risk"]!=RISK or type(cfg["workspace"]) is not str
            or not 1<=len(cfg["workspace"])<=63 or not WORKSPACE.fullmatch(cfg["workspace"])
            or type(cfg["capFen"]) is not int or cfg["capFen"] not in ((100,) if cfg["mode"]==STRICT else (100,500,1000))
            or cfg["content"]!={STRICT:CURRENT_AUDIO,SOFT:CURRENT_TEXT,BOTH:CURRENT_BOTH}.get(cfg["mode"])
            or type(cfg["validUntil"]) is not str):denied()
    try:end=date.fromisoformat(cfg["validUntil"])
    except (ValueError,TypeError):denied()
    if end.isoformat()!=cfg["validUntil"] or not today<=end<=today+timedelta(days=31):denied()
    return Profile(cfg["mode"],cfg["workspace"],_ip(cfg["approvedIPv4"]),cfg["capFen"],end)


def read_profile(creds):
    # Exact same credential names as reviewed #81, allowing the restricted systemd ACL check to remain unchanged.
    names={p.name for p in creds.iterdir()}
    if names not in (gates.BASE,gates.BASE|gates.EXTRA):denied()
    for name in names:gates.file_info(creds/name,credential=True)
    if names==gates.BASE:return None
    return parse(gates.credential(creds,"provider-policy.json",2048))


def hosts(profile):
    return ("127.0.0.1 localhost\n"+profile.address+" "+profile.host+"\n").encode("ascii")


def egress_plan(profile):
    """No DNS lookup or configuration write. Such a rendered plan is NOT itself authorization."""
    return {"hosts85":hosts(profile).decode(),"nsswitch85.conf":FIXED_NSS.decode(),
            "egress85.conf":("[Service]\nIPAddressDeny=any\nIPAddressAllow=\nIPAddressAllow=127.0.0.1/32\n"
                    "IPAddressAllow="+profile.address+"/32\nRestrictAddressFamilies=AF_UNIX AF_INET\n"
                    "BindReadOnlyPaths="+CONFIG_ROOT+"/hosts85:/etc/hosts\n"
                    "BindReadOnlyPaths="+CONFIG_ROOT+"/nsswitch85.conf:/etc/nsswitch.conf\n"
                    "LoadCredential=provider-policy.json:"+CONFIG_ROOT+"/provider-policy.json\n"
                    "LoadCredential=dashscope.key:"+CONFIG_ROOT+"/dashscope.key\n")}


def verify_resolver(profile):
    # No DNS request. Only permit one exact hosts mapping and files-only NSS in this service namespace.
    for name,expected in (("/etc/hosts",hosts(profile)),("/etc/nsswitch.conf",FIXED_NSS)):
        p=Path(name)
        if p.resolve(strict=True)!=p:denied()
        fd=os.open(p,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK)
        with os.fdopen(fd,"rb") as f:
            s=os.fstat(f.fileno())
            if (not stat.S_ISREG(s.st_mode) or s.st_uid!=0 or s.st_mode & 0o022 or
                    not os.fstatvfs(f.fileno()).f_flag & os.ST_RDONLY or s.st_size!=len(expected)
                    or f.read(len(expected)+1)!=expected):denied()


def live(profile):
    if not isinstance(profile,Profile) or datetime.now(ZONE).date()>profile.end:
        denied()
    return True

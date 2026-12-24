"""Managed Linux node credential reader. No provisioning, model or network I/O."""
from hashlib import sha256
import json
import os,errno,stat,struct
from pathlib import Path

from . import web_component_formal_activation as a
from .web_component_persistent_host import _regular,_directory
from .web_component_operator_binding import need,_read

MARKER="CLOUD_MANAGED_NODE317.json"
MARKER_FORMAT="amadeus-managed-cloud-node-317-v1"
PENDING_FORMAT="amadeus-host-pending-cloud-node-317-v1"
PENDING_NAME="amadeus-cloud-pending-317"
FORMAT="amadeus-systemd-cloud-node-317-v1"
NAME="amadeus-node-317"
UNIT="amadeus-component282.service"
BASE=Path("/run/credentials")/UNIT

def unique(pairs):
    out={}
    for k,v in pairs:
        need(k not in out,"managed_cloud_duplicate_key");out[k]=v
    return out

def decode(raw):
    need(type(raw) is bytes and 0<len(raw)<=8192,"managed_cloud_credential_size")
    return json.loads(raw.decode("utf8"),object_pairs_hook=unique,
                     parse_constant=lambda _x:(_ for _ in ()).throw(ValueError("managed_cloud_json_constant")))

def scope_shape(scope):
    a._obj(scope,("node","pair","epoch","root_pin"))
    need(scope["node"]=="cloud" and a._uuid(scope["pair"])!=a._uuid(scope["epoch"]),"managed_cloud_scope")
    a._hex(scope["root_pin"]);return scope

def public_binding(public):
    from tools.component_owner_identity280 import ID_FORMAT
    a._obj(public,("format","role","authority","domain","public_key","spki_sha256"))
    need(public["format"]==ID_FORMAT and public["role"]=="cloud" and
         public["spki_sha256"]==a._pin(public["public_key"]),"managed_cloud_public")
    a._uuid(public["authority"]);a._uuid(public["domain"])
    return {"format":MARKER_FORMAT,"node":"cloud","public_key_sha256":public["spki_sha256"],
            "identity_sha256":a.digest(public)}

def marker(identity,expected_public):
    """Return None only for a genuinely old identity, not a corrupt marker."""
    identity=_directory(Path(identity),protected=True);p=identity/MARKER
    if not os.path.lexists(p):return None
    from tools.component_owner_identity280 import identity as load_identity
    public=load_identity(identity/"public.json","cloud")
    need(public["public_key"]==expected_public,"managed_cloud_enrolled_key_mismatch")
    expect=public_binding(public)
    data=decode(_read(_regular(p,protected=True),8192)[0])
    need(data==expect,"managed_cloud_marker_mismatch")
    return expect

def secrets_shape(vals):
    need(type(vals) is list and len(vals)==2 and type(vals[0]) is str and len(vals[0])==64 and vals[0].isascii()
         and all(c in "0123456789abcdef" for c in vals[0]),"managed_cloud_random_secret_required")
    need(type(vals[1]) is str and 16<=len(vals[1])<=128 and vals[1].isprintable(),"managed_cloud_browser_password")
    return tuple(vals)

def payload(scope,binding,node_secret,login):
    scope_shape(scope);a._obj(binding,("format","node","public_key_sha256","identity_sha256"))
    need(binding["format"]==MARKER_FORMAT and binding["node"]=="cloud","managed_cloud_marker_mismatch")
    a._hex(binding["public_key_sha256"]);a._hex(binding["identity_sha256"])
    secrets_shape([node_secret,login])
    return {"format":FORMAT,"scope":scope,"identity":binding,"secrets":[node_secret,login]}

def parse(raw,scope,binding):
    v=a._obj(decode(raw),("format","scope","identity","secrets"))
    need(v["format"]==FORMAT and v["scope"]==scope_shape(scope) and v["identity"]==binding,"managed_cloud_credential_binding")
    return secrets_shape(v["secrets"])

def _private_credential_path(path,*,folder=False):
    # systemd's production LoadCredential commonly grants the service user a
    # named POSIX ACL. This presents as root:root 0550/0440 even though the
    # group object has *zero* effective permission. Checking mode 077 alone
    # falsely rejects these legitimate, read-only service credentials.
    p=Path(path)
    need(p.is_absolute() and p.resolve()==p,"managed_cloud_systemd_path")
    st=p.lstat();trusted={0,os.geteuid()}
    need((stat.S_ISDIR(st.st_mode) if folder else stat.S_ISREG(st.st_mode) and st.st_nlink==1)
         and st.st_uid in trusted and not st.st_mode&0o222 and not st.st_mode&0o007,"managed_cloud_credential_permissions")
    try:raw=os.getxattr(p,"system.posix_acl_access",follow_symlinks=False)
    except OSError as ex:
        need(ex.errno in (errno.ENODATA,errno.ENOTSUP,errno.EOPNOTSUPP) and not st.st_mode&0o077,
             "managed_cloud_untrusted_credential_acl")
        return p
    need(4<len(raw)<=1024 and (len(raw)-4)%8==0 and struct.unpack_from("<I",raw)[0]==2,"managed_cloud_untrusted_credential_acl")
    rows={}
    for tag,perm,ident in struct.iter_unpack("<HHI",raw[4:]):
        need(tag in (1,2,4,8,16,32) and 0<=perm<=7 and (tag,ident) not in rows
             and (ident!=0xffffffff if tag in (2,8) else ident==0xffffffff),"managed_cloud_untrusted_credential_acl")
        rows[tag,ident]=perm
    basic={tag:rows.get((tag,0xffffffff)) for tag in (1,4,16,32)}
    need(all(v is not None for v in basic.values()) and basic[1]==(st.st_mode>>6)&7
         and basic[16]==(st.st_mode>>3)&7 and basic[32]==0 and not basic[4]&basic[16],
         "managed_cloud_untrusted_credential_acl")
    allowed=5 if folder else 4;mask=basic[16]
    need(not basic[1]&~allowed and not mask&~allowed,"managed_cloud_untrusted_credential_acl")
    for (tag,ident),perm in rows.items():
        if tag==2:need(ident in trusted and not perm&mask&~allowed,"managed_cloud_untrusted_credential_acl")
        elif tag==8:need(not perm&mask,"managed_cloud_untrusted_credential_acl")
    # A non-owner service must have the specific named ACL, never merely a
    # group grant. Root's ability to inspect its own protected mount is implicit.
    if os.geteuid() not in (0,st.st_uid):
        need(rows.get((2,os.geteuid()),0)&mask==allowed,"managed_cloud_untrusted_credential_acl")
    return p


def _read_mounted(base,scope,binding):
    base=_directory(Path(base))
    need(os.statvfs(base).f_flag&os.ST_RDONLY,"managed_cloud_credentials_not_readonly")
    _private_credential_path(base,folder=True)
    # New and old independent paths must not coexist. A misconfigured unit
    # does not silently fall back to two older plaintext-loaded credentials.
    need(not any(os.path.lexists(base/name) for name in ("node-passphrase","browser-password")),"managed_cloud_legacy_credential_conflict")
    p=_private_credential_path(base/NAME)
    return parse(_read(p,8192)[0],scope,binding)

def load(scope,binding):
    need(os.name=="posix" and os.geteuid()!=0,"managed_cloud_nonroot_service_required")
    supplied=os.environ.get("CREDENTIALS_DIRECTORY")
    need(type(supplied) is str and supplied==str(BASE),"managed_cloud_systemd_directory")
    return _read_mounted(BASE,scope,binding)


def legacy_load(scope):
    """Only for old explicitly non-managed node identities; no managed fallback."""
    scope_shape(scope)
    need(os.name=="posix" and os.geteuid()!=0 and os.environ.get("CREDENTIALS_DIRECTORY")==str(BASE),
         "managed_cloud_systemd_directory")
    base=_directory(BASE)
    need(os.statvfs(base).f_flag&os.ST_RDONLY,"managed_cloud_credentials_not_readonly")
    _private_credential_path(base,folder=True)
    need(not os.path.lexists(base/NAME),"managed_cloud_marker_required")
    vals=[_read(_private_credential_path(base/name),1024)[0].decode("utf8").removesuffix("\n")
          for name in ("node-passphrase","browser-password")]
    need(all(type(v) is str and 16<=len(v)<=128 and v.isprintable() for v in vals),"managed_cloud_legacy_password")
    return tuple(vals)

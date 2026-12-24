"""ECS-local managed cloud identity and systemd encrypted credential ceremony.

No password argument/environment/printing. A previously enrolled cloud key
may be rewrapped to a new directory; the old encrypted identity is retained.
Only the local machine's systemd host key can unwrap the pending/final blobs.
The daily service account never needs the random node password from the owner.
"""
import argparse,base64,getpass,json,os,re,secrets,stat,subprocess,sys,platform
from hashlib import sha256
from pathlib import Path

from amadeus import web_component_formal_activation as a
from amadeus import web_component_formal_dual as dual
from amadeus import web_component_systemd_credential317 as m
from amadeus.web_component_operator_binding import need,canonical,_read,digest
from amadeus.web_component_persistent_host import _regular,_directory,_separate,_no_inspection
from . import component_owner_identity280 as ids

CREDS=Path("/usr/bin/systemd-creds")
_MAX=32768
_PATH=re.compile(r"/[A-Za-z0-9_./-]{1,512}\Z")
def _file_hash(path,maximum=_MAX):return sha256(_read(Path(path),maximum)[0]).hexdigest()

def _private_new(p):
    p=Path(p)
    need(p.is_absolute() and p.resolve()==p and not os.path.lexists(p),"managed_cloud_new_path_required")
    parent=_directory(p.parent,protected=True);_no_inspection(parent)
    need(parent.stat().st_uid==0 and not any((x/".git").exists() or (x/"AGENTS.md").exists() for x in p.parents),"managed_cloud_admin_private_parent")
    return p

class SystemdCipher:
    """OS trust (fixed executable, root-owned) and host-key-only crypto.
    The production subprocess environment is intentionally rebuilt. No key,
    terminal variable or SYSTEMD_CREDENTIAL_SECRET override is inherited.
    """
    def __init__(self):
        p=_regular(CREDS);st=p.stat()
        need(os.name=="posix" and st.st_uid==0 and not st.st_mode&0o022 and p.parent.stat().st_uid==0 and not p.parent.stat().st_mode&0o022,"managed_cloud_systemd_creds_binary")
        self.path=p
    def _run(self,argv,input):
        proc=subprocess.run([str(self.path),*argv],input=input,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
            env={"PATH":"/usr/bin:/bin","LANG":"C","LC_ALL":"C"},cwd="/",timeout=30)
        need(proc.returncode==0 and 0<len(proc.stdout)<=_MAX,"managed_cloud_systemd_creds_refused");return proc.stdout
    def encrypt(self,name,data):
        need(name in (m.NAME,m.PENDING_NAME) and type(data) is bytes and 0<len(data)<=8192,"managed_cloud_credential_shape")
        raw=self._run(["--name="+name,"--with-key=host","encrypt","-","-"],data)
        need(raw!=data and self.decrypt(name,raw)==data,"managed_cloud_host_key_check")
        return raw
    def decrypt(self,name,raw):
        need(name in (m.NAME,m.PENDING_NAME) and type(raw) is bytes and 0<len(raw)<=_MAX,"managed_cloud_credential_shape")
        return self._run(["--name="+name,"--refuse-null","decrypt","-","-"],raw)

def _cipher_bytes(path):
    p=_regular(Path(path),protected=True)
    need(p.stat().st_uid==0 and p.parent.stat().st_uid==0 and not p.parent.stat().st_mode&0o077,"managed_cloud_admin_private_file")
    return _read(p,_MAX)[0]

def service_identity(user,group):
    import pwd,grp
    need(type(user) is str and type(group) is str and user and group,"managed_cloud_service_identity")
    u=pwd.getpwnam(user);g=grp.getgrnam(group)
    need(u.pw_uid>0 and g.gr_gid>0 and (u.pw_gid==g.gr_gid or user in g.gr_mem),"managed_cloud_service_identity")
    return u.pw_uid,g.gr_gid

def _identity_output(path,service):
    path=Path(path);need(path.is_absolute() and path.resolve()==path and not os.path.lexists(path),"managed_cloud_new_identity_directory")
    parent=_directory(path.parent);_no_inspection(parent);st=parent.stat()
    # Root controls replacement. Service group gets traverse only; it cannot
    # list other protected identities or replace the new identity directory.
    need(st.st_uid==0 and st.st_gid==service[1] and stat.S_IMODE(st.st_mode)==0o710 and not any(
         (x/".git").exists() or (x/"AGENTS.md").exists() for x in path.parents),"managed_cloud_identity_parent_permissions")
    return path

def _transfer_new_identity(path,service):
    need({x.name for x in path.iterdir()}=={"private.pk8","public.json",m.MARKER},"managed_cloud_identity_layout")
    for name in ("private.pk8","public.json",m.MARKER):
        p=_regular(path/name,protected=True);os.chown(p,*service);p.chmod(0o400)
    os.chown(path,*service);path.chmod(0o500)

def _old_rewrap(old,dest,crypto,secret,new_secret,expected_pin):
    old=_directory(old,protected=True);pub=ids.identity(old/"public.json","cloud")
    need(pub["spki_sha256"]==a._hex(expected_pin),"managed_cloud_old_public_review")
    priv=_regular(old/"private.pk8",protected=True);ids._pw(secret);ids._pw(new_secret)
    need(a._file_sha(crypto.path)==crypto.sha,"managed_cloud_openssl_changed")
    dest.mkdir(mode=0o700)
    # Separate anonymous pipe FD selectors; OpenSSL emits encrypted PKCS8 directly.
    # Unencrypted private key never appears in Python stdout or on disk.
    r0,w0=os.pipe();r1,w1=os.pipe()
    try:
        os.write(w0,ids._pw(secret));os.close(w0);w0=None
        os.write(w1,ids._pw(new_secret));os.close(w1);w1=None
        p=subprocess.run([str(crypto.path),"pkcs8","-topk8","-in",str(priv),"-v2","aes-256-cbc",
                          "-passin","fd:"+str(r0),"-passout","fd:"+str(r1)],pass_fds=(r0,r1),
                         stdin=subprocess.DEVNULL,stdout=subprocess.PIPE,stderr=subprocess.DEVNULL,
                         env={"PATH":"/usr/bin:/bin","LANG":"C","LC_ALL":"C"},cwd=dest,timeout=15)
        pem=p.stdout;need(p.returncode==0 and pem.startswith(b"-----BEGIN ENCRYPTED " + b"PRIVATE KEY-----") and len(pem)<8192,
                         "managed_cloud_rewrap_failed")
    finally:
        for fd in (r0,r1,w0,w1):
            if fd is not None:os.close(fd)
    ids._write_new(dest/"private.pk8",pem);ids._write_new(dest/"public.json",canonical(pub))
    return pub

def _check_key(folder,crypto,secret,public):
    private=_regular(folder/"private.pk8",protected=True)
    der=ids._run(crypto,("pkey","-in",private,"-passin","stdin","-pubout","-outform","DER"),folder=folder,secret=secret)
    need(base64.b64encode(der).decode("ascii")==public["public_key"],"managed_cloud_private_public_mismatch")

def prepare_node(*,identity,pending,service,crypto,cipher,old=None,old_pin=None,old_secret=None):
    """New names only, no service start/enrollment. Returns public metadata."""
    need(os.name=="posix" and os.geteuid()==0 and type(service) is tuple and len(service)==2 and
         all(type(v) is int and v>0 for v in service),"managed_cloud_local_administrator")
    target=_identity_output(identity,service);pending=_private_new(pending);_separate(target,pending.parent)
    need(old is None and old_pin is None and old_secret is None or old is not None and callable(old_secret) and old_pin is not None,
         "managed_cloud_rewrap_explicit")
    random_pass=secrets.token_hex(32)
    if old is None:public=ids.generate(target,"cloud",crypto,random_pass)
    else:
        old=Path(old);_separate(target,old,pending.parent)
        public=_old_rewrap(old,target,crypto,old_secret(),random_pass,old_pin)
    binding=m.public_binding(public);_check_key(target,crypto,random_pass,public)
    raw=canonical({"format":m.PENDING_FORMAT,"identity":binding,"node_secret":random_pass})
    ids._write_new(pending,cipher.encrypt(m.PENDING_NAME,raw))
    ids._write_new(target/m.MARKER,canonical(binding));_transfer_new_identity(target,service)
    return {"prepared":True,"public":public,"pending_sha256":_file_hash(pending),"service_uid":service[0],"service_gid":service[1],"started":False}

def pending_secret(path,cipher,binding):
    doc=a._obj(m.decode(cipher.decrypt(m.PENDING_NAME,_cipher_bytes(path))),("format","identity","node_secret"))
    need(doc["format"]==m.PENDING_FORMAT and doc["identity"]==binding,"managed_cloud_pending_key_mismatch")
    secret=doc["node_secret"];m.secrets_shape([secret,"synthetic-length-check"])
    return secret

def plan_bind(profile,root_pin,identity,pending,output):
    need(type(profile) is dual.FormalDualProfile,"managed_cloud_signed_profile_required")
    e,g,b=profile.validate()
    public=ids.identity(Path(identity)/"public.json","cloud");role=e["roles"]["cloud"]
    need((public["public_key"],public["authority"],public["domain"])==(role["key"],role["authority"],role["domain"]),
         "managed_cloud_not_enrolled_identity")
    need(profile.anchor.pinned_sha256==root_pin,"managed_cloud_root_pin")
    binding=m.marker(Path(identity),role["key"]);need(binding is not None,"managed_cloud_marker_required")
    scope=m.scope_shape({"node":"cloud","pair":e["pair"],"epoch":e["epoch"],"root_pin":a._hex(root_pin)})
    out=_private_new(output);_separate(Path(identity),out.parent)
    p=Path(pending);_cipher_bytes(p);need(p!=out,"managed_cloud_pending_not_active")
    plan={"format":m.FORMAT,"scope":scope,"identity":binding,"boot_binding":b,"pending_sha256":_file_hash(p),
          "new_output":str(out),"started":False}
    return plan,digest(plan)

def bind_credential(profile,root_pin,identity,pending,output,*,confirm,cipher,crypto,login_secret):
    plan,expected=plan_bind(profile,root_pin,identity,pending,output)
    need(confirm==expected and callable(login_secret),"managed_cloud_exact_bind_review")
    secret=pending_secret(pending,cipher,plan["identity"])
    # The encrypted pending credential must actually unlock the selected
    # enrolled private key, not just assert the correct public digest.
    public=ids.identity(Path(identity)/"public.json","cloud")
    _check_key(Path(identity),crypto,secret,public)
    login=login_secret()
    raw=canonical(m.payload(plan["scope"],plan["identity"],secret,login))
    ids._write_new(output,cipher.encrypt(m.NAME,raw))
    return {"bound":True,"cipher_sha256":_file_hash(output),"started":False,"pending_retained":True}

def dropin_text(active,expected_sha,service):
    raw=_cipher_bytes(active);p=Path(active)
    need(_PATH.fullmatch(str(p)) is not None and sha256(raw).hexdigest()==a._hex(expected_sha) and
         type(service) is tuple and len(service)==2 and all(type(x) is int and x>0 for x in service),"managed_cloud_dropin_review")
    # No reset of unrelated credentials, no ExecStart/User/Group override.
    return ("# Review-only. Existing service UID:GID must remain %d:%d.\n"
            "# Remove old node-passphrase and browser-password LoadCredential entries only.\n"
            "[Service]\nLoadCredentialEncrypted=%s:%s\n")%(*service,m.NAME,p)

def _real_linux_host():
    if not sys.platform.startswith("linux") or any(x in platform.release().lower() for x in ("microsoft","wsl")):return False
    try:
        if Path("/proc/1/comm").read_text(encoding="ascii").strip()!="systemd":return False
        r=subprocess.run(["/usr/bin/systemd-detect-virt","--container","--quiet"],stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL,env={"PATH":"/usr/bin:/bin","LANG":"C"},timeout=8)
        return r.returncode==1
    except (OSError,ValueError,subprocess.SubprocessError):return False

def _local_admin(*,interactive=False):
    need(os.name=="posix" and os.geteuid()==0,"managed_cloud_local_administrator")
    need(_real_linux_host(),"managed_cloud_actual_linux_host_required")
    # A deliberately user-operated, verified SSH -tt terminal is supported.
    # The generated node secret is never printed or transferred. Daily login
    # is entered into getpass on the target host, not shell args or environment.
    if interactive:need(sys.stdin.isatty() and sys.stderr.isatty(),"managed_cloud_local_console_required")

def _login():
    _local_admin(interactive=True)
    first=getpass.getpass("Existing daily browser login password: ")
    second=getpass.getpass("Repeat that same daily password: ")
    need(first==second,"managed_cloud_login_confirmation");return first

def _profile(x):
    return dual.FormalDualProfile(ids.installed_anchor(x.root_public,x.root_pin),ids._read(x.enrollment),ids._read(x.boot_grant),
                                 a.OpenSSLVerifier(x.openssl,x.openssl_sha256))

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="action",required=True)
    fresh=sub.add_parser("prepare-node")
    for k in ("new-identity","new-pending","service-user","service-group","openssl","openssl-sha256"):fresh.add_argument("--"+k,required=True)
    fresh.add_argument("--old-identity");fresh.add_argument("--old-public-pin");fresh.add_argument("--old-pending")
    fresh.add_argument("--ack-local-random-node",action="store_true",required=True)
    plan=sub.add_parser("plan-bind");bind=sub.add_parser("bind-credential")
    for cmd in (plan,bind):
        for k in ("identity","pending","new-active","root-public","root-pin","enrollment","boot-grant","openssl","openssl-sha256"):
            cmd.add_argument("--"+k,required=True)
    bind.add_argument("--confirm-sha256",required=True)
    render=sub.add_parser("render-dropin")
    for k in ("active","expected-sha256","service-user","service-group","new-output"):render.add_argument("--"+k,required=True)
    x=p.parse_args(argv)
    try:
        _local_admin(interactive=x.action in ("prepare-node","bind-credential"))
        if x.action=="prepare-node":
            cipher=SystemdCipher();crypto=a.OpenSSLVerifier(x.openssl,x.openssl_sha256);old=Path(x.old_identity) if x.old_identity else None
            old_secret=None
            if old is not None:
                need(x.old_public_pin is not None,"managed_cloud_old_public_review")
                if x.old_pending:
                    old_secret=lambda:pending_secret(Path(x.old_pending),cipher,m.public_binding(ids.identity(old/"public.json","cloud")))
                else:
                    _local_admin(interactive=True);old_secret=lambda:getpass.getpass("Existing old node password (one-time rewrap only): ")
            else:need(x.old_public_pin is None and x.old_pending is None,"managed_cloud_rewrap_explicit")
            res=prepare_node(identity=Path(x.new_identity),pending=Path(x.new_pending),service=service_identity(x.service_user,x.service_group),
                    crypto=crypto,cipher=cipher,old=old,old_pin=x.old_public_pin,old_secret=old_secret)
        elif x.action=="render-dropin":
            out=_private_new(Path(x.new_output));text=dropin_text(Path(x.active),x.expected_sha256,service_identity(x.service_user,x.service_group))
            need("/etc/systemd/" not in str(out) and "/run/systemd/" not in str(out),"managed_cloud_review_only")
            ids._write_new(out,text.encode("ascii"));res={"rendered":True,"installed":False,"started":False}
        else:
            profile=_profile(x);args=(profile,x.root_pin,Path(x.identity),Path(x.pending),Path(x.new_active))
            if x.action=="plan-bind":
                body,confirmation=plan_bind(*args);res={"plan":body,"confirm_sha256":confirmation}
            else:res=bind_credential(*args,confirm=x.confirm_sha256,cipher=SystemdCipher(),crypto=profile.crypto,login_secret=_login)
        print(json.dumps(res,ensure_ascii=True,sort_keys=True));return 0
    except (ValueError,OSError,TypeError,KeyError,subprocess.SubprocessError):
        print('{"ok":false,"started":false,"error":"managed_cloud_credentials_refused"}');return 1
if __name__=="__main__":raise SystemExit(main())

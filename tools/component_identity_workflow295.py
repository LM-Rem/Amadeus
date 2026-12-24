"""Owner-operated first identity workflow; no trust installation or network activity.

Explicit paths, separately confirmed OpenSSL digest, hidden terminal input.
Reuse #280 exactly; only public enrollment metadata leaves the originating node.
"""
import argparse
import base64
import ctypes
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
from . import component_owner_identity280 as ids
from amadeus import web_component_formal_activation as auth

PC_ROLES=("root","owner","pc")
CONTROL_ROOT=Path(r"C:\Program Files\Amadeus-Control282" if os.name=="nt" else "/etc/amadeus-control282")
REPO=Path(__file__).resolve().parents[1]
def need(x,code):
    if not x:raise ValueError(code)
def canonical(p):
    p=Path(p)
    need(p.is_absolute() and p.resolve()==p,"identity295_canonical_absolute_path")
    for x in (p,*p.parents):
        if os.path.lexists(x):
            st=x.lstat();need(not x.is_symlink() and not getattr(st,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0x400),"identity295_link_or_reparse")
    if os.name=="nt":
        need(len(p.drive)==2 and p.drive[1]==":" and ctypes.windll.kernel32.GetDriveTypeW(str(p.anchor))==3,"identity295_local_drive_required")
    return p
def outside(p):
    p=canonical(p)
    need(all(p!=x and x not in p.parents and p not in x.parents for x in (REPO,CONTROL_ROOT)),"identity295_separate_from_source_and_control")
    return p
def _protect_windows(private,ancestors):
    # Read-only validation. No access rule is created/changed by this program.
    items={"private":[str(p) for p in private],"ancestors":[str(p) for p in ancestors]}
    ps=Path(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
    code=r"""
$ErrorActionPreference='Stop'
Import-Module -Name (Join-Path $PSHOME 'Modules\Microsoft.PowerShell.Security')
$x=ConvertFrom-Json -InputObject ([Console]::In.ReadToEnd())
$S=[Security.Principal.SecurityIdentifier]
$me=[Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$trust=@($me,'S-1-5-18','S-1-5-32-544','S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464')
foreach($q in @($x.private)+@($x.ancestors)){
  $a=Get-Acl -LiteralPath $q
  $raw=[System.Security.AccessControl.RawSecurityDescriptor]::new($a.GetSecurityDescriptorBinaryForm(),0)
  $owner=$a.GetOwner($S).Value
  if($null -eq $raw.DiscretionaryAcl -or $owner -notin $trust){exit 2}
  $private=$q -in @($x.private)
  foreach($r in $a.GetAccessRules($true,$true,$S)){
    # Windows 3.14 mode 0700 uses OWNER RIGHTS. This well-known SID
    # applies only to the object's actual owner, already checked above.
    # Do not treat it as Everyone, or accept a non-trusted object owner.
    $principal=$r.IdentityReference.Value
    $ownerRights=($principal -eq 'S-1-3-4' -and $owner -in $trust)
    if($r.AccessControlType -eq 'Allow' -and $principal -notin $trust -and -not $ownerRights){
      if($private){exit 3}
      if((([int]$r.PropagationFlags -band 2) -eq 0) -and (([int]$r.FileSystemRights -band 0x100D0040) -ne 0)){exit 4}
    }
  }
}"""
    env={k:v for k,v in os.environ.items() if k.upper() in ("SYSTEMROOT","WINDIR","COMSPEC","PATH","PATHEXT","TMP","TEMP","TMPDIR","USERPROFILE","LOCALAPPDATA","APPDATA","SYSTEMDRIVE")}
    env["PSModulePath"]=str(ps.parent/"Modules")
    r=subprocess.run([str(ps),"-NoProfile","-NonInteractive","-EncodedCommand",base64.b64encode(code.encode("utf-16le")).decode("ascii")],
                input=json.dumps(items,ensure_ascii=True).encode("ascii"),env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=45,
                creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    need(r.returncode==0,"identity295_private_permissions_required")
def protect(*paths):
    private=[canonical(p) for p in paths]
    for p in private:
        st=p.lstat()
        need((stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode) and st.st_nlink==1),"identity295_private_object_type")
    if os.name=="nt":
        _protect_windows(private,sorted({p for q in private for p in q.parents},key=str))
    else:
        me=os.geteuid()
        for q in private:
            st=q.lstat();need(st.st_uid==me and not st.st_mode&0o077,"identity295_private_permissions_required")
            for p in q.parents:
                st=p.lstat();need(st.st_uid in (0,me) and (not st.st_mode&0o022 or st.st_uid==0 and bool(st.st_mode&stat.S_ISVTX)),
                                 "identity295_unsafe_parent")
def preflight_new(folder,crypto):
    target=outside(folder)
    need(not os.path.lexists(target) and target.parent.is_dir(),"identity295_new_folder_required")
    # The operator first creates one protected parent; mkdir on Windows alone
    # is not an ACL protection primitive. Do not create/repair that parent.
    protect(target.parent)
    need(type(crypto) is auth.OpenSSLVerifier and auth._file_sha(crypto.path)==crypto.sha,"identity295_verified_openssl_required")
    return target
def public_summary(folder,roles):
    p=outside(folder)
    need(p.is_dir(),"identity295_public_folder")
    # No read of private.pk8; public-only inspection works after safe transfer.
    rows=[]
    for role in roles:
        i=ids.identity(p/role/"public.json",role)
        rows.append({k:i[k] for k in ("role","authority","domain","spki_sha256")})
    need(len({x["spki_sha256"] for x in rows})==len(rows),"identity295_duplicate_role_key")
    return rows
def create(folder,roles,crypto,*,confirm,secret,announce):
    need(roles in (PC_ROLES,("cloud",)),"identity295_role_set")
    target=preflight_new(folder,crypto)
    announce({"action":"Create encrypted local identities only","target":str(target),"roles":list(roles),
              "verified_openssl_sha256":crypto.sha,"installs_trust":False,"writes_configuration":False})
    phrase="CREATE PC" if roles==PC_ROLES else "CREATE CLOUD"
    need(confirm(phrase)==phrase,"identity295_not_confirmed")
    # Check again after the human pause, before creating anything.
    preflight_new(target,crypto);target.mkdir(mode=0o700,exist_ok=False);protect(target)
    for role in roles:
        password=secret(role)
        try:
            i=ids.generate(target/role,role,crypto,password)
        finally:
            password=None  # never retain or print passphrases
        protect(target,target/role,target/role/"private.pk8",target/role/"public.json")
        announce({"created":role,"authority":i["authority"],"spki_sha256":i["spki_sha256"]})
    return public_summary(target,roles)
def _read_public_file(path):
    p=canonical(path);need(p.is_file() and 0<p.stat().st_size<=2*1024*1024,"identity295_public_file_required");return p
def sign_step(kind,*,pc_id_dir,root_pin,cloud_public,pc_metadata,cloud_metadata,
              from_ms,until_ms,output_dir,crypto,enrollment,confirm,secret,announce):
    p=outside(pc_id_dir);folder=outside(output_dir)
    # Identity holding and evidence/signatures are separate; no control-root install.
    need(p!=folder and p not in folder.parents and folder not in p.parents,"identity295_separate_evidence_directory")
    protect(folder,p,p/"root",p/"owner",p/"pc")
    public={r:p/r/"public.json" for r in ("owner","pc")};public["cloud"]=_read_public_file(cloud_public) if cloud_public else None
    env=ids._read(_read_public_file(enrollment)) if enrollment else None
    need(kind in ("enrollment","boot-grant") and (kind=="boot-grant")==bool(env),"identity295_sign_kind")
    root_public=p/"root"/"public.json"
    draft=folder/(kind+"-draft.json");signed=folder/(kind+"-signed.json")
    need(not os.path.lexists(draft) and not os.path.lexists(signed),"identity295_new_signing_outputs")
    metadata={n:ids._read(_read_public_file(path)) for n,path in (("pc",pc_metadata),("cloud",cloud_metadata))}
    payload=ids.prepare(kind,root_public=root_public,root_pin=root_pin,metadata=metadata,from_ms=from_ms,until_ms=until_ms,
           role_public=public if kind=="enrollment" else None,signed_enrollment=env,crypto=crypto if env else None)
    ids._write_new(draft,(auth._json(payload)+"\n").encode("ascii"))
    view=ids.preview(kind,payload);announce(view)
    # The exact digest must be entered from a reviewed preview. There is no
    # automatic yes/digest propagation between enrollment and boot authorization.
    checked=confirm(view["confirm_sha256"])
    need(checked==view["confirm_sha256"] and ids.preview(kind,ids._read(draft))==view,"identity295_confirmation_mismatch")
    key=p/("root" if kind=="enrollment" else "owner")
    protect(key,key/"private.pk8")
    result=ids.sign_proposal(kind,ids._read(draft),key,crypto,lambda:secret(key.name),checked,
              trusted_root=root_public,root_pin=root_pin,enrollment=env)
    ids._write_new(signed,(auth._json(result)+"\n").encode("ascii"))
    return {"signed":kind,"file":str(signed),"public_envelope_sha256":auth.digest(result),"installs_trust":False,"starts_service":False}
def emit(value):print(json.dumps(value,ensure_ascii=True,sort_keys=True),flush=True)
def terminal():
    need(sys.stdin.isatty() and sys.stdout.isatty() and sys.stderr.isatty(),"identity295_interactive_terminal_required")
def confirmation(expected):
    terminal();return input("Review the preceding scope. Type "+expected+" to continue (Enter cancels): ").strip()
def ask_new(role):
    terminal();print("New passphrase for "+role+" (16+ printable ASCII; hidden, twice)",flush=True)
    return ids._ask(new=True)
def ask(role):
    terminal();print("Unlock only "+role+" (hidden input)",flush=True)
    return ids._ask()
def main(argv=None):
    cli=argparse.ArgumentParser(description=__doc__);s=cli.add_subparsers(dest="action",required=True)
    for name in ("new-pc","new-cloud","check-pc","check-cloud","public-pc","public-cloud"):
        d=s.add_parser(name);d.add_argument("--directory",required=True)
        if name.startswith(("new","check")):
            d.add_argument("--openssl",required=True);d.add_argument("--openssl-sha256",required=True)
    for name in ("enroll","boot-grant"):
        d=s.add_parser(name)
        for k in ("pc-id-directory","root-pin","pc-metadata","cloud-metadata","output-directory","openssl","openssl-sha256"):
            d.add_argument("--"+k,required=True)
        d.add_argument("--from-ms",required=True,type=int);d.add_argument("--until-ms",required=True,type=int)
        d.add_argument("--cloud-public" if name=="enroll" else "--signed-enrollment",required=True)
    x=cli.parse_args(argv)
    try:
        if x.action.startswith("public"):
            emit({"public":public_summary(x.directory,PC_ROLES if x.action.endswith("pc") else ("cloud",))});return 0
        if x.action in ("new-cloud","check-cloud"):
            # Deliberately reject Windows and recognizable WSL: cloud creation
            # must be run on the actual Linux ECS, not the Windows PC.
            need(os.name=="posix" and "microsoft" not in os.uname().release.lower() and "wsl" not in os.uname().release.lower(),"identity295_cloud_use_ecs_terminal")
        if not x.action.startswith("check"):terminal()
        # Supplied expected digest is mandatory; do not compute and accept
        # the digest of an unverified executable as its source authorization.
        crypto=auth.OpenSSLVerifier(canonical(x.openssl),x.openssl_sha256)
        if x.action.startswith("check"):
            preflight_new(x.directory,crypto)
            emit({"ready_for_new_identity":True,"writes":False,"verified_openssl_sha256":crypto.sha});return 0
        if x.action.startswith("new"):
            rows=create(x.directory,PC_ROLES if x.action.endswith("pc") else ("cloud",),crypto,
                    confirm=confirmation,secret=ask_new,announce=emit)
            emit({"public":rows,"installs_trust":False,"starts_service":False});return 0
        emit(sign_step("enrollment" if x.action=="enroll" else "boot-grant",pc_id_dir=x.pc_id_directory,root_pin=x.root_pin,
                cloud_public=getattr(x,"cloud_public",None),pc_metadata=x.pc_metadata,cloud_metadata=x.cloud_metadata,
                from_ms=x.from_ms,until_ms=x.until_ms,output_dir=x.output_directory,crypto=crypto,
                enrollment=getattr(x,"signed_enrollment",None),confirm=confirmation,secret=ask,announce=emit))
        return 0
    except (ValueError,TypeError,KeyError,IndexError,AttributeError,OSError,EOFError,KeyboardInterrupt,subprocess.SubprocessError) as error:
        code=str(error)
        emit({"ok":False,"code":code if code.startswith(("identity","activation","enrolled","dual_")) and code.isascii() and code.replace("_","").isalnum() and len(code)<100 else "identity295_stopped",
              "starts_service":False,"preserve_existing_files":True});return 1
if __name__=="__main__":raise SystemExit(main())

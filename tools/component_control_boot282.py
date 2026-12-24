"""Trusted standalone launcher; copy this reviewed file outside the payload and
protect it by OS policy before commissioning. Never imports target-code before
validating a separately pinned archive AND the ENTIRE extracted source slot.
Usage: python -I -S -B component_control_boot282.py --help
"""
import argparse,base64,hashlib,io,json,os,re,sqlite3,stat,subprocess,sys,zipfile
from pathlib import Path,PurePosixPath

ROOT=Path(r"C:\Program Files\Amadeus-Control282" if os.name=="nt" else "/etc/amadeus-control282")
FILE="trusted-install.json"; MAX=16*1024*1024
HEX=re.compile(r"[a-f0-9]{64}\Z")
def need(ok,code):
    if not ok:raise ValueError(code)
def strict(path,folder=False):
    p=Path(path);need(p.is_absolute() and p.resolve()==p,"explicit_canonical_path_required")
    st=p.lstat();need((stat.S_ISDIR(st.st_mode) if folder else stat.S_ISREG(st.st_mode) and st.st_nlink==1)
        and not getattr(st,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0x400),"unsafe_boot_file");return p
def canonical(x):return (json.dumps(x,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode("ascii")
def h(x):return hashlib.sha256(x).hexdigest()
def read(p,cap):
    p=strict(p);st=p.stat();need(0<st.st_size<=cap,"boot_file_size")
    with p.open("rb") as f:
        ident=lambda s:(s.st_dev,s.st_ino,s.st_size,s.st_mtime_ns)
        need(ident(os.fstat(f.fileno()))==ident(st),"boot_file_changed");data=f.read(cap+1)
        need(ident(os.fstat(f.fileno()))==ident(st)==ident(p.stat()) and len(data)==st.st_size,"boot_file_changed")
    return data
def json_bytes(raw):
    def pairs(items):
        o={}
        for k,v in items:need(k not in o,"boot_duplicate");o[k]=v
        return o
    return json.loads(raw,object_pairs_hook=pairs,parse_constant=lambda _:(_ for _ in ()).throw(ValueError("boot_json")))
def admin_batch(paths):
    """Check all actual ACLs in one process, including protected ancestors. No interpolated shell paths."""
    paths=list(paths)
    if os.name!="nt":
        for p in paths:
            st=p.lstat();need(st.st_uid==0 and st.st_mode&0o022==0,"admin_control_permissions")
        return
    ps=Path(r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe")
    script=r"""$ErrorActionPreference='Stop'; $list=ConvertFrom-Json ([Console]::In.ReadToEnd());
$S=[Security.Principal.SecurityIdentifier]; $trusted=@('S-1-5-18','S-1-5-32-544','S-1-5-80-956008885-3418522649-1831038044-1853292631-2271478464');
foreach($p in @($list)){ $a=Get-Acl -LiteralPath $p; $raw=[System.Security.AccessControl.RawSecurityDescriptor]::new($a.GetSecurityDescriptorBinaryForm(),0);
if($null -eq $raw.DiscretionaryAcl -or $null -eq $a -or $a.GetOwner($S).Value -notin $trusted){exit 2};
foreach($r in $a.GetAccessRules($true,$true,$S)){if($r.AccessControlType -eq 'Allow' -and (([int]$r.PropagationFlags -band 2) -eq 0) -and $r.IdentityReference.Value -notin $trusted -and (([int]$r.FileSystemRights -band 0xD0156) -ne 0)){exit 3}}};exit 0"""
    code=base64.b64encode(script.encode("utf-16le")).decode("ascii")
    r=subprocess.run([str(ps),"-NoLogo","-NoProfile","-NonInteractive","-EncodedCommand",code],input=canonical([str(p) for p in paths]),
        stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=60,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
    need(r.returncode==0,"admin_control_permissions")
def admin_owned(p):admin_batch([Path(p)])
def _root():
    p=strict(ROOT,True);admin_owned(p)
    for anc in p.parents:
        # On Windows Program Files must protect removal/renaming of our
        # existing child; OS volume's root has OS-specific default ACLs.
        if os.name=="nt" and anc==Path(p.anchor):break
        admin_owned(strict(anc,True))
    return p
def _paths(spec):
    need(type(spec) is dict and set(spec)=={"format","slot","archive","release_sha256","operator_config","config_sha256",
        "installation","installation_sha256","root_pin","bootstrap_sha256"} and spec["format"]=="amadeus-operator-install-282-v1","boot_pin_shape")
    for k in ("root_pin","installation_sha256","release_sha256","config_sha256","bootstrap_sha256"):
        need(type(spec[k]) is str and HEX.fullmatch(spec[k]),"boot_pin_shape")
    for k in ("slot","archive","operator_config","installation"):
        p=Path(spec[k]);need(p.is_absolute() and p.resolve()==p,"boot_pin_path")
    return spec
def verify(slot,archive,expected):
    slot=strict(slot,True);archive=strict(archive)
    need(slot not in archive.parents and HEX.fullmatch(expected),"boot_release_pin")
    raw=read(archive,MAX);need(h(raw)==expected,"boot_release_digest")
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        rows=z.infolist();need(1<len(rows)<=2048,"boot_release_members")
        names=[v.filename for v in rows];need(names==sorted(names) and len(set(x.casefold() for x in names))==len(names),"boot_release_order")
        parents=set()
        for v in rows:
            q=PurePosixPath(v.filename);need(str(q)==v.filename==v.orig_filename and not q.is_absolute() and ".." not in q.parts
                and not any(not c.isprintable() or c in "\\:" for c in v.filename) and v.compress_type==zipfile.ZIP_STORED
                and 0<v.file_size<=2*1024*1024 and v.file_size==v.compress_size,"boot_release_member")
            parents.update(str(x) for x in q.parents if str(x)!=".")
        marks=[x for x in names if re.fullmatch(r"MANIFEST[1-9][0-9]{1,6}\.json",x)]
        need(len(marks)==1,"boot_manifest")
        mark=marks[0];tabs=[{"path":n,"bytes":len(b),"sha256":h(b)} for n in names if n!=mark for b in [z.read(n)]]
        manifest={"format":"amadeus-product-"+mark[8:-5]+"-v1","mode":"offline-source-slot-not-deployed",
            "content_sha256":h(canonical(tabs)),"files":tabs}
        need(z.read(mark)==canonical(manifest),"boot_manifest")
        files=set(names);dirs=set(parents)
        def walk(d):
            for p in d.iterdir():
                rel=p.relative_to(slot).as_posix()
                if rel in dirs:
                    dirs.remove(rel);walk(strict(p,True))
                else:
                    need(rel in files,"boot_slot_extra")
                    files.remove(rel);need(read(strict(p),2*1024*1024)==z.read(rel),"boot_slot_bytes")
        walk(slot);need(not files and not dirs,"boot_slot_missing")
    return {"release_sha256":expected,"manifest_sha256":h(canonical(manifest)),"files":len(tabs)}
def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="act",required=True)
    d=sub.add_parser("attest-slot");d.add_argument("--slot",required=True);d.add_argument("--archive",required=True);d.add_argument("--release-sha256",required=True)
    d=sub.add_parser("install-pin");d.add_argument("--reviewed-manifest",required=True);d.add_argument("--expected-sha256",required=True);d.add_argument("--root-fingerprint",required=True)
    for n in ("plan-candidate","prepare-candidate"):
        d=sub.add_parser(n)
        for arg in ("cloud-cold","pc-cold","inspection-floor"):d.add_argument("--"+arg,required=True)
        if n=="prepare-candidate":d.add_argument("--owner-confirm",required=True)
    sub.add_parser("prepare-evidence").add_argument("--new-metadata",required=True)
    for n in ("provision-peer-ledger","bind-pc-credentials","bind-pc-managed-credentials","run-internal","run-internal-web-routes","provision-qq","run-internal-qq","run-internal-web-qq","run-internal-qq-features","run-internal-web-qq-features"):sub.add_parser(n)
    for n in ("run-internal","run-internal-qq","run-internal-web-qq","run-internal-qq-features","run-internal-web-qq-features"):
        sub.add_parser(n+"-semantic")
    a=p.parse_args(argv)
    try:
        need(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode,"boot_requires_I_S_B")
        if a.act=="attest-slot":
            out=verify(a.slot,a.archive,a.release_sha256)
            print(json.dumps({**out,"source_only":True,"startup_granted":False}));return 0
        root=_root();installed=root/FILE
        need(Path(__file__).resolve()==root/"component_control_boot282.py","boot_use_installed_launcher")
        admin_owned(strict(Path(__file__).resolve()))
        if a.act=="install-pin":
            raw=read(Path(a.reviewed_manifest).absolute(),16384);need(h(raw)==a.expected_sha256,"boot_install_review")
            spec=_paths(json_bytes(raw));need(spec["root_pin"]==a.root_fingerprint,"boot_install_review")
            need(h(read(Path(__file__).resolve(),128*1024))==spec["bootstrap_sha256"],"boot_launcher_identity")
            with installed.open("xb") as f:f.write(canonical(spec));f.flush();os.fsync(f.fileno())
            admin_owned(installed)
            print('{"trust_manifest_installed":true,"running":false}');return 0
        admin_owned(strict(installed));spec=_paths(json_bytes(read(installed,16384)))
        need(h(read(Path(__file__).resolve(),128*1024))==spec["bootstrap_sha256"],"boot_launcher_identity")
        # Host operator places the code slot in a location only administrators
        # can change; every ancestor in its deployment path must also be safe.
        slot=strict(spec["slot"],True);need(os.name!="nt" or root in slot.parents,"boot_windows_slot_below_protected_root")
        att=verify(slot,spec["archive"],spec["release_sha256"]);dirs=[slot]+list(slot.parents)
        for d in dirs:
            if os.name=="nt" and d==Path(slot.anchor):break
            admin_owned(d)
        # Without a mount/ACL that also protects children, a reviewed file may
        # change between verification and import. No injected import hooks.
        admin_batch(strict(path,path.is_dir()) for path in slot.rglob("*"))
        att=verify(slot,spec["archive"],spec["release_sha256"])
        config=read(spec["operator_config"],16384);setup=read(spec["installation"],32768)
        need(h(config)==spec["config_sha256"] and h(setup)==spec["installation_sha256"],"boot_installed_bytes")
        sys.path.insert(0,str(slot))
        if a.act in ("plan-candidate","prepare-candidate"):
            from amadeus.web_component_candidate_provision import installed_prepare
            return installed_prepare(a.act,spec,json_bytes(config),json_bytes(setup),att,cloud=a.cloud_cold,pc=a.pc_cold,
                                     inspection_floor=a.inspection_floor,confirmation=getattr(a,"owner_confirm",None))
        from amadeus.web_component_operator_entry import installed_run
        return installed_run(a.act,spec,json_bytes(config),json_bytes(setup),att,new_metadata=getattr(a,'new_metadata',None))
    except (OSError,ValueError,TypeError,KeyError,ImportError,RuntimeError,sqlite3.Error,zipfile.BadZipFile,subprocess.TimeoutExpired) as ex:
        e=str(ex);print(json.dumps({"started":False,"code":e if re.fullmatch(r"[a-z0-9_]{1,90}",e) else "operator_bootstrap_refused"}));return 1
if __name__=="__main__":raise SystemExit(main())


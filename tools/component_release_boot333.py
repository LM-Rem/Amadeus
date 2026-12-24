"""Independent protected release-selector candidate from trusted #282 verification.
The first cold ordinary run requires durable proof of both exact local applications.
A separately installed administrator-protected launcher is required.
"""
import argparse,base64,hashlib,io,json,os,re,sqlite3,stat,subprocess,sys,zipfile
from pathlib import Path,PurePosixPath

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
# This independent launcher is not installed by the source slot or by itself.
OLD_ROOT=Path(r"C:\Program Files\Amadeus-Control282" if os.name=="nt" else "/etc/amadeus-control282")
ROOT=Path(r"C:\Program Files\Amadeus-Release333" if os.name=="nt" else "/etc/amadeus-release333")
LAUNCHER="component_release_boot333.py"
OLD_LAUNCHER="component_control_boot282.py"
SELECTOR="release-selector333.json"
NEW_PIN="release-install333.json"
SELECTOR_FORMAT="amadeus-release-selector-333-v1"
PIN_CAP=16384


def _protected(*paths):
    """Check immutable files plus all ancestors, never accept caller trust flags."""
    checks=set()
    for p in paths:
        p=Path(p)
        checks.add(strict(p,p.is_dir()))
        for anc in p.parents:
            if os.name=="nt" and anc==Path(p.anchor):break
            checks.add(strict(anc,True))
    admin_batch(sorted(checks,key=str))


def _pinned_json(path,cap=PIN_CAP):
    _protected(path)
    raw=read(path,cap);obj=json_bytes(raw)
    need(raw==canonical(obj),"selector_noncanonical_pin")
    return raw,obj


def _uuid(v):
    from uuid import UUID
    need(type(v) is str and str(UUID(v))==v,"selector_request")
    return v


def _selector(doc):
    keys={"format","generation","retired_generation","node","pair","epoch","request",
          "retired_release_sha256","release_sha256","old_pin_sha256","new_pin_sha256",
          "root_pin","bootstrap_sha256"}
    need(type(doc) is dict and set(doc)==keys and doc["format"]==SELECTOR_FORMAT and
         type(doc["generation"]) is int and doc["generation"]==1 and
         type(doc["retired_generation"]) is int and doc["retired_generation"]==0 and
         doc["node"] in ("pc","cloud"),"selector_generation")
    for k in ("pair","epoch","request"):_uuid(doc[k])
    for k in ("retired_release_sha256","release_sha256","old_pin_sha256","new_pin_sha256",
              "root_pin","bootstrap_sha256"):
        need(type(doc[k]) is str and HEX.fullmatch(doc[k]),"selector_pin_shape")
    need(doc["release_sha256"]!=doc["retired_release_sha256"] and
         doc["old_pin_sha256"]!=doc["new_pin_sha256"],"selector_no_downgrade")
    return doc


def _disjoint(a,b):
    a,b=Path(a),Path(b)
    return a!=b and a not in b.parents and b not in a.parents


def _slot_inputs(pin):
    slot,archive,config,setup=(Path(pin[k]) for k in ("slot","archive","operator_config","installation"))
    _protected(slot,archive,config,setup)
    for p in (archive,config,setup):
        need(_disjoint(slot,p),"selector_configuration_outside_source")
    att=verify(slot,archive,pin["release_sha256"])
    # Reuse the trusted #282 exact file-list verifier, but protect every
    # extracted child as well, BEFORE importing any new source code.
    admin_batch(strict(p,p.is_dir()) for p in slot.rglob("*"))
    need(att==verify(slot,archive,pin["release_sha256"]),"selector_slot_drift")
    cb,sb=read(config,PIN_CAP),read(setup,32768)
    need(h(cb)==pin["config_sha256"] and h(sb)==pin["installation_sha256"],"selector_installed_bytes")
    return cb,sb,att


def _inputs(root,old_root,launcher):
    root,old_root,launcher=map(Path,(root,old_root,launcher))
    need(launcher==root/LAUNCHER and _disjoint(root,old_root),"selector_fixed_roots")
    _protected(root,old_root,launcher,old_root/OLD_LAUNCHER)
    _,selection=_pinned_json(root/SELECTOR)
    selection=_selector(selection)
    old_raw,old_pin=_pinned_json(old_root/FILE)
    new_raw,new_pin=_pinned_json(root/NEW_PIN)
    old_pin,new_pin=_paths(old_pin),_paths(new_pin)
    need((h(old_raw),h(new_raw),old_pin["release_sha256"],new_pin["release_sha256"],
          old_pin["root_pin"],new_pin["root_pin"])==
         (selection["old_pin_sha256"],selection["new_pin_sha256"],
          selection["retired_release_sha256"],selection["release_sha256"],
          selection["root_pin"],selection["root_pin"]),"selector_exact_pins")
    need(h(read(old_root/OLD_LAUNCHER,128*1024))==old_pin["bootstrap_sha256"] and
         h(read(launcher,128*1024))==new_pin["bootstrap_sha256"]==selection["bootstrap_sha256"],
         "selector_bootstrap_identity")
    old_slot,new_slot=Path(old_pin["slot"]),Path(new_pin["slot"])
    need(_disjoint(old_slot,new_slot) and _disjoint(old_pin["archive"],new_pin["archive"])
         and _disjoint(old_pin["operator_config"],new_pin["operator_config"])
         and (old_pin["installation_sha256"]==new_pin["installation_sha256"] or
              _disjoint(old_pin["installation"],new_pin["installation"])),"selector_no_inplace_replacement")
    need(os.name!="nt" or old_root in old_slot.parents and root in new_slot.parents,
         "selector_windows_slots_protected")
    old_config,old_setup,old_attestation=_slot_inputs(old_pin)
    new_config,new_setup,new_attestation=_slot_inputs(new_pin)
    oc,nc=json_bytes(old_config),json_bytes(new_config)
    for c in (oc,nc):
        need((c["node"],c["pair"],c["epoch"])==(selection["node"],selection["pair"],selection["epoch"]),
             "selector_node_binding")
    # Cold review location is taken from the exact OLD pinned config, not
    # a caller option. The comparison helper and host recheck actual evidence.
    review=json_bytes(read(Path(oc["activation"]["cold_backup_manifest"]),256*1024))
    return selection,(old_pin,new_pin,old_config,new_config,old_setup,new_setup,
                       old_attestation,new_attestation),review


def _compare(selection,inputs,review,compare):
    out=compare(*inputs,review)
    expected={"old_pin_sha256":selection["old_pin_sha256"],"new_pin_sha256":selection["new_pin_sha256"],
              "old_release_sha256":selection["retired_release_sha256"],"new_release_sha256":selection["release_sha256"]}
    need(type(out) is dict and out.get("bootstrap_changed") is True and
         all(out.get(k)==v for k,v in expected.items()),"selector_comparison_binding")
    for k in ("old_config_sha256","new_config_sha256","old_evidence_sha256","new_evidence_sha256"):
        need(type(out.get(k)) is str and HEX.fullmatch(out[k]),"selector_comparison_binding")
    return out


def _envelope(obj):
    need(type(obj) is dict and set(obj)=={"payload","signature"} and type(obj["payload"]) is dict
         and type(obj["signature"]) is str and re.fullmatch(r"[a-f0-9]{128}",obj["signature"]),
         "selector_bad_envelope")
    return obj["payload"]


def _digest(obj):
    # Formal activation proof digests omit the canonical document newline.
    return h(canonical(obj)[:-1])


def _authorization_inputs(root,selection,comparison):
    # Administrator must stage all exact signed documents in the protected
    # fixed root. An interrupted/missing stage is never treated as an empty
    # state. No CLI path override and no receipt generation from the selector.
    receipts={n:_pinned_json(root/(n+"-receipt333.json"),2*1024*1024)[1] for n in ("pc","cloud")}
    transition=_pinned_json(root/"transition333.json",2*1024*1024)[1]
    owner=_pinned_json(root/"selector-approval333.json",128*1024)[1]
    raw,evidence=_pinned_json(root/"reviewed-evidence333.json",128*1024)
    evidence_sha=h(raw)
    local=selection["node"]
    request=selection["request"]
    for n,r in receipts.items():
        q=_envelope(r)
        need((q["node"],q["request"],q["pair"],q["epoch"])==
             (n,request,selection["pair"],selection["epoch"]),"selector_receipt_binding")
    t=_envelope(transition)
    o=_envelope(owner)
    need((o.get("format"),o.get("scope"))==
         ("amadeus-s5-release-selector-approval333-v1","same-identities-release-pin-selection"),
         "selector_owner_scope")
    for k in ("request","pair","epoch","generation","retired_release_sha256","release_sha256"):
        need(o.get(k)==selection[k] and type(o.get(k)) is type(selection[k]),"selector_owner_exact_pin")
    need(o.get("external_channels_authorized") is False and
         o.get("transition_sha256")==_digest(transition) and
         o.get("receipts_sha256")=={n:_digest(r) for n,r in receipts.items()} and
         o.get("reviewed_evidence_sha256")==evidence_sha and
         type(o.get("until_ms")) is int and o["until_ms"]==t.get("until_ms"),
         "selector_owner_exact_approval")
    need(type(o.get("nodes")) is dict and set(o["nodes"])=={"pc","cloud"} and
         o["nodes"].get(local)=={k:selection[k] for k in ("old_pin_sha256","new_pin_sha256")},
         "selector_owner_exact_pin")
    need(type(evidence) is dict and evidence.get("format")=="amadeus-s5-release-evidence-review-333-v1" and
         evidence.get("request")==request and
         evidence.get("releases")=={"old":selection["retired_release_sha256"],"new":selection["release_sha256"]},
         "selector_evidence_binding")
    keys=("old_config_sha256","new_config_sha256","old_evidence_sha256","new_evidence_sha256",
          "old_pin_sha256","new_pin_sha256")
    need(evidence["nodes"][local]=={k:comparison[k] for k in keys},"selector_evidence_binding")
    # These are preliminary structural checks only! The host must verify the
    # enrolled owner signature and every cold receipt in the locked scope.
    return {"request":request,"receipts":receipts,"approval":transition,"selector_approval":owner,
            "reviewed_evidence":evidence,"reviewed_evidence_sha256":evidence_sha}


def _applied_inputs(root,selection,authorization):
    """Read both durably staged receipts; preliminary exact bindings, NOT signature authority."""
    o=authorization["selector_approval"]["payload"]
    fields={"format","scope","node","pair","epoch","request","generation","old_binding","new_binding",
            "transition_sha256","selector_approval_sha256","old_pin_sha256","new_pin_sha256",
            "location_sha256","sequence","applied_ms"}
    out={}
    for node in ("pc","cloud"):
        _,env=_pinned_json(root/(node+"-applied333.json"),128*1024)
        p=_envelope(env)
        need(set(p)==fields and (p["format"],p["scope"],p["node"])==
             ("amadeus-s5-release-applied333-v1","same-identities-release-applied",node),
             "selector_applied_shape")
        for k in ("pair","epoch","request","generation"):
            need(p[k]==selection[k] and type(p[k]) is type(selection[k]),"selector_applied_scope")
        need(p["transition_sha256"]==o["transition_sha256"] and
             p["selector_approval_sha256"]==_digest(authorization["selector_approval"]) and
             p["old_binding"]==o["old_binding"] and p["new_binding"]==o["new_binding"] and
             {k:p[k] for k in ("old_pin_sha256","new_pin_sha256")}==o["nodes"][node],
             "selector_applied_binding")
        cold=authorization["receipts"][node]["payload"]
        need(p["location_sha256"]==cold["location_sha256"] and
             type(p["sequence"]) is int and p["sequence"]==cold["ledger"]["sequence"]+1 and
             type(p["applied_ms"]) is int and 0<p["applied_ms"]<o["until_ms"],
             "selector_applied_binding")
        out[node]=env
    need(out["pc"]["payload"]["location_sha256"]!=out["cloud"]["payload"]["location_sha256"],
         "selector_applied_distinct_locations")
    return out


def _profile(entry,pin,config,setup):
    """Only existing fixed-pinned public profile declarations; no credentials."""
    c=entry.op.parse_config(json_bytes(config));s=entry.install_shape(json_bytes(setup))
    anchor=entry.installed_anchor(Path(s["root_public"]),pin["root_pin"])
    crypto=entry.auth.OpenSSLVerifier(s["openssl"],s["openssl_sha256"])
    ac=c.obj["activation"]
    return entry.dual.FormalDualProfile(anchor,entry.obj(s["enrollment"]),entry.obj(ac["record"]),crypto)


def _run_internal(root,selection,inputs,review,compare,host,entry):
    # No listener or business operation before both independently signed
    # application receipts and both historical profiles are authenticated.
    comparison=_compare(selection,inputs,review,compare)
    authorization=_authorization_inputs(root,selection,comparison)
    applied=_applied_inputs(root,selection,authorization)
    old_pin,new_pin,old_config,new_config,old_setup,new_setup,_,new_att=inputs
    old=_profile(entry,old_pin,old_config,old_setup)
    new=_profile(entry,new_pin,new_config,new_setup)
    proof={**authorization,"applied_receipts":applied}
    verified=host.verify_applied_pair(old,new,**proof)
    need(type(verified) is dict and verified.get("historical_completion_verified") is True
         and verified.get("startup_allowed") is False and verified.get("external_channels_authorized") is False
         and (verified.get("pair"),verified.get("epoch"))==(selection["pair"],selection["epoch"])
         and verified.get("binding")==authorization["selector_approval"]["payload"]["new_binding"],
         "selector_durable_pair_verification")
    # Entry independently loads and validates the newly pinned runtime profile.
    # The host's runtime verifier repeats proof under the actual service lease.
    proof.update(old=old,actual_old_pin_sha256=selection["old_pin_sha256"],
                 actual_new_pin_sha256=selection["new_pin_sha256"])
    return entry.installed_run("run-internal",new_pin,json_bytes(new_config),json_bytes(new_setup),
                               new_att,release_activation=proof)


def _invoke(root,selection,inputs,review,action,request,compare,host):
    need(action in ("inspect","capture","apply","inspect-applied"),"selector_run_not_authorized")
    if action!="inspect":
        need(_uuid(request)==selection["request"],"selector_wrong_request")
    comparison=_compare(selection,inputs,review,compare)
    meta={"generation":selection["generation"],"node":selection["node"],
          "retired_release_sha256":selection["retired_release_sha256"],
          "release_sha256":selection["release_sha256"],"startup_allowed":False,
          "external_channels_authorized":False}
    if action=="inspect":
        return {**meta,"compared":True,"comparison":comparison,"ready_for_run":False}
    if action=="capture":
        receipt=host.capture(*inputs,request=request)
        captured=_envelope(receipt)
        need(all(captured.get(k)==selection[k] for k in ("request","node","pair","epoch")),
             "selector_capture_receipt")
        return {**meta,"receipt":receipt,"ready_for_run":False}
    authorization=_authorization_inputs(root,selection,comparison)
    if action=="apply":
        # The host enforces owner selector signature + signed transition while
        # holding the real service lease; both are mandatory keyword inputs.
        result=host.apply(*inputs,**authorization)
        need(type(result) is dict and result.get("node")==selection["node"] and
             result.get("startup_allowed") is False and result.get("external_channels_authorized") is False,
             "selector_apply_result")
        return {**meta,"apply":result,"ready_for_run":False}
    receipt=host.signed_applied_receipt(*inputs,**authorization)
    q=_envelope(receipt)
    o=authorization["selector_approval"]["payload"]
    need(q.get("format")=="amadeus-s5-release-applied333-v1" and
         q.get("scope")=="same-identities-release-applied" and
         q.get("transition_sha256")==o["transition_sha256"] and
         q.get("selector_approval_sha256")==_digest(authorization["selector_approval"]),
         "selector_applied_receipt")
    for k in ("node","pair","epoch","request","generation","old_pin_sha256","new_pin_sha256"):
        need(q.get(k)==selection[k] and type(q.get(k)) is type(selection[k]),"selector_applied_receipt")
    # A single local receipt is never an activation grant. A durable future
    # startup verifier must check both node signatures and matching new
    # ledger/floor binding with nondecreasing sequence, plus the fresh gate.
    return {**meta,"applied_receipt":receipt,"ready_for_run":False}


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);sub=p.add_subparsers(dest="act",required=True)
    sub.add_parser("inspect")
    for action in ("capture","apply","inspect-applied"):
        sub.add_parser(action).add_argument("--request",required=True)
    sub.add_parser("run-internal")
    a=p.parse_args(argv)
    try:
        need(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode,"selector_requires_I_S_B")
        need(Path(__file__).resolve()==ROOT/LAUNCHER,"selector_use_fixed_launcher")
        selection,inputs,review=_inputs(ROOT,OLD_ROOT,Path(__file__).resolve())
        need(not any(x in sys.modules for x in ("amadeus","tools")),"selector_unexpected_preimport")
        sys.path.insert(0,inputs[1]["slot"])
        from amadeus.web_component_release_install333 import review_install_pair
        from amadeus import web_component_release_host333 as host
        if a.act=="run-internal":
            from amadeus import web_component_operator_entry as entry
            return _run_internal(ROOT,selection,inputs,review,review_install_pair,host,entry)
        out=_invoke(ROOT,selection,inputs,review,a.act,getattr(a,"request",None),review_install_pair,host)
        print(json.dumps(out,ensure_ascii=True));return 0
    except (OSError,ValueError,TypeError,KeyError,ImportError,RuntimeError,sqlite3.Error,zipfile.BadZipFile,subprocess.TimeoutExpired) as ex:
        e=str(ex);print(json.dumps({"started":False,"startup_allowed":False,
                                   "code":e if re.fullmatch(r"[a-z0-9_]{1,90}",e) else "selector_refused"}));return 1


if __name__=="__main__":raise SystemExit(main())

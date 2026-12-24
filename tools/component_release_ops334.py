"""Offline phase review and public-artifact staging for the fixed #333 selector.

Reads only explicitly supplied public plans/results/signatures. No config/pin
generation, systemd/SSH, credentials, installation, service launch or production
directory mutation. An optional output is a NEW private offline staging folder.
Never mistakes an unsigned phase plan for permission to run.
"""
import argparse
from copy import deepcopy
from pathlib import Path,PureWindowsPath,PurePosixPath
import os,sys

from . import component_control_boot282 as boot
from . import component_release_boot333 as selector
from . import component_release_sign333 as sign
from . import component_owner_identity280 as ids
from amadeus import web_component_formal_activation as a
from amadeus import web_component_formal_dual as f
from amadeus import web_component_release_host333 as host

NODES=("pc","cloud")
PREPARE="amadeus-s5-release-prepare334-v1"
REPORT="amadeus-s5-release-ops334-v1"
ROOTS={"pc":r"C:\Program Files\Amadeus-Release333","cloud":"/etc/amadeus-release333"}
COMPARE=("old_release_sha256","new_release_sha256",*sign.NODE_KEYS,"bootstrap_changed")
RESULT_META=("generation","node","retired_release_sha256","release_sha256","startup_allowed","external_channels_authorized","ready_for_run")


def need(ok,code):
    if not ok:raise ValueError(code)


def digest_doc(x):return boot.h(boot.canonical(x))


def _inside(node,value):
    cls=PureWindowsPath if node=="pc" else PurePosixPath
    root=cls(ROOTS[node])
    need(type(value) is str and 0<len(value)<=512 and value.isprintable(),"ops334_target_path")
    p=cls(value)
    need(str(p)==value and p.is_absolute() and ".." not in p.parts and root in p.parents and
         all(c not in value for c in ('"',"'","\n","\r")),"ops334_target_path")
    return p


def _prepared(n,plan):
    p=deepcopy(plan)
    need(type(p) is dict and p.get("format")==PREPARE and p.get("node")==n and p.get("root")==ROOTS[n] and
         type(p.get("generation")) is int and p["generation"]==1 and p.get("comparison_predicted_only") is True and
         all(p.get(k) is False for k in ("actual_protected_installation_verified","startup_allowed","external_channels_authorized","deployment_ready")),
         "ops334_prepare_binding")
    for k in ("pair","epoch","request"):a._uuid(p[k])
    need(p["pair"]!=p["epoch"],"ops334_prepare_binding")
    d=a._obj(p["documents"],("config","setup","pin","selector"))
    targets={}
    for name,row in d.items():
        a._obj(row,("target","sha256","bytes","document"))
        targets[name]=_inside(n,row["target"])
        need(digest_doc(row["document"])==a._hex(row["sha256"]) and type(row["bytes"]) is int and
             row["bytes"]==len(boot.canonical(row["document"])),"ops334_prepare_document_digest")
    need(len(set(targets.values()))==4 and targets["selector"].name==selector.SELECTOR
         and targets["pin"].name==selector.NEW_PIN,"ops334_prepare_target_binding")
    c=d["config"]["document"];s=d["setup"]["document"];pin=d["pin"]["document"]
    sel=selector._selector(d["selector"]["document"])
    need((sel["node"],sel["pair"],sel["epoch"],sel["request"])==(n,p["pair"],p["epoch"],p["request"]),
         "ops334_prepare_selector_scope")
    need((c["node"],c["pair"],c["epoch"])==(n,p["pair"],p["epoch"]) and s["node"]==n and
         (pin["operator_config"],pin["installation"],pin["config_sha256"],pin["installation_sha256"])==
         (d["config"]["target"],d["setup"]["target"],d["config"]["sha256"],d["setup"]["sha256"]) and
         sel["new_pin_sha256"]==d["pin"]["sha256"] and c["release"]["sha256"]==sel["release_sha256"]==pin["release_sha256"] and
         sel["root_pin"]==pin["root_pin"] and sel["bootstrap_sha256"]==pin["bootstrap_sha256"],
         "ops334_prepare_pin_binding")
    signed={"enrollment":_inside(n,s["enrollment"]),"grant":_inside(n,c["activation"]["record"])}
    need(len(set(targets.values())|set(signed.values()))==6,"ops334_signed_destination_collision")
    cmp=a._obj(p["comparison"],COMPARE)
    need(cmp["bootstrap_changed"] is True and cmp["new_config_sha256"]==a.digest(c) and
         (cmp["old_release_sha256"],cmp["new_release_sha256"],cmp["old_pin_sha256"],cmp["new_pin_sha256"])==
         (sel["retired_release_sha256"],sel["release_sha256"],sel["old_pin_sha256"],sel["new_pin_sha256"]),
         "ops334_prepare_comparison")
    for k in COMPARE:
        if k!="bootstrap_changed":a._hex(cmp[k])
    return p,sel,cmp,{k:str(v) for k,v in signed.items()}


def _result(n,sel,result,key):
    a._obj(result,(*RESULT_META,key,*(("compared",) if key=="comparison" else ())))
    need(type(result["generation"]) is int and result["generation"]==1 and result["node"]==n and
         result["retired_release_sha256"]==sel["retired_release_sha256"] and result["release_sha256"]==sel["release_sha256"] and
         all(result[k] is False for k in ("startup_allowed","external_channels_authorized","ready_for_run")),
         "ops334_selector_phase_result")
    if key=="comparison":need(result["compared"] is True,"ops334_inspect_required")
    return result[key]


def context(plans,inspections,captures):
    """Use ACTUAL successful fixed selector inspect + capture, never just
    predicted installation evidence. Still no claim of protected local ACLs
    beyond the independently reviewed operational procedure.
    """
    plans,inspections,captures=deepcopy((plans,inspections,captures))
    for x in (plans,inspections,captures):a._obj(x,NODES)
    prepared={n:_prepared(n,plans[n]) for n in NODES}
    first=prepared["pc"][1]
    shared=("pair","epoch","request","root_pin","retired_release_sha256","release_sha256")
    for k in shared:need(first[k]==prepared["cloud"][1][k],"ops334_pair_disagrees")
    evidence={"format":sign.REVIEW_FORMAT,"request":first["request"],
              "releases":{"old":first["retired_release_sha256"],"new":first["release_sha256"]},"nodes":{}}
    receipts={}
    for n,(_,sel,predicted,_) in prepared.items():
        actual=_result(n,sel,inspections[n],"comparison")
        need(a._same(actual,predicted),"ops334_actual_comparison_differs")
        receipt=_result(n,sel,captures[n],"receipt");payload=a._envelope(receipt)
        need((payload["node"],payload["pair"],payload["epoch"],payload["request"])==
             (n,sel["pair"],sel["epoch"],sel["request"]) and
             a._same(payload["releases"],evidence["releases"]) and
             (payload["new_config_sha256"],payload["new_evidence_sha256"])==
             (actual["new_config_sha256"],actual["new_evidence_sha256"]),"ops334_cold_receipt_binding")
        receipts[n]=receipt;evidence["nodes"][n]={k:actual[k] for k in sign.NODE_KEYS}
    return prepared,first,evidence,receipts


def _argv(n,action,request=None):
    cls=PureWindowsPath if n=="pc" else PurePosixPath
    out=["-I","-S","-B",str(cls(ROOTS[n])/selector.LAUNCHER),action]
    if action not in ("inspect","run-internal"):out.extend(("--request",request))
    # Interpreter must be the existing inspected interpreter for this host.
    # This is a display vector only, NEVER executed by this tool.
    return out


def _report(phase,shared,files,targets,action,extra=None):
    report={"format":REPORT,"phase":phase,"request":shared["request"],"pair":shared["pair"],"epoch":shared["epoch"],
            "releases":{"old":shared["retired_release_sha256"],"new":shared["release_sha256"]},
            "offline_only":True,"authorization_granted":False,"startup_allowed":False,
            "migration":False,"external_channels_authorized":False,
            "files_sha256":{name:digest_doc(doc) for name,doc in files.items()},
            "targets":targets,"planned_argv_tail":({n:_argv(n,action,shared["request"]) for n in NODES} if action else {}),
            "runtime_identity":{"pc":"same existing normal Windows user / CurrentUser DPAPI, never elevated",
              "cloud":"same amadeus-component282.service User/Group; original LoadCredentialEncrypted=amadeus-node-317"}}
    if extra:report.update(extra)
    return report,files


def _common_files(evidence,receipts):
    return {"reviewed-evidence333.json":evidence,**{n+"-receipt333.json":receipts[n] for n in NODES}}


def signing_stage(old,plans,inspections,captures):
    prepared,shared,evidence,receipts=context(plans,inspections,captures)
    sha=digest_doc(evidence)
    e,_,_,_=sign._review_inputs(old,receipts,shared["request"],evidence,sha)
    need(old.anchor.pinned_sha256==shared["root_pin"] and (e["pair"],e["epoch"])==(shared["pair"],shared["epoch"]),
         "ops334_old_profile_binding")
    files=_common_files(evidence,receipts)
    return _report("signing-input",shared,files,{},None,
           {"reviewed_evidence_sha256":sha,"next_requires_owner_signature":True,
            "signing_tool":"tools.component_release_sign333 (inspect, then sign in one existing recovery session)",
            "command_plan_is_not_executable":True})


def _bundle_shape(old,shared,evidence,receipts,bundle):
    b=deepcopy(bundle)
    a._obj(b,("format","request","old_binding","reviewed_evidence","reviewed_evidence_sha256","receipts_sha256",
             "enrollment","boot_grant","release_transition","selector_approval"))
    need((b["format"],b["request"],b["old_binding"],b["reviewed_evidence_sha256"])==
         (sign.BUNDLE_FORMAT,shared["request"],a.digest({"enrollment":old.enrollment,"boot_grant":old.boot_grant}),digest_doc(evidence))
         and a._same(evidence,b["reviewed_evidence"]) and
         a._same(b["receipts_sha256"],{n:a.digest(receipts[n]) for n in NODES}) and
         old.anchor.pinned_sha256==shared["root_pin"],"ops334_bundle_binding")
    return b


def apply_stage(old,plans,inspections,captures,bundle):
    prepared,shared,evidence,receipts=context(plans,inspections,captures)
    b=_bundle_shape(old,shared,evidence,receipts,bundle)
    new=sign.validate_bundle(old,receipts,shared["request"],digest_doc(evidence),b)
    _,_,binding=new.validate()
    files={**_common_files(evidence,receipts),"transition333.json":b["release_transition"],
           "selector-approval333.json":b["selector_approval"],"new-enrollment333.json":b["enrollment"],
           "new-boot-grant333.json":b["boot_grant"]}
    targets={}
    for n,(plan,_,_,paths) in prepared.items():
        cls=PureWindowsPath if n=="pc" else PurePosixPath;root=cls(ROOTS[n])
        targets[n]={name:str(root/name) for name in files if name not in ("new-enrollment333.json","new-boot-grant333.json")}
        targets[n].update({"new-enrollment333.json":paths["enrollment"],"new-boot-grant333.json":paths["grant"]})
        need(len(set(map(cls,targets[n].values())))==len(files),"ops334_stage_target_collision")
        stage=plan["stages"]["after_owner_signing"]
        need(stage["overwrite_allowed"] is False and stage["requires_verified_bundle"] is True and
             set(targets[n].values())=={row["target"] for row in stage["new_files"]} and
             len(stage["new_files"])==len(files),"ops334_apply_target_allowlist")
    return _report("apply-input",shared,files,targets,"apply",
           {"new_binding":binding,"after_apply_argv_tail":{n:_argv(n,"inspect-applied",shared["request"]) for n in NODES},
            "no_start_until_both_applied":True,"command_plan_is_not_executable":True})


def run_stage(old,plans,inspections,captures,bundle,applied):
    prepared,shared,evidence,receipts=context(plans,inspections,captures)
    b=_bundle_shape(old,shared,evidence,receipts,bundle)
    a._obj(applied,NODES)
    proofs={n:_result(n,prepared[n][1],applied[n],"applied_receipt") for n in NODES}
    # Both applications may have completed while cold approval was valid;
    # after its expiry ONLY historical completion is usable, not new apply.
    new=f.FormalDualProfile(old.anchor,b["enrollment"],b["boot_grant"],old.crypto)
    completed=host.verify_applied_pair(old,new,request=shared["request"],receipts=receipts,approval=b["release_transition"],
       reviewed_evidence=evidence,reviewed_evidence_sha256=digest_doc(evidence),selector_approval=b["selector_approval"],
       applied_receipts=proofs)
    files={n+"-applied333.json":proofs[n] for n in NODES}
    targets={n:{name:str((PureWindowsPath if n=="pc" else PurePosixPath)(ROOTS[n])/name) for name in files} for n in NODES}
    for n,(plan,_,_,_) in prepared.items():
        stage=plan["stages"]["after_dual_apply"]
        need(stage["overwrite_allowed"] is False and stage["requires_both_verified_applied_receipts"] is True and
             set(targets[n].values())=={row["target"] for row in stage["new_files"]} and
             len(stage["new_files"])==len(files),"ops334_run_target_allowlist")
    return _report("run-proof-input",shared,files,targets,"run-internal",
           {"new_binding":completed["binding"],"both_historical_completion_verified":True,
            "requires_actual_protected_stage_and_fresh_peer":True,"command_plan_is_not_executable":True})


def write_staging(path,report,files):
    """One fresh offline directory only. Never install into a live/checkout
    path, overwrite an existing stage, or repair interrupted files.
    """
    p=Path(path);need(p.is_absolute() and p.resolve()==p and p.parent.is_dir() and not os.path.lexists(p),
                       "ops334_new_staging_directory_required")
    for parent in (p,*p.parents):
        need(parent.name.lower() not in ("amadeus-release333","amadeus-control282","amadeus") and
             not (parent/".git").exists() and not (parent/"AGENTS.md").exists(),"ops334_live_or_checkout_refused")
    need(not ("phase-report334.json" in files) and report["files_sha256"]=={k:digest_doc(v) for k,v in files.items()},
         "ops334_staging_binding")
    p.mkdir(mode=0o700,exist_ok=False)
    for name,doc in (*files.items(),("phase-report334.json",report)):
        need(Path(name).name==name and name.endswith(".json"),"ops334_staging_filename")
        ids._write_new(p/name,boot.canonical(doc))
    return p


def _read(path):
    p=Path(path);need(p.is_absolute() and p.resolve()==p,"ops334_explicit_public_file_required")
    return boot.json_bytes(boot.read(p,8*1024*1024))


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("stage",choices=("signing-input","apply-input","run-proof-input"))
    for prefix in ("plan","inspect","capture"):
        for n in NODES:parser.add_argument("--"+n+"-"+prefix,required=True)
    for x in ("root-public","root-pin","old-enrollment","old-boot-grant","openssl","openssl-sha256"):
        parser.add_argument("--"+x,required=True)
    parser.add_argument("--bundle");parser.add_argument("--pc-applied");parser.add_argument("--cloud-applied")
    parser.add_argument("--out-new")
    x=parser.parse_args(argv)
    try:
        crypto=a.OpenSSLVerifier(Path(x.openssl),x.openssl_sha256)
        old=f.FormalDualProfile(ids.installed_anchor(Path(x.root_public),x.root_pin),
            _read(x.old_enrollment),_read(x.old_boot_grant),crypto)
        base=tuple({n:_read(getattr(x,n+"_"+suffix)) for n in NODES} for suffix in ("plan","inspect","capture"))
        if x.stage=="signing-input":
            need(not any((x.bundle,x.pc_applied,x.cloud_applied)),"ops334_unexpected_stage_inputs")
            report,files=signing_stage(old,*base)
        elif x.stage=="apply-input":
            need(x.bundle is not None and not any((x.pc_applied,x.cloud_applied)),"ops334_apply_inputs_required")
            report,files=apply_stage(old,*base,_read(x.bundle))
        else:
            need(all((x.bundle,x.pc_applied,x.cloud_applied)),"ops334_run_inputs_required")
            report,files=run_stage(old,*base,_read(x.bundle),{n:_read(getattr(x,n+"_applied")) for n in NODES})
        if x.out_new:write_staging(x.out_new,report,files)
        sys.stdout.write(boot.canonical(report).decode("ascii"));return 0
    except (OSError,ValueError,TypeError,KeyError,AttributeError) as exc:
        code=str(exc)
        safe=code.startswith(("ops334_","release_sign333_","release333_","release_transition_","enrolled_dual_"))
        sys.stdout.write(boot.canonical({"ok":False,"code":code if safe and code.replace("_","").isalnum() else "ops334_refused",
            "started":False,"preserve_existing_files":True}).decode("ascii"))
        return 1


if __name__=="__main__":raise SystemExit(main())

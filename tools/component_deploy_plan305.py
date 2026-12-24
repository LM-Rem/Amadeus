"""Pure path/port and canonical config staging for the approved s5 cutover.

Does not inspect old state, read credentials/private keys, run SSH, start/stop a
service, create a retirement marker in place, install trust, or confer approval.
No production discovery, generated UUID, zero-hash placeholder or inferred model.
"""
from pathlib import Path,PureWindowsPath,PurePosixPath
from hashlib import sha256
import argparse,json,os,re
from amadeus import web_component_operator_host as op
from amadeus import web_component_legacy_fence283 as fence
from amadeus import web_component_cold_capture as cold
from tools import component_control_boot282 as boot

PORTS={"pc_browser":19443,"cloud_browser":19444,"native_sync":19450,
       "admit_cloud":19451,"admit_pc":19452,"qq_checkpoint":19453,"reserved_semantic_pc":19454}
# The sem port is reserved only; owner grants #308 separately.
def need(x,c):
    if not x:raise ValueError(c)
def shape(d,keys):
    need(type(d) is dict and set(d)==set(keys),"deploy305_shape");return d
def hx(x):
    need(type(x) is str and re.fullmatch("[a-f0-9]{64}",x) and x!="0"*64,"deploy305_reviewed_sha_required");return x
def canonical(d):return boot.canonical(d)
def hashobj(d):return sha256(canonical(d)).hexdigest()
def path(s,pure):
    need(type(s) is str,"deploy305_absolute_path")
    p=pure(s)
    need(p.is_absolute() and str(p)==s and ".." not in p.parts and all(c.isprintable() for c in s)
         and not any(c in s for c in '<>*?"|'),"deploy305_absolute_path");return p
def sep(*ds):
    need(all(p!=q and p not in q.parents and q not in p.parents for i,p in enumerate(ds) for q in ds[i+1:]),"deploy305_path_overlap")
def paths(node,home,pc_user_home,units):
    need(node in ("pc","cloud"),"deploy305_node")
    ispc=node=="pc";pure=PureWindowsPath if ispc else PurePosixPath
    h=path(home,pure)
    ctrl=pure(r"C:\Program Files\Amadeus-Control282" if ispc else "/etc/amadeus-control282")
    proot=pure(r"C:\ProgramData" if ispc else "/var/lib");need(proot in h.parents and h.name.startswith("Amadeus-S5-" if ispc else "amadeus-s5-"),"deploy305_new_home")
    if ispc:
        old=path(pc_user_home,pure)/"AppData"/"Local"/"Amadeus-PC-Production149"/"state"
        need(old.drive==h.drive and units==[],"deploy305_same_volume_pc")
        oldqq=None
    else:
        need(pc_user_home is None and type(units) is list and len(units)==len(set(units)) and fence.UNITS<=set(units)
             and all(isinstance(v,str) and re.fullmatch(r"amadeus-[A-Za-z0-9_-]+\.(service|socket|timer|path)",v) for v in units),"deploy305_units_review")
        old=pure("/var/lib/amadeus-daily79");oldqq=pure("/var/lib/amadeus-qq171")
    sep(h,ctrl,old,*([oldqq] if oldqq else []))
    return pure,h,ctrl,old,oldqq
def layout(d):
    shape(d,("format","node","new_home","pc_user_home","legacy_units","pair","epoch","freeze_decision"))
    need(d["format"]=="amadeus-deploy-layout-305-v1","deploy305_format")
    role=d["node"];pure,h,ctrl,old,oldqq=paths(role,d["new_home"],d["pc_user_home"],d["legacy_units"])
    ids={op._uuid(d[x]) for x in ("pair","epoch","freeze_decision")}
    need(len(ids)==3,"deploy305_separate_decisions")
    slots={"business":{"old":str(old),"retired":str(h/"retired"/(role+"-business"))}}
    if oldqq:slots["qq"]={"old":str(oldqq),"retired":str(h/"retired"/"cloud-qq")}
    r={"format":fence.FMT,"profile":"formal","node":role,"pair":d["pair"],"epoch":d["epoch"],
       "decision":d["freeze_decision"],"fixture_root":None,"slots":slots,"units":d["legacy_units"]}
    if oldqq:r["service_identity"]={"uid":999,"gid":983}
    markers={k:fence.marker_bytes(role,d["pair"],d["epoch"],d["freeze_decision"],k) for k in slots}
    return r,markers
def tls_fragment(t,node,pure):
    shape(t,("node","target","browser_ca","sync","setup","qq","pins","starts_service","trust_installed"))
    need(t["node"]==node and t["starts_service"] is False and t["trust_installed"] is False,"deploy305_tls_not_authority")
    target=shape(t["target"],("browser_cert","browser_key"))
    sync=shape(t["sync"],("ca","cert","key","local_pin","peer_pin"))
    setup=shape(t["setup"],("server_lane","client_lane"))
    other="pc" if node=="cloud" else "cloud"
    server=shape(setup["server_lane"],("ca","cert","key","peer_sha256"));client=shape(setup["client_lane"],("ca","cert","key","peer_sha256"))
    qt="lane" if node=="pc" else "peer_lane"
    need(shape(t["qq"],(qt,))[qt]==(server if node=="pc" else client),"deploy305_qq_signed_lane")
    roles={"browser-pc":("browser-pc",),"browser-cloud":("browser-cloud",),
           "native-sync":("native-cloud-server","native-pc-client"),
           "admit-pc":("admit-pc-server","admit-pc-client"),"admit-cloud":("admit-cloud-server","admit-cloud-client")}
    pins=shape(t["pins"],roles);seen=set()
    for k,rs in roles.items():
        x=shape(pins[k],("ca_pin","leaf_pins"))
        for v in [x["ca_pin"],*shape(x["leaf_pins"],rs).values()]:
            need(hx(v) not in seen,"deploy305_distinct_tls_pin");seen.add(v)
    def leaf(k,r):return pins[k]["leaf_pins"][r]
    own="native-cloud-server" if node=="cloud" else "native-pc-client"
    peer="native-pc-client" if node=="cloud" else "native-cloud-server"
    need(sync["local_pin"]==leaf("native-sync",own) and sync["peer_pin"]==leaf("native-sync",peer)
         and server["peer_sha256"]==leaf("admit-"+node,"admit-"+node+"-client")
         and client["peer_sha256"]==leaf("admit-"+other,"admit-"+other+"-server"),"deploy305_tls_pin_direction")
    paths=[path(x,pure) for x in (*target.values(),t["browser_ca"],*(sync[k] for k in ("ca","cert","key")),
           *(v[k] for v in (server,client) for k in ("ca","cert","key")))]
    need(len(paths)==len(set(paths)),"deploy305_tls_role_path_overlap")
    return target,sync,setup
def render(d):
    required=("format","layout","cold_approval","release","identity","tls","review","pc_model")
    need(type(d) is dict and set(d) in (set(required),set(required)|{"reviewed_capabilities"}),"deploy305_shape")
    need(d["format"]=="amadeus-deploy-review-305-v1","deploy305_format")
    l,markers=layout(d["layout"]);ld=d["layout"];node=l["node"];pc=node=="pc"
    pure,h,ctrl,old,oldqq=paths(node,ld["new_home"],ld["pc_user_home"],ld["legacy_units"])
    need(op._uuid(d["cold_approval"]) not in (l["pair"],l["epoch"],l["decision"]),"deploy305_separate_decisions")
    reld=shape(d["release"],("slot","archive","sha256","bootstrap_sha256"))
    identity=shape(d["identity"],("root_public","root_pin","device_identity","openssl","openssl_sha256"))
    review=shape(d["review"],("retirement_sha256","classification_sha256","selection_sha256"))
    for k,v in review.items():hx(v)
    for x in ("root_pin","openssl_sha256"):hx(identity[x])
    for x in ("root_public","device_identity","openssl"):path(identity[x],pure)
    slot=path(reld["slot"],pure);archive=path(reld["archive"],pure);hx(reld["sha256"]);hx(reld["bootstrap_sha256"])
    if pc:need(ctrl in slot.parents,"deploy305_slot_below_control")
    else:need(pure("/opt") in slot.parents,"deploy305_admin_slot")
    need(slot not in archive.parents and archive!=slot,"deploy305_archive_outside_slot");sep(h,slot)
    target_tls,sync_tls,setup_tls=tls_fragment(d["tls"],node,pure)
    rt=h/"runtime-private";ap=h/"approval";cp=h/"cold-copies"/node
    retired=pure(l["slots"]["business"]["retired"]);oldpaths={k:str(retired/(node+".db"+suffix)) for k,suffix in (("business",""),("sync",".sync.sqlite3"))}
    legacy={"directory":str(retired),**oldpaths,"cold_business":str(cp/(node+".db")),"cold_sync":str(cp/(node+".db.sync.sqlite3")),"freeze":str(ap/"freeze-decision.json")}
    qq=None
    if not pc:
        q=pure(l["slots"]["qq"]["retired"]);qq={"policy":"preserve-held-no-send","files":{k:str(q/v) for k,v in cold.QQ.items()},"cold":{k:str(cp/"qq"/v) for k,v in cold.QQ.items()}}
    model=d["pc_model"];need(pc or model is None,"deploy305_cloud_local_model_forbidden")
    cfg={"format":op.FORMAT,"purpose":"formal-plan","pair":l["pair"],"epoch":l["epoch"],"node":node,"platform":"windows" if pc else "linux",
         "fixture_root":None,"witness_mode":"dual-node-mutual",
         "target":{"state":str(rt/"state"),"floor":str(rt/"native-floor"/"native.floor"),"witness":str(rt/"witness"/"witness.db"),
                   "browser_port":PORTS[node+"_browser"],**target_tls},
         "sync":{"receipt":str(rt/"sync-receipt"/"receipt.db"),"port":PORTS["native_sync"],"poll_seconds":5.0 if pc else None,**sync_tls},
         "legacy":legacy,"qq":qq,"release":{"artifact":str(archive),"sha256":reld["sha256"]},
         "selection":{"policy":"all_eligible","classification_sha256":review["classification_sha256"],"selection_sha256":review["selection_sha256"],"manifest":str(ap/"selection.json")},
         "activation":{"record":str(ctrl/"boot-grant.json"),"cold_backup_manifest":str(ap/"cold-review.json"),
                       "peer_readiness":str(h/"inspection"/"candidate"/"inspection-manifest.json"),"old_writer_proof":str(ap/"old-writer-proof.json")},
         "capabilities":{"llm":{"kind":"pc-local" if model is not None else "disabled","model":model},
                        "speech":{"kind":"disabled","voice":None},"asr":{"kind":"disabled","model":None},"vision":{"kind":"disabled"},
                        "avatar":{"kind":"disabled","path":None,"sha256":None},
                        "memory":{"planner":False,"summary":False,"semantic":False,"token_meter":False}}}
    # The default is deliberately minimal. An operator may explicitly
    # supply the final frozen candidate's reviewed capabilities; this is only
    # structural config validation, NOT any model/provider/feature approval.
    if "reviewed_capabilities" in d:
        need(type(d["reviewed_capabilities"]) is dict,"deploy305_caps_review")
        cfg["capabilities"]=d["reviewed_capabilities"]
    op.parse_config(cfg)
    setup={"format":"amadeus-operator-local-install-282-v1","node":node,
           "root_public":identity["root_public"],"enrollment":str(ctrl/"enrollment.json"),
           "openssl":identity["openssl"],"openssl_sha256":identity["openssl_sha256"],
           "device_identity":identity["device_identity"],"ledger":str(rt/"dual-ledger"/"peer.db"),
           "ledger_floor":str(rt/"dual-floor"/"peer.floor"),"retirement_sha256":review["retirement_sha256"],
           "listen_port":PORTS["admit_"+node],"peer_port":PORTS["admit_"+("cloud" if pc else "pc")],**setup_tls}
    pin={"format":"amadeus-operator-install-282-v1","slot":str(slot),"archive":str(archive),
         "release_sha256":reld["sha256"],"operator_config":str(ctrl/"operator.json"),"config_sha256":hashobj(cfg),
         "installation":str(ctrl/"installation.json"),"installation_sha256":hashobj(setup),"root_pin":identity["root_pin"],"bootstrap_sha256":reld["bootstrap_sha256"]}
    extra={"ports":PORTS,"inspection_floor":str(h/"inspection"/"floor"),
           "cold_root":str(h/"cold-copies"),"exchange":str(h/"capture-exchange"),
           "approval":str(ap),"startup_granted":False}
    if pc:
        extra["qq_retention"]={"path":str(rt/"qq-retention"/"retained.db"),"floor":str(rt/"qq-retention-floor"/"retained.floor"),
                               "lane":d["tls"]["qq"]["lane"],"port":PORTS["qq_checkpoint"]}
    else:
        # Deliberately incomplete; no credential path, provider IP, bearer,
        # owner/app or signed capability inferred from legacy settings.
        extra["qq_live_spec_partial"]={"peer_port":PORTS["qq_checkpoint"],"peer_lane":d["tls"]["qq"]["peer_lane"]}
    return l,markers,cfg,setup,pin,extra
def _read(q):
    p=Path(q);need(p.is_absolute() and p.resolve()==p and p.is_file() and p.stat().st_size<=256*1024,"deploy305_explicit_input")
    from tools.component_identity_workflow295 import protect
    protect(p)
    return boot.json_bytes(p.read_bytes())
def write_new(out,files):
    # Only new explicitly named private planning staging, never fixed install
    # paths or actual retired markers. A failed write leaves an incomplete
    # staging directory, not an installed/active program.
    p=Path(out);need(p.is_absolute() and p.resolve()==p and p.parent.is_dir() and p.name.startswith("amadeus-plan-305-") and not os.path.lexists(p),"deploy305_new_plan_directory")
    from tools.component_identity_workflow295 import protect
    protect(p.parent);p.mkdir(mode=0o700);protect(p)
    for k,v in files.items():
        with os.fdopen(os.open(p/k,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"wb") as fp:fp.write(v);fp.flush();os.fsync(fp.fileno())
    protect(*[p/k for k in files])
def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__);s=p.add_subparsers(dest="action",required=True)
    for k in ("layout","render"):
        q=s.add_parser(k);q.add_argument("--input",required=True);q.add_argument("--out-new",required=True)
    a=p.parse_args(argv)
    try:
        d=_read(a.input);out=layout(d) if a.action=="layout" else render(d)
        l,markers=out[:2];files={"legacy-layout.json":canonical(l),**{"blocker-bytes-"+k+".review-only":v for k,v in markers.items()}}
        if a.action=="render":
            cfg,setup,pin,extra=out[2:];files.update({"operator.json":canonical(cfg),"installation.json":canonical(setup),"trusted-install.reviewed.json":canonical(pin),"local-planning.json":canonical(extra)})
        write_new(a.out_new,files)
        print(json.dumps({"files_sha256":{k:sha256(v).hexdigest() for k,v in files.items()},"startup_granted":False,"installed":False}));return 0
    except (OSError,ValueError,TypeError,KeyError,AttributeError):
        print(json.dumps({"error":"deploy305_plan_refused","startup_granted":False,"installed":False}));return 1
if __name__=="__main__":raise SystemExit(main())


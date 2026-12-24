"""Read-only operational evidence for retiring fixed legacy PC/ECS paths.

Does NOT stop a service, rename/move data, set an ACL, sign, or permit startup.
The signed deployment binds the externally pinned manifest hash; the platform
operator separately attests ACLs, old writer/process/open handles and ingress.
Only the tiny marker is read in the hot guard. Legacy DB content is never read.
"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
from uuid import UUID

FMT = "amadeus-legacy-retirement-paths-283-v1"
QQ = {"inbox":"qq_inbox.sqlite3","dialogue":"qq_dialogue.sqlite3",
      "proactive":"qq_proactive.sqlite3","daily_cloud":"qq_cloud_daily.sqlite3"}
UNITS = {"amadeus-daily79.service","amadeus-daily79-init.service","amadeus-ip-edge.service"}
MAX = 32768


def _need(value, code):
    if not value: raise ValueError("legacy_fence_" + code)


def _uuid(value):
    try: return isinstance(value,str) and str(UUID(value)) == value
    except ValueError: return False


def _json(obj):
    return json.dumps(obj,sort_keys=True,separators=(",",":"),ensure_ascii=True,allow_nan=False).encode("ascii")


def _unique(pairs):
    out=dict(pairs); _need(len(out)==len(pairs),"duplicate_key"); return out


def marker_bytes(node,pair,epoch,decision,slot):
    _need(node in ("pc","cloud") and all(map(_uuid,(pair,epoch,decision))),"identity")
    _need(slot=="business" or (slot=="qq" and node=="cloud"),"slot")
    return _json(dict(format="amadeus-retired-path-marker-283-v1",node=node,pair=pair,epoch=epoch,
                      decision=decision,slot=slot))


def _path(value):
    _need(isinstance(value,(str,Path)) and len(str(value))<=768,"path")
    p=Path(value)
    _need(p.is_absolute() and p!=p.parent and ".." not in p.parts and
          not (os.name=="nt" and (p.drive.startswith("\\\\") or ":" in str(p)[2:])),"path")
    return p


def _plain(p,directory):
    # Reject links/junctions in every component, including parent and leaf.
    for a in (*reversed(p.parents),p):
        st=a.lstat()
        _need(not stat.S_ISLNK(st.st_mode) and not getattr(st,"st_file_attributes",0)&
              getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0x400),"link")
        want_dir = directory or a!=p
        _need((stat.S_ISDIR if want_dir else stat.S_ISREG)(st.st_mode),"path_type")
    _need(st.st_ino>0 and (directory or st.st_nlink==1),"file_identity")
    return st


def _id(st):
    return [st.st_dev,st.st_ino]


def _dbid(st):
    return [st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns]


def _read(p,cap):
    before=_plain(p,False)
    _need(0<before.st_size<=cap,"document_size")
    with p.open("rb") as f:
        _need(_dbid(os.fstat(f.fileno()))==_dbid(before),"changed")
        data=f.read(cap+1)
        _need(len(data)==before.st_size and _dbid(os.fstat(f.fileno()))==_dbid(before),"changed")
    _need(_dbid(_plain(p,False))==_dbid(before),"changed")
    return data


def _names(node,slot):
    if slot=="qq": return QQ
    db=node+".db"
    # PC owner.sqlite3 is part of the original identity; it is NOT a new budget/slot.
    return {"business":db,"sync":db+".sync.sqlite3",**({"owner":"owner.sqlite3"} if node=="pc" else {})}


def _linux_owner(st):
    _need(st.st_uid==0 and st.st_mode & 0o022==0,"root_permissions")


def _service_identity(layout):
    value=layout.get("service_identity")
    required=layout["node"]=="cloud" and layout["profile"]=="formal"
    if value is None:
        _need(not required and "service_identity" not in layout,"service_identity_required")
        return None
    _need(layout["node"]=="cloud" and os.name=="posix" and type(value) is dict and set(value)=={"uid","gid"}
          and all(type(v) is int and 0<v<2**31-1 for v in value.values()),"service_identity")
    return value["uid"],value["gid"]


def _linux_admin_tree(path,layout):
    """Non-root service cannot substitute an ancestor of a permanent blocker.
    /tmp's sticky root is allowed ONLY in explicitly scoped synthetic tests.
    """
    for d in (path,*path.parents):
        st=d.lstat()
        if layout["profile"]=="synthetic" and d==_path(layout["fixture_root"]).parent:
            _need(st.st_uid==0 and st.st_mode&stat.S_ISVTX,"fixture_sticky_parent")
        else:_linux_owner(st)


def _linux_mode(st,uid,gid,mode,code):
    _need((st.st_uid,st.st_gid,stat.S_IMODE(st.st_mode))==(uid,gid,mode),code)


def _linux_retirement_access(layout,old,retired,*,before=False):
    """Original business and QQ stores remain under the SAME service principal.
    The administrator owns all parent/blocker namespaces, not the SQLite files.
    No user can replace a blocker when crossing its root-owned parent. The
    original service may still hold SQLite locks in its separate private roots.
    """
    ident=_service_identity(layout)
    if ident is None:return None
    uid,gid=ident
    _plain(old.parent,True);_plain(retired.parent,True)
    _linux_admin_tree(old.parent,layout);_linux_admin_tree(retired.parent,layout)
    _linux_mode(retired.parent.stat(),0,gid,0o710,"retired_admin_parent_permissions")
    base=old if before else retired
    _linux_mode(_plain(base,True),uid,gid,0o700,"retired_service_directory_permissions")
    if not before:_linux_mode(_plain(old,False),0,gid,0o640,"blocker_admin_permissions")
    return ident


def _logical(layout,profile,node):
    slots=layout["slots"]
    _need(type(slots) is dict and set(slots)==({"business","qq"} if node=="cloud" else {"business"}),"slots")
    pts=[]
    for slot,row in slots.items():
        _need(type(row) is dict and set(row)=={"old","retired"},"slot_layout")
        old,retired=map(_path,(row["old"],row["retired"]))
        pts.extend((old,retired))
        if profile=="formal":
            if node=="pc":
                _need(os.name=="nt" and bool(os.environ.get("USERPROFILE")),"platform")
                expected=Path(os.environ["USERPROFILE"])/"AppData"/"Local"/"Amadeus-PC-Production149"/"state"
            else:
                _need(os.name=="posix" and Path("/proc/sys/kernel").is_dir(),"platform")
                expected=Path("/var/lib")/("amadeus-daily79" if slot=="business" else "amadeus-qq171")
            _need(old==expected,"legacy_root")
        else:
            root=_path(layout["fixture_root"])
            _need(root.parent==Path(tempfile.gettempdir()).resolve() and root.name.startswith("amadeus-283-")
                  and all(root in x.parents for x in (old,retired)),"fixture_root")
    _need(all(x!=y and x not in y.parents and y not in x.parents
              for i,x in enumerate(pts) for y in pts[i+1:]),"layout_overlap")


def _layout(layout):
    keys={"format","profile","node","pair","epoch","decision","fixture_root","slots","units"}
    _need(type(layout) is dict and set(layout) in (keys,keys|{"service_identity"}) and layout["format"]==FMT,"layout")
    profile,node=layout["profile"],layout["node"]
    _need(profile in ("formal","synthetic") and node in ("pc","cloud") and
          all(_uuid(layout[k]) for k in ("pair","epoch","decision")),"identity")
    _need((profile=="synthetic")==(layout["fixture_root"] is not None),"profile")
    _logical(layout,profile,node);_service_identity(layout)
    units=layout["units"]
    _need(type(units) is list and len(units)<=16 and len(set(units))==len(units) and
          all(isinstance(x,str) and re.fullmatch(r"amadeus-[A-Za-z0-9_-]+\.(service|socket|timer|path)",x) for x in units),"units")
    _need(not units if node=="pc" else UNITS<=set(units),"unit_inventory")
    return profile,node


def _masks(layout):
    if layout["node"]!="cloud":return {}
    base=Path("/etc/systemd/system") if layout["profile"]=="formal" else _path(layout["fixture_root"])/"masks"
    _plain(base,True)
    if layout["profile"]=="formal":_linux_owner(base.stat())
    out={}
    for unit in layout["units"]:
        p=base/unit;st=p.lstat()
        _need(stat.S_ISLNK(st.st_mode) and os.readlink(p)=="/dev/null","persistent_mask")
        if layout["profile"]=="formal":_need(st.st_uid==0,"mask_owner")
        out[unit]=_id(st)
    return out


def observe_before(layout):
    """During the approved stopped window, before any same-volume retirement rename."""
    profile,node=_layout(layout);paths={}
    for slot,row in layout["slots"].items():
        old,retired=map(_path,(row["old"],row["retired"]))
        _need(not os.path.lexists(retired),"retired_destination_exists")
        paths[slot]={"retired":_id(_plain(old,True)),"files":{}}
        service=_linux_retirement_access(layout,old,retired,before=True)
        for key,name in _names(node,slot).items():
            p=old/name
            st=_plain(p,False);_need(st.st_size>0,"empty_legacy_file")
            if service is not None:_linux_mode(st,*service,0o600,"retired_service_file_permissions")
            _need(not any(os.path.lexists(str(p)+s) for s in ("-wal","-shm","-journal")),"sqlite_sidecar")
            paths[slot]["files"][key]=_dbid(st)
    return {"format":"amadeus-legacy-before-retirement-283-v1",
            "layout_sha256":sha256(_json(layout)).hexdigest(),"slots":paths}


def observe_layout(layout,*,before):
    """Bounded no-content capture after actual retirement, not proof of owner consent."""
    profile,node=_layout(layout);out={}
    for slot,row in layout["slots"].items():
        old,retired=map(_path,(row["old"],row["retired"]))
        marker=_plain(old,False);base=_plain(retired,True)
        _need(marker.st_dev==base.st_dev,"same_device_retirement_required")
        service=_linux_retirement_access(layout,old,retired)
        wanted=marker_bytes(node,layout["pair"],layout["epoch"],layout["decision"],slot)
        _need(_read(old,2048)==wanted,"marker_contents")
        files={}
        for key,name in _names(node,slot).items():
            p=retired/name
            st=_plain(p,False);_need(st.st_size>0,"empty_legacy_file")
            if service is not None:_linux_mode(st,*service,0o600,"retired_service_file_permissions")
            _need(not any(os.path.lexists(str(p)+s) for s in ("-wal","-shm","-journal")),"sqlite_sidecar")
            files[key]=_dbid(st)
        out[slot]={"block":_id(marker),"old_parent":_id(old.parent.stat()),"retired_parent":_id(retired.parent.stat()),
                   "retired":_id(base),"files":files}
    prior={"format":"amadeus-legacy-before-retirement-283-v1",
           "layout_sha256":sha256(_json(layout)).hexdigest(),
           "slots":{slot:{key:values[key] for key in ("retired","files")} for slot,values in out.items()}}
    _need(_json(before)==_json(prior),"pre_retirement_identity_or_generation_changed")
    return {"layout":layout,"before":prior,"snapshot":out,"masks":_masks(layout)}


def stopped_unit(unit,data):
    _need(type(data) is str and len(data)<=2048,"unit_state")
    parts=[line.split("=",1) for line in data.splitlines() if line]
    _need(all(len(x)==2 for x in parts),"unit_output")
    v=dict(parts)
    _need(len(parts)==len(v) and set(v)<= {"Id","LoadState","ActiveState","SubState","MainPID","ControlPID"}
          and all(v.get(k)==s for k,s in {"Id":unit,"LoadState":"masked","ActiveState":"inactive","SubState":"dead"}.items())
          and all(v.get(k,"0")=="0" for k in ("MainPID","ControlPID")),"unit_not_stopped")
    _need(not unit.endswith(".service") or set(v)>={"MainPID","ControlPID"},"unit_pid_missing")


class LegacyPathFence:
    """A guard, never an admission grant. Fresh OS-open-handle and ACL proof is separate."""
    def __init__(self,raw,pinned):
        self._raw,self._digest=raw,pinned

    @classmethod
    def from_manifest(cls,path,*,expected_sha256,node,pair,epoch,profile="formal"):
        p=_path(path)
        raw=_read(p,MAX)
        _need(type(expected_sha256) is str and sha256(raw).hexdigest()==expected_sha256,"external_digest")
        obj=json.loads(raw,object_pairs_hook=_unique)
        _need(type(obj) is dict and set(obj)=={"layout","before","snapshot","masks"},"manifest")
        layout=obj["layout"]
        _need(_layout(layout)==(profile,node) and (layout["pair"],layout["epoch"])==(pair,epoch),"binding")
        fence=cls(raw,expected_sha256);fence.check();return fence

    def check(self):
        # Do NOT hash legacy DBs on chat/static assets/peer traffic.
        obj=json.loads(self._raw);actual=observe_layout(obj["layout"],before=obj["before"])
        _need(_json(actual)==_json(obj),"retired_state_changed")
        return {"path_fence":True,"manifest_sha256":self._digest,"formal_start_allowed":False}

    def retired_files(self):
        self.check();layout=json.loads(self._raw)["layout"];out={}
        for slot,row in layout["slots"].items():
            out.update({key:Path(row["retired"])/name for key,name in _names(layout["node"],slot).items()})
        return out

    def require_service_identity(self):
        """Runtime (not administrator preparation) under exact enrolled nonroot identity."""
        obj=json.loads(self._raw);ident=_service_identity(obj["layout"])
        if ident is not None:
            _need((os.geteuid(),os.getegid())==ident and os.geteuid()!=0,"service_runtime_identity")
        self.check()

    def check_cold(self):
        out=self.check();layout=json.loads(self._raw)["layout"];checked=False
        if layout["profile"]=="formal" and layout["node"]=="cloud":
            for unit in layout["units"]:
                r=subprocess.run(["/usr/bin/systemctl","show","--no-pager",
                                  "-p","Id,LoadState,ActiveState,SubState,MainPID,ControlPID","--",unit],
                                 env={"PATH":"/usr/bin:/bin","LC_ALL":"C","SYSTEMD_PAGER":"cat"},
                                 capture_output=True,text=True,timeout=8,check=True)
                stopped_unit(unit,r.stdout)
            self.check();checked=True
        return {**out,"cloud_units_sampled":checked,"existing_handles_verified":False,"owner_authorized":False}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--layout",required=True)
    parser.add_argument("--write-new-manifest",required=True)
    phase=parser.add_mutually_exclusive_group(required=True)
    phase.add_argument("--capture-before",action="store_true")
    phase.add_argument("--previous-observation")
    parser.add_argument("--acknowledge-retired-metadata-only",action="store_true",required=True)
    args=parser.parse_args()
    layout=json.loads(_read(_path(args.layout),MAX),object_pairs_hook=_unique)
    captured=(observe_before(layout) if args.capture_before else observe_layout(layout,before=
              json.loads(_read(_path(args.previous_observation),MAX),object_pairs_hook=_unique)))
    raw=_json(captured)
    out=_path(args.write_new_manifest);_plain(out.parent,True)
    old=[_path(x) for row in layout["slots"].values() for x in row.values()]
    _need(not any(out==p or p in out.parents for p in old),"output_not_independent")
    fd=os.open(out,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    with os.fdopen(fd,"wb") as f:f.write(raw);f.flush();os.fsync(f.fileno())
    print(json.dumps({"manifest_sha256":sha256(raw).hexdigest(),"captured_only":True,
                      "owner_authorized":False,"service_started":False}))

if __name__=="__main__":main()
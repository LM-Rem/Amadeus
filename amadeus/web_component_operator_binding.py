"""Read-only release and cold binding for a private operator. No live enrollment.

The externally obtained release SHA is the trust boundary; the file named by
ordinary operator JSON is NOT by itself such an approval. Slots contain only
the reviewed release, never credentials, state, a checkout or extra bytecode.
"""
from contextlib import ExitStack, closing
from hashlib import sha256
import io
import json
import os
from pathlib import Path, PurePosixPath
import re
import sqlite3
import stat
import sys
from threading import RLock
import zipfile

from .web_component_persistent_host import _regular, _directory

HEX=re.compile(r"[0-9a-f]{64}\Z")
MAX_PACKAGE=16*1024*1024
MAX_DB=64*1024*1024
QQ=("inbox","dialogue","proactive","daily_cloud")

def need(ok,code):
    if not ok:raise ValueError(code)

def canonical(x):
    return (json.dumps(x,ensure_ascii=True,sort_keys=True,separators=(",",":"),allow_nan=False)+"\n").encode("ascii")

def digest(x):return sha256(canonical(x)).hexdigest()

def _stat(st):
    return st.st_dev,st.st_ino,st.st_size,st.st_mtime_ns

def _idpath(p):return _stat(_regular(p).stat())

def _read(p,cap):
    p=_regular(p)
    before=_idpath(p);need(0<before[2]<=cap,"operator_artifact_size")
    with p.open("rb") as f:
        need(_stat(os.fstat(f.fileno()))==before,"operator_artifact_changed")
        raw=f.read(cap+1)
        need(_stat(os.fstat(f.fileno()))==before,"operator_artifact_changed")
    need(len(raw)==before[2] and _idpath(p)==before,"operator_artifact_changed")
    return raw,before

def running_origins(slot,*,required=("amadeus.web_component_operator_entry",)):
    """Run only under a trusted external -I -S -B bootstrap adding this slot.
    Reject alternative first-party module origins or import search directories.
    This is installation diagnostics, not a sandbox against a compromised OS.
    """
    slot=_directory(Path(slot))
    need(sys.flags.isolated and sys.flags.no_site and sys.dont_write_bytecode,"operator_isolated_interpreter_required")
    need(not (set(required)-sys.modules.keys()),"operator_entry_not_loaded")
    need(sys.path and Path(sys.path[0])==slot,"operator_slot_first_required")
    for x in sys.path[1:]:
        p=Path(x)
        need(p.is_absolute() and p!=slot and any(p==Path(b) or Path(b) in p.parents for b in {sys.base_prefix,sys.base_exec_prefix})
             and not {"site-packages","dist-packages"}&set(p.parts),"operator_import_search_path")
    for name,m in tuple(sys.modules.items()):
        if m is None or name.partition(".")[0] not in {"amadeus","tools","research"}:continue
        expected=slot.joinpath(*name.split("."))
        loc=getattr(m,"__file__",None)
        if loc is None:need(list(map(Path,getattr(m,"__path__",[])))==[expected],"operator_module_namespace")
        else:
            need(Path(loc) in (expected.with_suffix(".py"),expected/"__init__.py") and Path(loc).resolve()==Path(loc)
                 and getattr(getattr(m,"__spec__",None),"origin",None)==loc,"operator_module_origin")
            if hasattr(m,"__path__"):need(list(map(Path,m.__path__))==[expected],"operator_module_namespace")

class HeldLegacy:
    """Extra per-process exclusion on old SQLite writers. Never a replacement
    for persistent service retirement. No live/cold DB bytes hashed per request.
    Never stops another process; existing uncheckpointed sidecars refuse.
    """
    def __init__(self,config,expected,retired_files):
        self.c=config;self.expected=expected;self.retired=retired_files;self.handles=[];self._stack=None;self._lock=RLock();self._verify=None
    def _pairs(self):
        c=self.c;o=c['legacy'];node=c['node']
        for x in ('business','sync'):
            need(Path(o[x])==self.retired[x],'operator_retired_path_mismatch')
            yield node+'/'+x,Path(o[x]),Path(o['cold_'+x])
        if node=='cloud':
            for k in QQ:
                need(Path(c['qq']['files'][k])==self.retired[k],'operator_retired_path_mismatch')
                yield 'qq/'+k,Path(c['qq']['files'][k]),Path(c['qq']['cold'][k])
    def __enter__(self):
        from .web_component_cold_capture import _reserve
        need(self._stack is None,'operator_fence_reentry')
        try:
            stack=self._stack=ExitStack();seen=set();pairs=list(self._pairs())
            originals=[p for _,p,_ in pairs]
            if self.c['node']=='pc':originals.append(self.retired['owner'])
            self._verify=stack.enter_context(_reserve(originals)) # Dedicated lock subprocess on POSIX, not hash-reader process.
            for name,p,q in pairs:
                for f in (p,q):
                    _regular(f,protected=True);need(not any(os.path.lexists(str(f)+s) for s in ('-wal','-shm','-journal')),'operator_legacy_sidecar')
                    before=_idpath(f);need(before[:2] not in seen and 100<=before[2]<=MAX_DB,'operator_legacy_alias');seen.add(before[:2])
                    h=sha256()
                    with f.open('rb') as stream:
                        need(_stat(os.fstat(stream.fileno()))==before,'operator_legacy_fence_lost')
                        for block in iter(lambda:stream.read(1024*1024),b''):h.update(block)
                    need(h.hexdigest()==self.expected[name] and _idpath(f)==before,'operator_cold_mismatch')
                    self.handles.append((f,before))
            self.check();return self
        except BaseException:
            self.__exit__(None,None,None);raise
    def check(self):
        with self._lock:
            need(self._stack is not None and self._verify is not None and len(self.handles)==(12 if self.c['node']=='cloud' else 4),'operator_legacy_fence_lost')
            self._verify()
            for p,ident in self.handles:
                need(_idpath(p)==ident and not any(os.path.lexists(str(p)+s) for s in ('-wal','-shm','-journal')),'operator_legacy_fence_lost')
    def __exit__(self,*exc):
        with self._lock:
            try:
                if self._stack is not None:self._stack.close()
            finally:self.handles.clear();self._stack=None;self._verify=None

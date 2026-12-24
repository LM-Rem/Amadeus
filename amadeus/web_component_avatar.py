"""Opt-in, source-bound local role pack for s5; no upload/catalogue/download or disk cache."""
from base64 import b64encode
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from secrets import token_urlsafe
from threading import RLock
from time import monotonic
import json,os,re,stat

from .web_amf2_runtime import LocalAccess
from .web_daily_live import _stage_frame
from .web_daily_avatar import ROOT as PIN_ROOT

CONSENT="load-configured-local-role-this-session"
TTL=10
MAX_BYTES=12*1024*1024
FIXTURE=b"AMADEUS-254-EMPTY-SYNTHETIC-ROLE\0"+bytes(160)
_TOKEN=re.compile(r"[A-Za-z0-9_-]{16,128}\Z")


def _scope(owner,access):
    if (type(owner) is not str or not _TOKEN.fullmatch(owner) or type(access) is not LocalAccess
            or access.route!="pc_local" or access.mode!="normal" or access.channel not in ("pc","web")):
        raise ValueError("ordinary_avatar_owner_required")


def _pins():
    doc=json.loads((PIN_ROOT/"pins.json").read_bytes())
    if set(doc)!={"model","runtime"} or tuple(len(doc[k]) for k in ("model","runtime"))!=(30,3):
        raise ValueError("role_pins_unavailable")
    if any(type(v) is not str or not re.fullmatch(r"[0-9a-f]{64}",v) for part in doc.values() for v in part.values()):
        raise ValueError("role_pins_unavailable")
    return doc


def _validate_pinned(raw):
    # Match the existing browser sandbox's exact positional format, before any executable
    # runtime blob is delivered. No filenames/paths from the bundle can become requests.
    if raw[:8]!=b"AMR86V1!" or raw[8:12]!=bytes((33,0,0,0)):raise ValueError("role_pack_format")
    pins=_pins();at=12
    for group in ("model","runtime"):
        for name in sorted(pins[group]):
            if at+4>len(raw):raise ValueError("role_pack_format")
            n=int.from_bytes(raw[at:at+4],"little");at+=4
            if not 1<=n<=2*1024*1024 or at+n>len(raw) or sha256(raw[at:at+n]).hexdigest()!=pins[group][name]:
                raise ValueError("role_pack_digest")
            at+=n
    if at!=len(raw):raise ValueError("role_pack_format")


@dataclass(repr=False)
class _Grant:
    token:str
    expires:float


class ComponentAvatar:
    def __init__(self,path,digest,*,fixture=False,clock=monotonic):
        self.path=Path(path).absolute()
        if (not re.fullmatch(r"[0-9a-f]{64}",digest or "") or type(fixture) is not bool or
                self.path.suffix.lower()!=".av86" or self.path.resolve()!=self.path):
            raise ValueError("fixed_local_role_required")
        self.digest=digest;self.fixture=fixture;self.clock=clock;self._lock=RLock();self._grants={}
    @property
    def etag(self):return '"'+self.digest+'"'
    def _checked(self):
        # Re-read exact bytes against the authority's explicit fixed digest on each admission.
        # Identity/size and exact content digest, not Windows' eventually updated timestamps,
        # decide authority. Identical explicitly approved bytes remain valid after a metadata touch.
        p=self.path
        try:
            if p.resolve()!=p:raise ValueError("role_pack_unavailable")
            before=p.lstat()
            if not stat.S_ISREG(before.st_mode) or before.st_nlink!=1 or not 144<=before.st_size<=MAX_BYTES:
                raise ValueError("role_pack_unavailable")
            with p.open("rb") as f:
                first=os.fstat(f.fileno());raw=f.read(MAX_BYTES+1);last=os.fstat(f.fileno())
            after=p.lstat()
            def stamp(x):return (x.st_dev,x.st_ino,x.st_size)
            if (any(stamp(x)!=stamp(before) for x in (first,last,after)) or
                    len(raw)!=before.st_size or sha256(raw).hexdigest()!=self.digest):
                raise ValueError("role_pack_digest")
            if self.fixture:
                # Test-only mode accepts exactly a copyrighted-content-free empty payload.
                if raw!=FIXTURE:raise ValueError("synthetic_role_required")
            else:_validate_pinned(raw)
            return raw
        except OSError:raise ValueError("role_pack_unavailable") from None
    def sweep(self,owners):
        with self._lock:
            now=self.clock()
            for owner,g in list(self._grants.items()):
                if owner not in owners or now>=g.expires:self._grants.pop(owner,None)
    def revoke(self,owner,token=None):
        with self._lock:
            g=self._grants.get(owner)
            if g and (token is None or token==g.token):self._grants.pop(owner,None)
    def clear(self):
        with self._lock:self._grants.clear()
    def authorize(self,owner,access,consent):
        _scope(owner,access)
        if consent!=CONSENT:raise ValueError("role_confirmation_required")
        with access.guard(),self._lock:
            self.revoke(owner);self._checked()
            token=token_urlsafe(24);self._grants[owner]=_Grant(token,self.clock()+TTL)
            return {"lease":token,"etag":self.etag,"fixture":self.fixture}
    def _get(self,owner,token,access,*,stage=False):
        _scope(owner,access)
        g=self._grants.get(owner)
        if g is None or (not stage and (type(token) is not str or token!=g.token)) or self.clock()>=g.expires:
            raise ValueError("role_lease_unavailable")
        try:return g,self._checked()
        except ValueError:self.revoke(owner);raise
    def check(self,owner,token,access):
        with access.guard(),self._lock:
            g,_=self._get(owner,token,access);g.expires=self.clock()+TTL
            return {"ok":True,"etag":self.etag}
    def pack(self,owner,token,access):
        with access.guard(),self._lock:
            _,raw=self._get(owner,token,access)
            return raw,self.etag
    def stage(self,owner,access):
        with access.guard(),self._lock:
            self._get(owner,None,access,stage=True)
            return _fixture_frame(self.digest) if self.fixture else _stage_frame()


def _fixture_frame(digest):
    """Empty, non-Live2D diagnostic sandbox; the real parent uses exactly its original protocol."""
    expected=json.dumps(digest)
    code=("""
(() => {
 const root=document.body, parentOrigin=new URL(location.href).origin;
 const tell=(state)=>parent.postMessage({type:"avatar86-state",state},parentOrigin);
 const faces=["anger","joy","neutral","sadness","shy","shy2","smile1","smile2","surprise","unhappy"];
 const motions=[...faces,"random1","random2","random3","random4","random5","none"];
 let ready=false,rev=-1;
 const clear=()=>{root.dataset.face="neutral";root.dataset.motion="none";root.dataset.level="0";};
 clear();root.dataset.maxLevel="0";
 addEventListener("message",async e=>{
   if(e.source!==parent||e.origin!==parentOrigin)return;
   if(e.data?.type==="avatar86-pack"&&e.data.buffer instanceof ArrayBuffer&&!ready){
    const digest=[...new Uint8Array(await crypto.subtle.digest("SHA-256",e.data.buffer))].map(x=>x.toString(16).padStart(2,"0")).join("");
    if(digest!=="""+expected+"""){tell("unavailable");return;}
    ready=true;root.dataset.ready="true";tell("ready");return;
   }
   if(!ready||e.data?.type!=="avatar86-control")return;
   const {action,value}=e.data;
   if(action==="clear"||action==="pause"){clear();return;}
   if(action==="face"&&faces.includes(value))root.dataset.face=value;
   if(action==="motion"&&motions.includes(value?.name)&&Number.isSafeInteger(value.revision)&&value.revision>rev){rev=value.revision;root.dataset.motion=value.name;}
   if(action==="level"&&Number.isFinite(value)){const x=Math.max(0,Math.min(1,value));root.dataset.level=String(x);root.dataset.maxLevel=String(Math.max(Number(root.dataset.maxLevel),x));}
 });
 addEventListener("keydown",e=>{if(e.key==="Escape"){clear();tell("escape");}});
 addEventListener("pagehide",clear);
 tell("boot");
})();""").encode()
    tag=b64encode(sha256(code).digest()).decode("ascii")
    policy=("default-src 'none'; sandbox allow-scripts; base-uri 'none'; frame-ancestors 'self'; "
            "form-action 'none'; style-src 'unsafe-inline'; img-src blob: data:; connect-src 'none'; "
            f"script-src 'sha256-{tag}'; worker-src 'none'; object-src 'none'")
    page=b'<!doctype html><meta charset="utf-8"><style>body{background:#122239;color:#fff;text-align:center}</style><body><h2>Empty synthetic stage (not a Live2D rendering)</h2><script>'+code+b"</script></body>"
    return page,policy


def patch_live_js(raw):
    """No legacy cache read-before-auth, no boot without explicit button press."""
    text=raw.decode("utf8")
    def once(old,new):
        nonlocal text
        if text.count(old)!=1:raise ValueError("component_avatar_ui_contract_changed")
        text=text.replace(old,new,1)
    a=text.index("  async function tryAutoLoadServerAvatar() {")
    z=text.index("  function closeStageFrame() {",a)
    text=text[:a]+("""
  let roleLease=null,roleEpoch=0,roleTimer=null;
  function releaseComponentRole(){
    roleEpoch++;clearTimeout(roleTimer);roleTimer=null;
    const lease=roleLease;roleLease=null;
    if(lease&&state.session)apiJson("/api/live/avatar/release",{lease}).catch(()=>{});
    clearAvatarCache();
  }
  function checkComponentRole(){
    clearTimeout(roleTimer);
    const owner=state.session,epoch=roleEpoch,lease=roleLease;
    if(!owner||!lease)return;
    roleTimer=setTimeout(async()=>{
      const controller=new AbortController();const deadline=setTimeout(()=>controller.abort(),1400);
      try{
        if(owner!==state.session||epoch!==roleEpoch||state.privateMode||document.hidden||!navigator.onLine)throw Error("role_scope");
        const turn=state.lastMeta?.media_ephemeral?null:state.turn;
        const result=await apiJson("/api/live/avatar/check",{lease,turn},{signal:controller.signal});
        if(owner!==state.session||epoch!==roleEpoch)return;
        if(result.ok!==true)throw Error("role_scope");
        if(result.pose_current===false){stopPlayback("",true);interruptPerformance();}
        checkComponentRole();
      }catch{if(owner===state.session&&epoch===roleEpoch){closeStageFrame();notify("角色授权已失效，已卸载。");}}
      finally{clearTimeout(deadline);}
    },1400);
  }
  async function tryAutoLoadServerAvatar() {
    if(!state.session||state.privateMode||document.hidden||!navigator.onLine||state.frame)return;
    releaseComponentRole();
    const owner=state.session,epoch=roleEpoch;
    const current=()=>owner===state.session&&epoch===roleEpoch&&!state.privateMode&&!document.hidden&&navigator.onLine;
    const controller=new AbortController();const deadline=setTimeout(()=>controller.abort(),6000);
    try{
      await clearAvatarCache();if(!current())return;
      const g=await apiJson("/api/live/avatar/authorize",{consent:"""+json.dumps(CONSENT)+"""},{signal:controller.signal});
      if(!current()){if(g.lease&&owner===state.session)apiJson("/api/live/avatar/release",{lease:g.lease}).catch(()=>{});return;}
      roleLease=g.lease;
      const r=await fetch("/api/live-avatar-pack",{headers:{"X-Amadeus-Avatar-Lease":roleLease},credentials:"same-origin",cache:"no-store",redirect:"error",signal:controller.signal});
      if(!r.ok||r.headers.get("ETag")!==g.etag||!current())throw Error("role_denied");
      const buf=await r.arrayBuffer();
      if(buf.byteLength<144||buf.byteLength>12*1024*1024||!current())throw Error("role_size");
      const digest=[...new Uint8Array(await crypto.subtle.digest("SHA-256",buf))].map(x=>x.toString(16).padStart(2,"0")).join("");
      if('"'+digest+'"'!==g.etag||!current())throw Error("role_digest");
      openStageFrame(buf,false);checkComponentRole();
    }catch{if(owner===state.session&&epoch===roleEpoch){closeStageFrame();notify("本机角色包未授权或摘要不符，未载入。");}}
    finally{clearTimeout(deadline);}
  }
""")+text[z:]
    once('function closeStageFrame() {','function closeStageFrame() {\n    releaseComponentRole();if(state.frame){stopPlayback("",true);interruptPerformance();}')
    once('} else if (e.data.state === "escape") {','} else if(["selection","unavailable"].includes(e.data.state)){closeStageFrame();notify("角色包未通过校验。");\n    } else if (e.data.state === "escape") {')
    once('    tryAutoLoadServerAvatar();','    clearAvatarCache();')  # enterStage only
    old='await tryAutoLoadServerAvatar(); if (!state.frame) openStageFrame();'
    if text.count(old)!=2:raise ValueError("component_avatar_ui_contract_changed")
    text=text.replace(old,'await tryAutoLoadServerAvatar();')
    once('    await clearAvatarCache();\n    $("a-note").textContent = "已清除浏览器角色缓存，下次载入将重新拉取。";',
         '    closeStageFrame();await clearAvatarCache();\n    $("a-note").textContent = "已关闭角色并清除浏览器缓存；再次授权后重新载入。";')
    once('if (state.privateMode === on) return;','if (state.privateMode === on) return;\n    closeStageFrame();')
    once('window.addEventListener("offline",()=>{clearFile141();stopScreen135();});',
         'window.addEventListener("offline",()=>{clearFile141();stopScreen135();closeStageFrame();});')
    once('if (document.hidden) { clearFile141();stopScreen135();','if (document.hidden) { closeStageFrame();clearFile141();stopScreen135();')
    once('if (present && state.autoFace && state.lastMeta) {','if (present && state.autoFace && state.lastMeta && !state.lastMeta.media_ephemeral) {')
    # Avoid a misleading claim about a persistent browser cache; body is only held in RAM.
    text=text.replace("已启用缓存与口型/表情联动。","已启用本次会话的口型/表情联动。").replace("正在从服务器载入并缓存 Live2D 角色…","正在载入已授权的角色包…")
    return text.encode("utf8")

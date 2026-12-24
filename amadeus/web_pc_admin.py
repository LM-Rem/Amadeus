"""Opt-in PC-independent admin preview. Fresh, unpaired loopback HTTPS; no production state or inference."""
from contextlib import contextmanager
from dataclasses import replace
import argparse
import getpass
import hmac
import os
import stat
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
from uuid import uuid4

from . import web, web_admin, web_admin_routes as routes, web_live_context as ctx, web_live_replication as pc
from .web_admin_persona import apply_instructions
from .web_replica_dialogue import PCDialogue
from .web_memory_agent import MemoryAgentStore

_MODEL = "synthetic:pc-admin"


class _PCView:
    """Bridge real PC objects, not synthetic session/CSRF grants or a separate owner namespace."""
    def __init__(self, server):
        self._pc = server
        self._dialogue = server.dialogue
        self.replica = server.replica
        self.live_policy = SimpleNamespace(persona=ctx.DEFAULT_PERSONA, context_mode="memory")
        self.live_private = self

    @property
    def password(self):
        return self._pc.password

    @property
    def sessions(self):
        return self._pc.sessions

    @property
    def failures(self):
        return self._pc.failures

    def private_present(self):
        # HTTP and commit paths run under the real PC server gate. A private room with no
        # messages is still private. Fail closed if this dialogue was replaced/disabled.
        return (self._pc.dialogue is not self._dialogue
                or any(r.mode != "ordinary" for r in self._dialogue.rooms.values()))


class PCAdminController(routes.AdminController):
    def _load_flow(self):
        # This preview never mounts the cloud-worker planning/generation pipeline on a PC node.
        return {"rev":0,"enabled":False}

    def planner(self, data):
        if data == {"action":"get"}:
            return {"rev":0,"enabled":False,"available":False,"reason":"pc_planner_unconfigured"}
        raise web._Problem(409, "pc_planner_unconfigured")

    def for_dialogue_turn(self, mode, history, prompt):
        if mode == "ordinary":
            return self.context_for(prompt)
        if mode != "private":
            raise ValueError("invalid_mode")
        profile = self.persona_snapshot()
        # Only private RAM history, not the ordinary SQLite store or approved proposals.
        out = ctx.build_private_context(history,prompt,persona_version=profile["personaId"])
        return replace(out,system_prompt=apply_instructions(out.system_prompt,profile["instructions"]),
                       persona_revision=profile["rev"])


class _PCAdminMixin(routes._Mixin):
    def _headers_ok(self):
        if self.path in web_admin.ASSET_PATHS | routes._PATHS:
            # Preserve PC direct-source admission controls that the shared admin header path
            # does not itself check (Via, X-Real-IP, etc.). Never consult forwarding metadata.
            names={"via","forwarded","x-forwarded","x-real-ip","client-ip","x-client-ip","true-client-ip",
                   "cf-connecting-ip","x-original-url","x-rewrite-url","x-original-host"}
            if any(k.lower() in names or k.lower().startswith(("x-forwarded-","proxy-","x-envoy-"))
                   for k in self.headers):
                raise web._Problem(403,"direct_connection_required")
        return super()._headers_ok()

    def _owner(self):
        # Same proof as the PC's existing dialogue mutations, under its own session gate.
        self.server.prune(time.monotonic())
        _, session = self._session()
        fields = self.headers.get_all("X-CSRF-Token", [])
        if (len(fields) != 1 or not web._TOKEN.fullmatch(fields[0])
                or not hmac.compare_digest(session.csrf,fields[0])):
            raise web._Problem(403, "invalid_csrf")
        return session.id

    def _post(self):
        if self.path in {"/api/pc-dialogue/mode","/api/pc-dialogue/clear"}:
            with self.server.gate:
                self._owner()
                self.server.admin_controller.clear()
        return super()._post()


@contextmanager
def mount_pc_admin(server, state_dir):
    """Only mount before serving on a standalone, unpaired PC. Default open_pc never calls this."""
    state=Path(state_dir).absolute()
    if (not isinstance(server, pc._Server) or not isinstance(server.dialogue,PCDialogue)
            or server.node!="pc" or not server.secure_cookie or server.server_address[0]!="127.0.0.1"
            or server.admission.is_lan or server.linked or server.replica.ledger.current.peer is not None
            or server.dialogue.context_hook is not None or getattr(server,"admin_controller",None) is not None
            or server.sessions or not state.is_dir() or state.resolve()!=state
            or os.name=="posix" and (state.stat().st_mode&0o077 or state.stat().st_uid!=os.geteuid())):
        raise ValueError("isolated_pc_admin_required")
    scope=state/".pc-admin-preview-scope"
    expected=("AMADEUS-PC-ADMIN-PREVIEW/1 "+server.replica.store.identity()+"\n").encode("ascii")
    try:
        st=scope.lstat()
        valid=(scope.resolve()==scope and stat.S_ISREG(st.st_mode) and st.st_nlink==1
               and st.st_size==len(expected) and (os.name!="posix" or not st.st_mode&0o077)
               and not getattr(st,"st_file_attributes",0)&getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0)
               and scope.read_bytes()==expected)
    except OSError:
        valid=False
    if not valid:
        raise ValueError("isolated_pc_admin_required")
    controller=PCAdminController(_PCView(server),state)
    original=server.RequestHandlerClass
    class Handler(_PCAdminMixin,original):pass
    server.admin_controller=controller
    server.dialogue.context_hook=controller
    server.RequestHandlerClass=Handler
    try:
        yield controller
    finally:
        server.RequestHandlerClass=original
        server.dialogue.context_hook=None
        controller.clear()
        del server.admin_controller


class _SyntheticPC:
    """Fixture explicitly rejects all other models and never constructs a network backend."""
    allowed=(_MODEL,)
    def models(self):
        return list(self.allowed)

    def reply(self, model, context, prompt, cancel):
        if model!=_MODEL or cancel.is_set():
            raise ValueError("model_offline")
        return "合成テストです。｜这是电脑合成预览。","neutral","none"


@contextmanager
def open_pc_admin_preview(root,password,cert,key,*,port=0,seed=True):
    """Creates NEW private PC/admin subdirectories only. Refuses to adopt an existing PC database."""
    root=Path(root).absolute()
    if root.resolve()!=root or not root.is_dir() or root.is_symlink():
        raise ValueError("isolated_pc_admin_required")
    pcdir,state=root/"pc-admin-synthetic-replica",root/"pc-admin-synthetic-settings"
    if os.path.lexists(pcdir) or os.path.lexists(state):
        raise ValueError("fresh_pc_admin_preview_required")
    pc.init_pc(pcdir)
    state.mkdir(mode=0o700)
    with pc.open_pc(pcdir,password,cert,key,port=port,frontend="shared",ollama_models=(_MODEL,)) as server:
        server.dialogue.backend=_SyntheticPC()
        scope=state/".pc-admin-preview-scope"
        with os.fdopen(os.open(scope,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"w",encoding="ascii",newline="\n") as f:
            f.write("AMADEUS-PC-ADMIN-PREVIEW/1 "+server.replica.store.identity()+"\n")
        with mount_pc_admin(server,state) as ctl:
            if seed:
                aid=str(uuid4()); op=str(uuid4())
                server.replica.state("agenda",{"op_id":aid,"title":"合成电脑研究日程","date":"2034-01-25"})
                text="我喜欢在电脑上整理读书笔记。"
                server.replica.state("_computed_chat",(_MODEL,{"op_id":op,"text":text},"分かった。｜知道了。"))
                MemoryAgentStore.initialize(ctl.proposals_path,server.replica)
                memory=MemoryAgentStore(ctl.proposals_path,server.replica)
                import json
                memory.begin(op,allowed=ctl.permitted).step(json.dumps(
                    {"action":"remember","category":"preference","quote":text},ensure_ascii=False))
            yield server,ctl


def main():
    from .web_live_preview import _make_ca_and_leaf
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--port",type=int,default=8781)
    port=ap.parse_args().port
    password=getpass.getpass("请输入至少 16 位临时电脑预览口令（不回显）：")
    with tempfile.TemporaryDirectory(prefix="amadeus-pc-admin-preview-") as tmp:
        root=Path(tmp).resolve()
        _,cert,key=_make_ca_and_leaf(root)
        with open_pc_admin_preview(root,password,cert,key,port=port) as (server,_):
            print(f"电脑独立后台（本机合成数据，不联云）：先登录 {server.origin}/ ，再访问 {server.origin}/admin",flush=True)
            print("使用临时测试证书与临时库，关闭后清除。本机人格及提议不与云端自动同步。",flush=True)
            try:server.serve_forever()
            except KeyboardInterrupt:pass

if __name__=="__main__":main()

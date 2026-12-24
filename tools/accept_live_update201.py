"""Strict digest, prior UI paths, shared QQ cloud daily budget and synthetic slot acceptance."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

from tools.build_live_update201 import verify
from tools.accept_live_update189 import _PROBE as _PRIOR

_ADMIN=r"""
from amadeus.web_admin_preview import open_admin_preview
from amadeus.web_pc_admin import open_pc_admin_preview
ar=scratch/"admin-fixture"; ar.mkdir(mode=0o700)
with open_admin_preview(ar,pw,cert,key) as (administration,control),serving(administration):
    h=Browser(administration)
    need(h.call("/admin")[0]==401,"admin_requires_session")
    need(b'href="/admin"' not in h.call("/")[1],"admin_hidden_from_normal")
    h.login()
    need(h.call("/admin")[0]==200 and h.call("/admin.js")[0]==200,"admin_assets")
    version=h.api("admin/persona",{"action":"get"})
    psave={"action":"save","expectedRev":version["rev"],"personaId":"kurisu-v5","instructions":"合成表达备注"}
    need(h.call("/api/admin/persona",psave)[0]==403,"admin_stepup")
    need(h.api("admin/unlock",{"password":pw})["unlocked"],"admin_unlocked")
    need(h.api("admin/persona",psave)["rev"]==1,"admin_persona_version")
    need(any("红茶" in hit["quote"] for hit in h.api("admin/memory/rag",{"queries":["红茶"]})["hits"]),"admin_rag_hit")
    need(h.api("admin/memory/proposals",{"action":"list","state":"pending"})["items"],"admin_source_proposal")
    need(not h.api("admin/memory/planner",{"action":"get"})["enabled"],"admin_planner_off")
    need(h.api("admin/memory/planner",{"action":"set","expectedRev":0,"enabled":True})["enabled"],"admin_planner_enabled")
    class FixtureMemoryLocal:
        def catalog(self):
            return {"online":True,"node_name":"fixture201","llm_models":["fixture201"],"memory_plan_ready":True,"memory_plan_models":["fixture201"],"tts_voices":[],"asr_models":[]}
        def run_memory_plan(self,model,prompt,cancel):
            return {"queries":["合成研究回顾"],"remember":{"category":"interest","quote":"合成新兴趣"}}
        def run_llm_motion(self,model,messages,cancel,*,image_b64=None):
            need("这些是当前仍有效的普通日程" in messages[0]["content"],"admin_local_evidence")
            return "そうね。｜知道了。","neutral","none"
    local=FixtureMemoryLocal();administration.live_text._local_pc_executor=local;administration.local_pc_executor=local
    administration.live_settings.update({"llm":{"provider":"pc_local","model":"fixture201"}})
    key0=str(uuid4());t=h.api("current76/new",{"op_id":key0,"text":"这是合成新兴趣","confirm_current_text":True})["turn"]
    for n in range(100):
        state=h.api("current76/show",{"turn":t})
        if state["status"]=="done":break
        time.sleep(.03)
    need(state["status"]=="done","admin_local_plan_reply")
    need(any(i["source"]["op_id"]==key0 for i in h.api("admin/memory/proposals",{"action":"list","state":"pending"})["items"]),"admin_local_plan_pending")
    h.logout()
pcroot=scratch/"pc-admin-fixture";pcroot.mkdir(mode=0o700)
with open_pc_admin_preview(pcroot,pw,cert,key) as (pa,_),serving(pa):
    ab=Browser(pa);need(ab.call("/admin")[0]==401,"pc_admin_auth")
    ab.login();need(ab.call("/admin")[0]==200,"pc_admin_shared_ui")
    need(ab.api("admin/persona",{"action":"get"})["rev"]==0,"pc_admin_node_config")
    need(ab.api("admin/memory/planner",{"action":"get"})["available"] is False,"pc_admin_planner_unconfigured")
    ab.logout()
"""
_ANCHOR="# Explicit v2 candidate separate from the default AMF1 HTTP service, never auto migrated."
if _PRIOR.count(_ANCHOR)!=1:raise RuntimeError("previous_probe_changed")
_PROBE=_PRIOR.replace(_ANCHOR,_ADMIN+"\n"+_ANCHOR,1).replace("qqCloudCurrentOnly=True)))","qqCloudCurrentOnly=True,adminHidden=True,adminLocalPlanner=True,pcAdminShared=True)))")


def accept(path,expected):
    with tempfile.TemporaryDirectory(prefix="amadeus-slot201-") as folder:
        root=Path(folder).resolve();slot=root/"slot";scratch=root/"scratch";scratch.mkdir(mode=0o700)
        verified=verify(path,expected,extract=slot)
        env={k:v for k,v in os.environ.items() if k.upper() in {
            "PATH","PATHEXT","SYSTEMROOT","WINDIR","COMSPEC","PROGRAMFILES","PROGRAMFILES(X86)","NUMBER_OF_PROCESSORS"}}
        env.update({k:str(scratch) for k in ("TMP","TEMP","TMPDIR","HOME","USERPROFILE","LOCALAPPDATA")})
        run=subprocess.run([sys.executable,"-I","-S","-B","-X","utf8","-c",_PROBE,str(slot),str(scratch)],
            cwd=scratch,env=env,capture_output=True,timeout=90,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
        if run.returncode:
            code=run.stderr.decode(errors="replace").splitlines()[-1:] or ["probe_failed"]
            raise RuntimeError("isolated product candidate: "+code[0][:180])
        return {**verified,**json.loads(run.stdout.decode("utf-8").splitlines()[-1])}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("zip");p.add_argument("--sha256",required=True)
    args=p.parse_args();print(json.dumps(accept(args.zip,args.sha256),ensure_ascii=False))
if __name__=="__main__":main()


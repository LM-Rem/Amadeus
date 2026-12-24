"""Local-only synthetic Memory Lab for next-generation component memory.

All databases, certificates and optional browser profile are disposable.
No existing state, provider, real model, remote endpoint or network connector.
"""
from contextlib import contextmanager
from dataclasses import replace
from hashlib import sha256
from http.server import ThreadingHTTPServer
import argparse
import base64
import getpass
import hmac
import json
import os
from pathlib import Path
import secrets
import shutil
import ssl
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Thread
import time
from uuid import uuid4

from amadeus import web, web_lan
from amadeus.web_amf2_runtime import LocalAccess
from amadeus.web_component_evidence_reply import ComponentEvidenceReply
from amadeus.web_component_lifetime import ComponentLifetime
from amadeus.web_memory_component_store import ComponentStore, Ref
from amadeus.web_memory_component_index import ComponentMemoryIndex
from amadeus.web_memory_window import TokenBudget
from research.clients.web_tls_fixture import make_test_pair, _openssl_bin

ROOT=Path(__file__).resolve().parents[2]
MODE="normal"
MODEL="synthetic-memory-lab"
ACK="そうね。｜知道了。"
DAY=86_400_000
LAMP="我的旧观测灯识别码是 ZK-427。"
TASK="下一步：保留合成校准卡片。"
LIKE="我一直喜欢拼图。"
PROMISE="我会整理观测草图。"
ASSETS={"/":(ROOT/"clients/memory_lab225/index.html","text/html; charset=utf-8"),
         "/lab.css":(ROOT/"clients/memory_lab225/lab.css","text/css; charset=utf-8"),
         "/lab.js":(ROOT/"clients/memory_lab225/lab.js","application/javascript; charset=utf-8"),
         "/admin-base.css":(ROOT/"clients/admin_ui/admin.css","text/css; charset=utf-8")}

def uid():return str(uuid4())


class Capture:
    model=MODEL
    def __init__(self):self.ctx=None
    def ready(self):return True
    def generate(self,ctx,prompt,cancel):
        if cancel.is_set():raise ValueError("cancelled")
        self.ctx=ctx
        content=ctx.system_prompt+"\n"+ "\n".join(m["content"] for m in ctx.history_messages if m["role"]=="user")
        markers=[x for x in ("ZK-427","第四格","2031-04-12","拼图","校准卡片") if x in content]
        if markers:
            return "確認した。｜合成演示：找到了预设资料。"
        return "記録がない。｜合成演示：没有找到预设标记。"


def pack(value):
    if isinstance(value,Ref):return {"kind":value.kind,"op":value.operation,"origin":value.origin,"digest":value.digest}
    if isinstance(value,dict):return {k:pack(v) for k,v in value.items()}
    if isinstance(value,(tuple,list)):return [pack(x) for x in value]
    return value


class Lab:
    def __init__(self,root):
        self.root=Path(root)
        self.store=None
        self.reset()
    def close(self):
        if self.store is not None:
            self.runtime.clear()
            self.index.close()
            self.store.close()
            self.store=None
    def reset(self):
        self.close()
        slot=self.root/uid()
        slot.mkdir(0o700)
        self.store=ComponentStore.initialize(slot/"components.db",slot/"floor.db",pair=uid(),node="pc")
        self.backend=Capture()
        self.budget=TokenBudget(MODEL)
        self.offset=0
        self.life=ComponentLifetime(self.store,clock_ms=lambda:time.time_ns()//1_000_000+self.offset*DAY)
        self.index=ComponentMemoryIndex.initialize(slot/"index.db",self.store)
        self.runtime=ComponentEvidenceReply(self.store,self.backend,enabled=True,budget=self.budget,
                                            lifetime=self.life,index=self.index)
        self.cognition=self.runtime.cognition
        self.labels={};self.proposals={};self.grants={}
        self.subject=uid();self.last=None;self.last_user=None;self.last_reply=None
        self.last_recall=None;self.note="已建立独立合成资料；请选择一个场景。"
        lamp=self.plain(LAMP)
        self.labels["lamp"]=lamp[0]
        self.observe("lamp",lamp,approve=True,importance="normal")
        self.labels["raw"]=self.plain("旧云纹扳手放在第四格。")[0]
        self.labels["task"]=self.plain(TASK)[0]
        self.task_pair=self.pair_for(self.labels["task"])
        fav=self.plain(LIKE);self.labels["preference"]=fav[0]
        self.observe("preference",fav)
        transient=self.plain("这次我喜欢蓝色标签。")
        self.labels["temporary"]=transient[0]
        self.observe("temporary",transient)
        promise=self.plain("你愿意帮我整理吗？","わかった。｜"+PROMISE)
        self.labels["promise"]=promise[1]
        self.observe("promise",promise,approve=True,importance="important",proactive=True)
        self.store.append_agenda(self.subject,uid(),"观测窗口日程：2031-04-08",mode=MODE)
        self.store.append_agenda(self.subject,uid(),"观测窗口日程：2031-04-12",mode=MODE)

    def plain(self,text,answer=ACK):
        return self.store.append_turn(uid(),text,answer,context=self.store.freeze([],mode=MODE),mode=MODE)
    def pair_for(self,user):
        _,rows=self.store.recent_turns(mode=MODE,limit=32)
        for u,a in rows:
            if u.ref==user:return (u.ref,a.ref)
        raise ValueError("fixture_turn_unavailable")
    def observe(self,label,pair,*,approve=False,importance="normal",proactive=False):
        rows=self.cognition.after_commit(*pair,stream="pc",allowed=True,auto_enabled=False)
        for item in rows:
            ref=item.get("proposal")
            if isinstance(ref,Ref):
                self.proposals[label]=ref
                if approve:
                    grant=self.cognition.review(ref,decision="approve",allowed=True)
                    self.grants[label]=grant
                    self.life.set_policy(grant,importance=importance,proactive=proactive,allowed=True)
                break

    def trace(self,ctx,prompt,receipt):
        # Parse actual runtime serialization, not a separately constructed approximation.
        layers={k:{"bytes":0,"tokens":0,"lines":0} for k in ("system","work","core","explicit","rag","agenda","recent","current")}
        def add(k,s):
            a=layers[k];a["bytes"]+=len(s.encode("utf8"));a["tokens"]+=self.budget.count(s);a["lines"]+=1
        scope=iter(receipt["groups"])
        for ln in ctx.system_prompt.splitlines(keepends=True):
            try:item=json.loads(ln)
            except (ValueError,TypeError):item={}
            kind=item.get("kind","") if isinstance(item,dict) else ""
            if "工作原话" in kind or "已审核" in kind or "检索到" in kind:
                group=next(scope,"unclassified")
                if group=="raw":add("agenda" if item.get("role")=="agenda" else "rag",ln)
                elif group in ("work","core","explicit"):add(group,ln)
                else:add("system",ln)
            else:add("system",ln)
        for m in ctx.history_messages:add("recent",m["content"])
        add("current",prompt)
        msgs=[{"role":"system","content":ctx.system_prompt},*ctx.history_messages,
              {"role":"user","content":prompt}]
        c=self.store.describe(receipt["answer"],mode=MODE)
        sources=[]
        for ref in c.parents:
            # Authority is the native result's dependencies, not a model-supplied ID.
            if ref==receipt["user"]:continue
            sources.append(pack(ref))
        return {"layers":layers,"messages":msgs,"contextLimit":self.budget.context_limit,
                "reserved":self.budget.output_reserve,"headroom":self.budget.headroom(msgs),
                "inputTokens":self.budget.context_limit-self.budget.output_reserve-self.budget.headroom(msgs),
                "serializedBytes":len(json.dumps(msgs,ensure_ascii=False,separators=(",",":")).encode("utf8")),
                "tokenMode":self.budget.mode,"groups":list(receipt["groups"]),"recent":receipt["recent"],
                "ragScanned":receipt.get("ragScanned",0),"ragPartial":receipt.get("ragPartial",False),
                "sourceRefs":sources,"workingCreated":pack(receipt["workingCreated"])}

    def ask(self,access,prompt,queries=(),**options):
        self.backend.ctx=None
        out=self.runtime.generate(access,op_id=uid(),prompt=prompt,queries=queries,**options)
        self.last_user=out["user"];self.last_reply=out["answer"]
        answer=self.runtime.answer(access,self.last_reply)
        self.last=self.trace(self.backend.ctx,prompt,out)
        self.note="完成真实组件运行时的一轮合成生成；没有调用真实语言模型。"
        self.last_recall=None
        return answer
    def evict(self,access):
        # Explicit isolate of the note followed by real recent-selector pressure.
        # No insertion of invented work summary; the runtime mints it when evicted.
        if self.store.status(self.labels["task"],mode=MODE)!="eligible":raise ValueError("task_withdrawn")
        self.ask(access,"继续当前任务。",recent=[self.task_pair])
        for n in range(6):
            self.plain(("合成干扰段落"+str(n)+"。")*42)
        self.ask(access,"保留必要上下文即可。")
        if not self.last["workingCreated"] and not any("summary" in x for x in self.life.select("",purpose="work",stream="pc",budget=self.budget,available_tokens=400,allowed=True)["groups"]):
            raise ValueError("fixture_work_not_created")
        # Read actual automatic work extract back in the subsequent prompt.
        self.ask(access,"现在回顾工作进度。",recent=[])
        self.note="真实窗口受预算挤压；下一轮引用的是带源的工作分量，不是外部模型重写。"

    def review(self,label,decision):
        if label not in self.proposals:raise ValueError("no_pending_fixture")
        if label in self.grants:raise ValueError("already_reviewed")
        ref=self.proposals[label]
        result=self.cognition.review(ref,decision=decision,allowed=True)
        if decision=="approve":
            self.grants[label]=result
            self.life.set_policy(result,importance="important",proactive=False,allowed=True)
        self.note="合成认知已审核；下一轮才会重新选取证据。"
        self.last_recall=None

    def revoke(self,label):
        if label not in self.grants:raise ValueError("no_approved_fixture")
        self.cognition.revoke_grant(self.grants[label],allowed=True)
        self.note="已撤回审核授权；依赖该授权的派生回答失效，独立用户原话可保留。"
        self.last_recall=None

    def withdraw(self,label):
        if label not in self.labels:raise ValueError("no_fixture_source")
        ref=self.labels[label]
        self.store.withdraw(uid(),ref.kind,ref.operation,mode=MODE)
        self.note="已撤回合成原文；依赖它的回答和工作分量失效，不保留旧提示词。"
        self.last_recall=None

    def recall(self,query,proactive_allowed):
        def one(purpose):
            report=self.life.select(query,purpose=purpose,budget=self.budget,available_tokens=600,
                                    allowed=True,proactive_allowed=proactive_allowed)
            return pack(report)
        self.last_recall={"explicit":one("explicit"),"proactive":one("proactive"),
                          "query":query,"allow":proactive_allowed,"ageDays":self.offset}
        self.note="只测资格，不调模型、不发送消息。"

    def label_state(self,ref):
        state=self.store.status(ref,mode=MODE)
        value={"ref":pack(ref),"state":state}
        if state=="eligible":
            try:value["text"]=self.store.read(ref,mode=MODE)
            except ValueError:pass
        return value

    def state(self):
        stats=self.store.stats(mode=MODE)
        rows=[]
        for name,ref in self.proposals.items():
            p={"label":name,"proposal":pack(ref),"state":self.store.status(ref,mode=MODE)}
            grant=self.grants.get(name)
            if grant is not None:
                p["grant"]=pack(grant);p["grantState"]=self.store.status(grant,mode=MODE)
                if p["grantState"]=="eligible":
                    p["approved"]=pack(self.cognition.project_approved(grant,allowed=True))
            elif p["state"]=="eligible":
                p["pending"]=pack(self.cognition.inspect_proposal(ref,allowed=True))
            rows.append(p)
        _,versions,_=self.store.agenda_versions(self.subject,mode=MODE)
        recent=[]
        _,pairs=self.store.recent_turns(mode=MODE,limit=16)
        for user,assistant in pairs:
            recent.append({"user":user.text,"assistant":assistant.text,"userRef":pack(user.ref),
                           "answerRef":pack(assistant.ref)})
        working=self.life.select("",purpose="work",stream="pc",budget=self.budget,available_tokens=400,
                                 allowed=True,max_groups=4)
        reply=None
        if self.last_reply is not None:
            status=self.store.status(self.last_reply,mode=MODE)
            reply={"state":status,"ref":pack(self.last_reply),"userState":self.store.status(self.last_user,mode=MODE)}
            if status=="eligible" and self.last is not None:
                reply.update(answer=self.store.read(self.last_reply,mode=MODE),trace=self.last)
            else:
                # Do not return a prior cache of text after its source/permission withdrawal.
                self.last=None;self.backend.ctx=None
        return {"stats":stats,"capacity":self.runtime.capacity.status(allowed=True),
                "sources":{k:self.label_state(v) for k,v in self.labels.items()},
                "proposals":rows,"agenda":[{"version":c.agenda[1],"state":c.state,"text":c.text,"ref":pack(c.ref)}
                  for c in reversed(versions)],"recent":recent,"work":pack(working),
                  "recall":self.last_recall,"reply":reply,"ageDays":self.offset,"note":self.note,"synthetic":True}


class Handler(web._Handler):
    def _headers_ok(self):
        super()._headers_ok()
        if self.client_address[0]!="127.0.0.1":raise web._Problem(403,"loopback_only")
        routes=(*ASSETS,"/api/session") if self.command=="GET" else (
            "/api/login","/api/logout","/api/lab/state","/api/lab/action")
        if self.path not in routes:raise web._Problem(404,"not_found")
        if self.command=="POST" and self.headers.get_all("Origin",[])!=[self.server.origin]:
            raise web._Problem(403,"invalid_origin")

    def _get(self):
        if self.path in ASSETS:
            path,kind=ASSETS[self.path]
            if path.resolve(strict=True)!=path or not stat.S_ISREG(path.lstat().st_mode):
                raise web._Problem(404,"not_found")
            self._reply(200,path.read_bytes(),kind);return
        super()._get()

    def _post(self):
        s=self.server
        if self.path in ("/api/login","/api/logout"):
            super()._post()
            if self.path=="/api/logout":
                with s.gate:
                    s.lab.runtime.clear();s.lab.last=None;s.lab.last_recall=None;s.lab.backend.ctx=None
            return
        with s.gate:
            s.prune(time.monotonic());token,session=self._session()
            csrf=self.headers.get_all("X-CSRF-Token",[])
            if len(csrf)!=1 or not hmac.compare_digest(csrf[0],session.csrf):
                raise web._Problem(403,"invalid_csrf")
        data=self._body()
        @contextmanager
        def guard():
            with s.gate:
                s.prune(time.monotonic())
                if s.sessions.get(token) is not session:raise web._Problem(401,"unauthorized")
                yield
        access=LocalAccess("pc",guard)
        try:
            with guard():
                if self.path=="/api/lab/state":
                    if data!={}:raise ValueError("invalid_request")
                else:
                    if type(data) is not dict or "action" not in data:raise ValueError("invalid_request")
                    action=data["action"]
                    lab=s.lab
                    if action=="ask" and set(data)=={"action","prompt","query"}:
                        p,q=data["prompt"],data["query"]
                        if type(p) is not str or not 1<=len(p.strip())<=600 or type(q) is not str or len(q)>64:
                            raise ValueError("invalid_lab_text")
                        lab.ask(access,p.strip(),[q.strip()] if q.strip() else [])
                    elif action=="evict" and set(data)=={"action"}:lab.evict(access)
                    elif action=="reset" and set(data)=={"action"}:lab.reset()
                    elif action=="age" and set(data)=={"action"}:
                        lab.offset=366 if not lab.offset else 0;lab.last_recall=None
                        lab.note="仅实验认知时钟已调整；原始资料未改写。"
                    elif action=="recall" and set(data)=={"action","query","allowed"}:
                        if type(data["allowed"]) is not bool or type(data["query"]) is not str or not 1<=len(data["query"].strip())<=80:
                            raise ValueError("invalid_recall")
                        lab.recall(data["query"].strip(),data["allowed"])
                    elif action in ("approve","reject") and set(data)=={"action","label"}:
                        lab.review(data["label"],action)
                    elif action=="withdraw" and set(data)=={"action","label"}:lab.withdraw(data["label"])
                    elif action=="revoke" and set(data)=={"action","label"}:lab.revoke(data["label"])
                    elif action=="reschedule" and set(data)=={"action"}:
                        lab.store.append_agenda(lab.subject,uid(),"观测窗口日程：2031-04-15",mode=MODE)
                        lab.note="合成日程已修订；旧日期仍可核对，旧派生回答不再有效。";lab.last_recall=None
                    else:raise ValueError("invalid_request")
                response=s.lab.state()
        except (ValueError,KeyError,TypeError) as exc:
            code=exc.args[0] if exc.args and type(exc.args[0]) is str else ""
            raise web._Problem(409,code if web._CODE.fullmatch(code) else "lab_action_failed") from None
        self._json(200,response)


class Server(web_lan._LanServer):
    def serve_forever(self,poll_interval=.1):
        ThreadingHTTPServer.serve_forever(self,poll_interval=poll_interval)
    def prune(self,now):
        before=len(self.sessions);super().prune(now)
        if before!=len(self.sessions):
            self.lab.runtime.clear();self.lab.last=None;self.lab.last_recall=None;self.lab.backend.ctx=None


@contextmanager
def opened(root,password,cert,key,*,port=0):
    tls=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER);tls.minimum_version=ssl.TLSVersion.TLSv1_2
    tls.load_cert_chain(cert,key,password=web_lan._reject_encrypted_key)
    lab=Lab(root)
    try:
        with Server(port,password.encode("utf8"),address="127.0.0.1",tls=tls) as server:
            server.lab=lab;server.RequestHandlerClass=Handler
            yield server
    finally:
        lab.close()


def pin(cert):
    openssl=_openssl_bin()
    pub=subprocess.run([openssl,"x509","-in",str(cert),"-pubkey","-noout"],capture_output=True,timeout=10,check=True).stdout
    der=subprocess.run([openssl,"pkey","-pubin","-outform","DER"],input=pub,capture_output=True,timeout=10,check=True).stdout
    return base64.b64encode(sha256(der).digest()).decode("ascii")


def edge_path():
    if os.name!="nt":return None
    for d in (os.environ.get("ProgramFiles(x86)"),os.environ.get("ProgramFiles"),os.environ.get("LOCALAPPDATA")):
        if d:
            p=Path(d)/"Microsoft/Edge/Application/msedge.exe"
            if p.is_file():return str(p)
    return None


def main():
    parser=argparse.ArgumentParser(description="本机独立记忆实验室：临时合成资料、无真实模型")
    parser.add_argument("--fixture",action="store_true",help="output synthetic local test endpoint JSON; no browser")
    parser.add_argument("--port",type=int,default=0)
    args=parser.parse_args()
    password=secrets.token_urlsafe(24)
    with TemporaryDirectory(prefix="amadeus-memory-lab225-") as tmp:
        root=Path(tmp).resolve()
        tls=root/"tls";tls.mkdir(0o700)
        sc,_=make_test_pair(tls)
        with opened(root,password,sc["cert"],sc["key"],port=args.port) as s:
            fingerprint=pin(sc["cert"])
            if args.fixture:
                print(json.dumps({"url":s.origin,"password":password,"ca":str(sc["ca"]),"spki":fingerprint}),flush=True)
                # The fixture controller owns this exact process and can request
                # graceful shutdown, preserving normal temporary file cleanup.
                Thread(target=lambda:(sys.stdin.readline(),s.shutdown()),daemon=True).start()
                s.serve_forever();return
            print("Amadeus 记忆实验室｜独立合成环境；关闭后删除，不连接真实模型或生产服务。",flush=True)
            print(s.origin,flush=True)
            print("请使用以下临时口令登录；关闭专用 Edge 窗口或按 Ctrl+C 结束：",password,flush=True)
            exe=edge_path()
            process=None
            if exe:
                process=subprocess.Popen([exe,"--user-data-dir="+str(root/"edge-profile"),
                    "--no-first-run","--no-default-browser-check","--disable-background-networking",
                    "--ignore-certificate-errors-spki-list="+fingerprint,s.origin+"/"])
                # This process owns a unique disposable browser profile. Closing
                # that window ends its lab server; unrelated Edge windows are untouched.
                Thread(target=lambda:(process.wait(),s.shutdown()),daemon=True).start()
            else:
                print("使用支持针对本次证书 SPKI 的独立浏览器会话访问；CA 位于临时目录：",sc["ca"],flush=True)
            try:s.serve_forever()
            except KeyboardInterrupt:pass
            finally:
                if process and process.poll() is None:
                    process.terminate()
                    try:process.wait(timeout=8)
                    except subprocess.TimeoutExpired:process.kill();process.wait()


if __name__=="__main__":main()

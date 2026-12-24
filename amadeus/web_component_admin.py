"""Optional owner-only component-memory settings mount for the isolated s5 daily host."""
from contextlib import nullcontext
from pathlib import Path
import hmac
import json
import ssl
import sqlite3
import re
import time
from uuid import NAMESPACE_URL,uuid5

from . import web,web_admin
from .web_admin_persona import PersonaAdmin
from .web_admin_stickers import StickerAdmin
from .web_memory_component_store import Ref
from .web_store import _uuid,_date,_text
from .web_component_lifetime import ComponentLifetime
from .web_component_capacity_gate import ComponentCapacityGate

M="normal"
BASE="/api/admin/"
PATHS={BASE+x for x in ("status","unlock","memory/query","memory/source","memory/agendas","memory/agenda/edit",
                        "memory/agenda/delete","memory/turn/delete","memory/rag","memory/proposals","memory/planner",
                        "persona","stickers")}
ASSETS=web_admin.ASSET_PATHS
TTL=600


def fail(code,status=400):raise web._Problem(status,code)
def keys(d,fields):
    if type(d) is not dict or set(d)!=set(fields):fail("invalid_payload")


def pack_ref(k):
    if type(k) is not str or len(k)>160:fail("invalid_payload")
    try:return Ref(*k.split("|"))
    except (TypeError,ValueError):fail("invalid_payload")

def _query(q):
    if type(q) is not str or len(q)>64 or q and not q.isprintable():fail("invalid_query")
    return q.strip()



class ComponentAdmin:
    def __init__(self,server,state,*,qq_dirs=None,clock=time.monotonic):
        self.server=server;self.store=server.daily.store;self.daily=server.daily
        self.life=ComponentLifetime(self.store);self.cognition=self.life.cognition
        self.index=server.daily.index;self.clock=clock;self.unlocks={}
        self.persona=PersonaAdmin(Path(state)/"component-persona.sqlite3",default_persona="kurisu-v5")
        self.capacity=ComponentCapacityGate(self.store)
        self.stickers=StickerAdmin(*qq_dirs) if qq_dirs is not None else None
        self.review_dir=Path(state)/"component-sticker-reviews"
        self.planner_rev=0;self.planner_enabled=False;self._planner_identity=None
        self.persona_bound=False

    def bind_persona(self):
        runtimes=tuple(self.daily.runs.values())
        if not runtimes or any(not callable(getattr(r,"bind_persona_provider",None)) for r in runtimes):return
        existing=[r.persona_provider for r in runtimes if r.persona_provider is not None]
        if existing:
            first=existing[0]
            if (not isinstance(first,PersonaAdmin) or first.path!=self.persona.path
                    or any(r is not first for r in existing)):raise ValueError("conflicting_persona_provider")
            self.persona=first
        # Validate storage before binding, avoiding a different provider on one model.
        self.persona.snapshot()
        for r in runtimes:r.bind_persona_provider(self.persona)
        self.persona_bound=all(r.persona_provider is self.persona for r in runtimes)

    def permitted(self):
        return not any(v.get("private") for k,v in self.daily.sessions.items() if k in self.server.sessions)

    def persona_current(self):
        return self.persona_bound and all(r.persona_provider is self.persona for r in self.daily.runs.values())

    def clear(self):
        self.unlocks.clear()
        for runtime in self.daily.runs.values():runtime.clear()

    def unlocked(self,token):
        now=self.clock()
        self.unlocks={k:v for k,v in self.unlocks.items() if k in self.server.sessions and v>now}
        return token in self.unlocks

    def revision(self,expect=None):
        self.daily.check()
        r=self.store.stats(mode=M)["revision"]
        if expect is not None and (type(expect) is not int or expect!=r):fail("stale_memory_cursor",409)
        return r

    def _turn(self,origin,op):
        if origin not in ("cloud","pc"):fail("invalid_payload")
        with self.store._tx() as (db,_):
            rows=list(db.execute("""SELECT c.key FROM components c JOIN refs r ON r.key=c.key
                                     WHERE c.origin=? AND c.op=? AND c.kind IN ('user','assistant')
                                     AND c.held=0 AND r.state='eligible'""",(origin,op)))
        items={r.kind:self.store.describe(r,mode=M) for (k,) in rows for r in (pack_ref(k),)}
        if not items:fail("source_unavailable",404)
        u,a=items.get("user"),items.get("assistant")
        ja,zh=(a.text.split("｜",1) if a and "｜" in a.text else ("",a.text if a else "（此答复已失效）"))
        refs=[]
        if a:
            for ref in a.parents:
                if ref.kind=="agenda":
                    v=self.store.describe(ref,mode=M)
                    refs.append({"agenda_id":v.agenda[0],"origin":ref.origin,"op_id":ref.operation})
        return {"origin":origin,"op_id":op,"modified_ms":(u or a).recorded_ms,
                "user_text":u.text if u else "（此原话已撤回）","assistant_ja":ja,"assistant_zh":zh,
                "original_answer":a.text if a else "（不可读取失效答复）","sources":refs,
                "input_refs":[r.wire() for r in a.parents] if a else []}

    def _agendas(self,query=""):
        rev,items=self.daily.agenda();out=[]
        for a in items.values():
            if query and query not in a["title"] and query not in a["date"]:continue
            _,versions,_=self.store.agenda_versions(a["id"],mode=M,limit=64,revision=rev)
            current=next(v for v in versions if v.state=="eligible")
            out.append({**a,"op_id":current.ref.operation,"origin":current.ref.origin,"modified_ms":current.recorded_ms,
                        "origin_recorded":a["original_date"] is not None,"timeline_truncated":len(versions)>=64,
                        "timeline":[{"kind":"created" if v.agenda[1]==1 else "revised","date":json.loads(v.text)["date"],
                                     "title":json.loads(v.text)["title"],"origin":v.ref.origin,"modified_ms":v.recorded_ms}
                                    for v in sorted(versions,key=lambda v:v.agenda[1])],
                        "linked_turns":[]})
        return sorted(out,key=lambda a:a["id"])

    def query(self,d):
        if set(d) not in ({"query"},{"query","cursor"}):fail("invalid_payload")
        q=_query(d["query"])
        # A filtered search is relevance-ranked, not exhaustive; all raw history is browsable by pages.
        with self.store._lock:
            rev=self.revision()
            if q:
                if "cursor" in d:fail("invalid_payload")
                hit=self.index.retrieve([q],mode=M,roles=("user","assistant"),limit=5)
                if hit.revision!=rev:fail("stale_memory_cursor",409)
                selected=list(dict.fromkeys((r.origin,r.operation) for r in hit.refs))
                return {"revision":rev,"agenda":self._agendas(q)[:20],"turns":[self._turn(*t) for t in selected],
                        "next_cursor":None,"partial":True}
            params=[];where=""
            if "cursor" in d:
                cur=d["cursor"];keys(cur,("revision","recorded_ms","written_ms","origin","seq"))
                self.revision(cur["revision"])
                if (cur["origin"] not in ("cloud","pc") or any(type(cur[k]) is not int or cur[k]<0 for k in ("recorded_ms","written_ms","seq"))):
                    fail("invalid_payload")
                where=" AND (c.recorded_ms,c.written_ms,c.origin,c.seq)<(?,?,?,?)"
                params=[cur[k] for k in ("recorded_ms","written_ms","origin","seq")]
            with self.store._tx() as (db,_):
                rows=list(db.execute("""SELECT c.recorded_ms,c.written_ms,c.origin,c.seq,c.op
                    FROM components c JOIN refs r ON r.key=c.key WHERE c.kind='user' AND c.held=0 AND r.state='eligible'"""+where+
                    " ORDER BY c.recorded_ms DESC,c.written_ms DESC,c.origin DESC,c.seq DESC LIMIT 21",params))
            cur=None
            if len(rows)>20:cur=dict(zip(("recorded_ms","written_ms","origin","seq"),tuple(rows[19])[:4]));cur["revision"]=rev
            return {"revision":rev,"agenda":self._agendas()[:20] if "cursor" not in d else [],
                    "turns":[self._turn(r[2],r[4]) for r in rows[:20]],"next_cursor":cur,"partial":bool(cur)}

    def agendas(self,d):
        if set(d) not in (set(),{"cursor"}):fail("invalid_payload")
        with self.store._lock:
            rev=self.revision();after=""
            if "cursor" in d:
                cur=d["cursor"];keys(cur,("revision","after"));self.revision(cur["revision"]);after=_uuid(cur["after"],"invalid_id")
            rows=[a for a in self._agendas() if a["id"]>after]
            return {"revision":rev,"agenda":rows[:12],"next_cursor":{"revision":rev,"after":rows[11]["id"]} if len(rows)>12 else None}

    def _proposal_view(self,state):
        if state not in ("pending","approved","rejected"):fail("invalid_payload")
        self.revision();out=[]
        with self.store._lock:
            stages=list(self.cognition._catalog())
            approved=set(self.cognition.approved_refs(allowed=self.permitted))
            grants={self.cognition._grant(r)[3]:r for kind,r,_,_ in stages if kind=="grant"}
            # Withdrawn/rejected proposals cannot expose their old source text.
            if state=="rejected":return []
            for kind,ref,_,_ in stages:
                if state=="pending" and kind=="proposal" and ref not in grants:
                    v=self.cognition.inspect_proposal(ref,allowed=self.permitted)
                elif state=="approved" and kind=="grant":
                    cand,src,ch,prop=self.cognition._grant(ref)
                    v={"source":src,"category":cand.category,"quote":cand.quote,"role":src.kind}
                else:continue
                src=v["source"]
                out.append({"id":ref.key,"state":state,"category":v["category"],"quote":v["quote"],
                            "role":v["role"],"source":{"origin":src.origin,"op_id":src.operation},
                            "effective":ref in approved})
                if len(out)>=64:break
        return out

    def dispatch(self,path,d,token):
        if type(d) is not dict:fail("invalid_payload")
        if not self.permitted():self.clear();fail("admin_private_active",409)
        name=path[len(BASE):]
        if name=="unlock":
            keys(d,("password",))
            if len(self.server.failures)>=web._LOGIN_LIMIT:fail("rate_limited",429)
            value=d["password"]
            try:ok=type(value) is str and len(value)<=1024 and hmac.compare_digest(value.encode("utf8"),self.server.password)
            except UnicodeError:ok=False
            if not ok:
                self.unlocks.pop(token,None);self.server.failures.append(time.monotonic());fail("invalid_credentials",401)
            self.unlocks[token]=self.clock()+TTL
            return {"unlocked":True,"expiresIn":TTL}
        if name=="status":
            keys(d,());self.revision()
            return {"ready":True,"protocol":"component","personaApplied":self.persona_current()}
        writes=(name in ("memory/agenda/edit","memory/agenda/delete","memory/turn/delete")
                or name in ("persona","memory/planner","memory/proposals","stickers") and d.get("action") not in
                           ("get","list","preview","check"))
        if writes and not self.unlocked(token):fail("admin_locked",403)
        if name=="memory/query":return self.query(d)
        if name=="memory/agendas":return self.agendas(d)
        if name=="memory/source":
            keys(d,("revision","origin","op_id"))
            with self.store._lock:
                rev=self.revision(d["revision"]);return {**self._turn(d["origin"],_uuid(d["op_id"],"invalid_op")),"revision":rev}
        if name in ("memory/agenda/edit","memory/agenda/delete"):
            edit=name.endswith("/edit")
            fields={"revision","id","expected_op","op_id","confirm"}
            keys(d,fields|({"title","date"} if edit else set()))
            if d["confirm"]!=("edit" if edit else "delete"):fail("invalid_confirmation")
            with self.store._lock:
                self.revision(d["revision"]);_,items=self.daily.agenda()
                a=items.get(_uuid(d["id"],"invalid_id"))
                if not a or not any(v["op_id"]==d["expected_op"] and v["current"] for v in a["timeline"]):fail("stale_agenda",409)
                if edit:
                    with self.capacity.commit(allowed=self.permitted,events=1,refs=1,edges=0):
                        return self.daily.edit({k:d[k] for k in ("id","op_id","title","date")})
                self.daily.withdraw(_uuid(d["op_id"],"invalid_op"),d["id"])
                return {"ok":True}
        if name=="memory/turn/delete":
            keys(d,("revision","origin","op_id","confirm","withdraw_op"))
            if d["confirm"]!="delete":fail("invalid_confirmation")
            with self.store._lock:
                self.revision(d["revision"]);self._turn(d["origin"],_uuid(d["op_id"],"invalid_op"))
                op=_uuid(d["withdraw_op"],"invalid_op")
                if self.daily.witness is not None:self.daily.witness.withdraw(self.store,op,"turn",d["op_id"])
                else:self.store.withdraw(op,"turn",d["op_id"],mode=M)
                self.daily.check()
                return {"ok":True}
        if name=="memory/rag":
            keys(d,("queries",))
            queries=d["queries"]
            if type(queries) is not list or not 1<=len(queries)<=3 or not all(_query(q) for q in queries):fail("invalid_query")
            with self.store._lock:
                rev=self.revision()
                hit=self.index.retrieve(queries,mode=M,limit=5,roles=("user","assistant","agenda"))
                if hit.revision!=rev or self.revision()!=rev:fail("stale_memory_cursor",409)
                out=[]
                for r in hit.refs:
                    c=self.store.describe(r,mode=M)
                    text=c.text;entry={"kind":r.kind,"origin":r.origin,"op_id":r.operation,
                                      "source_id":c.agenda[0] if r.kind=="agenda" else r.operation,
                                      "quote":text[:400],"modified_ms":c.recorded_ms,"ref":r.wire(),"truncated":len(text)>400}
                    if r.kind=="agenda":entry["date"]=json.loads(text)["date"]
                    out.append(entry)
                return {"revision":rev,"hits":out,"partial":hit.partial,"cursor":None}
        if name=="memory/proposals":
            if d.get("action")=="list":keys(d,("action","state"));return self._proposal_view(d["state"])
            if d.get("action")=="review":
                keys(d,("action","item_id","decision"));r=pack_ref(d["item_id"])
                if d["decision"]=="approve":
                    with self.capacity.commit(allowed=self.permitted,events=1,refs=1,edges=2):
                        self.cognition.review(r,decision=d["decision"],allowed=self.permitted)
                elif d["decision"]=="reject":
                    if self.daily.witness is None:self.cognition.review(r,decision="reject",allowed=self.permitted)
                    else:
                        self.cognition.inspect_proposal(r,allowed=self.permitted)
                        op=str(uuid5(NAMESPACE_URL,"amadeus-component-admin-reject:"+r.key))
                        self.daily.witness.withdraw(self.store,op,"claim",r.operation)
                        self.daily.check()
                else:fail("invalid_admin_action")
                return {"ok":True}
            if d.get("action")=="revoke":
                keys(d,("action","item_id"));r=pack_ref(d["item_id"])
                if self.daily.witness is None:self.cognition.revoke_grant(r,allowed=self.permitted)
                else:
                    self.cognition._grant(r) # exact valid owner grant, including conflicting grant
                    op=str(uuid5(NAMESPACE_URL,"amadeus-component-admin-revoke:"+r.key))
                    self.daily.witness.withdraw(self.store,op,"claim",r.operation)
                    self.daily.check()
                return {"ok":True}
            fail("invalid_admin_action")
        if name=="memory/planner":
            planner=self.daily.run.planner
            if self._planner_identity is not planner:
                self._planner_identity=planner;self.planner_rev+=1
            self.planner_enabled=bool(planner is not None and getattr(planner,"_enabled",False))
            if d.get("action")=="get":
                keys(d,("action",));return {"available":planner is not None,"enabled":self.planner_enabled,"rev":self.planner_rev,"ready":planner is not None}
            if d.get("action")!="set":fail("invalid_admin_action")
            keys(d,("action","expectedRev","enabled"))
            if planner is None or type(d["enabled"]) is not bool:fail("admin_disabled",409)
            if type(d["expectedRev"]) is not int or d["expectedRev"]!=self.planner_rev:fail("stale_revision",409)
            self.daily.clear()
            planner.configure(d["enabled"]);self.planner_rev+=1;self.planner_enabled=d["enabled"]
            return {"available":True,"ready":True,"enabled":self.planner_enabled,"rev":self.planner_rev}
        if name=="persona":
            action=d.get("action")
            if action=="get":
                keys(d,("action",));return {**self.persona.get(),"applied":self.persona_current()}
            if not self.persona_current():fail("admin_disabled",409)
            if action=="save":
                keys(d,("action","expectedRev","personaId","instructions"))
                result=self.persona.save(d["expectedRev"],d["personaId"],d["instructions"])
                self.daily.clear();return {**result,"applied":self.persona_current()}
            if action=="rollback":
                keys(d,("action","expectedRev","targetRev"))
                result=self.persona.rollback(d["expectedRev"],d["targetRev"])
                self.daily.clear();return {**result,"applied":self.persona_current()}
            fail("invalid_admin_action")
        if name=="stickers":
            if self.stickers is None:fail("sticker_catalog_not_configured",409)
            from . import qq_sticker_review
            if d.get("action") in ("prepare","check"):
                if d["action"]=="prepare":
                    keys(d,("action","revision"));self.review_dir.mkdir(mode=0o700,exist_ok=True)
                    return qq_sticker_review.prepare(self.stickers.state,self.stickers.creds,self.review_dir,d["revision"])
                keys(d,("action","revision","sha256"))
                if not self.review_dir.is_dir():fail("sticker_review_unavailable",409)
                return qq_sticker_review.check(self.stickers.state,self.stickers.creds,self.review_dir,d["revision"],d["sha256"])
            return self.stickers.handle(d)
        fail("not_found",404)


def _asset(path):
    mime,raw=web_admin.asset(path)
    if path=="/admin.js":
        s=raw.decode("utf8")
        s=s.replace('query.maxLength=128','query.maxLength=64')
        s=s.replace('invalid_csrf:"登录会话已改变。"', 'invalid_csrf:"登录会话已改变。",invalid_origin_or_csrf:"登录或同源会话已改变。"')
        s=s.replace('e.code==="invalid_csrf"','e.code==="invalid_csrf"||e.code==="invalid_origin_or_csrf"')
        s=s.replace('"invalid_csrf","forbidden"','"invalid_csrf","invalid_origin_or_csrf","forbidden"')
        s=s.replace('p("来源版本："+d.op_id,"sub"),','p("来源版本："+d.op_id,"sub"),p(d.input_refs?.length?"真实输入分量："+d.input_refs.map(v=>v.join(" · ")).join("；"):"无其他直接历史分量。","sub"),')
        s=s.replace('p("当前版本 "+x.rev+"。可调整人格和说话风格；固定权限、隐私与双语约束不可通过备注撤销。","sub")',
                    'p("当前版本 "+x.rev+"。"+(x.applied?"已绑定全部本机运行时。":"当前未绑定真实运行时，不允许保存。")+"固定权限、隐私与双语约束不可通过备注撤销。","sub")')
        s=s.replace("日程可改期或删除；AMF1 不支持安全撤回整段对话，因此不提供聊天删除按钮。","日程可改期或删除；原始普通对话可撤回，依赖旧回答会失效。")
        s=s.replace("return add(n,inspect,out);","const del=button('撤回整段普通对话',async()=>{if(!confirm('相关派生回答也将失效，确定撤回？'))return;await admin('memory/turn/delete',{revision,origin:t.origin,op_id:t.op_id,withdraw_op:crypto.randomUUID(),confirm:'delete'});await show('memory');},'danger');return add(n,inspect,del,out);")
        s=s.replace("只将经核对的日程依据加入 AMF1 持久生成。历史原话仍只能人工核对。","有据原话可通过分量来源依赖参与本机持久生成。")
        s=s.replace("list.append(n);}","if(i.state==='approved') n.append(p(i.effective?'当前有效':'同义重复或冲突，暂不进入提示','sub'),button('撤回授权',async()=>{if(!confirm('撤回该认知授权及后续依赖？'))return;await admin('memory/proposals',{action:'revoke',item_id:i.id});await proposals();},'danger'));list.append(n);}",1)
        s=s.replace('for(const h of r.hits)hits.append(card(el("span",','for(const h of r.hits){const item=card(el("span",')
        old='p((h.date?h.date+" · ":"")+"来源："+h.source_id+" · "+h.op_id,"sub")));'
        new='p((h.date?h.date+" · ":"")+"来源："+h.source_id+" · "+h.op_id,"sub"));if(h.kind!=="agenda")item.append(button("核对完整原文",async()=>{const d=await admin("memory/source",{revision:r.revision,origin:h.origin,op_id:h.op_id});item.append(p("你："+d.user_text,"pre"),p("Amadeus："+d.original_answer,"pre"));}));hits.append(item);}'
        s=s.replace(old,new)
        raw=s.encode("utf8")
    return mime,raw


def mount(server,state,*,qq_dirs=None,clock=time.monotonic):
    """Explicit opt-in mounting, no default /admin public route or ordinary UI link."""
    base=server.RequestHandlerClass
    state=Path(state).absolute()
    if (not getattr(server,"secure_cookie",False) or server.server_address[0]!="127.0.0.1"
        or not state.is_dir() or state.resolve()!=state or getattr(server,"component_admin",None) is not None):
        raise ValueError("authenticated_component_admin_required")
    with server.gate:
        ctl=ComponentAdmin(server,state,qq_dirs=qq_dirs,clock=clock)
        ctl.bind_persona()
    class Handler(base):
        def _headers_ok(self):
            if self.path not in PATHS|ASSETS:return super()._headers_ok()
            web._Handler._headers_ok(self)
            if (self.client_address[0]!="127.0.0.1" or self.server.server_address[0]!="127.0.0.1"
                    or not isinstance(self.connection,ssl.SSLSocket) or any(h.lower()=="forwarded" or h.lower().startswith("x-forwarded-") for h in self.headers)):
                fail("not_found",404)
            if self.path in PATHS and self.command!="POST" or self.path in ASSETS and self.command!="GET":fail("method_not_allowed",405)
            if self.command=="POST" and self.headers.get_all("Origin",[])!=[self.server.origin]:fail("invalid_origin",403)
        def _get(self):
            if self.path not in ASSETS:return super()._get()
            with self.server.gate:
                self._session_data()
                if not ctl.permitted():ctl.clear();fail("admin_private_active",409)
                try:mime,raw=_asset(self.path)
                except web_admin.AdminError as e:fail(e.code,e.status)
                return self._reply(200,raw,mime)
        def _post(self):
            if self.path not in PATHS:
                if self.path in ("/api/logout","/api/revoke","/api/live/private/mode"):
                    with server.gate:self._owner()
                    out=super()._post()
                    with server.gate:ctl.clear()
                    return out
                return super()._post()
            with server.gate:
                token,_=self._owner()
                if not ctl.permitted():ctl.clear();fail("admin_private_active",409)
            data=self._body(limit=3*1024*1024 if self.path==BASE+"stickers" else 32768)
            with server.gate:
                token,_=self._owner()
                # Raw memory results, mutations and native source proof use one
                # store lock through the reply. Persona/planner clear a runtime:
                # don't invert their runtime->store lock order.
                locked=self.path.startswith(BASE+"memory/") and self.path!=BASE+"memory/planner"
                with ctl.store._lock if locked else nullcontext():
                    try:
                        ctl.daily.check()
                        out=ctl.dispatch(self.path,data,token)
                        ctl.daily.check()
                    except web._Problem:raise
                    except (OSError,sqlite3.Error):fail("admin_storage_unavailable",409)
                    except (ValueError,KeyError,TypeError,OverflowError) as e:
                        code=str(e)
                        if not re.fullmatch(r"[a-z0-9_]{1,80}",code):code="admin_operation_refused"
                        fail(code,409 if any(k in code for k in ("stale","conflict","unavailable","reserved","capacity","revision")) else 400)
                    self._json(200,out)
    with server.gate:
        server.component_admin=ctl
        server.RequestHandlerClass=Handler
    return ctl

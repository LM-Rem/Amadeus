"use strict";
(() => {
const by = id => document.getElementById(id), panel=by("content"), notice=by("notice"), status=by("status");
const el=(tag,text="",cl="")=>{const n=document.createElement(tag);if(text!==null)n.textContent=String(text);if(cl)n.className=cl;return n;};
const add=(p,...children)=>{p.append(...children);return p;};
const p=(t,c="")=>el("p",t,c), head=t=>el("h2",t), row=(...c)=>add(el("div","","row"),...c), card=(...c)=>add(el("article","","card"),...c);
const field=(name,node)=>add(el("label",name,"block"),node);
function input(type="text",value=""){const n=el("input");n.type=type;n.value=value;return n;}
function area(value="",rows=4){const n=el("textarea");n.rows=rows;n.value=value;return n;}
function choose(items,value){const n=el("select");for(const x of items){const o=el("option",x);o.value=x;n.append(o);}n.value=value;return n;}
function button(label,fn,cls=""){const n=el("button",label,cls);n.type="button";n.addEventListener("click",()=>run(fn));return n;}
function detail(title,...children){return add(el("details"),el("summary",title),...children);}
const stamp=v=>Number.isFinite(v)&&v>0?new Date(v).toLocaleString("zh-CN"):"时间未记录";
const place=x=>x==="cloud"?"云端":x==="pc"?"电脑":"未标注";
const none=(n,t)=>n.append(p(t,"sub"));
const notify=t=>{notice.textContent=t;};
const todayState={session:null,tab:"overview",epoch:0,busy:false,unlockUntil:0};
const S=todayState;
const meta={
 overview:["概览","工作台概览","浏览普通记忆，调整人格与扩展设置。","WORKSPACE / 01"],
 memory:["普通记忆","普通记忆","沿记录回到原话，核对日程如何变化。","MEMORY / 02"],
 rag:["检索与提议","检索与提议","从可见记录查找证据，逐条决定哪些提议值得保留。","RETRIEVAL / 03"],
 persona:["人格与提示词","人格与提示词","配置角色的表达方式，查看提示词与版本历史。","PERSONA / 04"],
 tools:["工具注册表","工具注册表","查看工具边界，管理本机模型的记忆规划行为。","CAPABILITIES / 05"],
 stickers:["表情包","表情包","管理私人图片、动作映射与发布前审阅。","MEDIA LIBRARY / 06"]
};
const mobile=window.matchMedia("(max-width:760px)");
function menu(open,restore=false){
 const narrow=mobile.matches,active=narrow&&open,rail=by("sidebar"),shell=by("workspace");
 if(!active&&rail.contains(document.activeElement)&&narrow)by("menuToggle").focus();
 document.body.classList.toggle("menu-open",active);shell.inert=active;rail.inert=narrow&&!active;
 by("scrim").hidden=!active;by("menuToggle").setAttribute("aria-expanded",String(active));
 if(active){rail.setAttribute("role","dialog");rail.setAttribute("aria-modal","true");requestAnimationFrame(()=>{if(document.body.classList.contains("menu-open"))(rail.querySelector(".tab.active")||by("menuClose")).focus();});}
 else{rail.removeAttribute("role");rail.removeAttribute("aria-modal");if(restore&&narrow)by("menuToggle").focus();}
}
by("menuToggle").onclick=()=>menu(true);by("menuClose").onclick=()=>menu(false,true);by("scrim").onclick=()=>menu(false,true);
mobile.addEventListener("change",()=>menu(false));menu(false);
document.addEventListener("keydown",e=>{
 if(!document.body.classList.contains("menu-open"))return;
 if(e.key==="Escape"){e.preventDefault();menu(false,true);return;}if(e.key!=="Tab")return;
 const a=Array.from(by("sidebar").querySelectorAll("a[href],button:not(:disabled)")).filter(n=>n.offsetWidth);
 if(e.shiftKey&&document.activeElement===a[0]){e.preventDefault();a.at(-1).focus();}
 else if(!e.shiftKey&&document.activeElement===a.at(-1)){e.preventDefault();a[0].focus();}
});
function accessBox(open,focus=false){
 const shown=Boolean(open);by("accessBox").hidden=!shown;by("accessToggle").setAttribute("aria-expanded",String(shown));
 if(shown&&focus){const target=by("pw").disabled?by("accessToggle"):by("pw");target.focus();}
 else if(!shown&&by("accessBox").contains(document.activeElement)){by("accessToggle").focus();}
}
by("accessToggle").onclick=()=>accessBox(by("accessBox").hidden,true);
function decorate(tab){
 const [crumb,title,description,index]=meta[tab];by("crumbTitle").textContent=crumb;by("viewTitle").textContent=title;
 by("viewDesc").textContent=description;by("pageIndex").textContent=index;document.title=title+" · Amadeus";
 panel.classList.toggle("landing",tab==="overview"&&Boolean(S.session));
}
function overview(){
 panel.replaceChildren(by("overviewTemplate").content.cloneNode(true));accessText();
 for(const b of panel.querySelectorAll("[data-open]"))b.onclick=()=>run(()=>navigate(b.dataset.open));
}
async function navigate(tab){
 menu(false);await show(tab);by("viewTitle").focus({preventScroll:true});window.scrollTo(0,0);
}

const codes={admin_private_active:"已进入私密模式，管理内容已清空。结束私密会话后可重新连接。",invalid_credentials:"口令不正确，写入仍然锁定。",rate_limited:"验证次数过多，请稍后再试。",sticker_catalog_not_configured:"这个预览未连接私人表情目录；未读取或修改现用素材。",invalid_payload:"输入格式不对。",invalid_query:"查询过长或格式无效。",admin_locked:"本次操作需要写入权限，请先在上方输入日用口令解锁。",private_mode:"私密模式中，管理台已清屏。结束私密会话后可重新连接。",admin_disabled:"此服务尚未开放管理台。",source_unavailable:"原始来源已撤回或不可见。",stale_memory_cursor:"记忆已变化，请重新查询，避免覆盖其他端的修改。",stale_memory_receipt:"检索收据已过期，请从头重查。",stale_agenda:"这条日程已变化或删除，请重新查询。",invalid_csrf:"登录会话已改变。",unauthorized:"请先在日用页登录，再回到这里。",forbidden:"当前会话无权访问。",stale_revision:"版本已变化，请刷新后再操作。",invalid_confirmation:"确认信息无效，请重新操作。"};
function redact(msg){
  S.epoch++;S.session=null;S.busy=false;S.unlockUntil=0;
  by("pw").value="";by("pw").disabled=true;by("unlock").querySelector("button").disabled=true;
  menu(false);accessBox(false);panel.classList.remove("landing");by("sessionChip").classList.remove("valid");by("sessionLabel").textContent="未验证";by("accessLabel").textContent="写入解锁";
  panel.replaceChildren(head("管理内容已隐藏"),p("请从独立地址进入；普通界面不提供后台链接。"),
    button("重新核对会话",connect));status.textContent=msg;notify("");
}
function explain(e){if(e.name==="Superseded")return;
  if(e.code==="admin_locked"){S.unlockUntil=0;accessText();notify(codes.admin_locked);accessBox(true,true);return;}
  const msg=codes[e.code] || e.message || "未能完成，请刷新后再试。";
  if(e.code==="admin_private_active"||e.code==="private_mode"||e.code==="unauthorized"||e.code==="invalid_csrf"||e.code==="forbidden"){redact(msg);return;}
  notify(msg);
}
async function run(fn){if(S.busy)return;const e=S.epoch;S.busy=true;try{await fn();}catch(x){explain(x);}finally{if(S.epoch===e)S.busy=false;}}
const stale=()=>Object.assign(new Error("视图已更换"),{name:"Superseded"});
async function req(path,body,headers={}){
  const epoch=S.epoch;
  const o={method:body===undefined?"GET":"POST",credentials:"same-origin",cache:"no-store",referrerPolicy:"no-referrer",headers:{...headers},redirect:"error"};
  if(body!==undefined){if(!S.session?.csrf)throw Object.assign(new Error(),{code:"unauthorized"});o.headers["Content-Type"]="application/json";o.headers["X-CSRF-Token"]=S.session.csrf;o.body=JSON.stringify(body);}
  const r=await fetch(path,o);if(epoch!==S.epoch||document.hidden)throw stale();
  const j=await r.json().catch(()=>({}));if(epoch!==S.epoch||document.hidden)throw stale();
  if(!r.ok){const code=j.error||j.code||(r.status===401?"unauthorized":r.status===403?"forbidden":"");throw Object.assign(new Error(codes[code]||"操作未完成（"+r.status+(code?" · "+code:"")+"）。"),{code});}
  return j;
}
const admin=(name,b)=>req("/api/admin/"+name,b);
function accessText(){if(!S.session)return;const mins=Math.max(0,Math.ceil((S.unlockUntil-Date.now())/60000));by("sessionChip").classList.add("valid");by("sessionLabel").textContent="会话已验证";by("accessLabel").textContent=mins?"写入已解锁":"写入解锁";const ov=by("overviewAccess");if(ov)ov.textContent=mins?"已授权写入":"只读浏览";status.textContent=mins?"已登录 · 写入解锁中，约 "+mins+" 分钟后到期。":"已登录 · 当前可浏览，修改前需再次验证口令。";}
async function connect(){
 try{const ss=await req("/api/session");if(typeof ss.csrf!=="string"||!ss.csrf)throw Object.assign(new Error(),{code:"unauthorized"});
   S.session={csrf:ss.csrf};await admin("status",{});by("pw").disabled=false;by("unlock").querySelector("button").disabled=false;
   accessText();await show(S.tab);
 }catch(e){if(e.name!=="Superseded")redact(codes[e.code]||"管理台暂不可用。请在日用页正常登录，再重新核对。");}
}
by("unlock").addEventListener("submit",e=>{e.preventDefault();const pass=by("pw").value;by("pw").value="";if(!pass)return;
 run(async()=>{const r=await admin("unlock",{password:pass});if(!r.unlocked)throw Error("未能解锁。");S.unlockUntil=Date.now()+Math.min(600,Number(r.expiresIn)||0)*1000;accessText();accessBox(false);notify("写入已解锁；请重新点击需要执行的操作。");});});
async function show(tab){if(!Object.hasOwn(meta,tab))return;S.tab=tab;decorate(tab);document.querySelectorAll(".tab").forEach(b=>{b.classList.toggle("active",b.dataset.view===tab);b.setAttribute("aria-pressed",String(b.dataset.view===tab));});
 if(!S.session)return;panel.replaceChildren();notify("");
 if(tab==="overview")overview();else if(tab==="memory")await memory();else if(tab==="rag")await rag();else if(tab==="persona"||tab==="tools")await persona(tab==="tools");else if(tab==="stickers")await stickers();
}
document.querySelectorAll(".tab").forEach(b=>b.addEventListener("click",()=>run(()=>navigate(b.dataset.view))));
async function memory(){
 const query=input();query.maxLength=128;query.className="grow";query.setAttribute("aria-label","搜索普通来源");query.placeholder="标题、日期或对话关键词";
 const box=el("div"),actions=el("div","","acts"),all=detail("逐页浏览全部日程（不按关键词过滤）");
 const qform=el("form","","row");const go=el("button","搜索","primary");add(qform,query,go);
 add(panel,head("来源查询"),p("按来源查看普通对话和日程。日程可改期或删除；AMF1 不支持安全撤回整段对话，因此不提供聊天删除按钮。","sub"),qform,all,box,actions);
 let needle="",next=null,rev=null;
 async function load(more){if(!more){needle=query.value.trim();next=null;}else if(!next)return;
  const r=await admin("memory/query",more?{query:needle,cursor:next}:{query:needle});rev=r.revision;next=r.next_cursor;
  if(!more){box.replaceChildren(el("h3","日程与修订","stack"));if(!r.agenda.length)none(box,"没有匹配的当前日程。");
   else{for(const a of r.agenda)box.append(agendaCard(a,rev,()=>load(false)));if(r.agenda.length>=20)none(box,"此处显示前 20 条日程，可用标题或日期缩小范围。");}
   box.append(el("h3","原始对话","stack"));if(!r.turns.length&&!next)none(box,"没有匹配的普通对话。");}
  for(const t of r.turns)box.append(sourceCard(t,rev));
  actions.replaceChildren();if(next)actions.append(button("继续查更早对话",()=>load(true)));
 }
 const entries=el("div"),moreBtn=el("div");let pageCursor=null;
 async function allPage(more){const d=await admin("memory/agendas",more?{cursor:pageCursor}:{});if(!more)entries.replaceChildren();
  for(const item of d.agenda)entries.append(agendaCard(item,d.revision,async()=>{await allPage(false);await load(false);}));
  if(!more&&!d.agenda.length)none(entries,"没有有效日程。");
  pageCursor=d.next_cursor;moreBtn.replaceChildren();if(pageCursor)moreBtn.append(button("下一页日程",()=>allPage(true)));}
 add(all,button("从第一页开始",()=>allPage(false)),entries,moreBtn);
 qform.addEventListener("submit",e=>{e.preventDefault();run(()=>load(false));});await load(false);
}
function sourceCard(t,revision){
 const out=el("div");const n=card(el("span",place(t.origin)+" · "+stamp(t.modified_ms),"badge"),p("你："+t.user_text),p("Amadeus："+t.assistant_zh));
 const inspect=button("核对完整原文",async()=>{const d=await admin("memory/source",{origin:t.origin,op_id:t.op_id,revision});
  out.replaceChildren(el("h4","核对原始对话"),p("你："+d.user_text,"pre"),p("Amadeus："+d.original_answer,"pre"),
  p("来源版本："+d.op_id,"sub"),p(d.sources.length?"当轮明确引用的日程："+d.sources.map(v=>v.agenda_id+" · "+place(v.origin)+" · "+v.op_id).join("；"):"未记录当轮显式引用的日程；不能据此推断因果。","sub"));});
 return add(n,inspect,out);
}
function agendaCard(a,revision,reload){
 const n=card(el("h4",a.title),p("当前 "+a.current_date+" · 原定 "+(a.origin_recorded?a.original_date:"未记录"),"badge"));
 const hist=detail("修订时间线");
 for(const v of a.timeline||[])hist.append(p((v.kind==="created"?"建立":"修订")+" · "+v.date+" · "+v.title+" · "+place(v.origin)+" · "+stamp(v.modified_ms),"sub"));
 if(a.timeline_truncated)none(hist,"修订较多，仅显示摘要与原始记录。");n.append(hist);
 if(a.linked_turns?.length){const linked=detail("核对引用过本日程的对话");for(const t of a.linked_turns)linked.append(sourceCard(t,revision));n.append(linked);}
 const edit=detail("修改或删除此日程");const title=input("text",a.title);title.maxLength=120;const date=input("date",a.current_date);
 add(edit,field("标题",title),field("当前日期",date),p("修改会同步至已配对的普通副本；删除可能同时使引用它的旧回答失效。","sub"));
 const change=async(remove)=>{if(!confirm(remove?"确认从普通副本删除这条日程？":"确认提交本次标题和日期修改？"))return;
  const v={revision,id:a.id,expected_op:a.op_id,op_id:crypto.randomUUID(),confirm:remove?"delete":"edit"};
  if(!remove){v.title=title.value;v.date=date.value;}
  await admin("memory/agenda/"+(remove?"delete":"edit"),v);await reload();notify(remove?"日程已删除。":"日程已更新。");
 };
 add(edit,row(button("提交修改",()=>change(false)),button("删除此日程",()=>change(true),"danger")));return add(n,edit);
}
async function rag(){
 const terms=area("",3);terms.placeholder="每行一条，最多三条";
 const hits=el("div"),pages=el("div"),list=el("div"),sel=choose(["pending","approved","rejected"],"pending");
 for(const [i,n] of ["待审","已批准","已拒绝"].entries())sel.options[i].textContent=n;
 let qs=[],cursor=null;
 async function seek(more){if(!more){qs=terms.value.split(/\r?\n/).map(s=>s.trim()).filter(Boolean);if(qs.length<1||qs.length>3||qs.some(x=>x.length>64))throw Error("输入 1–3 条检索词，每条不超过 64 字。");}
  const r=await admin("memory/rag",more?{queries:qs,cursor}:{queries:qs});cursor=r.cursor;
  hits.replaceChildren();if(!r.hits.length)none(hits,"目前没有匹配的可见证据。");for(const h of r.hits)hits.append(card(el("span",(h.kind==="agenda"?"日程":"历史原话")+" · "+place(h.origin)+" · "+stamp(h.modified_ms),"badge"),p(h.quote,"pre"),p((h.date?h.date+" · ":"")+"来源："+h.source_id+" · "+h.op_id,"sub")));
  pages.replaceChildren();if(r.partial&&cursor)pages.append(button("继续查更早记录",()=>seek(true)));
 }
 async function proposals(){const res=await admin("memory/proposals",{action:"list",state:sel.value});
  list.replaceChildren();const items=Array.isArray(res)?res:res.items||res.proposals||[];if(!items.length)none(list,"这个分类没有仍可核对的提议。");
  for(const i of items){const n=card(el("span",i.category||"记忆提议","badge"),p(i.quote,"pre"),p(place(i.source?.origin)+" · "+(i.source?.op_id||""),"sub"));
   if(i.state==="pending"){const review=async decision=>{if(!confirm(decision==="approve"?"批准这条有来源的普通记忆提议？":"拒绝这条提议？"))return;await admin("memory/proposals",{action:"review",item_id:i.id,decision});await proposals();notify("审核结果已保存。");};
    n.append(row(button("批准",()=>review("approve")),button("拒绝",()=>review("reject"),"danger")));}
   list.append(n);}
 }
 add(panel,head("原文检索"),p("仅在已有的普通记录中查证，不调用模型。检索结果是证据，不是对经历的推断。","sub"),field("查找证据",terms),
 button("检索",()=>seek(false),"primary"),hits,pages,el("h3","模型记忆提议","spl"),p("只展示仍能核对的原话，可由本人审核。","sub"),row(sel,button("刷新提议",proposals)),list);
 sel.onchange=()=>run(proposals);await proposals();
}
async function persona(registry){
 const base=await admin("persona",{action:"get"});const draw=async x=>{panel.replaceChildren(head(registry?"工具能力清单":"人格设置"));
 if(registry){panel.append(p("工具注册表不授予外部执行权限。内部记忆规划器需要本人明确开启。","sub"));for(const t of x.tools||[])panel.append(card(el("h3",t.id),p(t.enabled?"已启用":"未启用 · 仅设计预览","badge")));
   try{const cfg=await admin("memory/planner",{action:"get"});const box=card(el("h3","本机模型自主记忆规划"),p(cfg.enabled?"已开启":"未开启","badge"),p(cfg.ready?"当前本机模型已支持规划。":"当前本机规划能力未就绪；请选择支持的本机模型并更新/连接电脑节点。","sub"),
     p("开启后，普通本机模型每轮最多多一次短规划：自行选择检索词或提议保留当前用户原话；只将经核对的日程依据加入 AMF1 持久生成。历史原话仍只能人工核对。不会调用云付费 API，私密和图片问答不进入规划。","sub"));
     if(cfg.available!==false)box.append(button(cfg.enabled?"关闭规划器":"开启规划器",async()=>{if(!confirm(cfg.enabled?"确认关闭自主记忆规划？":"确认开启本机模型额外一次有界记忆规划？"))return;
       await admin("memory/planner",{action:"set",expectedRev:cfg.rev,enabled:!cfg.enabled});await persona(true);notify("记忆规划设置已保存。");},"primary"));else box.append(p("独立 PC 预览目前仅管理记忆；规划器需通过支持该功能的日用本机计算入口。","sub"));panel.append(box);
   }catch(e){if(e.name==="Superseded"||["admin_private_active","private_mode","unauthorized","invalid_csrf","forbidden"].includes(e.code))throw e;panel.append(p("此节点暂不提供本机记忆规划器。","sub"));}
   return;}
 const id=choose(x.personaIds,x.personaId),style=area(x.instructions,5);style.maxLength=1200;
 const effective=detail("查看当前应用的完整无记忆提示词",p("按当前人格与风格生成。不含具体历史，也不是最近一轮模型实际收到的请求。","sub"),p(x.effectivePrompt,"pre"));
 const history=el("div");for(const r of x.history||[]){const cardn=card(p("版本 "+r.rev+" · "+r.personaId));
 if(r.rev!==x.rev)cardn.append(button("恢复此版本",async()=>{if(!confirm("确认以此版本另建当前修订？"))return;await draw(await admin("persona",{action:"rollback",expectedRev:x.rev,targetRev:r.rev}));notify("已恢复所选版本。");}));history.append(cardn);}
 add(panel,p("当前版本 "+x.rev+"。可调整人格和说话风格；固定权限、隐私与双语约束不可通过备注撤销。","sub"),
 field("基础人格",id),field("风格与表达备注（最多 1200 字）",style),button("保存为新版本",async()=>{await draw(await admin("persona",{action:"save",expectedRev:x.rev,personaId:id.value,instructions:style.value}));notify("新的人格版本已保存。");},"primary"),effective,detail("版本记录",history));};
 await draw(base);
}
const faceNames=["anger","joy","neutral","sadness","shy","shy2","smile","smile1","smile2","surprise","unhappy"];
async function stickers(){
 const data=await admin("stickers",{action:"list"});
 const draw=d=>{panel.replaceChildren(head("表情包草稿"),p("可导入私人图片、修改描述和表情映射。这里只保存草稿；不会发布、发送、重启服务或开启 QQ 权限。","sub"));
  panel.append(p(d.conflict?"草稿与当前版本冲突。请核对运行版本，再决定是否丢弃草稿。":d.pending?"有待发布的本地草稿。":"当前没有待发布草稿。","badge"));
  async function change(action,details){draw(await admin("stickers",{action,revision:d.revision,...details}));}
  const showList=(dest,items,view,readonly)=>{
   if(!items?.length){none(dest,"暂无表情包。");return;}
   for(const i of items){const n=card(el("h3",i.label||i.id),p("ID："+i.id+" · 映射："+(i.faces||[]).join("、"),"sub"));const preview=el("span");
    add(n,button("预览",async()=>{const r=await admin("stickers",{action:"preview",id:i.id,view});if(r.mime!=="image/png"||typeof r.data!=="string"||!r.data)throw Error("预览不可用。");
     const img=el("img","","preview");img.alt=i.label||i.id;img.src="data:image/png;base64,"+r.data;preview.replaceChildren(img);}),preview);
    if(!readonly){const edits=detail("描述与映射"),lab=input("text",i.label||""),f=choose(faceNames,faceNames[0]);
     add(edits,field("描述",lab),button("保存描述",()=>change("describe",{id:i.id,label:lab.value})),field("指定模型表情",f),button("设置映射",()=>change("map",{id:i.id,face:f.value})));
     for(const key of i.faces||[])edits.append(button("解除 "+key,()=>change("unmap",{face:key})));
     edits.append(button("从草稿移除",()=>{if(confirm("从草稿移除 "+i.id+"？"))return change("remove",{id:i.id,confirm:i.id});},"danger"));n.append(edits);}
    dest.append(n);}
  };
  if(!d.conflict){const current=el("div");showList(current,d.stickers,"draft",false);panel.append(current);
   const f=input("file");f.accept="image/png,image/jpeg";const id=input(),label=input();
   const upload=async()=>{const file=f.files?.[0];if(!file||!["image/png","image/jpeg"].includes(file.type)||file.size>2*1024*1024)throw Error("请选择不超过 2 MiB 的 PNG 或 JPEG。");
     if(!/^[a-z][a-z0-9_-]{0,31}$/.test(id.value))throw Error("ID 需以小写英文字母开头，最多 32 个小写字母、数字、连字符或下划线。");
     const epoch=S.epoch;const value=await new Promise((ok,no)=>{const reader=new FileReader();reader.onload=()=>ok(reader.result);reader.onerror=()=>no(Error("图片读取失败。"));reader.readAsDataURL(file);});
     if(epoch!==S.epoch||document.hidden)throw stale();const encoded=String(value).split(",")[1];
     await change("add",{id:id.value,label:label.value,mime:file.type,data:encoded});notify("图片已加入本地草稿。");};
   add(panel,detail("新增私人表情包",field("素材 ID",id),field("描述",label),field("图片（PNG / JPEG，≤ 2 MiB）",f),button("加入草稿",upload,"primary")));
  }
  if(d.pending&&!d.conflict){const reviewbox=el("div");
    panel.append(card(el("h3","发布前审阅"),p("只生成变更计划，不发布、不发消息、不重启。计划变化后旧摘要会失效。","sub"),
      button("生成发布审阅计划",async()=>{const r=await admin("stickers",{action:"prepare",revision:d.revision});
        const changeList=r.plan||{};
        reviewbox.replaceChildren(p("审阅摘要："+r.sha256,"pre"),p("新增："+(changeList.added||[]).join("、")),p("修改："+(changeList.changed||[]).join("、")),p("移除："+(changeList.removed||[]).join("、")),
        button("复核计划仍有效",async()=>{const checked=await admin("stickers",{action:"check",revision:d.revision,sha256:r.sha256});notify(checked.status==="current_not_published"?"计划仍有效，尚未发布。":"请重新审阅。");}));
      }),reviewbox));}
  if(d.pending||d.conflict){const active=detail("核对当前运行版本");showList(active,d.active,"active",true);panel.append(active,button("丢弃整份草稿",async()=>{if(confirm("确定丢弃整份未发布草稿？"))await change("discard",{confirm:"discard"});},"danger"));}
 };draw(data);
}
document.addEventListener("visibilitychange",()=>{if(document.hidden)redact("管理台在后台，已清空可见内容。");else run(connect);});
window.addEventListener("pagehide",()=>redact("已离开后台。"));
window.addEventListener("pageshow",e=>{if(e.persisted&&!document.hidden)run(connect);});
let ping=false;setInterval(async()=>{if(document.hidden||!S.session||ping||S.busy)return;ping=true;try{await admin("status",{});accessText();}catch(e){if(e.name!=="Superseded")redact(codes[e.code]||"会话检查失败，管理内容已清空。");}finally{ping=false;}},15000);
if(!document.hidden){run(connect);}else{redact("页面当前不可见。");}
})();

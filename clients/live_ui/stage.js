// Opaque-sandbox fullscreen Live2D renderer. Parallel SHA-256 + parallel runtime load + locked resize.
(() => {
  "use strict";
  // All recordings are read from the already verified bundle; no names become URLs.
  const FACES = Object.freeze(["anger", "joy", "neutral", "sadness", "shy", "shy2", "smile1", "smile2", "surprise", "unhappy"]);
  const MOTIONS = Object.freeze([...FACES, "random1", "random2", "random3", "random4", "random5"]);
  const JAW = "ParamMouthOpenY";
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  const lerp = (a, b, t) => a + (b - a) * t;
  const smooth = t => { t = clamp(t, 0, 1); return t*t*(3-2*t); };
  const bezier = (a,b,c,d,t) => lerp(lerp(lerp(a,b,t),lerp(b,c,t),t),lerp(lerp(b,c,t),lerp(c,d,t),t),t);

  // Cubism motion3: Bezier X is not necessarily linear. Respect stepped,
  // inverse-stepped and unrestricted Beziers, like the Windows viewer.
  function compileCurve(points, restricted) {
    if (!Array.isArray(points) || points.length < 2 || !points.every(Number.isFinite)) throw Error("curve");
    let start = points.slice(0,2);
    const first = start, segments = [];
    for (let i=2; i<points.length;) {
      const type = points[i++], count = type===1 ? 6 : 2;
      if (![0,1,2,3].includes(type) || i+count>points.length) throw Error("curve");
      const values=points.slice(i,i+count), end=values.slice(-2);
      if (end[0]<=start[0]) throw Error("curve");
      segments.push({type, start, end, values}); start=end; i+=count;
    }
    return time => {
      if (time<first[0]) return first[1];
      const s=segments.find(p => time<p.end[0]);
      if (!s) return start[1];
      const [x,y]=s.start, [xx,yy]=s.end;
      if (s.type===2) return y;
      if (s.type===3) return yy;
      let t=(time-x)/(xx-x);
      if (s.type===0) return lerp(y,yy,t);
      const [bx,by,cx,cy]=s.values;
      if (!restricted) {
        let lo=0, hi=1;
        for (let k=0;k<16;k++) {
          t=(lo+hi)/2;
          if (bezier(x,bx,cx,xx,t)<time) lo=t; else hi=t;
        }
      }
      return bezier(y,by,cy,yy,t);
    };
  }

  function loadPerformance(assets) {
    const d=new TextDecoder(), parse=name=>JSON.parse(d.decode(assets.get(name)));
    const refs=parse("红莉栖.model3.json").FileReferences;
    const faces=new Map(), motions=new Map();
    for (const name of FACES) {
      const ref=refs.Expressions.find(e=>e.Name===name);
      if (ref?.File?.replace(/^\.\//,"") !== name+".exp3.json") throw Error("face reference");
      faces.set(name,parse(name+".exp3.json").Parameters.filter(p=>p.Id!==JAW && Number.isFinite(p.Value) && ["Add","Multiply","Overwrite"].includes(p.Blend)));
    }
    for (const name of MOTIONS) {
      const ref=refs.Motions[name];
      if (ref?.length!==1 || ref[0].File.replace(/^\.\//,"")!==name+".motion3.json") throw Error("motion reference");
      const m=parse(name+".motion3.json"), duration=m.Meta.Duration;
      if (!Number.isFinite(duration)||duration<=0||duration>12) throw Error("motion duration");
      motions.set(name,{duration,curves:m.Curves.filter(p=>p.Target==="Parameter" && p.Id!==JAW)
        .map(p=>({id:p.Id,sample:compileCurve(p.Segments,m.Meta.AreBeziersRestricted===true)}))});
    }
    return {faces,motions};
  }

  class Performance121 {
    constructor(tables, core) {
      this.tables=tables; this.core=core; this.ranges=new Map();
      const ids=new Set([JAW]);
      for (const list of tables.faces.values()) for (const p of list) ids.add(p.Id);
      for (const {curves} of tables.motions.values()) for (const p of curves) ids.add(p.id);
      for (const id of ids) {
        const i=core.getParameterIndex(id);
        if (i>=0 && i<core.getParameterCount()) this.ranges.set(id,[i,core.getParameterMinimumValue(i),core.getParameterMaximumValue(i)]);
      }
      if (!this.ranges.has(JAW)) throw Error("no jaw");
      this.rev=-1; this.reset(); this.diagnostics=false;
    }
    reset() {
      this.face="neutral"; this.prev={}; this.faceAt=-Infinity;
      this.motion="none"; this.motionAt=-Infinity; this.level=0; this.levelAt=-Infinity;
    }
    weights(now) {
      const t=smooth((now-this.faceAt)/180), result={};
      for (const k of FACES) {
        const w=(this.prev[k]||0)*(1-t)+(k===this.face?t:0);
        if (w>1e-5) result[k]=w;
      }
      return result;
    }
    setFace(name,now) {
      if (name==="smile") name="smile1";
      if (!this.tables.faces.has(name)||name===this.face) return;
      this.prev=this.weights(now); this.face=name; this.faceAt=now;
    }
    setMotion(value,now) {
      if (!value || !Number.isSafeInteger(value.revision) || value.revision<0 || value.revision<=this.rev
          || !(value.name==="none" || this.tables.motions.has(value.name))) return;
      this.rev=value.revision; this.motion=value.name; this.motionAt=now;
    }
    setLevel(v,now) {
      if (!Number.isFinite(v)) return;
      this.level=clamp(v,0,1); this.levelAt=now;
    }
    frame(now,active) {
      const c=this.core, mix=(id, value, gain, operation) => {
        const range=this.ranges.get(id);
        if (!range) return 0;
        const [i,lo,hi]=range, base=c.getParameterValueByIndex(i);
        const target=operation==="Add"?base+value:operation==="Multiply"?base*value:value;
        c.setParameterValueByIndex(i,clamp(lerp(base,target,gain),lo,hi));
        return c.getParameterValueByIndex(i)-base;
      };
      const faceTracks=new Map();
      if (active) for (const [label,w] of Object.entries(this.weights(now))) {
        for (const p of this.tables.faces.get(label)) {
          const range=this.ranges.get(p.Id); if (!range) continue;
          const base=c.getParameterValueByIndex(range[0]);
          const delta=p.Blend==="Add"?p.Value:p.Blend==="Multiply"?base*(p.Value-1):p.Value-base;
          faceTracks.set(p.Id,(faceTracks.get(p.Id)||0)+delta*w);
        }
      }
      const clip=active && this.tables.motions.get(this.motion);
      const t=(now-this.motionAt)/1000;
      const playing=Boolean(clip && t>=0 && t<clip.duration);
      let peak=0;
      if (playing) {
        const gain=smooth(t/.18)*smooth((clip.duration-t)/.26);
        for (const p of clip.curves) if (!faceTracks.has(p.id)) {
          const d=mix(p.id,p.sample(t),gain,"Overwrite");
          if (this.diagnostics) peak=Math.max(peak,Math.abs(d));
        }
      }
      for (const [id,delta] of faceTracks) mix(id,delta,1,"Add");
      // Core restores its saved baseline after rendering; these authored layers
      // never accumulate and no recorded jaw keyframe is allowed to overwrite PCM.
      const [jaw,lo,hi]=this.ranges.get(JAW);
      c.setParameterValueByIndex(jaw,clamp(active && now-this.levelAt<220?this.level:0,lo,hi));
      if (this.diagnostics) {
        const p=(this.tables.faces.get(this.face)||[]).find(q=>q.Id!=="ParamMouthForm"&&this.ranges.has(q.Id));
        return {face:active?this.face:"neutral",faceReadback:p?c.getParameterValueByIndex(this.ranges.get(p.Id)[0]):0,
          motion:playing?this.motion:"none",motionRev:this.rev,motionAge:playing?t:0,motionDelta:peak,jaw:c.getParameterValueByIndex(jaw)};
      }
    }
  }

  if (typeof document==="undefined" && typeof module!=="undefined" && module.exports) {
    module.exports={compileCurve,loadPerformance,Performance121,FACES,MOTIONS}; return;
  }
  const pins = __PINS__, $ = id => document.getElementById(id);
  const parentOrigin = new URL(location.href).origin;
  const root = document.body;
  const note = s => { $("note").textContent = s; };
  const tell = (state, extra) => parent.postMessage({ type: "avatar86-state", state, ...(extra || {}) }, parentOrigin);

  let started = false, dead = false, app = null, model = null, baseBounds = null;
  let allowed = true, zoom = 1, performer = null;
  // Stable viewport lock prevents mobile virtual-keyboard height collapse from magnifying the character.
  let lockedW = 0, lockedH = 0, resizeRaf = 0;

  const permission = () => { if (dead || !allowed) throw Error("inactive"); };
  const toHex = buf => [...new Uint8Array(buf)].map(x => x.toString(16).padStart(2, "0")).join("");

  async function fromPack(fileOrBuffer) {
    const bytes = fileOrBuffer instanceof ArrayBuffer ? fileOrBuffer : await fileOrBuffer?.arrayBuffer();
    if (!bytes || bytes.byteLength > 12 * 1024 * 1024 || bytes.byteLength < 144) throw Error("pack");
    const d = new DataView(bytes), bins = [new Map(), new Map()];
    if (new TextDecoder().decode(new Uint8Array(bytes, 0, 8)) !== "AMR86V1!" || d.getUint32(8, true) !== 33) throw Error("pack");
    const jobs = [];
    let at = 12, i = 0;
    for (const group of ["model", "runtime"]) {
      for (const name of Object.keys(pins[group]).sort()) {
        if (at + 4 > bytes.byteLength) throw Error("pack");
        const n = d.getUint32(at, true); at += 4;
        if (n < 1 || n > 2 * 1024 * 1024 || at + n > bytes.byteLength) throw Error("pack");
        const part = bytes.slice(at, at + n); at += n;
        jobs.push({ idx: i, name, expected: pins[group][name], part });
      }
      i++;
    }
    if (at !== bytes.byteLength) throw Error("pack");
    // Parallelize all 33 SHA-256 digests for much faster startup.
    const digests = await Promise.all(jobs.map(j => crypto.subtle.digest("SHA-256", j.part)));
    permission();
    for (let k = 0; k < jobs.length; k++) {
      if (toHex(digests[k]) !== jobs[k].expected) throw Error("pack");
      bins[jobs[k].idx].set(jobs[k].name, jobs[k].part);
    }
    return bins;
  }

  async function read(input, kind) {
    const wanted = pins[kind], result = new Map(), list = [...input.files];
    if (list.length !== Object.keys(wanted).length || list.some(x => x.size <= 0 || x.size > 2 * 1024 * 1024) ||
        list.reduce((a, b) => a + b.size, 0) > 12 * 1024 * 1024) throw Error("selection");
    const items = [];
    for (const file of list) {
      const parts = file.webkitRelativePath.split("/"), base = parts.shift(), name = parts.join("/");
      if (!base || !Object.hasOwn(wanted, name) || result.has(name)) throw Error("selection");
      result.set(name, null);
      items.push({ file, name, expected: wanted[name] });
    }
    const buffers = await Promise.all(items.map(x => x.file.arrayBuffer()));
    const digests = await Promise.all(buffers.map(b => crypto.subtle.digest("SHA-256", b)));
    permission();
    for (let k = 0; k < items.length; k++) {
      if (toHex(digests[k]) !== items[k].expected) throw Error("mismatch");
      result.set(items[k].name, buffers[k]);
    }
    return result;
  }

  async function script(bytes) {
    const u = URL.createObjectURL(new Blob([bytes], { type: "text/javascript" }));
    try {
      await new Promise((ok, fail) => {
        const s = document.createElement("script");
        s.onload = ok; s.onerror = fail; s.src = u; document.head.append(s);
      });
    } finally { URL.revokeObjectURL(u); }
    permission();
  }

  function normalizedFiles(files) {
    const a = n => ({
      "红莉栖.moc3": "role.moc3",
      "红莉栖.2048/texture_00.png": "tex.png",
      "红莉栖.physics3.json": "role.physics3.json",
      "红莉栖.cdi3.json": "role.cdi3.json",
      "红莉栖.model3.json": "role.model3.json",
    }[n] || n);
    const d = new TextDecoder(), out = [];
    for (const [name, bytes] of files) {
      let raw = bytes; const alias = a(name);
      if (alias === "role.model3.json") {
        const m = JSON.parse(d.decode(bytes)), r = m.FileReferences;
        r.Moc = a(r.Moc); r.Textures = r.Textures.map(a); r.Physics = a(r.Physics); r.DisplayInfo = a(r.DisplayInfo);
        for (const e of r.Expressions) e.File = e.File.replace(/^\.\//, "");
        for (const es of Object.values(r.Motions)) for (const e of es) e.File = e.File.replace(/^\.\//, "");
        raw = JSON.stringify(m);
      }
      const f = new File([raw], alias, {
        type: alias.endsWith(".png") ? "image/png" : alias.endsWith(".json") ? "application/json" : "application/octet-stream",
      });
      Object.defineProperty(f, "webkitRelativePath", { value: "role/" + alias });
      out.push(f);
    }
    return out;
  }

  function currentBox() {
    const w = Math.max(1, Math.round(document.documentElement.clientWidth || window.innerWidth || 1));
    const h = Math.max(1, Math.round(document.documentElement.clientHeight || window.innerHeight || 1));
    return [w, h];
  }

  function applyLayout(w, h) {
    if (!app || !model || !baseBounds) return;
    const portrait = h > w;
    const targetH = portrait ? h * 1.18 : h * 1.24;
    const targetW = portrait ? w * 1.55 : w * 0.86;
    const s = Math.min(targetW / baseBounds.width, targetH / baseBounds.height) * zoom;
    const x = w / 2;
    const y = portrait ? h * 0.62 : h * 0.64;
    model.scale.set(s);
    model.position.set(x, y);
    root.dataset.modelScale = s.toFixed(5);
    root.dataset.modelX = x.toFixed(1);
    root.dataset.modelY = y.toFixed(1);
  }

  function syncViewport(force = false, hint = null) {
    if (!app || !model || !baseBounds) return;
    const [rawW, rawH] = hint && hint.w > 0 && hint.h > 0 ? [Math.round(hint.w), Math.round(hint.h)] : currentBox();
    const w = Math.max(1, rawW), h = Math.max(1, rawH);
    // On mobile/narrow viewports, if width barely changed and height shrank significantly
    // (virtual keyboard opened), lock scale & position to the pre-keyboard baseline.
    const likelyKeyboard = !force && lockedW > 0 && w <= 900 && Math.abs(w - lockedW) <= 12 && h < lockedH * 0.85;
    if (likelyKeyboard) {
      if (app.renderer.width !== lockedW || app.renderer.height !== lockedH) {
        app.renderer.resize(lockedW, lockedH);
      }
      applyLayout(lockedW, lockedH);
      return;
    }
    lockedW = w;
    lockedH = h;
    app.renderer.resize(w, h);
    applyLayout(w, h);
  }

  function scheduleSync() {
    syncViewport(false);
    cancelAnimationFrame(resizeRaf);
    resizeRaf = requestAnimationFrame(() => syncViewport(false));
  }

  function sync() {
    $("load").disabled = !allowed || dead || started || (!$("pack").files.length && (!$("model").files.length || !$("runtime").files.length));
  }
  $("pack").addEventListener("change", () => { if ($("pack").files.length) { $("model").value = $("runtime").value = ""; } sync(); });
  for (const name of ["model", "runtime"]) $(name).addEventListener("change", () => { if ($(name).files.length) $("pack").value = ""; sync(); });
  $("model").addEventListener("change", sync);
  $("runtime").addEventListener("change", sync);

  async function renderLoaded(assets, lib) {
    const source = normalizedFiles(assets);
    note("摘要通过，正在并行初始化 Live2D 运行时…");
    // Parallelize independent PixiJS and Cubism Core script loads before cubism4.min.js.
    await Promise.all([script(lib.get("pixi.min.js")), script(lib.get("live2dcubismcore.min.js"))]);
    globalThis.process = Object.freeze({ env: Object.freeze({ NODE_ENV: "production" }) });
    await script(lib.get("cubism4.min.js"));
    permission();
    const canvas = $("canvas"); canvas.hidden = false;
    const [w, h] = currentBox();
    app = new PIXI.Application({
      view: canvas,
      width: w,
      height: h,
      antialias: true,
      backgroundAlpha: 0,
      resolution: Math.min(window.devicePixelRatio || 1, 2),
      autoDensity: true,
    });
    model = await PIXI.live2d.Live2DModel.from(source, { autoHitTest: false, autoFocus: false, autoUpdate: false });
    permission();
    const c = model.internalModel.coreModel;
    performer = new Performance121(loadPerformance(assets), c);
    root.dataset.faceCount = String(performer.tables.faces.size);
    root.dataset.motionCount = String(performer.tables.motions.size);
    baseBounds = model.getLocalBounds();
    if (!(baseBounds.width > 0 && baseBounds.height > 0)) throw Error("bounds");
    model.anchor.set(0.5, 0.5);
    app.stage.addChild(model);
    syncViewport(true);
    addEventListener("resize", scheduleSync);
    if (typeof ResizeObserver === "function") {
      new ResizeObserver(scheduleSync).observe(document.documentElement);
    }
    model.internalModel.on("beforeModelUpdate", () => {
      const sampled = performer.frame(performance.now(), allowed && !document.hidden);
      if (sampled) root.dataset.performance121 = JSON.stringify(sampled);
    });
    app.ticker.maxFPS = 45;
    app.ticker.add(() => { if (!dead) model.update(app.ticker.deltaMS); });
    root.dataset.ready = "true";
    $("settings").hidden = true;
    tell("ready");
  }

  async function loadFromBuffer(buffer) {
    if (!allowed || started || dead || !(buffer instanceof ArrayBuffer)) return;
    started = true; sync(); let executed = false;
    try {
      $("settings").hidden = true;
      note("正在并行核对角色包摘要…");
      const [assets, lib] = await fromPack(buffer);
      permission();
      executed = true;
      await renderLoaded(assets, lib);
    } catch {
      if (dead) return;
      $("settings").hidden = false;
      if (executed) {
        note("渲染未能就绪，请卸载角色后重试。");
        tell("unavailable");
      } else {
        started = false; sync();
        note("自动载入的角色包摘要不匹配，请手动选择文件。");
        tell("selection");
      }
    }
  }

  async function load(e) {
    if (!e.isTrusted || !allowed || started || dead) return;
    started = true; sync(); let executed = false;
    try {
      note("正在本浏览器并行核对文件摘要…");
      const [assets, lib] = $("pack").files.length
        ? await fromPack($("pack").files[0])
        : [await read($("model"), "model"), await read($("runtime"), "runtime")];
      permission();
      executed = true;
      await renderLoaded(assets, lib);
    } catch {
      if (dead) return;
      if (executed) {
        note("渲染未能就绪，请卸载角色后重试。");
        tell("unavailable");
      } else {
        started = false; sync();
        note("文件摘要不匹配，请重新选择正确的 .av86 包或目录。");
        tell("selection");
      }
    }
  }
  $("load").addEventListener("click", load);
  const hardClear = () => { performer?.reset(); delete root.dataset.performance121; };
  addEventListener("keydown", e => { if (e.key === "Escape") { hardClear(); tell("escape"); } });
  addEventListener("visibilitychange", () => { if (document.hidden) hardClear(); });
  addEventListener("pagehide", hardClear);
  addEventListener("message", e => {
    if (e.source !== parent || e.origin !== parentOrigin) return;
    if (e.data?.type === "avatar86-pack" && e.data.buffer instanceof ArrayBuffer) {
      loadFromBuffer(e.data.buffer);
      return;
    }
    if (e.data?.type !== "avatar86-control") return;
    const { action, value } = e.data;
    if (action === "level") {
      if (allowed && !document.hidden) performer?.setLevel(value, performance.now());
    } else if (action === "face") {
      if (allowed && !document.hidden) performer?.setFace(value, performance.now());
    } else if (action === "motion") {
      if (allowed && !document.hidden) performer?.setMotion(value, performance.now());
    } else if (action === "diagnostics" && performer && typeof value === "boolean") {
      performer.diagnostics = value;
      if (!value) delete root.dataset.performance121;
    } else if (action === "zoom" && typeof value === "number" && Number.isFinite(value)) {
      zoom = Math.max(0.75, Math.min(1.4, value));
      if (lockedW && lockedH) applyLayout(lockedW, lockedH);
      else syncViewport(true);
    } else if (action === "viewport" && value && typeof value.w === "number" && typeof value.h === "number") {
      syncViewport(false, value);
    } else if (action === "clear") {
      hardClear();
    } else if (action === "pause") {
      allowed = false; hardClear();
    } else if (action === "resume") {
      allowed = true;
    }
  });
  tell("boot");
})();

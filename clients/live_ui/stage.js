// Opaque-sandbox fullscreen Live2D renderer. Parallel SHA-256 + parallel runtime load + locked resize.
(() => {
  "use strict";
  const pins = __PINS__, $ = id => document.getElementById(id);
  const parentOrigin = new URL(location.href).origin;
  const root = document.body;
  const note = s => { $("note").textContent = s; };
  const tell = (state, extra) => parent.postMessage({ type: "avatar86-state", state, ...(extra || {}) }, parentOrigin);

  let started = false, dead = false, app = null, model = null, baseBounds = null;
  let allowed = true, last = 0, level = 0, face = "neutral", zoom = 1, tables = {};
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
    for (const [label, fn] of Object.entries({ smile: "smile1.exp3.json", shy: "shy.exp3.json", surprise: "surprise.exp3.json" })) {
      tables[label] = JSON.parse(d.decode(files.get(fn))).Parameters.filter(
        x => ["Param3", "Param4", "Param8", "ParamMouthForm"].includes(x.Id) && x.Blend === "Add" && Number.isFinite(x.Value)
      );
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
    const ids = new Map(["ParamMouthOpenY", "Param3", "Param4", "Param8", "ParamMouthForm"].map(k => [k, c.getParameterIndex(k)]));
    const set = (k, v) => {
      const i = ids.get(k);
      if (i >= 0 && i < c.getParameterCount()) {
        c.setParameterValueByIndex(i, Math.max(c.getParameterMinimumValue(i), Math.min(c.getParameterMaximumValue(i), v)));
      }
    };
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
      for (const k of ["Param3", "Param4", "Param8", "ParamMouthForm"]) set(k, 0);
      if (allowed && !document.hidden) for (const p of tables[face] || []) set(p.Id, p.Value);
      set("ParamMouthOpenY", allowed && !document.hidden && performance.now() - last < 220 ? level : 0);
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
  addEventListener("keydown", e => { if (e.key === "Escape") tell("escape"); });
  addEventListener("message", e => {
    if (e.source !== parent) return;
    if (e.data?.type === "avatar86-pack" && e.data.buffer instanceof ArrayBuffer) {
      loadFromBuffer(e.data.buffer);
      return;
    }
    if (e.data?.type !== "avatar86-control") return;
    const { action, value } = e.data;
    if (action === "level" && typeof value === "number" && Number.isFinite(value)) {
      level = Math.max(0, Math.min(1, value));
      last = performance.now();
    } else if (action === "face" && ["neutral", "smile", "shy", "surprise"].includes(value)) {
      face = value;
    } else if (action === "zoom" && typeof value === "number" && Number.isFinite(value)) {
      zoom = Math.max(0.75, Math.min(1.4, value));
      if (lockedW && lockedH) applyLayout(lockedW, lockedH);
      else syncViewport(true);
    } else if (action === "viewport" && value && typeof value.w === "number" && typeof value.h === "number") {
      syncViewport(false, value);
    } else if (action === "clear") {
      level = 0; face = "neutral";
    } else if (action === "pause") {
      allowed = false;
    } else if (action === "resume") {
      allowed = true;
    }
  });
  tell("boot");
})();

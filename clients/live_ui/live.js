/* Neo-Amadeus client: starry obsidian stage, single circular expandable menu,
   default auto-speak with icon-only toggle, browser mic ASR, custom multi-vendor & PC model settings,
   IndexedDB Live2D cache + ETag revalidation, and keyboard-locked mobile viewport. */
(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const audio = $("live-audio");
  const CONSENT = "send-reviewed-japanese-segment-once";
  const IDB_NAME = "amadeus_live_avatar_v1";
  const IDB_STORE = "packs";
  const IDB_KEY = "default";
  const DEVICE_NAME_KEY = "amadeus.live.device_name";

  function defaultDeviceName() {
    try {
      const saved = (localStorage.getItem(DEVICE_NAME_KEY) || "").trim();
      if (saved && saved.length <= 64) return saved;
    } catch {}
    return window.matchMedia?.("(pointer: coarse)")?.matches ? "Phone" : "My Desk";
  }
  function saveDeviceName(name) {
    const clean = String(name || "").trim().slice(0, 64);
    if (!clean) return;
    try { localStorage.setItem(DEVICE_NAME_KEY, clean); } catch {}
  }
  function ensureDeviceNameInput() {
    const input = $("device-name");
    if (input && !input.value.trim()) input.value = defaultDeviceName();
  }

  const state = {
    session: null,
    app: null,
    liveStatus: null,
    settingsData: null,
    settingsTab: "llm",
    privateMode: false,
    proactiveEnabled: false,
    proactiveEpoch: 0,
    proactiveViewEpoch: 0,
    proactiveBusy: false,
    proactiveCard: null,
    proactiveTimer: null,
    memoryEpoch: 0,
    memoryCursor: null,
    memoryQuery: "",
    memoryRevision: null,
    memoryTurnCount: 0,
    memoryAgendaCount: 0,
    autoFace: true,
    autoSpeak: true,
    voicePolicyEpoch: 0,
    voicePolicyPending: 0,
    voicePolicyQueue: Promise.resolve(),
    activeTab: "log",
    epoch: 0,
    turn: null,
    op: null,
    parts: [],
    lastMeta: null,
    showJa: false,
    editId: null,
    ctl: null,
    speakCtl: null,
    speechPrefetch: false,
    playing: false,
    playRun: 0,
    activeUrl: null,
    // Mic ASR
    recState: "idle", // idle | recording | busy
    mediaStream: null,
    recorder: null,
    recChunks: [],
    recTimer: null,
    // Video call (multimodal vision)
    videoOn: false,
    videoEpoch: 0,
    videoStream: null,
    videoFacing: "user",
    videoSource: "",
    screenPending: false,
    stopScreenWatch: null,
    lastSnapUrl: null,
    lastSnapMeta: "",
    // Combobox menus
    comboOptions: { model: [], voice: [] },
    openCombo: null,
    // Live2D sandbox
    frame: null,
    loaded: false,
    pendingPack: null,
    face: "neutral",
    motionRevision: 0,
    presentationEpoch: 0,
    audioDone: null,
    poseTimer: null,
    zoom: 1,
    ctx: null,
    analyser: null,
    media: null,
    data: null,
    raf: 0,
    soundOk: false,
  };

  function setStatus(busy = false) {
    $("status-dot").classList.toggle("busy", busy);
  }
  function notify(msg) {
    const el = $("dock-notice");
    el.textContent = msg || "";
    el.hidden = !msg;
  }
  function todayISO() {
    const d = new Date();
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
  }

  // ---------- VisualViewport Keyboard Lift (mobile never shrinks Live2D stage) ----------
  function syncKeyboardOffset() {
    const vv = window.visualViewport;
    if (!vv) {
      document.documentElement.style.setProperty("--kb-offset", "0px");
      return;
    }
    const diff = Math.max(0, Math.round(window.innerHeight - (vv.height + vv.offsetTop)));
    document.documentElement.style.setProperty("--kb-offset", diff > 80 ? `${diff}px` : "0px");
  }
  if (window.visualViewport) {
    window.visualViewport.addEventListener("resize", syncKeyboardOffset);
    window.visualViewport.addEventListener("scroll", syncKeyboardOffset);
  }

  // ---------- IndexedDB Avatar Cache ----------
  function openAvatarDB() {
    return new Promise((resolve, reject) => {
      if (!window.indexedDB) return reject(new Error("no_idb"));
      const req = indexedDB.open(IDB_NAME, 1);
      req.onupgradeneeded = () => {
        if (!req.result.objectStoreNames.contains(IDB_STORE)) {
          req.result.createObjectStore(IDB_STORE);
        }
      };
      req.onsuccess = () => resolve(req.result);
      req.onerror = () => reject(req.error);
    });
  }
  async function readAvatarCache() {
    try {
      const db = await openAvatarDB();
      return await new Promise(resolve => {
        const tx = db.transaction(IDB_STORE, "readonly");
        const req = tx.objectStore(IDB_STORE).get(IDB_KEY);
        req.onsuccess = () => { db.close(); resolve(req.result || null); };
        req.onerror = () => { db.close(); resolve(null); };
      });
    } catch { return null; }
  }
  async function writeAvatarCache(etag, buffer) {
    try {
      const db = await openAvatarDB();
      await new Promise(resolve => {
        const tx = db.transaction(IDB_STORE, "readwrite");
        tx.objectStore(IDB_STORE).put({ etag: etag || "", buffer: buffer.slice(0) }, IDB_KEY);
        tx.oncomplete = () => { db.close(); resolve(); };
        tx.onerror = () => { db.close(); resolve(); };
      });
    } catch {}
  }
  async function clearAvatarCache() {
    try {
      const db = await openAvatarDB();
      await new Promise(resolve => {
        const tx = db.transaction(IDB_STORE, "readwrite");
        tx.objectStore(IDB_STORE).delete(IDB_KEY);
        tx.oncomplete = () => { db.close(); resolve(); };
        tx.onerror = () => { db.close(); resolve(); };
      });
    } catch {}
  }

  // ---------- HTTP Helpers ----------
  async function api(path, body = undefined, { method = body === undefined ? "GET" : "POST", signal, rawHeaders, rawBody } = {}) {
    const headers = rawHeaders ? { ...rawHeaders } : { Accept: "application/json" };
    if (method === "POST" && !rawHeaders) {
      headers["Content-Type"] = "application/json";
    }
    if (method === "POST" && state.session?.csrf && !headers["X-CSRF-Token"]) {
      headers["X-CSRF-Token"] = state.session.csrf;
    }
    const r = await fetch(path, {
      method,
      headers,
      body: method === "POST" ? (rawBody !== undefined ? rawBody : JSON.stringify(body)) : undefined,
      credentials: "same-origin",
      cache: "no-store",
      redirect: "error",
      signal,
    });
    if (!r.ok) {
      let err = {};
      try { err = await r.json(); } catch {}
      const e = new Error(err.error || `http_${r.status}`);
      e.status = r.status;
      throw e;
    }
    return r;
  }
  async function apiJson(path, body, opts) {
    return (await api(path, body, opts)).json();
  }

  // ---------- Expandable Single Circular Menu ----------
  function setMenuOpen(open) {
    const btn = $("btn-menu");
    const orbs = $("menu-orbs");
    btn.setAttribute("aria-expanded", String(open));
    orbs.hidden = !open;
  }
  $("btn-menu").addEventListener("click", () => {
    setMenuOpen($("btn-menu").getAttribute("aria-expanded") !== "true");
  });
  document.addEventListener("click", e => {
    if (!$("hud-menu-wrap").contains(e.target) && $("btn-menu").getAttribute("aria-expanded") === "true") {
      setMenuOpen(false);
    }
  });

  // ---------- Voice Toggle (icon-only, auto-speak ON by default) ----------
  function renderVoiceToggle() {
    const btn = $("btn-voice-toggle");
    const on = state.autoSpeak;
    btn.classList.toggle("active", on);
    btn.setAttribute("aria-pressed", String(on));
    btn.title = on ? "自动朗读：已开启（点击关闭）" : "自动朗读：已关闭（点击开启）";
    $("voice-toggle-icon").innerHTML = `<use href="#${on ? "i-vol-on" : "i-vol-off"}"/>`;
  }

  // ---------- Live2D Sandbox Bridge ----------
  function sendStage(action, value) {
    state.frame?.contentWindow?.postMessage({ type: "avatar86-control", action, value }, "*");
  }
  function pushStageViewport() {
    if (!state.frame || !state.loaded) return;
    sendStage("viewport", { w: window.innerWidth, h: window.innerHeight });
  }
  addEventListener("resize", () => {
    syncKeyboardOffset();
    pushStageViewport();
  });
  function resetMouth() {
    cancelAnimationFrame(state.raf);
    state.raf = 0;
    sendStage("level", 0);
  }
  function ensureAudioGraph() {
    if (!state.ctx) {
      try { state.ctx = new AudioContext(); } catch { return; }
    }
    state.ctx.resume().then(() => {
      if (state.media) return;
      try {
        const node = state.ctx.createAnalyser();
        node.fftSize = 256;
        const src = state.ctx.createMediaElementSource(audio);
        src.connect(state.ctx.destination);
        src.connect(node);
        state.media = src;
        state.analyser = node;
        state.data = new Float32Array(node.fftSize);
        state.soundOk = true;
      } catch {
        state.soundOk = false;
      }
    }).catch(() => { state.soundOk = false; });
  }
  function pumpMouth() {
    if (state.raf || audio.paused || !state.frame || !state.loaded || !state.soundOk || document.hidden) return;
    const step = () => {
      state.raf = 0;
      if (audio.paused || !state.frame || !state.loaded || document.hidden) return;
      state.analyser.getFloatTimeDomainData(state.data);
      let s = 0;
      for (const x of state.data) s += x * x;
      sendStage("level", Math.min(1, Math.sqrt(s / state.data.length) * 5.2));
      state.raf = requestAnimationFrame(step);
    };
    step();
  }
  audio.addEventListener("playing", pumpMouth);
  for (const ev of ["pause", "ended", "emptied", "error"]) audio.addEventListener(ev, resetMouth);

  function openStageFrame(autoBuffer = null, fromCache = false) {
    if (state.frame) return;
    ensureAudioGraph();
    state.pendingPack = autoBuffer instanceof ArrayBuffer ? autoBuffer : null;
    const f = document.createElement("iframe");
    f.setAttribute("sandbox", "allow-scripts");
    f.title = "Amadeus Live2D Stage";
    f.referrerPolicy = "no-referrer";
    f.src = "/live-stage-frame";
    state.frame = f;
    state.loaded = false;
    $("avatar-stage").replaceChildren(f);
    $("stage-prompt").hidden = true;
    $("a-open").hidden = true;
    $("a-close").hidden = false;
    $("a-note").textContent = autoBuffer
      ? (fromCache ? "正在从本地缓存秒开 Live2D 角色…" : "正在从服务器载入并缓存 Live2D 角色…")
      : "请在屏幕中央卡片选择本机 .av86 包或文件夹。";
    if ($("modal-avatar").open) $("modal-avatar").close();
  }
  async function tryAutoLoadServerAvatar() {
    if (!state.session) return;
    // Step 1: instant boot from IndexedDB cache when available
    const cached = await readAvatarCache();
    if (cached && cached.buffer instanceof ArrayBuffer && cached.buffer.byteLength >= 144 && !state.frame && state.session) {
      openStageFrame(cached.buffer.slice(0), true);
    }
    // Step 2: revalidate ETag against server (304 = zero bytes transferred)
    try {
      const headers = {};
      if (cached?.etag) headers["If-None-Match"] = cached.etag;
      const r = await fetch("/api/live-avatar-pack", {
        headers,
        credentials: "same-origin",
        cache: "no-store",
        redirect: "error",
      });
      if (r.status === 304) return;
      if (r.status === 401) { showGate("会话已失效，请重新登录。"); return; }
      if (r.status === 404) { await clearAvatarCache(); return; }
      if (!r.ok || !state.session) return;
      const etag = r.headers.get("ETag") || "";
      const buf = await r.arrayBuffer();
      if (!state.session || buf.byteLength < 144) return;
      await writeAvatarCache(etag, buf);
      if (!state.frame) {
        openStageFrame(buf, false);
      } else if (cached?.etag && cached.etag !== etag) {
        closeStageFrame();
        openStageFrame(buf, false);
      }
    } catch {
      // Offline/error keeps cached stage or manual selection fallback
    }
  }
  function closeStageFrame() {
    clearPerformance();
    state.frame?.remove();
    state.frame = null;
    state.loaded = false;
    state.pendingPack = null;
    $("stage-prompt").hidden = false;
    $("a-open").hidden = false;
    $("a-close").hidden = true;
    $("a-controls").hidden = true;
    $("a-note").textContent = "已卸载角色。";
  }

  addEventListener("message", e => {
    if (!state.frame || e.origin !== "null" || e.source !== state.frame.contentWindow || e.data?.type !== "avatar86-state") return;
    if (e.data.state === "boot") {
      if (state.pendingPack instanceof ArrayBuffer) {
        const buf = state.pendingPack;
        state.pendingPack = null;
        state.frame.contentWindow.postMessage({ type: "avatar86-pack", buffer: buf }, "*", [buf]);
      }
      return;
    }
    if (e.data.state === "ready") {
      state.loaded = true;
      $("a-controls").hidden = false;
      $("a-note").textContent = "角色已就绪，已启用缓存与口型/表情联动。";
      sendStage("face", state.face);
      sendStage("zoom", state.zoom);
      pushStageViewport();
      pumpMouth();
    } else if (e.data.state === "escape") {
      stopPlayback("已停止朗读。"); interruptPerformance();
    }
  });

  // ---------- Voice Playback (Single & Whole-turn Sequential + Auto-Speak) ----------
  function clearAudio() {
    if (state.audioDone) state.audioDone();
    audio.pause();
    audio.removeAttribute("src");
    audio.load();
    if (state.activeUrl) {
      URL.revokeObjectURL(state.activeUrl);
      state.activeUrl = null;
    }
    resetMouth();
  }
  function stopPlayback(msg = "") {
    state.playRun++;
    state.speakCtl?.abort();
    state.speakCtl = null;
    state.playing = false;
    clearAudio();
    $("btn-stop").hidden = true;
    setStatus(false);
    for (const pill of $("segment-strip").querySelectorAll(".seg-pill")) {
      pill.classList.remove("playing");
    }
    if (msg) notify(msg);
  }
  function renderSegments(activeIndex = -1) {
    const strip = $("segment-strip");
    if (state.parts.length <= 1) {
      strip.hidden = true;
      return;
    }
    strip.hidden = false;
    strip.replaceChildren(...state.parts.map((p, i) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "seg-pill" + (i === activeIndex ? " playing" : p.used ? " done" : "");
      b.textContent = `${i + 1}`;
      b.title = p.zh;
      b.addEventListener("click", () => playRange([i]));
      return b;
    }));
  }
  // The opt-in permits at most one segment ahead for THIS login. It is not persisted.
  function resetSpeechPrefetch() {
    state.speechPrefetch = false;
    const box = $("speech-prefetch-optin");
    if (box) box.checked = false;
  }
  $("speech-prefetch-optin")?.addEventListener("change", e => {
    state.speechPrefetch = Boolean(state.session && e.target.checked);
    e.target.checked = state.speechPrefetch;
  });

  async function fetchSegmentWav(index, run) {
    if (!run.current()) throw new DOMException("stopped","AbortError");
    const p = run.parts[index];
    if (!p) throw new Error("missing_part");
    if (p.blobUrl) return p.blobUrl;
    // Set BEFORE transport. Abort/network failure cannot tell us whether a
    // provider accepted the call; neither replay nor a replacement run retries it.
    if (p.used || p.speechIssued) throw new Error("already_issued");
    p.speechIssued = true;
    try {
      const r = await api(run.base + "/speak", {turn:run.turn, index, consent:CONSENT}, {signal:run.ctl.signal});
      const blob = await r.blob();
      if (!run.current()) throw new DOMException("stopped","AbortError");
      if (!blob.size || !/^audio\/wav(?:;|$)/i.test(blob.type)) throw new Error("invalid_audio");
      p.used = true;
      p.blobUrl = URL.createObjectURL(blob);
      return p.blobUrl;
    } catch (e) {
      // Only this explicit server reply is guaranteed to precede reservation.
      // Do not auto-retry; a later deliberate new play may try this slot.
      if (e?.status === 429 && e?.message === "voice_busy") p.speechIssued = false;
      throw e;
    }
  }

  async function confirmPlayable(index, run) {
    // Buffering cannot preserve authorization. Re-check the same turn before
    // promoting a prefetched/cached clip, including private-session expiry,
    // agenda withdrawal, and credentials revoked by a different device.
    const snapshot = await apiJson(run.base + "/show", {turn:run.turn}, {signal:run.ctl.signal});
    const p = run.parts[index], s = snapshot.parts?.[index];
    if (!run.current() || snapshot.status !== "done" || !s || !s.used || s.ja !== p.ja || s.zh !== p.zh) {
      throw new Error("not_current");
    }
  }

  function playClip126(url, run, onStarted) {
    return new Promise((resolve,reject) => {
      let settled = false, begun = false;
      const finish = err => {
        if (settled) return;
        settled = true;
        audio.removeEventListener("playing", started);
        audio.removeEventListener("ended", ended);
        audio.removeEventListener("error", failed);
        if (state.audioDone === cancelled) state.audioDone = null;
        err ? reject(err) : resolve();
      };
      const started = () => {
        if (!begun && run.current() && audio.currentSrc === url && !audio.paused) {
          begun = true; onStarted();
        }
      };
      const ended = () => finish();
      const failed = () => finish(new Error("audio_error"));
      const cancelled = () => finish(new DOMException("stopped","AbortError"));
      state.audioDone = cancelled;
      audio.addEventListener("playing", started);
      audio.addEventListener("ended", ended);
      audio.addEventListener("error", failed);
      audio.src = url;
      audio.play().catch(finish);
    });
  }

  async function playRange(indices) {
    if (!state.session || !state.turn || !indices.length || state.recState !== "idle" || document.hidden) return;
    ensureAudioGraph();
    stopPlayback();
    const id = ++state.playRun, owner = state.session, turn = state.turn, parts = state.parts;
    const privateMode = state.privateMode, ctl = new AbortController();
    const run = {ctl, turn, parts, base:privateMode ? "/api/live/private" : "/api/current76",
      current:() => id === state.playRun && owner === state.session && state.turn === turn && state.parts === parts
        && !ctl.signal.aborted && privateMode === state.privateMode && !document.hidden && state.recState === "idle"};
    state.speakCtl = ctl;
    state.playing = true;
    $("btn-stop").hidden = false;
    setStatus(true);
    // Exactly one lookahead; rejection is consumed immediately so aborting or a
    // failed provider cannot surface an unhandled promise or interrupt the audible segment.
    let ahead = null;
    try {
      for (let n=0;n<indices.length;n++) {
        if (!run.current()) return;
        const idx = indices[n], p = parts[idx];
        const cached = Boolean(p.blobUrl);
        const fromAhead = ahead !== null;
        let url;
        if (fromAhead) {
          const buffered = await ahead; ahead = null;
          if (!run.current()) return;
          if (buffered.err) throw buffered.err;
          url = buffered.url;
        } else {
          url = await fetchSegmentWav(idx, run);
        }
        if (!run.current()) return;
        if (fromAhead || cached) await confirmPlayable(idx, run);
        if (!run.current()) return;
        await playClip126(url, run, () => {
          $("seg-indicator").hidden = false;
          $("seg-indicator").textContent = (idx+1) + "/" + parts.length;
          renderSegments(idx);
          $("caption-ja").textContent = p.ja;
          $("caption-zh").textContent = p.zh;
          if (state.speechPrefetch && n+1<indices.length && !ahead && run.current()) {
            ahead = fetchSegmentWav(indices[n+1],run).then(url=>({url}),err=>({err}));
          }
        });
      }
      if (run.current()) {
        stopPlayback("");
        if (state.autoFace) releasePerformanceAfter(600);
        $("seg-indicator").hidden = true;
        renderSegments(-1);
      }
    } catch (err) {
      if (id === state.playRun) {
        const msg = err?.name === "NotAllowedError" ? "浏览器阻止了自动播放；点击段号可播放已收到的语音。"
          : err?.status === 401 ? "登录已失效，已停止朗读。"
          : err?.message === "voice_busy" ? "语音通道被占用，本段未提交；可手动再试。"
          : err?.message === "not_current" || err?.status === 409 ? "本段已不再有效或已被使用，未重复合成。"
          : "本段语音未能播放。已提交的合成不会自动重试。";
        stopPlayback(msg); clearPerformance();
        if (err?.status === 401) showGate(msg);
      }
    }
  }
  function revokeTurnBlobs() {
    for (const p of state.parts) {
      if (p.blobUrl) URL.revokeObjectURL(p.blobUrl);
    }
    clearSnapPreview();
  }
  function clearSnapPreview() {
    if ($("modal-snap")?.open) $("modal-snap").close();
    for (const id of ["vision-snap-img","snap-full-img"]) $(id)?.removeAttribute("src");
    for (const id of ["vision-snap-meta","snap-full-meta"]) if ($(id)) $(id).textContent="";
    if (state.lastSnapUrl) {
      URL.revokeObjectURL(state.lastSnapUrl);
      state.lastSnapUrl = null;
      state.lastSnapMeta = "";
    }
    const bar = $("vision-snap-bar");
    if (bar) bar.hidden = true;
  }

  // ---------- Browser Microphone ASR ----------
  function releaseMic() {
    clearTimeout(state.recTimer);
    state.recTimer = null;
    if (state.recorder) {
      state.recorder.ondataavailable = state.recorder.onstop = state.recorder.onerror = null;
      if (state.recorder.state !== "inactive") { try { state.recorder.stop(); } catch {} }
    }
    state.recorder = null;
    for (const t of state.mediaStream?.getTracks() || []) { t.stop(); }
    state.mediaStream = null;
    state.recChunks = [];
  }
  function setMicUI(mode) {
    state.recState = mode;
    const btn = $("btn-mic");
    btn.classList.toggle("recording", mode === "recording");
    btn.classList.toggle("busy", mode === "busy");
    btn.setAttribute("aria-pressed", String(mode === "recording"));
    btn.disabled = mode === "busy";
    btn.title = mode === "recording" ? "再次点击结束并识别" : mode === "busy" ? "正在识别语音…" : "语音输入（点击开始录音）";
  }
  async function blobToPcm16(blob) {
    const rate = 16000;
    const raw = await blob.arrayBuffer();
    const ctx = new OfflineAudioContext(1, 1, rate);
    const decoded = await ctx.decodeAudioData(raw);
    let mono;
    if (decoded.sampleRate === rate && decoded.numberOfChannels === 1) {
      mono = decoded.getChannelData(0);
    } else {
      const targetLen = Math.min(rate * 30, Math.ceil(decoded.duration * rate));
      const renderCtx = new OfflineAudioContext(1, Math.max(1, targetLen), rate);
      const src = renderCtx.createBufferSource();
      src.buffer = decoded;
      src.connect(renderCtx.destination);
      src.start(0);
      const resampled = await renderCtx.startRendering();
      mono = resampled.getChannelData(0);
    }
    const len = Math.min(mono.length, rate * 30);
    const out = new DataView(new ArrayBuffer(len * 2));
    for (let i = 0; i < len; i++) {
      const x = Math.max(-1, Math.min(1, mono[i]));
      out.setInt16(i * 2, Math.round(x * (x < 0 ? 32768 : 32767)), true);
    }
    return out.buffer;
  }
  async function toggleMic() {
    if (!state.session) return;
    if (state.recState === "recording") {
      try { state.recorder?.stop(); } catch { releaseMic(); setMicUI("idle"); }
      return;
    }
    if (state.recState !== "idle") return;
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia || !window.MediaRecorder) {
      notify("当前浏览器环境不支持麦克风录音；仍可键盘输入。");
      return;
    }
    stopPlayback(); interruptPerformance();
    const micOwner = state.session, micEpoch = state.epoch;
    setMicUI("busy");
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true }, video: false });
      if (micOwner !== state.session || micEpoch !== state.epoch) { for (const track of stream.getTracks()) track.stop(); if (micOwner === state.session && state.recState === "busy") setMicUI("idle"); return; }
      state.mediaStream = stream;
      state.recChunks = [];
      const pref = ["audio/webm;codecs=opus", "audio/mp4", "audio/webm"].find(x => MediaRecorder.isTypeSupported(x));
      const rec = new MediaRecorder(stream, pref ? { mimeType: pref, audioBitsPerSecond: 64000 } : undefined);
      state.recorder = rec;
      rec.ondataavailable = ev => { if (ev.data.size) state.recChunks.push(ev.data); };
      rec.onerror = () => { releaseMic(); setMicUI("idle"); notify("录音失败，已释放麦克风。"); };
      rec.onstop = async () => {
        const chunks = state.recChunks.slice();
        const mime = rec.mimeType || chunks[0]?.type || "audio/webm";
        releaseMic();
        if (!chunks.length) { setMicUI("idle"); return; }
        setMicUI("busy");
        notify("正在识别语音…");
        try {
          const pcm = await blobToPcm16(new Blob(chunks, { type: mime }));
          const res = await apiJson("/api/live/asr", undefined, {
            method: "POST",
            rawHeaders: { "Content-Type": "application/octet-stream", Accept: "application/json" },
            rawBody: pcm,
          });
          if (micOwner !== state.session || micEpoch !== state.epoch) return;
          if (res?.text) {
            const input = $("chat-input");
            input.value = (input.value ? input.value + " " : "") + res.text;
            input.dispatchEvent(new Event("input"));
            input.focus();
            notify("识别完成，核对后按 Enter 发送。");
          } else {
            notify("未识别出有效文字。");
          }
        } catch (err) {
          notify(err?.message === "pc_offline" || err?.status === 503 ? "语音识别服务离线；可在「设置 → 语音识别」配置云端 ASR 或启动电脑桥接。" : "语音识别失败，请重试或检查设置。");
        } finally {
          setMicUI("idle");
        }
      };
      rec.start(200);
      setMicUI("recording");
      notify("正在录音，再次点击麦克风按钮结束（最长 30 秒）…");
      state.recTimer = setTimeout(() => { if (state.recState === "recording") state.recorder?.stop(); }, 30000);
    } catch {
      releaseMic();
      setMicUI("idle");
      notify("未获得麦克风权限；仍可键盘输入。");
    }
  }

  // ---------- Multimodal Video Call (Top-Right PiP + One-Shot Frame) ----------
  const visual128 = window.AmadeusVisual128.create({
    document, getVideo: () => $("video-preview"),
    getScope: () => state.session && state.videoOn && !state.privateMode && canUseVideo() ? state.videoStream : null,
    onChange: enabled => {
      const button = $("btn-visual-recent");
      button.setAttribute("aria-pressed", String(enabled));
      button.classList.toggle("active", enabled);
      button.title = enabled ? "关闭近期画面对照" : "开启近期画面对照（仅本机观察，每次附图前确认）";
    },
  });
  let fileInput141=null,fileThumb141=null,fileBlob141=null,fileWatch141=null,fileSent141=false;
  const file141=window.AmadeusVisual128.createFile({
    document,getScope:()=>state.session&&canUseVideo()&&!document.hidden&&navigator.onLine?(state.session.csrf+":"+(state.privateMode?"p":"o")):null,
    onChange({phase,blob,width,height,videoStill}){
      const bar=$("file141-bar"),img=$("file141-thumb");
      if(blob!==fileBlob141){
        img.removeAttribute("src");if(fileThumb141)URL.revokeObjectURL(fileThumb141);
        fileBlob141=blob;fileThumb141=blob?URL.createObjectURL(blob):null;if(fileThumb141)img.src=fileThumb141;
      }
      bar.hidden=phase==="empty";img.hidden=!blob;
      $("file141-label").textContent=phase==="empty"?"":blob?`${videoStill?'已选视频单帧':'本机图片'} · ${width}×${height} · 发送前确认`:
        phase==="video-picking"?"请在本机视频中选择一帧…":phase==="picking"?"正在选择本机文件…":"正在本机检查并转换图片…";
      if(phase==="empty"){
        if(fileInput141){fileInput141.onchange=null;fileInput141.oncancel=null;fileInput141.value="";fileInput141.remove();fileInput141=null;}
        fileWatch141?.();fileWatch141=null;
      }
    },
  });
  function clearFile141(){
    file141.clear();if(fileSent141){fileSent141=false;clearSnapPreview();}
  }
  function pickFile141(video=false){
    if(!state.session||document.hidden||!navigator.onLine||!canUseVideo()){notify("需在线登录并选择支持视觉的模型。");return;}
    if($("chat-send").disabled){notify("请先完成或取消当前一轮。");return;}
    stopVideoCall();if(fileSent141){fileSent141=false;clearSnapPreview();}
    let ver;try{ver=file141.begin();}catch{notify("上一张图片仍在解码，请稍后再选。");return;}
    const inp=fileInput141=document.createElement("input");inp.type="file";inp.accept=video?"video/mp4,.mp4":"image/png,image/jpeg";inp.hidden=true;
    inp.id=video?"video147-selection":"file141-selection";document.body.append(inp);
    const owner=state.session;
    fileWatch141=watchVisualOwner135(owner,()=>file141.epoch===ver&&file141.phase!=="empty",
      ()=>{if(file141.epoch===ver){clearFile141();notify("无法确认本次会话，已移除图片。");}});
    inp.oncancel=()=>{file141.clearIf(ver);};
    inp.onchange=async()=>{
      const file=inp.files?.[0];inp.value="";inp.remove();if(fileInput141===inp)fileInput141=null;
      if(!file){file141.clearIf(ver);return;}
      try{await (video?file141.prepareVideo(file,ver):file141.prepare(file,ver));}
      catch{notify(video?"无法读取这个视频。请选择常规 H.264 MP4（可带 AAC），最多 24 MiB、120 秒、约 207 万像素，单边不超过 2048。":"无法使用这张图。请选择完整的静态 PNG/JPEG：最多 8 MiB、1200 万像素，单边不超过 6000 像素。");}
    };
    try{inp.click();}catch{file141.clearIf(ver);}
  }
  function clearPendingVision(lane = state.privateMode ? "private" : "ordinary", op = state.op, expectedOwner = state.session) {
    if (!state.session || expectedOwner !== state.session) return;
    apiJson("/api/live/vision/clear", op ? {lane,op_id:op} : {lane}).catch(()=>{});
  }
  function restoreUnsentDraft(text, message) {
    const input = $("chat-input");
    if (!input.value) input.value = text;
    else if (input.value !== text) input.value = text + "\n" + input.value;
    input.dispatchEvent(new Event("input", {bubbles:true}));
    setStatus(false); notify(message); input.focus();
  }
  const _NON_VISION_RE = /(embed|embedding|bge-|rerank|whisper|asr|tts-1|mini-tts|cosyvoice)/i;
  const _VISION_RE = /(qwen[\d._-]*vl|qwen[\d._-]*omni|qwen3\.5|qwen3\.6|qvq|gpt-4o(?:-|$)|gpt-4\.1|gpt-4-vision|gpt-4-turbo|gpt-5|(?:^|\/|-)o[134](?:-|$)|glm-4(?:\.[156])?v|kimi-latest|kimi-vl|kimi-k2\.5|vision|claude-(?:3|4)|gemini-(?:1\.5|2|3)|gemma[-]?[34]|llava|minicpm-v|internvl|pixtral|moondream)/i;
  function isVisionModel(name) {
    if (!name || typeof name !== "string") return false;
    const m = name.trim().toLowerCase();
    if (!m || _NON_VISION_RE.test(m)) return false;
    const pcVis = state.settingsData?.pc?.llm_vision_models || state.liveStatus?.pc_catalog?.llm_vision_models || [];
    if (pcVis.includes(name)) return true;
    return _VISION_RE.test(m);
  }
  function canUseVideo() {
    return Boolean(state.liveStatus?.llm_vision);
  }
  function syncVideoButtonUI() {
    const btn = $("btn-video");
    const ok = canUseVideo();
    $("btn-file141").disabled=!ok;$("btn-video147").disabled=!ok;
    $("btn-file141").title=ok?"选择本机 PNG / JPEG，发送前核对图片":"请先在设置中启用支持视觉的语言模型";
    if(!ok && (file141.phase!=="empty"||fileSent141))clearFile141();
    const screen = state.videoSource==="screen", screenBtn=$("btn-screen");
    screenBtn.classList.toggle("video-on",screen);
    screenBtn.disabled=state.privateMode || state.screenPending;
    screenBtn.setAttribute("aria-pressed",String(screen));
    screenBtn.title=screen?"停止屏幕共享":state.privateMode?"私密会话不开放共享屏幕":"选择浏览器标签页、窗口或屏幕（逐张预览确认）";
    $("btn-video-flip").hidden=screen;
    $("btn-visual-recent").hidden=screen;
    $("video-pip").setAttribute("aria-label",screen?"共享屏幕预览（未自动发送）":"摄像头画面预览");
    $("video-badge-label").textContent=screen?"屏幕共享":"LIVE";
    $("video-badge").title=screen?"仅在输入问题后预览一张，确认才附图":"发送消息时附带当前摄像头画面";
    btn.classList.toggle("video-on", state.videoOn && !screen);
    btn.classList.toggle("video-unsupported", !ok && !state.videoOn);
    btn.setAttribute("aria-pressed", String(state.videoOn && !screen));
    $("btn-visual-recent").disabled = !state.videoOn || screen || state.privateMode || !ok;
    btn.title = screen ? "切换为摄像头，结束屏幕共享" : state.videoOn
      ? "关闭视频通话"
      : ok
        ? "开启视频通话（发消息时附带画面截图）"
        : "视频通话（当前模型不支持视觉，点击查看说明）";
    if (!ok && state.videoOn) {
      stopVideoCall();
      notify("当前模型不支持多模态视觉，已自动关闭画面共享。");
    }
  }
  function stopVideoCall(clearRemote = true) {
    const hadVideo = state.videoOn || state.videoStream || visual128.enabled;
    state.videoEpoch++; visual128.reset(); if (clearRemote && hadVideo) clearPendingVision();
    state.stopScreenWatch?.();state.stopScreenWatch=null;
    if (state.videoSource==="screen") clearSnapPreview();
    state.screenPending=false;state.videoSource="";state.videoOn = false;
    if (state.videoStream) {
      for (const t of state.videoStream.getTracks()) { try { t.stop(); } catch {} }
    }
    state.videoStream = null;
    const v = $("video-preview");
    if (v) v.srcObject = null;
    $("video-pip").hidden = true;
    $("video-pip").classList.remove("shutter");
    syncVideoButtonUI();
  }
  async function startVideoCall(facing = state.videoFacing) {
    if (!state.session) return;
    if (!canUseVideo()) {
      notify("当前语言模型不支持多模态视觉；请在「设置 → 语言模型」切换为视觉模型（如 qwen3-vl-flash / gpt-4o-mini / 本地 gemma4）或开启视觉选项后再开视频。");
      return;
    }
    if (!window.isSecureContext || !navigator.mediaDevices?.getUserMedia) {
      notify("当前浏览器环境不支持调用摄像头。");
      return;
    }
    clearFile141();
    if(state.videoSource==="screen" || state.screenPending)stopVideoCall();
    const owner = state.session, scopeEpoch = ++state.videoEpoch;
    const hadVideo = state.videoOn || state.videoStream || visual128.enabled;
    visual128.reset(); if (hadVideo) clearPendingVision();
    if (state.videoStream) {
      for (const t of state.videoStream.getTracks()) { try { t.stop(); } catch {} }
      state.videoStream = null;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: facing, width: { ideal: 640 }, height: { ideal: 480 } },
        audio: false,
      });
      if (owner !== state.session || scopeEpoch !== state.videoEpoch || !canUseVideo()) { for (const t of stream.getTracks()) t.stop(); return; }
      state.videoFacing = facing;state.videoSource="camera";
      state.videoStream = stream;
      state.videoOn = true;
      const v = $("video-preview");
      v.srcObject = stream;
      $("video-pip").classList.toggle("rear", facing === "environment");
      $("video-pip").hidden = false;
      syncVideoButtonUI();
      notify("视频通话已开启：发送消息时会附带当前画面截图。");
    } catch {
      if (owner !== state.session || scopeEpoch !== state.videoEpoch) return;
      stopVideoCall();
      notify("未获得摄像头权限或设备被占用；仍可正常文字/语音对话。");
    }
  }
  function watchScreenSession135(owner,stream) {
    return watchVisualOwner135(owner,()=>state.videoStream===stream && state.videoSource==="screen",
      ()=>{stopVideoCall();notify("无法确认当前会话，已停止屏幕共享。");});
  }
  function watchVisualOwner135(owner,stillCurrent,onLost) {
    let ctl=null,timer=null,deadline=null,ended=false;
    const current=()=>!ended && state.session===owner && stillCurrent();
    const lost=()=>{if(current())onLost();};
    async function check(){
      if(!current())return;
      if(document.hidden||!navigator.onLine){lost();return;}
      ctl=new AbortController();
      deadline=setTimeout(lost,6000); // covers stalled fetch even if navigator.onLine remains true
      try{
        const s=await apiJson("/api/session",undefined,{signal:ctl.signal});
        if(current() && (s?.device_id!==owner.device_id || s?.csrf!==owner.csrf)){lost();return;}
      }catch{lost();}
      finally{clearTimeout(deadline);ctl=null;if(current())timer=setTimeout(check,10000);}
    }
    timer=setTimeout(check,10000); // metadata only: never capture pixels on a timer
    return ()=>{ended=true;clearTimeout(timer);clearTimeout(deadline);ctl?.abort();};
  }
  async function toggleScreen135() {
    if(state.videoSource==="screen"){stopVideoCall();notify("已停止屏幕共享。");return;}
    if(!state.session || state.privateMode || state.screenPending || document.hidden || !navigator.onLine)return;
    if(!canUseVideo()){notify("当前模型未启用视觉，可继续只发送文字。");return;}
    if(!window.isSecureContext || !navigator.mediaDevices?.getDisplayMedia){notify("当前浏览器不支持屏幕选取，可继续文字交流。");return;}
    clearFile141();stopVideoCall(); const owner=state.session, epoch=++state.videoEpoch;
    state.screenPending=true;syncVideoButtonUI();
    let stream;
    try{
      // Called synchronously from the menu click up to this await. Never request system audio.
      stream=await navigator.mediaDevices.getDisplayMedia({video:true,audio:false});
      if(owner!==state.session || epoch!==state.videoEpoch || state.privateMode || document.hidden || !navigator.onLine || !canUseVideo())return;
      const videos=stream.getVideoTracks(), track=videos[0];
      if(videos.length!==1 || stream.getAudioTracks().length || track.readyState!=="live")throw Error("unsupported_display");
      state.screenPending=false;state.videoStream=stream;state.videoOn=true;state.videoSource="screen";
      const stop=()=>{if(state.videoStream===stream){stopVideoCall();notify("屏幕共享已结束；没有保持后台采集。");}};
      track.addEventListener("ended",stop,{once:true}); stream.addEventListener("inactive",stop,{once:true});
      $("video-preview").srcObject=stream;$("video-pip").classList.add("rear");$("video-pip").hidden=false;
      if(!visual128.setEnabled(true,{screen:true})){stop();return;}
      state.stopScreenWatch=watchScreenSession135(owner,stream);
      syncVideoButtonUI();notify("正在本机预览共享屏幕。发问时先核对一张截图；不会发送视频或系统声音。");
    }catch{
      if(epoch===state.videoEpoch && owner===state.session){stopVideoCall();notify("未开始屏幕共享，仍可正常输入文字。");}
    }finally{
      if(stream && stream!==state.videoStream)for(const track of stream.getTracks())try{track.stop();}catch{}
      if(epoch===state.videoEpoch && state.screenPending){state.screenPending=false;syncVideoButtonUI();}
    }
  }
  function stopScreen135() { if(state.screenPending||state.videoSource==="screen")stopVideoCall(); }
  async function toggleVideoCall() {
    if (state.videoOn && state.videoSource!=="screen") {
      stopVideoCall();
      notify("视频通话已关闭。");
    } else {
      await startVideoCall(state.videoFacing);
    }
  }
  async function captureAndStageFrame(opId, signal, lane) {
    if (!state.videoOn || !state.videoStream || !canUseVideo()) return { ok: false };
    const v = $("video-preview");
    if (!v || v.readyState < 2 || !v.videoWidth || !v.videoHeight) return { ok: false, reason: "摄像头画面未就绪" };
    const stream = state.videoStream;
    const maxEdge = 896;
    const scale = Math.min(1, maxEdge / Math.max(v.videoWidth, v.videoHeight));
    const w = Math.max(1, Math.round(v.videoWidth * scale));
    const h = Math.max(1, Math.round(v.videoHeight * scale));
    const c = document.createElement("canvas");
    c.width = w;
    c.height = h;
    const ctx = c.getContext("2d");
    if (!ctx) return { ok: false, reason: "无法创建抓拍画布" };
    ctx.drawImage(v, 0, 0, w, h);
    let blob = await new Promise(resolve => c.toBlob(resolve, "image/jpeg", 0.85));
    if (blob && blob.size > 480 * 1024) {
      blob = await new Promise(resolve => c.toBlob(resolve, "image/jpeg", 0.72));
    }
    if (!blob || blob.size < 128 || blob.size > 512 * 1024) {
      return { ok: false, reason: "截图大小超出限制" };
    }
    if (stream !== state.videoStream || !state.videoOn || signal?.aborted) return {ok:false,reason:"摄像头已切换或关闭"};
    return stageVisionBlob(opId, blob, w, h, signal, lane);
  }
  async function stageVisionBlob(opId, blob, w, h, signal, lane, paired=false) {
    if (signal?.aborted) throw new DOMException("aborted", "AbortError");
    const pip = $("video-pip");
    pip.classList.remove("shutter");
    void pip.offsetWidth;
    pip.classList.add("shutter");
    await api("/api/live/vision/frame", undefined, {
      method: "POST",
      rawHeaders: { "Content-Type": "image/jpeg", "X-Amadeus-Op": opId, "X-Amadeus-Vision-Lane": lane, Accept: "application/json" },
      rawBody: blob,
      signal,
    });
    return {
      ok: true,
      blobUrl: URL.createObjectURL(blob),
      width: w,
      height: h,
      bytes: blob.size, paired,
    };
  }

  // ---------- Expression, Provenance & Telemetry ----------
  const MODEL_FACES = ["neutral", "anger", "joy", "sadness", "shy", "shy2", "smile1", "smile2", "surprise", "unhappy"];
  const MODEL_MOTIONS = ["none", ...MODEL_FACES, "random1", "random2", "random3", "random4", "random5"];
  function setFace(face) {
    if (face === "smile") face = "smile1";
    if (!MODEL_FACES.includes(face)) return;
    clearTimeout(state.poseTimer); state.poseTimer = null;
    state.face = face;
    for (const c of $("face-chips").querySelectorAll(".chip")) {
      c.classList.toggle("active", c.dataset.face === face);
    }
    sendStage("face", face);
  }
  function setMotion(name) {
    if (!MODEL_MOTIONS.includes(name)) name = "none";
    clearTimeout(state.poseTimer); state.poseTimer = null;
    sendStage("motion", {name, revision: ++state.motionRevision});
  }
  function clearPerformance(hard = true) { if (hard) sendStage("clear", true); setMotion("none"); setFace("neutral"); resetMouth(); }
  function interruptPerformance() { state.presentationEpoch++; clearPerformance(); }
  function releasePerformanceAfter(ms) {
    clearTimeout(state.poseTimer);
    const rev = state.motionRevision;
    state.poseTimer = setTimeout(() => { if (state.autoFace && rev === state.motionRevision) clearPerformance(false); }, ms);
  }
  function updateContextPill(meta) {
    const pill = $("context-pill");
    if (!meta) {
      if (state.privateMode) {
        pill.textContent = "私密 · 不入库";
        pill.classList.add("private");
        pill.hidden = false;
      } else {
        pill.hidden = true;
      }
      return;
    }
    if (meta.private || meta.context_mode === "private") {
      const h = Number(meta.history_turns) || 0;
      pill.textContent = h > 0 ? `私密 · 内存 ${h}轮` : "私密 · 不入库";
      pill.classList.add("private");
      pill.hidden = false;
    } else if (meta.context_mode === "stateless") {
      pill.textContent = "单轮无记忆";
      pill.classList.remove("private");
      pill.hidden = false;
    } else {
      const h = Number(meta.history_turns) || 0;
      const a = Number(meta.agenda_count) || 0;
      pill.textContent = `记忆 ${h}轮 · 日程 ${a}项`;
      pill.classList.remove("private");
      pill.hidden = false;
    }
  }
  async function refreshLiveStatus() {
    if (!state.session) return;
    const owner = state.session, voiceEpoch = state.voicePolicyEpoch;
    try {
      const st = await apiJson("/api/live/status");
      if (owner !== state.session) return;
      state.liveStatus = st;
      if (typeof st.auto_speak === "boolean" && voiceEpoch === state.voicePolicyEpoch && !state.voicePolicyPending) {
        state.autoSpeak = st.auto_speak;
        renderVoiceToggle();
      }
      syncVideoButtonUI();
      $("meta-node").textContent = `${st.llm_provider || "default"} · ${st.text_model || "-"}`;
      $("meta-voice").textContent = `${st.tts_provider || "default"} · ${st.tts_voice || "-"}`;
      $("meta-asr").textContent = `${st.asr_provider || "pc_local"}${st.pc_online ? " · PC在线" : ""}`;
      $("meta-context").textContent = `${st.context_mode || "memory"} · ${st.persona || "kurisu-v5"}`;
    } catch {}
  }

  // ---------- Chat & Turn Lifecycle ----------
  async function sendChat(text) {
    const clean = text.trim();
    if (!clean || !state.session) return;
    if(file141.phase!=="empty"&&file141.phase!=="ready"){notify("图片尚未准备好，输入尚未发送。");return;}
    if(state.screenPending){notify("正在等待屏幕选择；输入尚未发送。");return;}
    ensureAudioGraph();
    stopPlayback(); clearPerformance();
    revokeTurnBlobs();
    state.ctl?.abort();
    const ctl = (state.ctl = new AbortController());
    const myEpoch = ++state.epoch, poseEpoch = state.presentationEpoch;
    const opId = crypto.randomUUID();
    state.op = opId;
    state.turn = null;
    state.parts = [];
    $("chat-send").disabled = true;
    $("chat-input").value = "";
    $("chat-input").style.height = "auto";
    const isPrivate = state.privateMode, sendOwner = state.session;
    const newEndpoint = isPrivate ? "/api/live/private/new" : "/api/current76/new";
    const showEndpoint = isPrivate ? "/api/live/private/show" : "/api/current76/show";
    setStatus(true);
    notify(isPrivate ? "私密思考中（不写入数据库）…" : "正在等待回复…");
    try {
      let snap = null;
      let snapErrMsg = "";
      const lane = isPrivate ? "private" : "ordinary";
      if(file141.phase==="ready"){
        const ver=file141.epoch;let offer,staging=false;
        try{
          offer=await file141.review({signal:ctl.signal});
          if(myEpoch!==state.epoch||ctl.signal.aborted)return;
          if(offer.choice==="cancel"){restoreUnsentDraft(clean,"未发送，已清除图片并保留输入草稿。");return;}
          if(offer.choice==="attach"){
            if(!offer.valid()||!canUseVideo())throw Error("expired_review");
            staging=true;snap=await stageVisionBlob(opId,offer.blob,offer.width,offer.height,offer.signal,lane,false);
            if(!offer.valid()||myEpoch!==state.epoch)throw Error("expired_review");
            snap.file=true;
          }
        }catch{
          if(staging)clearPendingVision(lane,opId,sendOwner);
          if(snap?.blobUrl)URL.revokeObjectURL(snap.blobUrl);
          if(myEpoch===state.epoch&&!ctl.signal.aborted)restoreUnsentDraft(clean,"本机图片未附加，本轮未发送。");
          return;
        }finally{offer?.release?.();file141.clearIf(ver);}
      }else if (state.videoOn && state.videoStream && canUseVideo()) {
        if (state.videoSource==="screen" || visual128.enabled) {
          const isScreen=state.videoSource==="screen";
          let offer;
          try {
            offer = await visual128.review({signal:ctl.signal});
            if (myEpoch !== state.epoch || ctl.signal.aborted) { clearPendingVision(lane,opId,sendOwner); return; }
            if (offer.choice === "cancel") { clearPendingVision(lane,opId,sendOwner); restoreUnsentDraft(clean,"未发送，已保留输入草稿。"); return; }
            if (offer.choice === "attach") {
              if (!offer.valid()) throw Error("expired_review");
              snap = await stageVisionBlob(opId,offer.blob,offer.width,offer.height,offer.signal,lane,offer.paired);
              if (!offer.valid() || myEpoch !== state.epoch) throw Error("expired_review");
              if(isScreen)snap.screen=true;
            }
          } catch {
            clearPendingVision(lane,opId,sendOwner);
            if(snap?.blobUrl) URL.revokeObjectURL(snap.blobUrl);
            if(isScreen && state.videoSource==="screen" && myEpoch===state.epoch)stopScreen135();
            if(myEpoch === state.epoch && !ctl.signal.aborted) restoreUnsentDraft(clean,"画面未成功附加，本轮未发送；请重新确认。");
            return;
          } finally { offer?.release?.(); }
        } else {
          try {
            const cap = await captureAndStageFrame(opId, ctl.signal, lane);
            if (cap?.ok) snap=cap;
            else if (cap?.reason) snapErrMsg=cap.reason;
          } catch (capErr) {
            clearPendingVision(lane,opId,sendOwner);
            if (myEpoch !== state.epoch) return;
            snapErrMsg = capErr?.message || "上传失败";
          }
        }
      }
      if(myEpoch !== state.epoch || ctl.signal.aborted){ clearPendingVision(lane,opId,sendOwner); if(snap?.blobUrl) URL.revokeObjectURL(snap.blobUrl); return; }
      if (snap) {
        if (state.lastSnapUrl) URL.revokeObjectURL(state.lastSnapUrl);
        fileSent141=!!snap.file;state.lastSnapUrl = snap.blobUrl;
        const kb = Math.max(1, Math.round(snap.bytes / 1024));
        state.lastSnapMeta = `${snap.file?"已附本机图片":snap.paired ? "已附前后对照" : "已发送画面"} · ${snap.width}×${snap.height} · ${kb} KB`;
        $("vision-snap-img").src = snap.blobUrl;
        $("vision-snap-meta").textContent = state.lastSnapMeta;
        $("vision-snap-bar").hidden = false;
        notify(`已附带${snap.file?"已确认的本机图片":snap.paired ? "单张前后对照图" : snap.screen ? "已确认的屏幕截图" : "当前摄像头画面"}（${snap.width}×${snap.height}，${kb} KB），正在等待回复…`);
      } else if (snapErrMsg) {
        $("vision-snap-bar").hidden = true;
        notify(`摄像头抓拍/上传失败（${snapErrMsg}），本轮仅发送文字。`);
      } else {
        $("vision-snap-bar").hidden = true;
      }
      const first = await apiJson(newEndpoint, { op_id: opId, text: clean, confirm_current_text: true }, { signal: ctl.signal });
      if (myEpoch !== state.epoch) return;
      state.turn = first.turn;
      let result = null;
      for (let i = 0; i < 80; i++) {
        result = await apiJson(showEndpoint, { turn: state.turn }, { signal: ctl.signal });
        if (myEpoch !== state.epoch) return;
        if (result.status === "done") break;
        if (!["queued", "running"].includes(result.status)) throw new Error("turn_failed");
        await new Promise(r => setTimeout(r, 280));
      }
      if (!result || result.status !== "done" || !Array.isArray(result.parts)) throw new Error("turn_timeout");
      state.parts = result.parts.map(p => ({ ja: p.ja, zh: p.zh, used: p.used === true, blobUrl: null }));
      state.lastMeta = result.meta || null;
      if (snap && state.lastSnapUrl===snap.blobUrl) {
        const suffix = result.meta?.vision === true
          ? " · 模型已接收"
          : result.meta?.vision === false
            ? " · 未附带到模型"
            : "";
        $("vision-snap-meta").textContent = state.lastSnapMeta + suffix;
        $("vision-snap-bar").hidden = false;
      }
      $("caption-zh").textContent = state.parts.map(p => p.zh).join("");
      $("caption-ja").textContent = state.parts.map(p => p.ja).join(" ");
      $("caption-ja").hidden = !state.showJa;
      $("caption-box").hidden = false;
      updateContextPill(state.lastMeta);
      const present = poseEpoch === state.presentationEpoch && state.recState === "idle" && !document.hidden;
      if (present && state.autoFace && state.lastMeta) { setFace(state.lastMeta.face || "neutral"); setMotion(state.lastMeta.motion || "none"); }
      renderSegments(-1);
      notify("");
      setStatus(false);
      if (!isPrivate) {
        refreshState();
        refreshLiveStatus();
      }
      // Auto-speak ON by default
      if (present && state.autoSpeak && state.parts.length) {
        playRange(state.parts.map((_, i) => i));
      } else if (present && state.autoFace) releasePerformanceAfter(1800);
    } catch (e) {
      if (myEpoch !== state.epoch) return;
      if (e.status === 401) { showGate("会话已失效，请重新登录。"); return; }
      clearPendingVision(isPrivate ? "private" : "ordinary", opId,sendOwner);
      setStatus(false);
      notify("本轮回复未完成；可检查网络或「设置」中的模型配置。");
    } finally {
      if (myEpoch === state.epoch) $("chat-send").disabled = false;
    }
  }

  // ---------- Custom Editable Combobox Dropdowns ----------
  function comboEls(kind) {
    return {
      wrap: document.querySelector(`.combo-wrap[data-combo="${kind}"]`),
      input: $(kind === "model" ? "set-model" : "set-voice"),
      btn: $(kind === "model" ? "combo-btn-model" : "combo-btn-voice"),
      menu: $(kind === "model" ? "combo-menu-model" : "combo-menu-voice"),
    };
  }
  function closeCombos() {
    for (const kind of ["model", "voice"]) {
      const { input, btn, menu } = comboEls(kind);
      if (menu) menu.hidden = true;
      if (input) input.setAttribute("aria-expanded", "false");
      if (btn) btn.setAttribute("aria-expanded", "false");
    }
    state.openCombo = null;
  }
  function renderComboMenu(kind, filterText = "") {
    const { input, menu } = comboEls(kind);
    const items = state.comboOptions[kind] || [];
    const q = (filterText || "").trim().toLowerCase();
    const matched = q ? items.filter(x => x.toLowerCase().includes(q)) : items;
    if (!matched.length) {
      const empty = document.createElement("div");
      empty.className = "combo-empty";
      empty.textContent = items.length ? "无匹配项，可直接保留当前输入" : "暂无预设候选，可直接手动输入";
      menu.replaceChildren(empty);
      return;
    }
    const cur = input.value.trim();
    menu.replaceChildren(...matched.map(val => {
      const opt = document.createElement("button");
      opt.type = "button";
      opt.role = "option";
      opt.className = "combo-option" + (val === cur ? " selected" : "");
      opt.setAttribute("aria-selected", String(val === cur));
      const label = document.createElement("span");
      label.textContent = val;
      opt.append(label);
      if (kind === "model" && state.settingsTab === "llm" && isVisionModel(val)) {
        const tag = document.createElement("span");
        tag.className = "combo-tag";
        tag.textContent = "视觉";
        opt.append(tag);
      }
      opt.addEventListener("pointerdown", e => {
        // Prevent input blur before selection commits
        e.preventDefault();
        input.value = val;
        closeCombos();
        input.focus();
      });
      return opt;
    }));
  }
  function openCombo(kind, showAll = false) {
    closeCombos();
    const { input, btn, menu } = comboEls(kind);
    renderComboMenu(kind, showAll ? "" : input.value);
    menu.hidden = false;
    input.setAttribute("aria-expanded", "true");
    btn.setAttribute("aria-expanded", "true");
    state.openCombo = kind;
    menu.scrollIntoView({ block: "nearest" });
  }

  // ---------- Settings Modal (Multi-Vendor + Custom API Key + PC Local) ----------
  function renderPcBanner(pc) {
    const el = $("pc-status-banner");
    if (pc?.online) {
      el.classList.add("online");
      el.textContent = `电脑节点在线（${pc.node_name || "PC"}）：LLM ${pc.llm_models.length} 个 · TTS ${pc.tts_voices.length} 音色 · ASR ${pc.asr_models.length} 个`;
    } else {
      el.classList.remove("online");
      el.textContent = "电脑节点离线（启动 Amadeus-PC-Bridge.cmd 可接入本地模型）";
    }
  }
  function populateSettingsTab(tab) {
    state.settingsTab = tab;
    if ($("speech-prefetch-row")) $("speech-prefetch-row").hidden = tab !== "tts";
    for (const k of ["llm", "tts", "asr"]) {
      $(`stab-${k}`).classList.toggle("active", k === tab);
      $(`stab-${k}`).setAttribute("aria-selected", String(k === tab));
    }
    if (!state.settingsData) return;
    const presets = state.settingsData.presets[tab] || {};
    const cur = state.settingsData[tab] || {};
    const sel = $("set-provider");
    sel.replaceChildren(...Object.entries(presets).map(([id, p]) => {
      const opt = document.createElement("option");
      opt.value = id;
      opt.textContent = p.label;
      return opt;
    }));
    sel.value = cur.provider in presets ? cur.provider : Object.keys(presets)[0];
    applySettingsPresetUI(cur);
  }
  function applySettingsPresetUI(saved = null) {
    const tab = state.settingsTab;
    const prov = $("set-provider").value;
    const preset = state.settingsData?.presets?.[tab]?.[prov] || {};
    const pc = state.settingsData?.pc || {};
    const isLocalOrDefault = prov === "server_default" || prov === "pc_local";
    $("set-url-row").hidden = isLocalOrDefault || prov === "dashscope_tts";
    $("set-key-row").hidden = isLocalOrDefault;
    $("set-model-row").hidden = prov === "server_default" || (tab === "tts" && prov === "pc_local");
    $("set-vision-row").hidden = tab !== "llm";
    $("set-voice-row").hidden = tab !== "tts" || prov === "server_default";
    $("set-lang-row").hidden = tab !== "asr";

    $("set-base-url").value = saved ? (saved.base_url || preset.base_url || "") : (preset.base_url || "");
    $("set-model").value = saved ? (saved.model || preset.model || "") : (preset.model || "");
    if (tab === "llm") {
      $("set-vision").value = saved?.vision || "auto";
    }
    if (tab === "tts") {
      $("set-voice").value = saved ? (saved.voice || preset.voice || "") : (preset.voice || "");
    }
    if (tab === "asr") {
      $("set-lang").value = saved?.language || "auto";
    }
    $("set-api-key").value = "";
    const hasKey = saved ? saved.has_key : (state.settingsData?.[tab]?.provider === prov && state.settingsData?.[tab]?.has_key);
    const hint = saved ? saved.key_hint : (state.settingsData?.[tab]?.provider === prov ? state.settingsData?.[tab]?.key_hint : "");
    $("set-api-key").placeholder = hasKey ? `已保存（${hint}），留空保留` : "粘贴 API Key…";

    // Populate custom combobox candidate arrays from presets or live PC catalog
    const models = prov === "pc_local"
      ? (tab === "llm" ? pc.llm_models || [] : tab === "asr" ? pc.asr_models || ["sensevoice-int8"] : [])
      : (Array.isArray(preset.models) && preset.models.length ? preset.models : (preset.model ? [preset.model] : []));
    const voices = prov === "pc_local"
      ? (pc.tts_voices || ["F1", "F2", "F3", "F4", "F5", "kurisu"])
      : (preset.voices || []);
    state.comboOptions.model = [...models];
    state.comboOptions.voice = [...voices];
    closeCombos();
  }
  async function loadSettings() {
    if (!state.session) return;
    $("settings-note").textContent = "正在加载设置…";
    try {
      const data = await apiJson("/api/live/settings");
      state.settingsData = data;
      renderPcBanner(data.pc);
      populateSettingsTab(state.settingsTab);
      $("settings-note").textContent = "";
    } catch {
      $("settings-note").textContent = "无法加载设置。";
    }
  }
  async function saveSettings(clearKey = false) {
    const tab = state.settingsTab;
    const body = {};
    const section = {
      provider: $("set-provider").value,
      base_url: $("set-base-url").value.trim(),
      model: $("set-model").value.trim(),
    };
    if (tab === "llm") section.vision = $("set-vision").value;
    if (tab === "tts") section.voice = $("set-voice").value.trim();
    if (tab === "asr") section.language = $("set-lang").value;
    if (clearKey) section.clear_key = true;
    else {
      const keyVal = $("set-api-key").value.trim();
      if (keyVal) section.api_key = keyVal;
    }
    body[tab] = section;
    $("settings-note").textContent = "正在保存…";
    try {
      const data = await apiJson("/api/live/settings", body);
      state.settingsData = data;
      renderPcBanner(data.pc);
      populateSettingsTab(tab);
      $("settings-note").textContent = clearKey ? "已清除密钥并保存。" : "已保存（API Key 仅保存在服务端）。";
      refreshLiveStatus();
    } catch (err) {
      $("settings-note").textContent = `保存失败：${err.message || "请检查 URL 与必填项"}`;
    }
  }

  // Opt-in, in-page follow-up. Never send system notifications.
  function renderProactiveControls() {
    const active = state.proactiveEnabled && !state.privateMode;
    $("proactive-panel").hidden = state.privateMode;
    $("proactive-toggle").textContent = active ? "关闭本次跟进" : "开启本次跟进";
    $("proactive-toggle").setAttribute("aria-pressed", String(active));
    $("proactive-toggle").disabled = state.proactiveBusy;
    for (const id of ["proactive-check", "proactive-paused"]) $(id).disabled = !active || state.proactiveBusy;
    $("proactive-diary").disabled = state.privateMode || state.proactiveBusy;
  }
  function clearProactive() {
    state.proactiveEpoch++; state.proactiveViewEpoch++;
    state.proactiveEnabled = false;
    state.proactiveBusy = false;
    state.proactiveCard = null;
    clearTimeout(state.proactiveTimer); state.proactiveTimer = null;
    $("proactive-card").replaceChildren();
    $("proactive-entries").replaceChildren();
    $("proactive-status").textContent = "本次会话默认关闭。开启后仅在普通网页会话内提示，不发送系统通知。";
    renderProactiveControls();
  }
  function proactiveButton(label, callback) {
    const button = document.createElement("button");
    button.type = "button"; button.className = "mini-btn"; button.textContent = label;
    button.addEventListener("click", callback);
    return button;
  }
  function renderProactiveCard(card, announce) {
    const previous = state.proactiveCard?.token;
    clearTimeout(state.proactiveTimer); state.proactiveTimer = null;
    state.proactiveCard = card || null;
    const target = $("proactive-card"); target.replaceChildren();
    if (!card) { if ($("dock-notice").textContent === "Amadeus 有一条日程跟进，可在日程簿查看。") notify(""); return; }
    const lifetime = Number(card.expires) * 1000 - Date.now();
    if (!(lifetime > 0)) { state.proactiveCard = null; return; }
    state.proactiveTimer = setTimeout(() => renderProactiveCard(null, false), Math.min(lifetime, 900000));
    const row = document.createElement("div"); row.className = "list-item";
    const main = document.createElement("div"); main.className = "list-item-main";
    const name = document.createElement("strong"); name.textContent = card.title;
    const date = document.createElement("small"); date.textContent = `当前安排 ${card.current_date}` + (card.original_date && card.original_date !== card.current_date ? ` · 原定 ${card.original_date}` : "");
    main.append(name, date);
    const actions = document.createElement("div"); actions.className = "list-item-actions";
    actions.append(proactiveButton("忽略本次", () => proactiveAction("dismiss", {card: card.token})), proactiveButton("暂停跟进", () => proactiveAction("pause", {card: card.token})));
    row.append(main, actions); target.append(row);
    if (announce && previous !== card.token && !$("modal-agenda").open) notify("Amadeus 有一条日程跟进，可在日程簿查看。");
  }
  function renderProactiveEntries(action, entries) {
    const area = $("proactive-entries"); area.replaceChildren();
    if (!entries?.length) {
      const empty = document.createElement("div"); empty.className = "empty-hint";
      empty.textContent = action === "diary" ? "今天暂无可核对的有效日程操作。" : "暂无仍有效的暂停日程。";
      area.append(empty); return;
    }
    for (const e of entries) {
      const item = document.createElement("div"); item.className = "list-item";
      const main = document.createElement("div"); main.className = "list-item-main";
      const title = document.createElement("strong"); title.textContent = e.title;
      const detail = document.createElement("small");
      detail.textContent = `${e.kind === "revised" ? "今日已修订" : e.kind === "created" ? "今日新增" : "当前安排"} · ${e.current_date}` + (e.original_date && e.original_date !== e.current_date ? ` · 原定 ${e.original_date}` : "");
      main.append(title, detail); item.append(main);
      if (action === "paused") item.append(proactiveButton("恢复跟进", () => proactiveAction("resume", {id: e.id, op_id: e.op_id})));
      area.append(item);
    }
  }
  async function proactiveAction(action, extra = {}, automatic = false, retried = false) {
    if (!state.session || state.privateMode || state.proactiveBusy) return;
    const epoch = state.proactiveEpoch, owner = state.session, revision = state.app?.revision;
    const manualList = action === "diary" || action === "paused", view = state.proactiveViewEpoch;
    const listOpen = () => view === state.proactiveViewEpoch && $("modal-agenda").open;
    let reread = false;
    state.proactiveBusy = true; renderProactiveControls();
    try {
      const result = await apiJson("/api/live/proactive", {action, mode: "normal", ...extra});
      if (epoch !== state.proactiveEpoch || state.privateMode || owner !== state.session) {
        if (state.privateMode && state.session) apiJson("/api/live/proactive", {action: "disable", mode: "private"}).catch(() => {});
        return;
      }
      state.proactiveEnabled = result.enabled === true;
      $("proactive-status").textContent = result.reason === "quiet" ? "静默时段，不主动打扰。" : state.proactiveEnabled ? "已开启本次会话的主动跟进，仅根据有效日程提出建议。" : "本次会话跟进已关闭。";
      if (["next", "enable", "pause", "dismiss", "disable", "resume"].includes(action)) renderProactiveCard(revision === state.app?.revision ? result.card : null, automatic);
      if (manualList && listOpen()) {
        if (revision === state.app?.revision) renderProactiveEntries(action, result.entries);
        else {
          // Never display entries validated against an obsolete view. Retry the human's
          // selected list once, not the unrelated suggestion ("next") endpoint.
          $("proactive-entries").replaceChildren();
          reread = !retried;
          $("proactive-status").textContent = reread ? "日程已更新，正在重新核对列表。" : "日程仍在变化，请重新点击查看列表。";
        }
      }
      if (["disable", "resume", "pause", "dismiss"].includes(action)) $("proactive-entries").replaceChildren();
    } catch (e) {
      if (epoch === state.proactiveEpoch && !state.privateMode && owner === state.session) {
        if (e.status === 401) { showGate("会话已失效，请重新登录。"); return; }
        renderProactiveCard(null, false);
        $("proactive-entries").replaceChildren();
        $("proactive-status").textContent = "跟进暂不可用；请在日程簿重试。";
      }
    } finally {
      if (epoch === state.proactiveEpoch) { state.proactiveBusy = false; renderProactiveControls(); }
    }
    if (epoch !== state.proactiveEpoch || owner !== state.session || state.privateMode) return;
    if (manualList) {
      if (reread && listOpen() && (action === "diary" || state.proactiveEnabled)) await proactiveAction(action, extra, false, true);
      return;
    }
    if (state.proactiveEnabled && (["enable", "resume"].includes(action) || revision !== state.app?.revision)) await proactiveAction("next");
  }
  function tickProactive() {
    if (state.proactiveCard && Number(state.proactiveCard.expires) <= Date.now() / 1000) renderProactiveCard(null, false);
    if (state.proactiveEnabled && !state.privateMode && state.session && document.visibilityState === "visible" && !$("modal-agenda").open) proactiveAction("next", {}, true);
  }
  document.addEventListener("visibilitychange", tickProactive);
  window.setInterval(tickProactive, 60000);

  // ---------- Agenda, History, Memory & Devices ----------
  async function refreshState() {
    if (!state.session) return;
    const owner = state.session, epoch = state.epoch;
    try {
      const s = await apiJson("/api/state");
      if (owner !== state.session || epoch !== state.epoch) return;
      // Concurrent reads of this same authenticated replica may arrive out of order.
      // A lower revision cannot supersede a newer snapshot already shown to the user.
      if (state.app && s.revision < state.app.revision) return;
      if (state.app && s.revision !== state.app.revision) {
        if ($("modal-agenda").open && $("proactive-entries").childElementCount)
          $("proactive-status").textContent = "日程已更新，请重新点击查看列表。";
        $("proactive-entries").replaceChildren();
        renderProactiveCard(null, false);
      }
      state.app = s;
      reflection127.revisionChanged(s.revision);
      if (state.memoryRevision !== null && s.revision !== state.memoryRevision) {
        clearMemoryQuery();
        $("memory-meta").textContent = "来源已变化，请重新检索。";
      }
      renderAgenda();
      renderHistory();
      tickProactive();
      if (!state.privateMode && !state.turn && Array.isArray(s.messages) && s.messages.length) {
        const lastAssistant = [...s.messages].reverse().find(m => m.role === "assistant");
        if (lastAssistant) {
          $("caption-zh").textContent = lastAssistant.text.includes("｜")
            ? lastAssistant.text.split("｜").slice(1).join("｜")
            : lastAssistant.text;
          $("caption-ja").textContent = lastAssistant.text.includes("｜")
            ? lastAssistant.text.split("｜")[0]
            : "";
          $("caption-ja").hidden = !state.showJa || !$("caption-ja").textContent;
          $("caption-box").hidden = false;
          $("segment-strip").hidden = true;
          updateContextPill(null);
        }
      }
    } catch (e) {
      if (e.status === 401) showGate("会话已失效，请重新登录。");
    }
  }
  function renderAgenda() {
    const list = $("agenda-list");
    const items = [...(state.app?.agenda || [])].sort((a, b) => a.date.localeCompare(b.date));
    if (!items.length) { list.innerHTML = '<div class="empty-hint">暂无日程，上方可直接添加。</div>'; return; }
    list.replaceChildren(...items.map(item => {
      const row = document.createElement("div"); row.className = "list-item";
      const main = document.createElement("div"); main.className = "list-item-main";
      const t = document.createElement("strong"); t.textContent = item.title;
      const d = document.createElement("small"); d.textContent = item.date;
      main.append(t, d);
      const act = document.createElement("div"); act.className = "list-item-actions";
      const edit = document.createElement("button"); edit.type = "button"; edit.className = "mini-btn"; edit.textContent = "编辑";
      edit.addEventListener("click", () => {
        state.editId = item.id;
        $("agenda-title").value = item.title;
        $("agenda-date").value = item.date;
        $("agenda-cancel-edit").hidden = false;
        $("agenda-title").focus();
      });
      const hist = document.createElement("button"); hist.type = "button"; hist.className = "mini-btn"; hist.textContent = "版本";
      hist.addEventListener("click", () => loadVersions(item.id));
      const del = document.createElement("button"); del.type = "button"; del.className = "mini-btn danger"; del.innerHTML = '<svg class="icon-sm"><use href="#i-trash"/></svg>';
      del.addEventListener("click", async () => { await apiJson("/api/delete", { op_id: crypto.randomUUID(), id: item.id }); refreshState(); });
      act.append(edit, hist, del);
      row.append(main, act);
      return row;
    }));
  }
  async function loadVersions(id) {
    try {
      const r = await apiJson("/api/history", { id });
      $("versions-list").replaceChildren(...(r.history || []).map(v => {
        const li = document.createElement("li");
        li.textContent = `${v.date} · ${v.title}${v.current ? "（当前）" : ""}`;
        return li;
      }));
      $("agenda-versions").hidden = false;
    } catch {}
  }
  function renderHistory() {
    const q = $("history-filter").value.trim().toLowerCase();
    const list = $("history-list");
    const msgs = (state.app?.messages || []).filter(m => !q || m.text.toLowerCase().includes(q));
    if (!msgs.length) { list.innerHTML = '<div class="empty-hint">暂无匹配的对话记录。</div>'; return; }
    list.replaceChildren(...msgs.map(m => {
      const b = document.createElement("div"); b.className = "msg-bubble " + m.role;
      const s = document.createElement("small"); s.textContent = m.role === "user" ? "YOU" : "AMADEUS";
      const p = document.createElement("p");
      p.textContent = m.role === "assistant" && m.text.includes("｜") ? m.text.split("｜").slice(1).join("｜") : m.text;
      b.append(s, p);
      if (m.role === "assistant" && m.text.includes("｜")) {
        const ja = document.createElement("p"); ja.className = "ja-line"; ja.lang = "ja"; ja.textContent = m.text.split("｜")[0];
        b.append(ja);
      }
      return b;
    }));
    list.scrollTop = list.scrollHeight;
  }
  const reflection127 = window.AmadeusReflection127.create({apiJson,getSession:()=>state.session,isPrivate:()=>state.privateMode,getRevision:()=>state.app?.revision,onUnauthorized:()=>showGate("会话已失效，请重新登录。")});
  function switchHistoryTab(tab) {
    if(state.privateMode && tab === "reflection")tab="log";
    state.activeTab = tab;
    for(const key of ["log","memory","reflection"]){
      const active=key===tab;
      $("tab-"+key).classList.toggle("active",active);$("tab-"+key).setAttribute("aria-selected",String(active));
      $("panel-"+key).hidden=!active;
    }
    if(tab==="reflection"){clearMemoryQuery();reflection127.open();}
    else {reflection127.clear();if(tab==="memory") runMemoryQuery();}
  }
  function clearMemoryQuery() {
    state.memoryEpoch++; state.memoryCursor = null; state.memoryRevision = null;
    state.memoryTurnCount = 0; state.memoryAgendaCount = 0;
    $("memory-more").hidden = true; $("memory-more").disabled = false;
    $("memory-agenda-list").replaceChildren(); $("memory-turns-list").replaceChildren();
    $("memory-meta").textContent = "";
  }
  function memoryTurnElement(turn) {
    const b = document.createElement("div"); b.className = "msg-bubble assistant";
    const src = document.createElement("small"); src.textContent = `ORIGIN · ${String(turn.origin || "").toUpperCase()} · ${String(turn.op_id || "").slice(0, 8)}`;
    const u = document.createElement("p"); u.textContent = `你：${turn.user_text}`;
    const answer = document.createElement("p"); answer.className = "ja-line"; answer.textContent = `Amadeus：${turn.assistant_zh}`;
    b.append(src, u, answer); return b;
  }
  function memoryAgendaElement(item) {
    const row = document.createElement("div"); row.className = "list-item";
    const main = document.createElement("div"); main.className = "list-item-main";
    const title = document.createElement("strong"); title.textContent = item.title;
    if (item.revised && item.original_date !== item.current_date) {
      const badge = document.createElement("span"); badge.className = "badge-revised";
      badge.textContent = `原定 ${item.original_date} → ${item.current_date}`; title.append(badge);
    }
    const date = document.createElement("small"); date.textContent = `当前 ${item.current_date} · 来源节点 ${item.origin}`;
    main.append(title, date);
    if (item.timeline?.length || item.linked_turns?.length) {
      const details = document.createElement("details");
      const summary = document.createElement("summary"); summary.textContent = "修订与关联原文"; details.append(summary);
      for (const v of item.timeline || []) {
        const line = document.createElement("small"); line.textContent = `${v.kind === "created" ? "原定" : "修订"} ${v.date} · ${v.origin} · ${String(v.op_id).slice(0,8)}${v.current ? " · 当前" : ""}`;
        details.append(line, document.createElement("br"));
      }
      if (item.timeline_truncated) { const hint = document.createElement("small"); hint.textContent = "仅显示原始与近期修订，完整历史见日程簿。"; details.append(hint); }
      for (const t of item.linked_turns || []) details.append(memoryTurnElement(t));
      main.append(details);
    }
    row.append(main); return row;
  }
  async function runMemoryQuery(more = false) {
    if (!state.session || state.privateMode) return;
    const q = $("memory-query").value.trim();
    if (more && (!state.memoryCursor || state.memoryQuery !== q)) return;
    if (!more) { clearMemoryQuery(); state.memoryQuery = q; }
    const epoch = ++state.memoryEpoch, cursor = more ? state.memoryCursor : null;
    $("memory-more").disabled = true;
    $("memory-meta").textContent = "正在检索…";
    try {
      const body = {query: q}; if (cursor) body.cursor = cursor;
      const res = await apiJson("/api/live/memory/query", body);
      if (epoch !== state.memoryEpoch || state.privateMode || !state.session) return;
      if (more && state.memoryRevision !== res.revision) throw new Error("stale_memory_cursor");
      state.memoryRevision = res.revision; state.memoryCursor = res.next_cursor || null;
      const aList = $("memory-agenda-list"), tList = $("memory-turns-list");
      if (!more) {
        state.memoryAgendaCount = res.agenda.length;
        if (!res.agenda.length) aList.innerHTML = '<div class="empty-hint">无匹配的有效日程。</div>';
        else aList.replaceChildren(...res.agenda.map(memoryAgendaElement));
        if (!res.turns.length) tList.innerHTML = '<div class="empty-hint">无匹配的普通对话原文。</div>';
        else tList.replaceChildren(...res.turns.map(memoryTurnElement));
      } else {
        if (state.memoryTurnCount === 0 && res.turns.length) tList.replaceChildren();
        tList.append(...res.turns.map(memoryTurnElement));
      }
      state.memoryTurnCount += res.turns.length;
      $("memory-meta").textContent = `修订 ${res.revision} · 匹配日程 ${state.memoryAgendaCount} 项 · 原文依据 ${state.memoryTurnCount} 轮`;
      $("memory-more").hidden = !state.memoryCursor;
    } catch (e) {
      if (epoch !== state.memoryEpoch || state.privateMode || !state.session) return;
      if (e.status === 401) { showGate("会话已失效，请重新登录。"); return; }
      clearMemoryQuery();
      $("memory-meta").textContent = "记忆可能已变化或数据库水位异常，请重新检索。";
    } finally { if (epoch === state.memoryEpoch) $("memory-more").disabled = false; }
  }
  async function setPrivateMode(enabled) {
    const on = Boolean(enabled);
    if (state.privateMode === on) return;
    resetSpeechPrefetch();
    clearFile141();clearPendingVision(); stopVideoCall(); reflection127.clear();
    state.ctl?.abort(); state.epoch++;
    stopPlayback(); interruptPerformance(); releaseMic(); setMicUI("idle"); revokeTurnBlobs();
    state.turn = null; state.parts = []; state.lastMeta = null;
    if (!on) { try { await apiJson("/api/live/private/stop", { clear: true }); } catch {} }
    state.privateMode = on;
    $("chat-send").disabled = false;
    $("chat-input").value = ""; $("chat-input").style.height = "auto";
    syncVideoButtonUI();
    $("tab-reflection").disabled = on;
    if (on && state.activeTab === "reflection") switchHistoryTab("log");
    if (on && (state.proactiveEnabled || state.proactiveBusy)) apiJson("/api/live/proactive", {action: "disable", mode: "private"}).catch(() => {});
    clearProactive();
    clearMemoryQuery();
    $("memory-query").value = "";
    document.body.classList.toggle("private-mode", on);
    $("private-pill").hidden = !on;
    $("btn-private").classList.toggle("active", on);
    $("btn-private").setAttribute("aria-pressed", String(on));
    $("chat-input").placeholder = on ? "私密会话（不入库、不留历史）… (Enter 发送)" : "输入消息… (Enter 发送)";
    $("caption-zh").textContent = ""; $("caption-ja").textContent = "";
    $("segment-strip").hidden = true; $("caption-box").hidden = true;
    updateContextPill(null);
    clearPerformance();
    setStatus(false);
    notify(on ? "已进入私密会话：对话仅留内存，退出即清除。" : "已退出私密会话并清空临时记忆。");
    if (!on) refreshState();
  }
  async function refreshDevices() {
    try {
      const r = await apiJson("/api/devices");
      $("device-list").replaceChildren(...(r.devices || []).map(d => {
        const row = document.createElement("div"); row.className = "list-item";
        const main = document.createElement("div"); main.className = "list-item-main";
        const t = document.createElement("strong"); t.textContent = d.name;
        const s = document.createElement("small"); s.textContent = d.current ? "当前设备" : "已登录的其他浏览器";
        main.append(t, s);
        const btn = document.createElement("button"); btn.type = "button"; btn.className = "mini-btn danger"; btn.textContent = "撤销";
        btn.addEventListener("click", async () => {
          await apiJson("/api/revoke", { id: d.id });
          if (d.current) { await clearAvatarCache(); showGate("当前设备已撤销，请重新登录。"); }
          else refreshDevices();
        });
        row.append(main, btn); return row;
      }));
    } catch {}
  }

  // ---------- Auth Transitions ----------
  function showGate(msg = "") {
    resetSpeechPrefetch();
    if (state.privateMode) apiJson("/api/live/private/stop", { clear: true }).catch(() => {});
    state.ctl?.abort(); state.epoch++;
    clearFile141();releaseMic(); setMicUI("idle"); stopVideoCall(false); closeCombos();
    stopPlayback(); interruptPerformance(); revokeTurnBlobs(); closeStageFrame(); setMenuOpen(false);
    state.session = null; state.app = null; state.privateMode = false;
    reflection127.clear(); $("tab-reflection").disabled = false;
    clearProactive();
    clearMemoryQuery();
    $("memory-query").value = "";
    state.turn = null; state.op = null; state.parts = []; state.lastMeta = null;
    $("chat-input").value = ""; $("chat-send").disabled = false;
    document.body.classList.remove("private-mode");
    $("private-pill").hidden = true;
    $("btn-private").classList.remove("active");
    $("btn-private").setAttribute("aria-pressed", "false");
    $("context-pill").hidden = true;
    for (const d of document.querySelectorAll("dialog[open]")) d.close();
    $("stage-app").hidden = true; $("gate").hidden = false;
    ensureDeviceNameInput();
    $("login-status").textContent = msg; $("password").value = "";
  }
  function enterStage(session) {
    resetSpeechPrefetch();
    state.session = session;
    $("gate").hidden = true; $("stage-app").hidden = false;
    $("agenda-date").value = todayISO();
    renderVoiceToggle();
    setStatus(false);
    refreshState();
    refreshLiveStatus();
    refreshDevices();
    tryAutoLoadServerAvatar();
  }

  // ---------- Event Wiring ----------
  $("login-form").addEventListener("submit", async e => {
    e.preventDefault();
    $("login-btn").disabled = true;
    $("login-status").textContent = "正在验证身份…";
    try {
      const deviceName = $("device-name").value.trim() || defaultDeviceName();
      const password = $("password").value;
      $("device-name").value = deviceName;
      const s = await apiJson("/api/login", { device_name: deviceName, password });
      saveDeviceName(deviceName);
      if (window.PasswordCredential && navigator.credentials && typeof navigator.credentials.store === "function") {
        try {
          const cred = new window.PasswordCredential({ id: "amadeus", name: "Amadeus", password });
          navigator.credentials.store(cred).catch(() => {});
        } catch {}
      }
      enterStage(s);
    } catch (err) {
      $("login-status").textContent = err.status === 401 ? "口令不正确，请重试。" : "登录失败，请检查连接。";
    } finally {
      $("login-btn").disabled = false;
    }
  });
  $("chat-form").addEventListener("submit", e => { e.preventDefault(); sendChat($("chat-input").value); });
  $("chat-input").addEventListener("keydown", e => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); $("chat-form").requestSubmit(); }
  });
  $("chat-input").addEventListener("input", () => {
    const el = $("chat-input"); el.style.height = "auto"; el.style.height = Math.min(el.scrollHeight, 120) + "px";
  });

  $("btn-mic").addEventListener("click", toggleMic);
  $("btn-voice-toggle").addEventListener("click", () => {
    state.autoSpeak = !state.autoSpeak;
    renderVoiceToggle();
    const owner = state.session, enabled = state.autoSpeak;
    state.voicePolicyEpoch++; state.voicePolicyPending++;
    state.voicePolicyQueue = state.voicePolicyQueue.catch(() => {}).then(async () => {
      if (owner !== state.session) return;
      try { await apiJson("/api/live/settings", { auto_speak: enabled }); }
      catch { if (owner === state.session) notify("语音开关已本地生效，保存设置失败。"); }
    }).finally(() => { state.voicePolicyPending--; });
    if (!state.autoSpeak) {
      stopPlayback("自动朗读已关闭。"); interruptPerformance();
    } else if (state.turn && state.parts.length && !state.playing) {
      playRange(state.parts.map((_, i) => i));
    }
  });
  $("btn-stop").addEventListener("click", () => { stopPlayback("已停止朗读。"); interruptPerformance(); });
  $("btn-lang").addEventListener("click", () => {
    state.showJa = !state.showJa;
    $("caption-ja").hidden = !state.showJa || !$("caption-ja").textContent;
  });

  $("stage-prompt").addEventListener("click", async () => { await tryAutoLoadServerAvatar(); if (!state.frame) openStageFrame(); });
  $("a-open").addEventListener("click", async () => { await tryAutoLoadServerAvatar(); if (!state.frame) openStageFrame(); });
  $("a-close").addEventListener("click", closeStageFrame);
  $("a-clear-cache").addEventListener("click", async () => {
    await clearAvatarCache();
    $("a-note").textContent = "已清除浏览器角色缓存，下次载入将重新拉取。";
  });
  $("face-chips").addEventListener("click", e => { const btn = e.target.closest("[data-face]"); if (btn) setFace(btn.dataset.face); });
  $("motion-chips").addEventListener("click", e => { const btn = e.target.closest("[data-motion]"); if (btn) setMotion(btn.dataset.motion); });
  $("auto-face").addEventListener("change", () => { state.autoFace = $("auto-face").checked; if (!state.autoFace) clearPerformance(); });
  $("zoom-range").addEventListener("input", () => {
    const pct = Number($("zoom-range").value);
    state.zoom = pct / 100; $("zoom-val").textContent = pct + "%"; sendStage("zoom", state.zoom);
  });

  $("btn-private").addEventListener("click", () => { setMenuOpen(false); setPrivateMode(!state.privateMode); });
  $("btn-file141").addEventListener("click",()=>pickFile141(false));
  $("btn-video147").addEventListener("click",()=>pickFile141(true));
  $("file141-remove").addEventListener("click",()=>{clearFile141();notify("本机图片已移除，文字未发送。");});
  $("btn-screen").addEventListener("click",()=>{setMenuOpen(false);toggleScreen135();});
  $("btn-video").addEventListener("click", () => { setMenuOpen(false); toggleVideoCall(); });
  $("btn-visual-recent").addEventListener("click", () => {if(state.videoSource!=="screen")visual128.setEnabled(!visual128.enabled);});
  $("btn-video-close").addEventListener("click", () => { stopVideoCall(); notify("视频通话已关闭。"); });
  $("btn-video-flip").addEventListener("click", () => {
    if(state.videoSource==="screen")return;
    const next = state.videoFacing === "user" ? "environment" : "user";
    startVideoCall(next);
  });
  const openSnapModal = () => {
    if (!state.lastSnapUrl) return;
    $("snap-full-img").src = state.lastSnapUrl;
    $("snap-full-meta").textContent = state.lastSnapMeta;
    $("modal-snap").showModal();
  };
  $("vision-snap-bar").addEventListener("click", openSnapModal);
  $("vision-snap-bar").addEventListener("keydown", e => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openSnapModal(); }
  });
  $("btn-avatar").addEventListener("click", () => { setMenuOpen(false); $("modal-avatar").showModal(); });
  $("btn-agenda").addEventListener("click", () => { setMenuOpen(false); refreshState(); $("modal-agenda").showModal(); });
  $("modal-agenda").addEventListener("close", () => $("proactive-entries").replaceChildren());
  $("proactive-toggle").addEventListener("click", () => proactiveAction(state.proactiveEnabled ? "disable" : "enable"));
  $("proactive-check").addEventListener("click", () => proactiveAction("next"));
  $("proactive-diary").addEventListener("click", () => proactiveAction("diary"));
  $("proactive-paused").addEventListener("click", () => proactiveAction("paused"));
  $("modal-agenda").addEventListener("close", () => {
    ++state.proactiveViewEpoch;
    $("proactive-entries").replaceChildren();
  });

  $("btn-history").addEventListener("click", () => { setMenuOpen(false); refreshState(); switchHistoryTab(state.activeTab); $("modal-history").showModal(); });
  $("btn-settings").addEventListener("click", () => { setMenuOpen(false); loadSettings(); $("modal-settings").showModal(); });
  $("btn-devices").addEventListener("click", () => { setMenuOpen(false); refreshLiveStatus(); refreshDevices(); $("modal-devices").showModal(); });
  $("context-pill").addEventListener("click", () => { if (!state.privateMode) { switchHistoryTab("memory"); $("modal-history").showModal(); } });

  $("tab-log").addEventListener("click", () => switchHistoryTab("log"));
  $("tab-memory").addEventListener("click", () => switchHistoryTab("memory"));
  $("tab-reflection").addEventListener("click", () => switchHistoryTab("reflection"));
  $("memory-form").addEventListener("submit", e => { e.preventDefault(); runMemoryQuery(); });
  $("memory-more").addEventListener("click", () => runMemoryQuery(true));
  $("memory-query").addEventListener("input", () => { if ($("memory-query").value.trim() !== state.memoryQuery) clearMemoryQuery(); });

  for (const k of ["llm", "tts", "asr"]) {
    $(`stab-${k}`).addEventListener("click", () => populateSettingsTab(k));
  }
  $("set-provider").addEventListener("change", () => applySettingsPresetUI(null));
  $("settings-form").addEventListener("submit", e => { e.preventDefault(); saveSettings(false); });
  $("set-clear-key").addEventListener("click", () => saveSettings(true));
  $("set-reset-default").addEventListener("click", () => {
    const def = state.settingsTab === "asr" ? "pc_local" : "server_default";
    $("set-provider").value = def;
    applySettingsPresetUI(null);
    saveSettings(true);
  });

  for (const kind of ["model", "voice"]) {
    const { wrap, input, btn } = comboEls(kind);
    btn.addEventListener("click", e => {
      e.stopPropagation();
      if (state.openCombo === kind) closeCombos();
      else { openCombo(kind, true); input.focus(); }
    });
    input.addEventListener("focus", () => openCombo(kind, true));
    input.addEventListener("input", () => openCombo(kind, false));
    wrap.addEventListener("keydown", e => {
      if (e.key === "Escape" && state.openCombo === kind) {
        e.preventDefault();
        e.stopPropagation();
        closeCombos();
      }
    });
  }
  $("modal-settings").addEventListener("click", e => {
    if (state.openCombo && !e.target.closest(".combo-wrap")) closeCombos();
  });
  $("modal-settings").addEventListener("close", closeCombos);

  for (const b of document.querySelectorAll("[data-close]")) b.addEventListener("click", () => $(b.dataset.close).close());
  for (const dlg of document.querySelectorAll("dialog")) dlg.addEventListener("click", e => { if (e.target === dlg) dlg.close(); });

  $("agenda-form").addEventListener("submit", async e => {
    e.preventDefault();
    const payload = { op_id: crypto.randomUUID(), title: $("agenda-title").value.trim(), date: $("agenda-date").value };
    if (state.editId !== null) payload.id = state.editId;
    if (!payload.title || !payload.date) return;
    await apiJson("/api/agenda", payload);
    state.editId = null; $("agenda-title").value = ""; $("agenda-date").value = todayISO(); $("agenda-cancel-edit").hidden = true;
    refreshState();
  });
  $("agenda-cancel-edit").addEventListener("click", () => {
    state.editId = null; $("agenda-title").value = ""; $("agenda-date").value = todayISO(); $("agenda-cancel-edit").hidden = true;
  });
  $("versions-close").addEventListener("click", () => { $("agenda-versions").hidden = true; });
  $("history-filter").addEventListener("input", renderHistory);
  $("btn-logout").addEventListener("click", async () => { try { await apiJson("/api/logout", {}); } catch {} showGate("已安全退出。"); });

  addEventListener("keydown", e => {
    if (e.key === "Escape") {
      if (state.playing) stopPlayback("已停止朗读。");
      else if ($("btn-menu").getAttribute("aria-expanded") === "true") setMenuOpen(false);
      interruptPerformance();
    }
  });
  window.addEventListener("offline",()=>{clearFile141();stopScreen135();});
  document.addEventListener("visibilitychange", () => { if (document.hidden) { clearFile141();stopScreen135();stopPlayback(); interruptPerformance(); } else pumpMouth(); });
  addEventListener("pagehide", () => { clearFile141();releaseMic(); stopVideoCall(); stopPlayback(); revokeTurnBlobs(); closeStageFrame(); });

  renderVoiceToggle();
  ensureDeviceNameInput();
  apiJson("/api/session").then(enterStage).catch(() => showGate(""));
})();

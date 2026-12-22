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

  const state = {
    session: null,
    app: null,
    liveStatus: null,
    settingsData: null,
    settingsTab: "llm",
    privateMode: false,
    autoFace: true,
    autoSpeak: true,
    activeTab: "log",
    epoch: 0,
    turn: null,
    op: null,
    parts: [],
    lastMeta: null,
    showJa: false,
    editId: null,
    ctl: null,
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
    videoStream: null,
    videoFacing: "user",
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
    resetMouth();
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
      stopPlayback("已停止朗读。");
    }
  });

  // ---------- Voice Playback (Single & Whole-turn Sequential + Auto-Speak) ----------
  function clearAudio() {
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
  async function fetchSegmentWav(index, runId) {
    const p = state.parts[index];
    if (!p) throw new Error("missing_part");
    if (p.blobUrl) return p.blobUrl;
    if (p.used) return null;
    const speakEndpoint = state.privateMode ? "/api/live/private/speak" : "/api/current76/speak";
    const r = await api(speakEndpoint, { turn: state.turn, index, consent: CONSENT });
    if (runId !== state.playRun) return null;
    const blob = await r.blob();
    if (runId !== state.playRun || !blob.size) return null;
    p.used = true;
    p.blobUrl = URL.createObjectURL(blob);
    return p.blobUrl;
  }
  async function playRange(indices) {
    if (!state.turn || !indices.length) return;
    ensureAudioGraph();
    stopPlayback();
    const runId = ++state.playRun;
    state.playing = true;
    $("btn-stop").hidden = false;
    setStatus(true);
    try {
      for (const idx of indices) {
        if (runId !== state.playRun) return;
        const p = state.parts[idx];
        $("seg-indicator").hidden = false;
        $("seg-indicator").textContent = `${idx + 1}/${state.parts.length}`;
        renderSegments(idx);
        const url = await fetchSegmentWav(idx, runId);
        if (runId !== state.playRun) return;
        if (!url) continue;
        $("caption-ja").textContent = p.ja;
        await new Promise((resolve, reject) => {
          const done = () => { audio.onended = null; audio.onerror = null; resolve(); };
          audio.onended = done;
          audio.onerror = () => { done(); reject(new Error("audio_error")); };
          audio.src = url;
          audio.play().catch(err => reject(err));
        });
      }
      if (runId === state.playRun) {
        stopPlayback("");
        $("seg-indicator").hidden = true;
        renderSegments(-1);
      }
    } catch (err) {
      if (runId === state.playRun) {
        const msg = err?.name === "NotAllowedError"
          ? "浏览器阻止了自动播放；点击语音图标或段号播放。"
          : (err?.status === 503 || err?.message === "pc_offline")
            ? "语音服务暂不可用（如用电脑本地音色，请确认 Amadeus-PC-Bridge.cmd 已启动在线）；可检查「设置 → 语音」或点击段号重试。"
            : "语音播放未完成；可点击段号重试。";
        stopPlayback(msg);
      }
    }
  }
  function revokeTurnBlobs() {
    for (const p of state.parts) {
      if (p.blobUrl) URL.revokeObjectURL(p.blobUrl);
    }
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
    stopPlayback();
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { channelCount: 1, echoCancellation: true }, video: false });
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
    btn.classList.toggle("video-on", state.videoOn);
    btn.classList.toggle("video-unsupported", !ok && !state.videoOn);
    btn.setAttribute("aria-pressed", String(state.videoOn));
    btn.title = state.videoOn
      ? "关闭视频通话"
      : ok
        ? "开启视频通话（发消息时附带画面截图）"
        : "视频通话（当前模型不支持视觉，点击查看说明）";
    if (!ok && state.videoOn) {
      stopVideoCall();
      notify("当前模型不支持多模态视觉，已自动关闭摄像头。");
    }
  }
  function stopVideoCall() {
    state.videoOn = false;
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
    if (state.videoStream) {
      for (const t of state.videoStream.getTracks()) { try { t.stop(); } catch {} }
      state.videoStream = null;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: facing, width: { ideal: 640 }, height: { ideal: 480 } },
        audio: false,
      });
      state.videoFacing = facing;
      state.videoStream = stream;
      state.videoOn = true;
      const v = $("video-preview");
      v.srcObject = stream;
      $("video-pip").classList.toggle("rear", facing === "environment");
      $("video-pip").hidden = false;
      syncVideoButtonUI();
      notify("视频通话已开启：发送消息时会附带当前画面截图。");
    } catch {
      stopVideoCall();
      notify("未获得摄像头权限或设备被占用；仍可正常文字/语音对话。");
    }
  }
  async function toggleVideoCall() {
    if (state.videoOn) {
      stopVideoCall();
      notify("视频通话已关闭。");
    } else {
      await startVideoCall(state.videoFacing);
    }
  }
  async function captureAndStageFrame(opId, signal) {
    if (!state.videoOn || !state.videoStream || !canUseVideo()) return { ok: false };
    const v = $("video-preview");
    if (!v || v.readyState < 2 || !v.videoWidth || !v.videoHeight) return { ok: false, reason: "摄像头画面未就绪" };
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
    const pip = $("video-pip");
    pip.classList.remove("shutter");
    void pip.offsetWidth;
    pip.classList.add("shutter");
    await api("/api/live/vision/frame", undefined, {
      method: "POST",
      rawHeaders: { "Content-Type": "image/jpeg", "X-Amadeus-Op": opId, Accept: "application/json" },
      rawBody: blob,
      signal,
    });
    return {
      ok: true,
      blobUrl: URL.createObjectURL(blob),
      width: w,
      height: h,
      bytes: blob.size,
    };
  }

  // ---------- Expression, Provenance & Telemetry ----------
  function setFace(face) {
    if (!["neutral", "smile", "shy", "surprise"].includes(face)) return;
    state.face = face;
    for (const c of $("face-chips").querySelectorAll(".chip")) {
      c.classList.toggle("active", c.dataset.face === face);
    }
    sendStage("face", face);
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
    try {
      const st = await apiJson("/api/live/status");
      state.liveStatus = st;
      if (typeof st.auto_speak === "boolean") {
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
    ensureAudioGraph();
    stopPlayback();
    revokeTurnBlobs();
    state.ctl?.abort();
    const ctl = (state.ctl = new AbortController());
    const myEpoch = ++state.epoch;
    const opId = crypto.randomUUID();
    state.op = opId;
    state.turn = null;
    state.parts = [];
    $("chat-send").disabled = true;
    $("chat-input").value = "";
    $("chat-input").style.height = "auto";
    const isPrivate = state.privateMode;
    const newEndpoint = isPrivate ? "/api/live/private/new" : "/api/current76/new";
    const showEndpoint = isPrivate ? "/api/live/private/show" : "/api/current76/show";
    setStatus(true);
    notify(isPrivate ? "私密思考中（不写入数据库）…" : "正在等待回复…");
    try {
      let snap = null;
      let snapErrMsg = "";
      if (state.videoOn && state.videoStream && canUseVideo()) {
        try {
          const cap = await captureAndStageFrame(opId, ctl.signal);
          if (cap?.ok) {
            snap = cap;
          } else if (cap?.reason) {
            snapErrMsg = cap.reason;
          }
        } catch (capErr) {
          if (myEpoch !== state.epoch) return;
          snapErrMsg = capErr?.message || "上传失败";
        }
      }
      if (snap) {
        if (state.lastSnapUrl) URL.revokeObjectURL(state.lastSnapUrl);
        state.lastSnapUrl = snap.blobUrl;
        const kb = Math.max(1, Math.round(snap.bytes / 1024));
        state.lastSnapMeta = `已发送画面 · ${snap.width}×${snap.height} · ${kb} KB`;
        $("vision-snap-img").src = snap.blobUrl;
        $("vision-snap-meta").textContent = state.lastSnapMeta;
        $("vision-snap-bar").hidden = false;
        notify(`已附带当前摄像头画面（${snap.width}×${snap.height}，${kb} KB），正在等待回复…`);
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
      state.parts = result.parts.map(p => ({ ja: p.ja, zh: p.zh, used: false, blobUrl: null }));
      state.lastMeta = result.meta || null;
      if (snap) {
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
      if (state.autoFace && state.lastMeta?.face) setFace(state.lastMeta.face);
      renderSegments(-1);
      notify("");
      setStatus(false);
      if (!isPrivate) {
        refreshState();
        refreshLiveStatus();
      }
      // Auto-speak ON by default
      if (state.autoSpeak && state.parts.length) {
        playRange(state.parts.map((_, i) => i));
      }
    } catch (e) {
      if (myEpoch !== state.epoch) return;
      if (e.status === 401) { showGate("会话已失效，请重新登录。"); return; }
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

  // ---------- Agenda, History, Memory & Devices ----------
  async function refreshState() {
    if (!state.session) return;
    try {
      const s = await apiJson("/api/state");
      state.app = s;
      renderAgenda();
      renderHistory();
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
  function switchHistoryTab(tab) {
    state.activeTab = tab;
    const isLog = tab === "log";
    $("tab-log").classList.toggle("active", isLog); $("tab-log").setAttribute("aria-selected", String(isLog));
    $("tab-memory").classList.toggle("active", !isLog); $("tab-memory").setAttribute("aria-selected", String(!isLog));
    $("panel-log").hidden = !isLog; $("panel-memory").hidden = isLog;
    if (!isLog) runMemoryQuery();
  }
  async function runMemoryQuery() {
    if (!state.session) return;
    const q = $("memory-query").value.trim();
    $("memory-meta").textContent = "正在检索…";
    try {
      const res = await apiJson("/api/live/memory/query", { query: q });
      $("memory-meta").textContent = `修订 ${res.revision} · 匹配日程 ${res.agenda.length} 项 · 原文依据 ${res.turns.length} 轮`;
      const aList = $("memory-agenda-list");
      if (!res.agenda.length) {
        aList.innerHTML = '<div class="empty-hint">无匹配的有效日程。</div>';
      } else {
        aList.replaceChildren(...res.agenda.map(item => {
          const row = document.createElement("div"); row.className = "list-item";
          const main = document.createElement("div"); main.className = "list-item-main";
          const t = document.createElement("strong"); t.textContent = item.title;
          if (item.revised && item.original_date !== item.current_date) {
            const badge = document.createElement("span"); badge.className = "badge-revised";
            badge.textContent = `原定 ${item.original_date} → ${item.current_date}`;
            t.append(badge);
          }
          const d = document.createElement("small"); d.textContent = `当前 ${item.current_date} · 来源节点 ${item.origin}`;
          main.append(t, d); row.append(main); return row;
        }));
      }
      const tList = $("memory-turns-list");
      if (!res.turns.length) {
        tList.innerHTML = '<div class="empty-hint">无匹配的普通对话原文。</div>';
      } else {
        tList.replaceChildren(...res.turns.map(turn => {
          const b = document.createElement("div"); b.className = "msg-bubble assistant";
          const s = document.createElement("small"); s.textContent = `ORIGIN · ${String(turn.origin || "").toUpperCase()} · ${String(turn.op_id || "").slice(0, 8)}`;
          const u = document.createElement("p"); u.textContent = `你：${turn.user_text}`;
          const a = document.createElement("p"); a.className = "ja-line"; a.textContent = `Amadeus：${turn.assistant_zh}`;
          b.append(s, u, a); return b;
        }));
      }
    } catch (e) {
      if (e.status === 401) { showGate("会话已失效，请重新登录。"); return; }
      $("memory-meta").textContent = "检索未能完成（可能存在数据库水位异常）。";
    }
  }
  async function setPrivateMode(enabled) {
    const on = Boolean(enabled);
    if (state.privateMode === on) return;
    state.ctl?.abort(); state.epoch++;
    stopPlayback(); revokeTurnBlobs();
    state.turn = null; state.parts = []; state.lastMeta = null;
    if (!on) { try { await apiJson("/api/live/private/stop", { clear: true }); } catch {} }
    state.privateMode = on;
    document.body.classList.toggle("private-mode", on);
    $("private-pill").hidden = !on;
    $("btn-private").classList.toggle("active", on);
    $("btn-private").setAttribute("aria-pressed", String(on));
    $("chat-input").placeholder = on ? "私密会话（不入库、不留历史）… (Enter 发送)" : "输入消息… (Enter 发送)";
    $("caption-zh").textContent = ""; $("caption-ja").textContent = "";
    $("segment-strip").hidden = true; $("caption-box").hidden = true;
    updateContextPill(null);
    if (state.autoFace) setFace("neutral");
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
    if (state.privateMode) apiJson("/api/live/private/stop", { clear: true }).catch(() => {});
    releaseMic(); setMicUI("idle"); stopVideoCall(); closeCombos();
    stopPlayback(); revokeTurnBlobs(); closeStageFrame(); setMenuOpen(false);
    state.session = null; state.app = null; state.privateMode = false;
    state.turn = null; state.parts = []; state.lastMeta = null;
    document.body.classList.remove("private-mode");
    $("private-pill").hidden = true;
    $("btn-private").classList.remove("active");
    $("btn-private").setAttribute("aria-pressed", "false");
    $("context-pill").hidden = true;
    for (const d of document.querySelectorAll("dialog[open]")) d.close();
    $("stage-app").hidden = true; $("gate").hidden = false;
    $("login-status").textContent = msg; $("password").value = "";
  }
  function enterStage(session) {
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
      const s = await apiJson("/api/login", { device_name: $("device-name").value.trim(), password: $("password").value });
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
    apiJson("/api/live/settings", { auto_speak: state.autoSpeak }).catch(() => {});
    if (!state.autoSpeak) {
      stopPlayback("自动朗读已关闭。");
    } else if (state.turn && state.parts.length && !state.playing) {
      playRange(state.parts.map((_, i) => i));
    }
  });
  $("btn-stop").addEventListener("click", () => stopPlayback("已停止朗读。"));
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
  $("auto-face").addEventListener("change", () => { state.autoFace = $("auto-face").checked; });
  $("zoom-range").addEventListener("input", () => {
    const pct = Number($("zoom-range").value);
    state.zoom = pct / 100; $("zoom-val").textContent = pct + "%"; sendStage("zoom", state.zoom);
  });

  $("btn-private").addEventListener("click", () => { setMenuOpen(false); setPrivateMode(!state.privateMode); });
  $("btn-video").addEventListener("click", () => { setMenuOpen(false); toggleVideoCall(); });
  $("btn-video-close").addEventListener("click", () => { stopVideoCall(); notify("视频通话已关闭。"); });
  $("btn-video-flip").addEventListener("click", () => {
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
  $("btn-history").addEventListener("click", () => { setMenuOpen(false); refreshState(); switchHistoryTab(state.activeTab); $("modal-history").showModal(); });
  $("btn-settings").addEventListener("click", () => { setMenuOpen(false); loadSettings(); $("modal-settings").showModal(); });
  $("btn-devices").addEventListener("click", () => { setMenuOpen(false); refreshLiveStatus(); refreshDevices(); $("modal-devices").showModal(); });
  $("context-pill").addEventListener("click", () => { if (!state.privateMode) { switchHistoryTab("memory"); $("modal-history").showModal(); } });

  $("tab-log").addEventListener("click", () => switchHistoryTab("log"));
  $("tab-memory").addEventListener("click", () => switchHistoryTab("memory"));
  $("memory-form").addEventListener("submit", e => { e.preventDefault(); runMemoryQuery(); });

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
    }
  });
  addEventListener("pagehide", () => { releaseMic(); stopVideoCall(); stopPlayback(); revokeTurnBlobs(); closeStageFrame(); });

  renderVoiceToggle();
  apiJson("/api/session").then(enterStage).catch(() => showGate(""));
})();

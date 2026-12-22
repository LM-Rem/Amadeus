/* Neo-Amadeus client: fullscreen Live2D stage, single-click sequential reading, full modal workspace. */
(() => {
  "use strict";
  const $ = id => document.getElementById(id);
  const audio = $("live-audio");
  const CONSENT = "send-reviewed-japanese-segment-once";

  const state = {
    session: null,
    app: null,
    epoch: 0,
    turn: null,
    op: null,
    parts: [],
    showJa: false,
    editId: null,
    ctl: null,
    playing: false,
    playRun: 0,
    activeUrl: null,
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

  function setStatus(label, busy = false) {
    $("status-label").textContent = label;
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

  async function api(path, body = undefined, { method = body === undefined ? "GET" : "POST", signal } = {}) {
    const headers = { Accept: "application/json" };
    if (method === "POST") {
      headers["Content-Type"] = "application/json";
      if (state.session?.csrf) headers["X-CSRF-Token"] = state.session.csrf;
    }
    const r = await fetch(path, {
      method,
      headers,
      body: method === "POST" ? JSON.stringify(body) : undefined,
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

  // ---------- Live2D Sandbox Bridge ----------
  function sendStage(action, value) {
    state.frame?.contentWindow?.postMessage({ type: "avatar86-control", action, value }, "*");
  }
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

  function openStageFrame(autoBuffer = null) {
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
      ? "正在从服务器自动载入私有 Live2D 角色…"
      : "请在屏幕中央卡片选择本机 .av86 包或文件夹，载入后自动全屏。";
    if ($("modal-avatar").open) $("modal-avatar").close();
  }
  async function tryAutoLoadServerAvatar() {
    if (state.frame || !state.session) return;
    try {
      const r = await fetch("/api/live-avatar-pack", {
        credentials: "same-origin",
        cache: "no-store",
        redirect: "error",
      });
      if (!r.ok || !state.session || state.frame) return;
      const buf = await r.arrayBuffer();
      if (!state.session || state.frame || buf.byteLength < 144) return;
      openStageFrame(buf);
    } catch {
      // Fall back silently to manual local file selection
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
    $("a-note").textContent = "已卸载本机角色。";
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
      $("a-note").textContent = "角色已就绪，正在全屏驱动口型与表情。";
      sendStage("face", state.face);
      sendStage("zoom", state.zoom);
      pumpMouth();
    } else if (e.data.state === "escape") {
      stopPlayback("已停止朗读。");
    }
  });

  // ---------- Voice Playback (Single & Whole-turn Sequential) ----------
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
    $("btn-play-all").disabled = !state.turn || !state.parts.length;
    setStatus("READY", false);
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
    p.used = true;
    const r = await api("/api/current76/speak", { turn: state.turn, index, consent: CONSENT });
    if (runId !== state.playRun) return null;
    const blob = await r.blob();
    if (runId !== state.playRun || !blob.size) return null;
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
    setStatus("SPEAKING", true);
    try {
      for (const idx of indices) {
        if (runId !== state.playRun) return;
        const p = state.parts[idx];
        $("seg-indicator").hidden = false;
        $("seg-indicator").textContent = `${idx + 1} / ${state.parts.length}`;
        renderSegments(idx);
        const url = await fetchSegmentWav(idx, runId);
        if (runId !== state.playRun) return;
        if (!url) continue;
        // Show the currently speaking segment clearly
        $("caption-ja").textContent = p.ja;
        await new Promise((resolve, reject) => {
          const done = () => {
            audio.onended = null;
            audio.onerror = null;
            resolve();
          };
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
    } catch {
      if (runId === state.playRun) stopPlayback("语音播放未完成；可点击单段重试。");
    }
  }
  function revokeTurnBlobs() {
    for (const p of state.parts) {
      if (p.blobUrl) URL.revokeObjectURL(p.blobUrl);
    }
  }

  // ---------- Chat & Turn Lifecycle ----------
  async function sendChat(text) {
    const clean = text.trim();
    if (!clean || !state.session) return;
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
    setStatus("THINKING", true);
    notify("正在等待百炼回复…");
    try {
      const first = await apiJson("/api/current76/new", {
        op_id: opId,
        text: clean,
        confirm_current_text: true,
      }, { signal: ctl.signal });
      if (myEpoch !== state.epoch) return;
      state.turn = first.turn;
      let result = null;
      for (let i = 0; i < 80; i++) {
        result = await apiJson("/api/current76/show", { turn: state.turn }, { signal: ctl.signal });
        if (myEpoch !== state.epoch) return;
        if (result.status === "done") break;
        if (!["queued", "running"].includes(result.status)) throw new Error("turn_failed");
        await new Promise(r => setTimeout(r, 280));
      }
      if (!result || result.status !== "done" || !Array.isArray(result.parts)) throw new Error("turn_timeout");
      state.parts = result.parts.map(p => ({ ja: p.ja, zh: p.zh, used: false, blobUrl: null }));
      const fullZh = state.parts.map(p => p.zh).join("");
      const fullJa = state.parts.map(p => p.ja).join(" ");
      $("caption-zh").textContent = fullZh;
      $("caption-ja").textContent = fullJa;
      $("caption-ja").hidden = !state.showJa;
      $("caption-box").hidden = false;
      $("btn-play-all").disabled = false;
      renderSegments(-1);
      notify("");
      setStatus("READY", false);
      refreshState();
    } catch (e) {
      if (myEpoch !== state.epoch) return;
      if (e.status === 401) { showGate("会话已失效，请重新登录。"); return; }
      setStatus("ERROR", false);
      notify("本轮回复未完成；可检查网络后重新发送。");
    } finally {
      if (myEpoch === state.epoch) $("chat-send").disabled = false;
    }
  }

  // ---------- Agenda, History & Devices Modals ----------
  async function refreshState() {
    if (!state.session) return;
    try {
      const s = await apiJson("/api/state");
      state.app = s;
      renderAgenda();
      renderHistory();
      if (!state.turn && Array.isArray(s.messages) && s.messages.length) {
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
          $("btn-play-all").disabled = true;
          $("segment-strip").hidden = true;
        }
      }
    } catch (e) {
      if (e.status === 401) showGate("会话已失效，请重新登录。");
    }
  }

  function renderAgenda() {
    const list = $("agenda-list");
    const items = [...(state.app?.agenda || [])].sort((a, b) => a.date.localeCompare(b.date));
    if (!items.length) {
      list.innerHTML = '<div class="empty-hint">暂无日程，上方可直接添加。</div>';
      return;
    }
    list.replaceChildren(...items.map(item => {
      const row = document.createElement("div");
      row.className = "list-item";
      const main = document.createElement("div");
      main.className = "list-item-main";
      const t = document.createElement("strong");
      t.textContent = item.title;
      const d = document.createElement("small");
      d.textContent = item.date;
      main.append(t, d);
      const act = document.createElement("div");
      act.className = "list-item-actions";
      const edit = document.createElement("button");
      edit.type = "button"; edit.className = "mini-btn"; edit.textContent = "编辑";
      edit.addEventListener("click", () => {
        state.editId = item.id;
        $("agenda-title").value = item.title;
        $("agenda-date").value = item.date;
        $("agenda-cancel-edit").hidden = false;
        $("agenda-title").focus();
      });
      const hist = document.createElement("button");
      hist.type = "button"; hist.className = "mini-btn"; hist.textContent = "版本";
      hist.addEventListener("click", () => loadVersions(item.id));
      const del = document.createElement("button");
      del.type = "button"; del.className = "mini-btn danger"; del.innerHTML = '<svg class="icon-sm"><use href="#i-trash"/></svg>';
      del.addEventListener("click", async () => {
        await apiJson("/api/delete", { op_id: crypto.randomUUID(), id: item.id });
        refreshState();
      });
      act.append(edit, hist, del);
      row.append(main, act);
      return row;
    }));
  }

  async function loadVersions(id) {
    try {
      const r = await apiJson("/api/history", { id });
      const ol = $("versions-list");
      ol.replaceChildren(...(r.history || []).map(v => {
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
    if (!msgs.length) {
      list.innerHTML = '<div class="empty-hint">暂无匹配的对话记录。</div>';
      return;
    }
    list.replaceChildren(...msgs.map(m => {
      const b = document.createElement("div");
      b.className = "msg-bubble " + m.role;
      const s = document.createElement("small");
      s.textContent = m.role === "user" ? "YOU" : "AMADEUS";
      const p = document.createElement("p");
      p.textContent = m.role === "assistant" && m.text.includes("｜")
        ? m.text.split("｜").slice(1).join("｜")
        : m.text;
      b.append(s, p);
      return b;
    }));
    list.scrollTop = list.scrollHeight;
  }

  async function refreshDevices() {
    try {
      const r = await apiJson("/api/devices");
      const list = $("device-list");
      list.replaceChildren(...(r.devices || []).map(d => {
        const row = document.createElement("div");
        row.className = "list-item";
        const main = document.createElement("div");
        main.className = "list-item-main";
        const t = document.createElement("strong");
        t.textContent = d.name;
        const s = document.createElement("small");
        s.textContent = d.current ? "当前设备" : "已登录的其他浏览器";
        main.append(t, s);
        const btn = document.createElement("button");
        btn.type = "button";
        btn.className = "mini-btn danger";
        btn.textContent = "撤销";
        btn.addEventListener("click", async () => {
          await apiJson("/api/revoke", { id: d.id });
          if (d.current) showGate("当前设备已撤销，请重新登录。");
          else refreshDevices();
        });
        row.append(main, btn);
        return row;
      }));
    } catch {}
  }

  // ---------- Auth Transitions ----------
  function showGate(msg = "") {
    stopPlayback();
    revokeTurnBlobs();
    closeStageFrame();
    state.session = null;
    state.app = null;
    state.turn = null;
    state.parts = [];
    for (const d of document.querySelectorAll("dialog[open]")) d.close();
    $("stage-app").hidden = true;
    $("gate").hidden = false;
    $("login-status").textContent = msg;
    $("password").value = "";
  }
  function enterStage(session) {
    state.session = session;
    $("gate").hidden = true;
    $("stage-app").hidden = false;
    $("agenda-date").value = todayISO();
    setStatus("READY", false);
    refreshState();
    refreshDevices();
    tryAutoLoadServerAvatar();
  }

  // ---------- Event Wiring ----------
  $("login-form").addEventListener("submit", async e => {
    e.preventDefault();
    $("login-btn").disabled = true;
    $("login-status").textContent = "正在验证身份…";
    try {
      const s = await apiJson("/api/login", {
        device_name: $("device-name").value.trim(),
        password: $("password").value,
      });
      enterStage(s);
    } catch (err) {
      $("login-status").textContent = err.status === 401 ? "口令不正确，请重试。" : "登录失败，请检查连接。";
    } finally {
      $("login-btn").disabled = false;
    }
  });

  $("chat-form").addEventListener("submit", e => {
    e.preventDefault();
    sendChat($("chat-input").value);
  });
  $("chat-input").addEventListener("keydown", e => {
    if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
      e.preventDefault();
      $("chat-form").requestSubmit();
    }
  });
  $("chat-input").addEventListener("input", () => {
    const el = $("chat-input");
    el.style.height = "auto";
    el.style.height = Math.min(el.scrollHeight, 120) + "px";
  });

  $("btn-play-all").addEventListener("click", () => {
    if (!state.parts.length) return;
    const indices = state.parts.map((_, i) => i);
    playRange(indices);
  });
  $("btn-stop").addEventListener("click", () => stopPlayback("已停止朗读。"));
  $("btn-lang").addEventListener("click", () => {
    state.showJa = !state.showJa;
    $("caption-ja").hidden = !state.showJa || !$("caption-ja").textContent;
  });

  $("stage-prompt").addEventListener("click", async () => {
    await tryAutoLoadServerAvatar();
    if (!state.frame) openStageFrame();
  });
  $("a-open").addEventListener("click", async () => {
    await tryAutoLoadServerAvatar();
    if (!state.frame) openStageFrame();
  });
  $("a-close").addEventListener("click", closeStageFrame);
  $("face-chips").addEventListener("click", e => {
    const btn = e.target.closest("[data-face]");
    if (!btn) return;
    state.face = btn.dataset.face;
    for (const c of $("face-chips").querySelectorAll(".chip")) c.classList.toggle("active", c === btn);
    sendStage("face", state.face);
  });
  $("zoom-range").addEventListener("input", () => {
    const pct = Number($("zoom-range").value);
    state.zoom = pct / 100;
    $("zoom-val").textContent = pct + "%";
    sendStage("zoom", state.zoom);
  });

  $("btn-avatar").addEventListener("click", () => $("modal-avatar").showModal());
  $("btn-agenda").addEventListener("click", () => { refreshState(); $("modal-agenda").showModal(); });
  $("btn-history").addEventListener("click", () => { refreshState(); $("modal-history").showModal(); });
  $("btn-devices").addEventListener("click", () => { refreshDevices(); $("modal-devices").showModal(); });
  for (const b of document.querySelectorAll("[data-close]")) {
    b.addEventListener("click", () => $(b.dataset.close).close());
  }
  for (const dlg of document.querySelectorAll("dialog")) {
    dlg.addEventListener("click", e => {
      if (e.target === dlg) dlg.close();
    });
  }

  $("agenda-form").addEventListener("submit", async e => {
    e.preventDefault();
    const payload = {
      op_id: crypto.randomUUID(),
      title: $("agenda-title").value.trim(),
      date: $("agenda-date").value,
    };
    if (state.editId !== null) payload.id = state.editId;
    if (!payload.title || !payload.date) return;
    await apiJson("/api/agenda", payload);
    state.editId = null;
    $("agenda-title").value = "";
    $("agenda-date").value = todayISO();
    $("agenda-cancel-edit").hidden = true;
    refreshState();
  });
  $("agenda-cancel-edit").addEventListener("click", () => {
    state.editId = null;
    $("agenda-title").value = "";
    $("agenda-date").value = todayISO();
    $("agenda-cancel-edit").hidden = true;
  });
  $("versions-close").addEventListener("click", () => { $("agenda-versions").hidden = true; });
  $("history-filter").addEventListener("input", renderHistory);
  $("btn-logout").addEventListener("click", async () => {
    try { await apiJson("/api/logout", {}); } catch {}
    showGate("已安全退出。");
  });

  addEventListener("keydown", e => {
    if (e.key === "Escape") {
      if (state.playing) stopPlayback("已停止朗读。");
    }
  });
  addEventListener("pagehide", () => {
    stopPlayback();
    revokeTurnBlobs();
    closeStageFrame();
  });

  // Bootstrap existing session
  apiJson("/api/session").then(enterStage).catch(() => showGate(""));
})();

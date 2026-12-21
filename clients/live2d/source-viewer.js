(() => {
  "use strict";
  const canvas = document.querySelector("#avatar");
  const status = document.querySelector("#state");
  const framing = [...document.querySelectorAll("#framing button")];
  const neutral = [0, 0, 1, 0, 0, 0];
  // Fractions of the character's artboard. These are local crops,
  // not character parameters, camera input, or instructions from the session.
  const crops = Object.freeze({
    half: {width: 0.85, height: 0.68, subjectY: 0.355, screenY: 0.45},
    close: {width: 0.60, height: 0.46, subjectY: 0.255, screenY: 0.46},
  });
  const EXPRESSION_TTL_MS = 220;
  const selection = globalThis.amadeusAvatar;
  const expressionAssets = selection?.expressionAssets || {};
  const motionNames = new Set(selection?.motions || []);
  let motion = "none", motionStarted = -Infinity;
  const clamp = (x, low, high) => Math.max(low, Math.min(high, x));
  const lerp = (a, b, t) => a + (b - a) * t;
  const bezier = (a, b, c, d, t) => lerp(lerp(lerp(a, b, t), lerp(b, c, t), t),
    lerp(lerp(b, c, t), lerp(c, d, t), t), t);

  // These files are hash-pinned by the host. Compile Cubism linear, Bezier,
  // stepped and inverse-stepped parameter segments just once per asset.
  function compileCurve(points, restricted) {
    if (!Array.isArray(points) || points.length < 2 || !points.every(Number.isFinite)) {
      throw Error("invalid motion curve");
    }
    let a = points.slice(0, 2);
    const first = a, segments = [];
    for (let i = 2; i < points.length;) {
      const type = points[i++];
      if (![0, 1, 2, 3].includes(type)) throw Error("unsupported motion segment");
      const count = type === 1 ? 6 : 2;
      const values = points.slice(i, i + count);
      if (values.length !== count) throw Error("truncated motion segment");
      const end = values.slice(-2);
      if (end[0] <= a[0]) throw Error("non-increasing motion segment");
      segments.push({a, end, type, values});
      a = end;
      i += count;
    }
    return time => {
      if (time < first[0]) return first[1];
      const s = segments.find(item => time < item.end[0]);
      if (!s) return a[1];
      const [x, y] = s.a, [endX, endY] = s.end;
      if (s.type === 2) return y;
      if (s.type === 3) return endY;
      let t = (time - x) / (endX - x);
      if (s.type === 0) return lerp(y, endY, t);
      const [bx, by, cx, cy] = s.values;
      if (!restricted) {
        let lo = 0, hi = 1;
        for (let i = 0; i < 15; i++) {
          t = (lo + hi) / 2;
          if (bezier(x, bx, cx, endX, t) < time) lo = t;
          else hi = t;
        }
      }
      return bezier(y, by, cy, endY, t);
    };
  }
  let pose = neutral, last = 0, visibilityEpoch = 0;
  let expression = "neutral", revision = -1, expressionAt = -Infinity;
  let softRelease = false, enteredAt = -Infinity, fading = null;
  const smooth = progress => {
    const t = Math.max(0, Math.min(1, progress));
    return t * t * (3 - 2 * t);
  };
  function expressionFrame(now) {
    if (document.hidden || now - expressionAt >= EXPRESSION_TTL_MS) return null;
    if (expression !== "neutral") return {label: expression, revision, strength: smooth((now - enteredAt) / 180)};
    if (fading && now - fading.at < 260) {
      return {...fading, strength: fading.strength * (1 - smooth((now - fading.at) / 260))};
    }
    return null;
  }
  const visible = epoch => visibilityEpoch === epoch && !document.hidden;

  async function receivePose(epoch) {
    if (!visible(epoch)) return;
    const requested = performance.now();
    try {
      const response = await fetch("pose.json", {cache: "no-store", signal: AbortSignal.timeout(700)});
      const next = await response.json();
      if (visible(epoch) && response.ok && Array.isArray(next) && next.length === 6 && next.every(Number.isFinite)) {
        pose = next;
        // A slow response must never refresh a frame sampled before Esc.
        last = requested;
      }
    } catch (_) {
      // Stale frames are neutralized by the renderer; do not keep a mouth open.
    }
    if (visible(epoch)) setTimeout(() => receivePose(epoch), 30);
  }

  async function receiveExpression(epoch) {
    if (!visible(epoch)) return;
    const requested = performance.now();
    try {
      const response = await fetch("expression.json", {
        cache: "no-store", signal: AbortSignal.timeout(EXPRESSION_TTL_MS),
      });
      const next = await response.json();
      if (visible(epoch) && response.ok && performance.now() - requested < EXPRESSION_TTL_MS &&
          Array.isArray(next)) {
        const [version, label, mode, clip] = next;
        const release = next.length === 3 && label === "neutral" && mode === "release";
        const play = next.length === 4 && mode === "play" && motionNames.has(clip);
        const nextMotion = play ? clip : "none";
        if ((next.length === 2 || release || play) && Number.isSafeInteger(version) && version >= 0 &&
            typeof label === "string" && (label === "neutral" || Object.hasOwn(expressionAssets, label)) &&
            (version > revision || (version === revision && label === expression &&
              release === softRelease && nextMotion === motion))) {
          const now = performance.now();
          if (version > revision) {
            const previous = release && expression !== "neutral" ? expressionFrame(now) : null;
            fading = previous?.strength > 0 ? {...previous, at: now} : null;
            revision = version;
            expression = label;
            softRelease = release;
            enteredAt = now;
            motion = nextMotion;
            motionStarted = play ? now : -Infinity;
          }
          // Identical renewals do not restart the face ramp or the motion clock.
          // During a short transport gap the clock still elapses; on a hidden
          // window the visibility handler discards that motion altogether.
          expressionAt = requested;
        }
      }
    } catch (_) {
      // Errors never renew the lease; the next rendered frames return to baseline.
    }
    if (visible(epoch)) setTimeout(() => receiveExpression(epoch), 40);
  }

  async function setup() {
    const app = new PIXI.Application({view: canvas, resizeTo: window, antialias: true,
      backgroundAlpha: 0, resolution: Math.min(devicePixelRatio, 1.5), autoDensity: true});
    // Portable previews and the other source entries intentionally use the old model.
    const candidates = ["ParamMouthOpenY", "ParamMouthForm", "ParamEyeROpen", "ParamEyeLOpen",
      "ParamEyeBallX", "ParamEyeBallY", "ParamBreath"];
    async function loadModel(url) {
      const model = await PIXI.live2d.Live2DModel.from(url,
        {autoHitTest: false, autoFocus: false, autoUpdate: false});
      const original = model.getLocalBounds();
      const core = model.internalModel.coreModel;
      const known = new Map();
      for (const name of candidates) {
        const index = core.getParameterIndex(name);
        if (index >= 0 && index < core.getParameterCount()) {
          known.set(name, [index, core.getParameterMinimumValue(index), core.getParameterMaximumValue(index)]);
        }
      }
      if (!known.has("ParamMouthOpenY") ||
          ![original.width, original.height].every(value => Number.isFinite(value) && value >= 1)) {
        model.destroy();
        throw Error("empty model or missing mouth parameter");
      }
      return {model, original, core, known};
    }
    let label = selection?.label, notice = selection?.notice, active;
    let expressionsEnabled = false;
    try {
      active = await loadModel(selection?.model || "kurisu/amadeusV1.model3.json");
      expressionsEnabled = selection?.expressions === true;
    } catch (error) {
      if (!selection?.fallback) throw error;
      active = await loadModel(selection.fallback);
      label = "红莉栖 · 旧版";
      notice = "新角色无法渲染；已切回旧版红莉栖。";
    }
    const {model, original, core, known} = active;
    let debugBadge = null, frameExpression = null, lastApplied = null;
    if (globalThis.amadeusExpressionDebug === true) {
      const header = document.querySelector("header");
      if (header) {
        debugBadge = document.createElement("small");
        debugBadge.id = "expression-debug";
        debugBadge.textContent = expressionsEnabled ? "等待表情" : "旧角色：无表情通道";
        header.append(document.createElement("br"), debugBadge);
      }
    }
    const faces = new Map(), clips = new Map(), faceIds = new Set();
    const parameter = id => {
      const index = core.getParameterIndex(id);
      return index >= 0 && index < core.getParameterCount()
        ? [index, core.getParameterMinimumValue(index), core.getParameterMaximumValue(index)] : null;
    };
    if (expressionsEnabled) {
      const directory = new URL(".", new URL(selection.model, location.href));
      async function readAsset(filename) {
        const response = await fetch(new URL(filename, directory), {signal: AbortSignal.timeout(4000)});
        if (!response.ok) throw Error("animation asset unavailable");
        return response.json();
      }
      // Load assets once, not on the reply/audio path. A single bad animation
      // must not disable the character or play a delayed gesture.
      await Promise.allSettled([
        ...Object.entries(expressionAssets).filter(([key]) => key !== "smile").map(async ([key, name]) => {
          const data = await readAsset(name + ".exp3.json");
          const values = data.Parameters.flatMap(({Id: id, Value: value, Blend: blend}) => {
            const range = id !== "ParamMouthOpenY" && parameter(id);
            return range && Number.isFinite(value) && ["Add", "Multiply", "Overwrite"].includes(blend)
              ? [{id, range, value, blend}] : [];
          });
          if (values.length) {
            faces.set(key, values);
            for (const {id} of values) faceIds.add(id);
          }
        }),
        ...[...motionNames].map(async key => {
          const data = await readAsset(key + ".motion3.json");
          const duration = data.Meta.Duration;
          if (!Number.isFinite(duration) || duration <= 0 || duration > 8) return;
          const curves = data.Curves.flatMap(curve => {
            const id = curve.Id;
            const range = curve.Target === "Parameter" && id !== "ParamMouthOpenY" && parameter(id);
            return range ? [{id, range, sample: compileCurve(curve.Segments, data.Meta.AreBeziersRestricted)}] : [];
          });
          if (curves.length) clips.set(key, {duration, curves});
        }),
      ]);
      if (faces.has("smile1")) faces.set("smile", faces.get("smile1"));
      if (debugBadge) debugBadge.textContent =
        `已加载 ${faces.size - Number(faces.has("smile"))}/10 表情 · ${clips.size}/15 动作`;
    }
    model.anchor.set(0.5, 0.5);
    app.stage.addChild(model);
    let frame = "fit";
    function compose() {
      const width = app.screen.width, height = app.screen.height;
      if (![width, height].every(value => Number.isFinite(value) && value > 0)) return;
      if (frame === "fit") {
        // Preserve the original default transform exactly.
        model.scale.set(Math.min(width * 0.98 / original.width, height * 0.96 / original.height));
        model.position.set(width / 2, height * 0.51);
        return;
      }
      const crop = crops[frame];
      const scale = Math.min(width * 0.98 / (original.width * crop.width),
        height * 0.96 / (original.height * crop.height));
      model.scale.set(scale);
      model.position.set(width / 2, height * crop.screenY + (0.5 - crop.subjectY) * original.height * scale);
    }
    compose();
    app.renderer.on("resize", compose);

    const internal = model.internalModel;
    for (const button of framing) {
      const mode = button.dataset.frame;
      if (mode !== "fit" && !Object.hasOwn(crops, mode)) continue;
      button.disabled = false;
      button.addEventListener("click", () => {
        frame = mode;
        for (const item of framing) item.setAttribute("aria-pressed", String(item === button));
        compose();
      });
    }
    document.body.dataset.params = [...known.keys()].join(" ");
    const set = (id, value) => {
      const range = known.get(id);
      if (range) core.setParameterValueByIndex(range[0], Math.max(range[1], Math.min(range[2], value)));
    };
    internal.on("beforeModelUpdate", () => {
      frameExpression = null;
      const now = performance.now();
      const fresh = now - last < 220 && last > 0;
      const [mouth, poseSmile, lids, x, y, breath] = fresh ? pose : neutral;
      const appliedExpression = expressionsEnabled ? expressionFrame(now) : null;
      const gain = appliedExpression?.strength || 0;
      const activeLabel = appliedExpression?.label;
      set("ParamMouthOpenY", mouth);
      set("ParamMouthForm", poseSmile * 0.45);
      set("ParamEyeROpen", lids);
      set("ParamEyeLOpen", lids);
      set("ParamEyeBallX", x * 0.6);
      set("ParamEyeBallY", y * 0.6);
      set("ParamBreath", breath);
      const face = gain > 0 && faces.get(activeLabel);
      const clip = expressionsEnabled && now - expressionAt < EXPRESSION_TTL_MS && clips.get(motion);
      const time = (now - motionStarted) / 1000;
      let playingMotion = false, motionReadback = null;
      const blendValue = ([index, low, high], value, weight, operation = "Overwrite") => {
        const base = core.getParameterValueByIndex(index);
        const target = operation === "Add" ? base + value : operation === "Multiply" ? base * value : value;
        const mixed = clamp(lerp(base, target, weight), low, high);
        core.setParameterValueByIndex(index, mixed);
        return mixed;
      };
      // Body/head/gaze tracks mix with the idle pose. The explicit facial
      // expression wins face-track conflicts. Neither layer authors PCM jaw.
      if (clip && time >= 0 && time < clip.duration) {
        const weight = smooth(time / .18) * smooth((clip.duration - time) / .26);
        for (const {id, range, sample} of clip.curves) {
          if (!face || !faceIds.has(id)) {
            const base = debugBadge ? core.getParameterValueByIndex(range[0]) : 0;
            const applied = blendValue(range, sample(time), weight);
            if (debugBadge && !motionReadback && Math.abs(applied - base) > .02) {
              motionReadback = {id, applied: core.getParameterValueByIndex(range[0])};
            }
          }
        }
        playingMotion = true;
      }
      if (face) {
        for (const {id, range, value, blend} of face) {
          const applied = blendValue(range, value, gain, blend);
          if (debugBadge && !frameExpression) {
            frameExpression = {label: activeLabel, revision: appliedExpression.revision, id, applied};
          }
        }
        if (frameExpression) {
          const form = known.get("ParamMouthForm");
          frameExpression.form = form ? core.getParameterValueByIndex(form[0]).toFixed(2) : "—";
        }
      }
      if (debugBadge && expressionsEnabled && !document.hidden) {
        const now = performance.now();
        if (lastApplied && now - lastApplied.at >= 8000) lastApplied = null;
        if (frameExpression) {
          if (lastApplied?.revision !== frameExpression.revision) lastApplied = {...frameExpression, at: now};
          else if (frameExpression.applied > lastApplied.applied) {
            lastApplied = {...frameExpression, at: lastApplied.at};
          }
        }
        const activeFrame = frameExpression;
        const marker = activeFrame || lastApplied;
        const text = marker
          ? (activeFrame ? "Core 已应用 " : "当前中性，上一表情 ") +
            marker.label + " #" + marker.revision + " · " + marker.id + "=" +
            marker.applied.toFixed(2) + " · 嘴角=" + marker.form
          : "等待表情（未应用非中性参数）";
        const markerMotion = motionReadback ? ` · ${motionReadback.id}=${motionReadback.applied.toFixed(2)}` : "";
        const message = text + (playingMotion ? ` · 动作 ${motion} #${revision}${markerMotion}` : "");
        if (debugBadge.textContent !== message) debugBadge.textContent = message;
        document.body.dataset.activeMotion = playingMotion ? motion : "";
        document.body.dataset.motionParameter = motionReadback?.id || "";
        document.body.dataset.expressionCount = String(faces.size - Number(faces.has("smile")));
        document.body.dataset.motionCount = String(clips.size);
      }
      document.body.dataset.mouth = core.getParameterValueByIndex(known.get("ParamMouthOpenY")[0]).toFixed(3);
      document.body.dataset.motionAt = Date.now();
    });
    app.ticker.maxFPS = 45;
    let first = true;
    app.ticker.add(() => {
      model.update(app.ticker.deltaMS);
      if (first) {
        first = false;
        document.body.dataset.ready = "true";
        status.textContent = notice || (label ? `${label} 已加载` : "角色已加载");
        if (label) document.title = `Amadeus · ${label}`;
        if (expressionsEnabled && !document.hidden) receiveExpression(visibilityEpoch);
      }
    });
    function startVisible() {
      if (document.hidden) return;
      receivePose(visibilityEpoch);
      if (expressionsEnabled && !first) receiveExpression(visibilityEpoch);
    }
    document.addEventListener("visibilitychange", () => {
      // An in-flight request from the previous visibility cycle cannot replay.
      visibilityEpoch++;
      pose = neutral;
      last = 0;
      expressionAt = enteredAt = motionStarted = -Infinity;
      fading = frameExpression = lastApplied = null;
      if (debugBadge && expressionsEnabled) debugBadge.textContent = "等待可见窗口的新表情";
      startVisible();
    });
    startVisible();
  }

  setup().catch(error => {
    document.body.dataset.error = String(error);
    status.textContent = "无法加载本机角色。聊天窗口仍可使用。";
  });
})();

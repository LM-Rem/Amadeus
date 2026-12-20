(() => {
  "use strict";
  const canvas = document.querySelector("#avatar");
  const status = document.querySelector("#state");
  const framing = [...document.querySelectorAll("#framing button")];
  const neutral = [0, 0, 1, 0, 0, 0];
  // Fractions of the fixed Kurisu asset's artboard. These are local crops,
  // not character parameters, camera input, or instructions from the session.
  const crops = Object.freeze({
    half: {width: 0.85, height: 0.68, subjectY: 0.355, screenY: 0.45},
    close: {width: 0.60, height: 0.46, subjectY: 0.255, screenY: 0.46},
  });
  let pose = neutral, last = 0, shown = false;

  async function receive() {
    const requested = performance.now();
    try {
      const response = await fetch("pose.json", {cache: "no-store", signal: AbortSignal.timeout(700)});
      const next = await response.json();
      if (response.ok && Array.isArray(next) && next.length === 6 && next.every(Number.isFinite)) {
        pose = next;
        // A slow response must never refresh a frame sampled before Esc.
        last = requested;
      }
    } catch (_) {
      // Stale frames are neutralized by the renderer; do not keep a mouth open.
    }
    if (document.visibilityState !== "hidden") setTimeout(receive, 30);
    else shown = false;
  }

  async function setup() {
    const app = new PIXI.Application({view: canvas, resizeTo: window, antialias: true,
      backgroundAlpha: 0, resolution: Math.min(devicePixelRatio, 1.5), autoDensity: true});
    const model = await PIXI.live2d.Live2DModel.from("kurisu/amadeusV1.model3.json",
      {autoHitTest: false, autoFocus: false, autoUpdate: false});
    const original = model.getLocalBounds();
    if (![original.width, original.height].every(value => Number.isFinite(value) && value >= 1)) {
      throw Error("empty model");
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

    const internal = model.internalModel, core = internal.coreModel;
    const candidates = ["ParamMouthOpenY", "ParamMouthForm", "ParamEyeROpen", "ParamEyeLOpen",
      "ParamEyeBallX", "ParamEyeBallY", "ParamBreath"];
    const known = new Map();
    for (const name of candidates) {
      const index = core.getParameterIndex(name);
      if (index >= 0 && index < core.getParameterCount()) {
        known.set(name, [index, core.getParameterMinimumValue(index), core.getParameterMaximumValue(index)]);
      }
    }
    if (!known.has("ParamMouthOpenY")) throw Error("missing mouth parameter");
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
      const fresh = performance.now() - last < 220 && last > 0;
      const [mouth, smile, lids, x, y, breath] = fresh ? pose : neutral;
      set("ParamMouthOpenY", mouth);
      set("ParamMouthForm", smile * 0.45);
      set("ParamEyeROpen", lids);
      set("ParamEyeLOpen", lids);
      set("ParamEyeBallX", x * 0.6);
      set("ParamEyeBallY", y * 0.6);
      set("ParamBreath", breath);
      document.body.dataset.mouth = mouth.toFixed(3);
      document.body.dataset.motionAt = Date.now();
    });
    app.ticker.maxFPS = 45;
    let first = true;
    app.ticker.add(() => {
      model.update(app.ticker.deltaMS);
      if (first) {
        first = false;
        document.body.dataset.ready = "true";
        status.textContent = "角色已加载";
      }
    });
    document.addEventListener("visibilitychange", () => {
      if (!document.hidden && !shown) {
        shown = true;
        receive();
      }
    });
    shown = true;
    receive();
  }

  setup().catch(error => {
    document.body.dataset.error = String(error);
    status.textContent = "无法加载本机角色。聊天窗口仍可使用。";
  });
})();

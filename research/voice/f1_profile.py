"""Measure fixed local F1 graph timing. No audio device, cloud, or conversation DB."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from time import perf_counter

SHORT = "こんにちは。"
MEDIUM = "雨が止んでも、地面のくぼみに水が残ることがあるの。"
FIXED_TURN = "水は低いところに流れて、くぼみにたまるから。"
LONG = ("鉛筆で紙に字が書けるのは、芯に含まれる黒鉛が細かな粒になって紙の繊維に残るからよ。"
        "よく見ると、紙にも小さな凹凸があるの。")
PLANS = {"stock": (4, False, SHORT), "nospin": (4, True, SHORT),
         "nospin2": (2, True, SHORT), "nospin6": (6, True, SHORT),
         "representative": (4, False, LONG)}


def worker(mode):
    import numpy as np
    import onnxruntime as ort
    from amadeus.speech import JapaneseVoice
    from amadeus.voice_fast import first_sound_blocks
    from supertonic import TTS
    threads, no_spin, prime = PLANS[mode]
    ctor = ort.InferenceSession
    graphs = defaultdict(list)
    loads = {}

    class Observed(ctor):
        def __init__(self, path, sess_options, **kw):
            self.graph = Path(path).stem
            if no_spin and not loads:
                sess_options.add_session_config_entry("session.intra_op.allow_spinning", "0")
                sess_options.add_session_config_entry("session.inter_op.allow_spinning", "0")
            start = perf_counter()
            super().__init__(path, sess_options, **kw)
            loads[self.graph] = round((perf_counter() - start) * 1000, 2)

        def run(self, output_names, input_feed, run_options=None):
            t = perf_counter()
            try:
                return super().run(output_names, input_feed, run_options)
            finally:
                graphs[self.graph].append(round((perf_counter()-t)*1000, 2))

    voice = JapaneseVoice.__new__(JapaneseVoice)
    from amadeus.speech import TTS_DIR
    start = perf_counter()
    ort.InferenceSession = Observed
    try:
        voice.engine = TTS(model_dir=TTS_DIR, auto_download=False, intra_op_num_threads=threads)
        voice.style = voice.engine.get_voice_style("F1")
        voice.rate = voice.engine.sample_rate
    finally:
        ort.InferenceSession = ctor
    print(json.dumps({"mode": mode, "load_ms": round((perf_counter()-start)*1000,2),
                      "graphs_ms":loads, "providers":voice.engine.model.dp_ort.get_providers()}), flush=True)
    for name, text in (("prime", prime), ("long-first", LONG), ("long-repeat", LONG), ("medium", MEDIUM), ("fixed-first-block", first_sound_blocks(LONG)[0])):
        np.random.seed(76)
        graphs.clear()
        start = perf_counter()
        pcm = voice.generate(text)
        elapsed = (perf_counter()-start)*1000
        print(json.dumps({"mode":mode,"case":name,"chars":len(text),"tts_ms":round(elapsed,2),
                          "pcm_s":round(len(pcm)/voice.rate,3),
                          "pcm_sha256": hashlib.sha256(pcm.tobytes()).hexdigest()[:16],
                          "graphs_ms":dict(graphs)}), flush=True)


def fixed_short():
    """First/then five identical short blocks, no device and no auto-download."""
    import numpy as np
    from amadeus.speech import JapaneseVoice
    t = perf_counter()
    voice = JapaneseVoice()
    setup = round((perf_counter()-t)*1000,1)
    for i in range(6):
        np.random.seed(76)
        t = perf_counter()
        pcm = voice.generate(FIXED_TURN)
        print(json.dumps({"case":"fixed_short", "trial":i+1, "chars":len(FIXED_TURN),
                          "voice_init_ms":setup if i==0 else None,
                          "tts_ms":round((perf_counter()-t)*1000,1),
                          "pcm_s":round(len(pcm)/voice.rate,3)}),flush=True)


def cancel_native():
    """Cancel a real call during its vector-estimator graph; then synthesize again."""
    from queue import Queue
    from threading import Event, Thread
    from time import sleep
    from amadeus.speech import JapaneseVoice
    voice = JapaneseVoice(allow_cancel=True)
    assert voice.supports_fenced_preview
    stop, entered = Event(), Event()
    result = Queue()
    target = voice.engine.model.vector_est_ort
    original = target.run
    def tracked(*args, **kw):
        entered.set()
        return original(*args, **kw)
    target.run = tracked
    def work():
        try:
            voice.generate_interruptible(LONG,stop)
            result.put("unexpected complete")
        except Exception as exc:
            result.put(type(exc).__name__)
    run = Thread(target=work, daemon=True)
    run.start()
    assert entered.wait(12), "native vector estimator was not entered"
    sleep(.08)
    t=perf_counter()
    stop.set()
    run.join(4)
    assert not run.is_alive(), "interruption failed to release native thread"
    stopped_ms=round((perf_counter()-t)*1000,1)
    outcome=result.get_nowait()
    assert outcome != "unexpected complete"
    pcm=voice.generate_interruptible(SHORT,Event())
    assert len(pcm) and voice._run_options is None
    print(json.dumps({"native_cancel_ms":stopped_ms,"result":outcome,
                      "recovery_pcm_s":round(len(pcm)/voice.rate,3)}),flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--worker",choices=PLANS)
    p.add_argument("--cancel-native",action="store_true")
    p.add_argument("--fixed-short",action="store_true", help="measure the identical short sentence six times without output")
    p.add_argument("--cases",nargs="+",choices=PLANS,default=list(PLANS))
    a=p.parse_args()
    if a.fixed_short:
        fixed_short()
    elif a.cancel_native:
        cancel_native()
    elif a.worker:
        worker(a.worker)
    else:
        failed=[]
        for key in a.cases:
            try:
                subprocess.run([sys.executable,"-B","-X","utf8","-m",__spec__.name,"--worker",key],
                               check=True, timeout=95)
            except (subprocess.TimeoutExpired,subprocess.CalledProcessError) as exc:
                print(json.dumps({"mode":key,"failure":str(exc)}),flush=True)
                failed.append(key)
        if failed:
            raise SystemExit(1)


"""Paired local TTS precision probe. No audio devices, service, or production writes."""
import argparse
from collections import Counter
from hashlib import file_digest
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from time import monotonic
import xml.etree.ElementTree as ET

from amadeus.kurisu_voice_worker import PILOT, REQUIRED, validate_model
from research.voice.kurisu_pilot import activate_runtime, work_path

SEEDS = (1, 2)
DECODE = {
    "do_sample": True, "temperature": .9, "top_k": 50, "top_p": 1.,
    "repetition_penalty": 1.05, "subtalker_dosample": True,
    "subtalker_temperature": .9, "subtalker_top_k": 50, "subtalker_top_p": 1.,
}
MODIFIED = frozenset(f"openvino_{stem}.{ext}" for stem in ("talker_model", "code_predictor_model")
                     for ext in ("xml", "bin"))


def digest(p):
    with p.open("rb") as f:
        return file_digest(f,"sha256").hexdigest()


def constants(folder):
    result = {}
    for name in sorted(MODIFIED):
        if not name.endswith(".xml"):
            continue
        root = ET.parse(folder/name)
        counts = Counter()
        for node in root.findall(".//layer[@type='Const']/data"):
            count = int(node.get("size", 0))
            if count >= 1024:
                counts[node.get("element_type","?")] += count
        result[name] = dict(counts)
    return result


def materialize_ov(out, engine):
    raw = work_path("ov-stable/raw")
    raw_stems = {
        "raw": {"openvino_talker_model", "openvino_code_predictor_model"},
        "talker-bf16": {"openvino_talker_model"},
        "predictor-bf16": {"openvino_code_predictor_model"},
    }[engine]
    for name in REQUIRED:
        source, compressed = raw/name, PILOT/name
        if name not in MODIFIED and not source.samefile(compressed) and digest(source)!=digest(compressed):
            raise ValueError(f"Unexpected non-quantization asset difference: {name}")
    out.mkdir()
    for name in REQUIRED:
        src = (raw if Path(name).stem in raw_stems else PILOT)/name
        try:
            os.link(src, out/name)
        except OSError:
            shutil.copyfile(src, out/name)
    return out


def normalize(value):
    return re.sub(r"[\s、。，．！？!?「」『』・]", "", value)


def unexpected_tandem(expected, actual):
    """A limited ASR-based marker; do not label every pronunciation an error."""
    found = []
    for size in range(2, 9):
        for i in range(len(actual) - size * 2 + 1):
            unit = actual[i:i+size]
            if len(set(unit)) >= 2 and actual[i+size:i+2*size] == unit and unit*2 not in expected:
                if unit not in found:
                    found.append(unit)
    return found


def merged_voice():
    path = work_path("ov-stable/merged")
    cfg = json.loads((path/"config.json").read_bytes())
    if cfg.get("tts_model_type")!="custom_voice" or cfg["talker_config"]["spk_id"]!={"pilot":3000}:
        raise ValueError("Expected the merged LoRA and its embedded training reference")
    return path


def setup(engine, out):
    if engine in ("int8", "raw", "talker-bf16", "predictor-bf16"):
        validate_model(PILOT,pilot=True)
        folder = PILOT if engine=="int8" else materialize_ov(out/"ov-view", engine)
        sys.path.insert(0,str(Path("build/kurisu-runtime").resolve(strict=True)))
        from openvino_genai import Text2SpeechPipeline
        print(json.dumps({"graph_constants_bytes":constants(folder),"engine":engine}),flush=True)
        pipe=Text2SpeechPipeline(str(folder),"CPU",INFERENCE_NUM_THREADS=8,PERFORMANCE_HINT="LATENCY")
        def say(text, seed, cap):
            cfg=pipe.get_generation_config()
            cfg.rng_seed=seed
            for k,v in DECODE.items():
                setattr(cfg,k,v)
            cfg.max_new_tokens=cap
            result=pipe.generate(text,generation_config=cfg,speaker="pilot",language="japanese")
            return result.speeches[0].data,result.output_sample_rate
        return say

    free, used = [int(x.strip()) for x in subprocess.check_output(
        ["nvidia-smi","--query-gpu=memory.free,memory.used","--format=csv,noheader,nounits"],
        text=True).splitlines()[0].split(",")]
    if free<5000 or used>3500:
        raise RuntimeError("GPU already busy; leaving other applications alone")
    torch=activate_runtime("cuda:0")
    from qwen_tts import Qwen3TTSModel
    path=merged_voice()
    if not torch.cuda.is_bf16_supported():
        raise RuntimeError("Device does not support BF16")
    model=Qwen3TTSModel.from_pretrained(str(path),device_map="cuda:0",dtype=torch.bfloat16,
               attn_implementation="sdpa",trust_remote_code=False,local_files_only=True,use_safetensors=True)
    model.model.eval()
    weight=next(model.model.talker.parameters())
    if (str(weight.device),str(weight.dtype))!=("cuda:0","torch.bfloat16"):
        raise RuntimeError("Expected active BF16 CUDA parameter")
    print(json.dumps({"dtype":str(weight.dtype),"device":str(weight.device),"torch":torch.__version__,
                      "gpu_used_mib_start":used,"gpu_free_mib_start":free}),flush=True)
    def say(text,seed,cap):
        with torch.inference_mode():
            torch.manual_seed(seed)
            wav,rate=model.generate_custom_voice(text=text,language="Japanese",speaker="pilot",
                       non_streaming_mode=True,max_new_tokens=cap,**DECODE)
            torch.cuda.synchronize()
            return wav[0],rate
    return say


def max_gap(pcm, np):
    chunks=pcm[:len(pcm)//480*480].reshape(-1,480)
    if not len(chunks):
        return None
    quiet=np.sqrt(np.mean(chunks**2,axis=1))<.004
    voiced=np.flatnonzero(~quiet)
    longest=current=0
    for row in quiet[voiced[0]:voiced[-1]+1] if len(voiced) else ():
        current=current+1 if row else 0
        longest=max(current,longest)
    return round(longest*.02,3)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--engine",choices=("int8","raw","bf16","talker-bf16","predictor-bf16"),required=True)
    p.add_argument("--fixture",required=True,help="Existing ignored JSON under build/kurisu-pilot")
    p.add_argument("--out",required=True,help="New output tag under build/kurisu-pilot")
    p.add_argument("--warm", action="store_true", help="One neutral voice request before measured segments")
    args=p.parse_args()
    for key in ("HF_HUB_OFFLINE","TRANSFORMERS_OFFLINE","HF_DATASETS_OFFLINE","HF_HUB_DISABLE_TELEMETRY",
                "OPENVINO_TELEMETRY_DISABLED","DO_NOT_TRACK"):
        os.environ[key]="1"
    cases=json.loads(work_path(args.fixture).read_bytes())
    if list(cases) not in (["risk","everyday","holdout"],["risk","everyday","holdout","holdout_extra"]) or any(not (isinstance(t,str) and 1<=len(t)<=90 and t.isprintable()) for t in cases.values()):
        raise ValueError("Expected three or four short Japanese fixture segments")
    destination=work_path(args.out)
    destination.mkdir(exist_ok=False)
    t=monotonic()
    say=setup(args.engine,destination)
    print(json.dumps({"engine":args.engine,"setup_s":round(monotonic()-t,3),"seeds":SEEDS,
                      "sampling":DECODE}),flush=True)
    import numpy as np
    import soundfile as sf
    from amadeus.speech import Transcriber
    asr=Transcriber("ja")
    if args.warm:
        t=monotonic()
        pcm,rate=say("こんにちは。テストを始めます。",79,110)
        a=np.asarray(pcm)
        if rate!=24000 or not len(a) or not np.isfinite(a).all() or np.max(np.abs(a))<1e-5:
            raise ValueError("Warm-up did not generate real PCM")
        print(json.dumps({"engine":args.engine,"warmup_s":round(monotonic()-t,3)}),flush=True)
    for key,text in cases.items():
        for seed in SEEDS:
            cap=min(288,max(75,len(text)*6+14))
            t=monotonic()
            pcm,rate=say(text,seed,cap)
            synth_s=monotonic()-t
            a=np.asarray(pcm,dtype=np.float32).reshape(-1)
            if rate!=24000 or not len(a) or len(a)>60*rate or not np.isfinite(a).all() or np.max(np.abs(a))<1e-5:
                raise ValueError("Invalid pilot PCM")
            transcript=asr.decode(a,rate)
            repeated=unexpected_tandem(normalize(text),normalize(transcript))
            summary={"engine":args.engine,"case":key,"seed":seed,"chars":len(text),"tokens_cap":cap,
                     "audio_s":round(len(a)/rate,3),"synth_s":round(synth_s,3),
                     "production_cap_reject":len(a)>=min(32*rate,(cap-1)*1920),
                     "asr_tandem":bool(repeated),"inner_quiet_s":max_gap(a,np)}
            sf.write(destination/f"{key}-{seed}.wav",a,rate,subtype="PCM_16")
            with (destination/"results.local.jsonl").open("a",encoding="utf-8") as log:
                log.write(json.dumps({**summary,"asr":transcript,"asr_repeated":repeated},ensure_ascii=False)+"\n")
            print(json.dumps(summary),flush=True)


if __name__=="__main__":
    main()


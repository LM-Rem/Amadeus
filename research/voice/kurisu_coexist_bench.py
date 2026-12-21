"""Offline co-residency bench, only synthetic turns, owned loopback server, no audio device."""
import argparse
import contextlib
import http.client
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import threading
import time

from amadeus.local import GEMMA, Ollama, decode_pair
from amadeus.persona import LANG
from amadeus.kurisu_voice_worker import PILOT, validate_model
from research.voice.kurisu_pilot import PROMPTS, activate_runtime, work_path

def log(**kw):
    print(json.dumps(kw, ensure_ascii=True), flush=True)

def gpu():
    a = subprocess.check_output(['nvidia-smi', '--query-gpu=memory.used,memory.free', '--format=csv,noheader,nounits'], text=True, creationflags=subprocess.CREATE_NO_WINDOW)
    return [int(i.strip()) for i in a.splitlines()[0].split(',')]

def rpc(port, path, payload=None, timeout=100):
    con=http.client.HTTPConnection('127.0.0.1',port,timeout=timeout)
    try:
        con.request('GET' if payload is None else 'POST',path,None if payload is None else json.dumps(payload,ensure_ascii=False).encode(),{'Content-Type':'application/json'})
        r=con.getresponse()
        b=r.read(200000)
        if r.status!=200: raise ValueError(f"isolated {path}: HTTP {r.status} {b[:160]!r}")
        return json.loads(b)
    finally:
        con.close()

@contextlib.contextmanager
def server(path):
    manifest=path/'manifests'/'registry.ollama.ai'/'library'/'gemma4'/'12b-it-q4_K_M'
    if not manifest.is_file(): raise ValueError("Gemma local manifest is missing")
    with socket.socket() as s:
        s.bind(('127.0.0.1',0))
        port=s.getsockname()[1]
    env=dict(os.environ, OLLAMA_HOST=f'127.0.0.1:{port}',OLLAMA_MODELS=str(path),OLLAMA_NO_CLOUD='1',OLLAMA_NOPRUNE='1',OLLAMA_NUM_PARALLEL='1')
    exe=shutil.which('ollama.exe')
    if not exe: raise RuntimeError('Ollama not installed')
    p=subprocess.Popen([exe,'serve'], env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
    started=False
    try:
        for _ in range(35):
            if p.poll() is not None: raise RuntimeError('owned server exited')
            try: version=rpc(port,'/api/version',timeout=.5)['version']; break
            except (OSError,ValueError,http.client.HTTPException): time.sleep(.2)
        else: raise RuntimeError('server not ready')
        if GEMMA not in [m['name'] for m in rpc(port,'/api/tags')['models']]: raise RuntimeError('Gemma not visible')
        if rpc(port,'/api/ps')['models']: raise RuntimeError('Unexpected existing models on fresh port')
        started=True; log(owned_port=port,version=version)
        yield port
    finally:
        if started and p.poll() is None:
            try:
                if rpc(port,'/api/ps')['models']:
                    rpc(port,'/api/generate',{'model':GEMMA,'keep_alive':0,'stream':False},timeout=15)
            except Exception as e: log(unload=type(e).__name__)
        if p.poll() is None: p.terminate()
        try: p.wait(5)
        except subprocess.TimeoutExpired: p.kill(); p.wait()
        log(own_server_closed=True)

def speech(kind):
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1', OPENVINO_TELEMETRY_DISABLED='1', DO_NOT_TRACK='1')
    t=time.monotonic()
    if kind=='cpu':
        sys.path.insert(0,str(Path('build/kurisu-runtime').resolve()))
        from openvino_genai import Text2SpeechPipeline
        validate_model(PILOT,pilot=True)
        model=Text2SpeechPipeline(str(PILOT),'CPU',INFERENCE_NUM_THREADS=8,PERFORMANCE_HINT='LATENCY')
        def synth(text,seed):
            cfg=model.get_generation_config(); cfg.max_new_tokens=95
            if hasattr(cfg,'rng_seed'): cfg.rng_seed=seed
            r=model.generate(text,generation_config=cfg,speaker='pilot',language='japanese')
            return r.speeches[0].data,r.output_sample_rate
    else:
        torch=activate_runtime('cuda:0')
        from qwen_tts import Qwen3TTSModel
        folder=work_path('ov-stable/merged')
        cfg=json.loads((folder/'config.json').read_bytes())
        if cfg.get('tts_model_type')!='custom_voice' or cfg['talker_config']['spk_id']!={'pilot':3000}: raise ValueError('Wrong merged voice')
        torch.cuda.reset_peak_memory_stats()
        model=Qwen3TTSModel.from_pretrained(str(folder),device_map='cuda:0',dtype=torch.bfloat16,attn_implementation='sdpa',trust_remote_code=False,local_files_only=True,use_safetensors=True)
        model.model.eval()
        log(weight_device=str(next(model.model.talker.parameters()).device), dtype=str(next(model.model.talker.parameters()).dtype))
        def synth(text,seed):
            with torch.inference_mode():
                torch.manual_seed(seed)
                wav,rate=model.generate_custom_voice(text=text,language='Japanese',speaker='pilot',non_streaming_mode=True,max_new_tokens=95)
                torch.cuda.synchronize()
                return wav[0],rate
    log(tts=kind,cold_setup_s=round(time.monotonic()-t,3))
    def measure(text,seed):
        import numpy as np
        t=time.monotonic()
        a,rate=synth(text,seed)
        a=np.asarray(a).reshape(-1)
        if rate!=24000 or not 4800<len(a)<94*1920 or not np.isfinite(a).all() or np.max(np.abs(a))<.018: raise ValueError('bad or capped waveform')
        return {'pcm_s':round(time.monotonic()-t,3),'wav_s':round(len(a)/rate,3)}
    return measure

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--tts',choices=['cpu','cuda'],required=True)
    ap.add_argument('--models',type=Path,required=True)
    ap.add_argument('--gemma-layers',type=int,choices=range(1,64))
    a=ap.parse_args()
    baseline=gpu()
    if baseline[1]<8000: raise RuntimeError(f'GPU is already busy; no external process stopped: {baseline}')
    log(preamble_mib=baseline)
    stop=threading.Event(); vals=[]
    def watch():
        while not stop.is_set():
            try: vals.append(gpu()[0])
            except (OSError,ValueError,subprocess.SubprocessError): pass
            stop.wait(.30)
    th=threading.Thread(target=watch,daemon=True); th.start()
    try:
        talk=speech(a.tts)
        log(stage='warmup',**talk(PROMPTS[1],101),current_mib=gpu())
        with server(a.models.resolve(strict=True)) as port:
            gen=Ollama(GEMMA)
            for i,(text,zh) in enumerate([('窓を開けよう。','打开窗户吧。'),('水を飲もう。','喝水吧。'),('本を閉じよう。','合上书吧。'),('明日また話そう。','明天再聊吧。')]):
                body=json.loads(gen.prepare([{'role':'system','content':'短い返事。\n'+LANG['dual']},{'role':'user','content':f'機器試験です。ja を「{text}」、zh を「{zh}」としてそのまま返してください。'}]))
                body.update(stream=False,keep_alive='2m'); body['options'].update(temperature=0,seed=79)
                if a.gemma_layers: body['options']['num_gpu']=a.gemma_layers
                t=time.monotonic(); result=rpc(port,'/api/chat',body,timeout=200)
                spoken,_=decode_pair(result['message']['content']).split('｜',1)
                if spoken != text: raise RuntimeError('different synthetic text; cannot compare TTS latency')
                gen_s=time.monotonic()-t
                wave=talk(spoken,110+i); elapsed=time.monotonic()-t
                ps=rpc(port,'/api/ps')['models']
                reported=[{'model':m['name'],'vram_mib':round(m['size_vram']/2**20),'size_mib':round(m['size']/2**20),'ctx':m.get('context_length')} for m in ps]
                if not any(m['model']==GEMMA for m in reported): raise RuntimeError('Gemma evicted')
                log(turn=i+1,exact=(spoken==text),chars=len(spoken),gemma_s=round(gen_s,3),total_s=round(elapsed,3),**wave,cold_or_reload_s=round(result['load_duration']/1e9,3),resident=reported,card_mib=gpu())
    finally:
        stop.set(); th.join(4)
        log(card_sampled_peak_mib=max(vals,default=0),samples=len(vals))
        if a.tts=='cuda' and 'torch' in sys.modules:
            torch=sys.modules['torch']
            if torch.cuda.is_initialized(): log(torch_peak_allocated_mib=round(torch.cuda.max_memory_allocated()/2**20),torch_peak_reserved_mib=round(torch.cuda.max_memory_reserved()/2**20))
if __name__=='__main__':
    main()

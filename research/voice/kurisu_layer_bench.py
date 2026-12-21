"""Direct no-install llama.cpp layer split; no default endpoints or settings are changed."""
import argparse, contextlib, json, os, re, shutil, socket, subprocess, threading, time
from collections import deque
from pathlib import Path

from amadeus.local import GEMMA, Ollama, decode_pair
from amadeus.persona import LANG
from research.voice.kurisu_coexist_bench import gpu, log, rpc, speech
from research.voice.kurisu_pilot import PROMPTS

@contextlib.contextmanager
def server(path, layers):
    install=Path(shutil.which('ollama.exe')).parent/'lib'/'ollama'
    exe=install/'llama-server.exe'
    backend=install/'cuda_v13'/'ggml-cuda.dll'
    if not exe.is_file() or not backend.is_file(): raise FileNotFoundError('Missing local llama-server or NVIDIA backend')
    ref=path/'manifests'/'registry.ollama.ai'/'library'/'gemma4'/'12b-it-q4_K_M'
    a=[m for m in json.loads(ref.read_bytes())['layers'] if m['mediaType']=='application/vnd.ollama.image.model']
    if len(a)!=1 or not re.fullmatch(r'sha256:[0-9a-f]{64}',a[0]['digest']): raise ValueError('unexpected GGUF reference')
    blob=path/'blobs'/a[0]['digest'].replace(':','-')
    if blob.stat().st_size!=a[0]['size']: raise ValueError('wrong GGUF size')
    with blob.open('rb') as f:
        if f.read(4)!=b'GGUF': raise ValueError('Not a GGUF')
    env=dict(os.environ,GGML_BACKEND_PATH=str(backend),PATH=str(install)+';'+str(backend.parent)+';'+os.environ['PATH'])
    with socket.socket() as s: s.bind(('127.0.0.1',0)); port=s.getsockname()[1]
    cmd=[str(exe),'-m',str(blob),'--alias','local-gemma','--host','127.0.0.1','--port',str(port),'--ctx-size','8192','--parallel','1','--n-gpu-layers',str(layers),'--device','CUDA0','--fit','off','--reasoning','off','--verbosity','6','--threads','8','--threads-batch','8']
    t=time.monotonic(); p=subprocess.Popen(cmd,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,stdin=subprocess.DEVNULL,text=True,encoding='utf-8',errors='replace',creationflags=subprocess.CREATE_NO_WINDOW)
    proof=[]; last=deque(maxlen=6)
    def read():
        for line in p.stdout:
            last.append(line.strip())
            if re.search(r'offload|using device CUDA0|CUDA0.*buffer size',line,re.I):
                proof.append(line.strip()[:330])
    th=threading.Thread(target=read,daemon=True);th.start()
    try:
        for _ in range(400):
            if p.poll() is not None: raise RuntimeError(f'owned llama-server exited: {list(last)}')
            try:
                if rpc(port,'/health',timeout=.8)['status']=='ok':break
            except (ValueError,OSError,KeyError): pass
            time.sleep(.2)
        else:raise RuntimeError('owned llama-server not ready')
        if not any(f'offloaded {layers}/49 layers' in v for v in proof):raise RuntimeError(f'No CUDA layer proof: {proof}, {list(last)}')
        log(layer_setting=layers,init_s=round(time.monotonic()-t,3),proof=proof,port=port)
        yield port
    finally:
        if p.poll() is None:p.terminate()
        try:p.wait(6)
        except subprocess.TimeoutExpired:p.kill();p.wait()
        th.join(3)
        log(closed_port=port)

def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--tts',choices=['cpu','cuda'],required=True)
    ap.add_argument('--layers',type=int,nargs='+',choices=range(1,50),required=True)
    ap.add_argument('--models',type=Path,required=True)
    a=ap.parse_args()
    used,free=gpu()
    if free<8000:raise RuntimeError('Other workload present; refusing to evict')
    talk=speech(a.tts)
    log(tts_warmup=talk(PROMPTS[1],101))
    adapter=Ollama(GEMMA)
    for layers in a.layers:
        with server(a.models.resolve(strict=True),layers) as port:
            vals=[]; stop=threading.Event()
            def poll():
                while not stop.is_set(): vals.append(gpu()[0]);stop.wait(.3)
            th=threading.Thread(target=poll,daemon=True);th.start()
            try:
                for i,(ja,zh) in enumerate([('窓を開けよう。','打开窗户吧。'),('水を飲もう。','喝水吧。'),('本を閉じよう。','合上书吧。'),('明日また話そう。','明天再聊吧。')]):
                    m=json.loads(adapter.prepare([{'role':'system','content':'短い返事。\n'+LANG['dual']},{'role':'user','content':f'機器試験です。ja を「{ja}」、zh を「{zh}」としてそのまま返してください。'}]))
                    body={'model':'local-gemma','messages':m['messages'],'response_format':{'type':'json_schema','json_schema':{'name':'pair','strict':True,'schema':m['format']}},'temperature':0,'seed':79,'max_tokens':512,'stream':False}
                    t=time.monotonic(); r=rpc(port,'/v1/chat/completions',body,timeout=160)
                    spoken,_=decode_pair(r['choices'][0]['message']['content']).split('｜',1)
                    if spoken!=ja: raise ValueError('different synthetic text; cannot compare TTS latency')
                    gen=time.monotonic()-t; wave=talk(spoken,110+i)
                    log(layers=layers,turn=i+1,exact=(spoken==ja),chars=len(spoken),gemma_s=round(gen,3),total_s=round(time.monotonic()-t,3),**wave,card_mib=gpu())
            finally:
                stop.set();th.join(3);log(layers=layers,card_sampled_peak_mib=max(vals,default=0),samples=len(vals))
        time.sleep(2)
if __name__=='__main__':main()

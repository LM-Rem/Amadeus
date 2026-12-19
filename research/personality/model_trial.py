"""Same local dual-language pipeline, isolated synthetic history and no audio devices."""
from base64 import b64encode
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor
import http.client
import io
import json
from pathlib import Path
from statistics import median
import struct
from time import perf_counter, time
import zlib

from amadeus.core import Chat, Refused, Store
from amadeus.local import GEMMA, Ollama
from amadeus.speech import JapaneseVoice, Transcriber, spoken

QWEN = "Qwen3.6-35B-M:latest"
SCENES = (
    "你比较喜欢雨天还是晴天？",
    "没考好，有点难过。",
    "你刚才的推理真漂亮。",
    "你是不是害羞了？",
    "我写的代码终于跑通了！",
    "这个实验不需要对照组吧？",
    "夜中に思いついたアイデアって、朝になると変に見えない？",
    "你还记得上个月陪我去海边那天穿的衣服吗？",
)
THREAD = ("我觉得只要程序能跑就够了。", "那我把所有测试删了，反正都能跑。", "刚才我想删的是什么？", "你刚才反驳得倒挺有道理嘛。")
VOICE = ("我喜欢安静的雨天，你呢？", "你是不是嘴硬了？", "忙了这么久，最后还是落选了。")


def api(endpoint, payload=None):
    with closing(http.client.HTTPConnection("127.0.0.1", 11434, timeout=150)) as conn:
        conn.request("POST" if payload else "GET", "/api/" + endpoint,
                     json.dumps(payload).encode() if payload else None,
                     {"Content-Type":"application/json"})
        response = conn.getresponse()
        data = json.load(response)
        if response.status != 200 or data.get("error"):
            raise RuntimeError(data.get("error", response.status))
        return data


def panel(reverse):
    """Draw a synthetic status display with two unequal columns and a numeric label."""
    w,h = 480,300
    rows = [bytearray(b"\xf7\xf8\xfa"*w) for _ in range(h)]
    def rect(x,y,width,height,color):
        for line in rows[y:y+height]:
            line[x*3:(x+width)*3] = bytes(color)*width
    rect(0,0,w,90,(23,35,46))
    digits = {"2":"111001111100111", "7":"111001001001001",
              "4":"101101111001001", "5":"111100111001111"}
    for i,digit in enumerate("45" if reverse else "27"):
        for n, bit in enumerate(digits[digit]):
            if bit == "1":
                rect(198+i*46+n%3*12,15+n//3*12,12,12,(255,255,255))
    for i,color in enumerate(((223,46,48),(12,83,218))):
        size = 150 if i == int(reverse) else 65
        rect(70+200*i,270-size,140,size,color)
    def chunk(tag,data):
        return struct.pack(">I",len(data))+tag+data+struct.pack(">I",zlib.crc32(tag+data))
    return (b"\x89PNG\r\n\x1a\n"+chunk(b"IHDR",struct.pack(">IIBBBBB",w,h,8,2,0,0,0))
            +chunk(b"IDAT",zlib.compress(b"".join(b"\0"+line for line in rows)))+chunk(b"IEND",b""))


def media(model, raw, prompt):
    msg = {"role":"user", "content":prompt, "images":[b64encode(raw).decode()]}
    result = api("chat", {"model":model, "messages":[msg], "stream":False, "think":False,
                          "options":{"num_ctx":8192,"num_predict":80,"temperature":0}})
    return result["message"]["content"]


def audio_check(model, tts, asr):
    import numpy as np
    import soundfile as sf
    for line in ("青い傘を忘れた。", "こんにちは。今日は何を調べますか。", "明日は金曜日です。"):
        np.random.seed(0)
        sample = tts.generate(line)
        buf = io.BytesIO()
        sf.write(buf,sample,tts.rate,format="WAV",subtype="PCM_16")
        buf.seek(0)
        pcm,rate = sf.read(buf,dtype="float32")
        heard = asr.decode(pcm,rate)
        try:
            result = media(model,buf.getvalue(),"请逐字转写这段日语，不翻译。")
        except RuntimeError as exc:
            result = str(exc)[:140]
        print("source",line,"ASR",heard,"native",result,flush=True)


def run(model):
    caps = api("show", {"model": model})["capabilities"]
    print("model", model, caps, flush=True)
    client = Ollama(model)
    logs = []
    def ask(chat, question, group):
        parts = []
        start = perf_counter()
        try:
            chat.send(question,parts.append)
            result = "".join(parts)
        except Refused as exc:
            result = ""
            print("refused",group,str(exc),flush=True)
        seconds = round(perf_counter()-start,3)
        logs.append(dict(group=group, question=question, answer=result, seconds=seconds))
        print(group, seconds, result, flush=True)
        return result

    for i,question in enumerate(SCENES):
        store = Store(":memory:")
        with closing(store.db):
            ask(Chat(store,client,"dual"),question,"warmup" if not i else "single")
    store = Store(":memory:")
    with closing(store.db):
        chat = Chat(store,client,"dual")
        for question in THREAD:
            ask(chat,question,"thread")
        memory = store.memory
        memory.put("ollama","项目代号","蓝杉",int(time())-1)
        memory.put("ollama","项目代号","紫藤",int(time()))
        ask(Chat(store,client,"dual"),"我的项目代号是什么？","memory")
        memory.forget("ollama","项目代号")
        ask(Chat(store,client,"dual"),"我的项目代号是什么？","erased")
    import numpy as np
    tts = JapaneseVoice("F1")
    asr = Transcriber()
    np.random.seed(0)
    sample = tts.generate("青い傘を忘れた。")
    print("ASR",asr.decode(sample,tts.rate),flush=True)
    with ThreadPoolExecutor(max_workers=1) as pool:
        for question in VOICE:
            store = Store(":memory:")
            with closing(store.db):
                chat = Chat(store,client,"dual")
                started = perf_counter()
                task = pool.submit(asr.decode,sample,tts.rate)
                line = ask(chat,question,"voice")
                if line:
                    pcm = tts.generate(spoken(line,"dual"))
                    logs[-1]["pcm"] = round(perf_counter()-started,3)
                    print("pcm",logs[-1]["pcm"],len(pcm),task.result(),flush=True)
    good = [x["seconds"] for x in logs if x["group"]=="single" and x["answer"]]
    print("single",len(good),median(good) if good else None,flush=True)
    folder = Path(__file__).parent/"private"
    folder.mkdir(exist_ok=True)
    (folder/("gemma-run.json" if model==GEMMA else "qwen-run.json")).write_text(
        json.dumps(logs,ensure_ascii=False,indent=2),encoding="utf-8")
    if "vision" in caps:
        for reverse in (False,True):
            print("panel",reverse,media(model,panel(reverse),"读出顶部数字和较高柱的颜色、位置。只回答数字、颜色、左或右。"),flush=True)
    if "audio" in caps:
        audio_check(model, tts, asr)


if __name__ == "__main__":
    if api("ps")["models"]:
        raise SystemExit("本机模型正在使用，请在服务空闲且模型卸载后再测。")
    for name in (GEMMA, QWEN):
        try:
            run(name)
        finally:
            api("generate",{"model":name,"keep_alive":0,"stream":False})

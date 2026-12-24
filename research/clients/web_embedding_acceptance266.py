"""One explicit local, CPU-only synthetic multilingual retrieval test.

Not a model downloader, production index, LLM call, or automatic fallback.
No files or real history read. Caller must separately authorize installed model
runtime use. Compare vector rankings, not inferred factual truth.
"""
import argparse,http.client,json,math,time
MODEL="qwen3-embedding:0.6b"
DIM=1024
# Same synthetic target as #236, with distinct and confusing eligible exemplars.
DOCS=(
    ("target","以前那个蓝色提示灯的识别编号是 ZK-427。"),
    ("other_lamp","红色报警灯的设备序列号是 AB-118。"),
    ("same_color","蓝色电源按钮表面有三道刻痕。"),
    ("other_code","会议室的绿色指示灯编号是 XR-502。"),
    ("negated","白色指示灯目前没有分配识别编号。"),
    ("same_type","夜间走廊的照明灯位于右侧。"),
    ("different","我把纸质笔记夹在书架第二层。"),
    ("schedule","观星日程改到了星期一。"),
    ("device","备用显示设备在桌子的第四格。"),
    ("weather","昨天夜里下过小雨。"),
    ("japanese_other","赤い警報ランプの番号は MN-934 です。"),
)
QUERIES=(
    ("direct","以前那个蓝色提示灯的识别编号是什么？",True),
    ("paraphrase","还记得夜里那个指示设备的代号吗？",True),
    ("japanese","前の青いランプの識別番号は何だった？",True),
    ("no_evidence","备用房间钥匙放在哪里？",False),
)
INSTRUCT="Instruct: Given a personal conversation recall query, retrieve user-authored records that directly provide the requested past detail, preserving speaker and distinctions.\nQuery: "


def _request(route,body=None):
    c=http.client.HTTPConnection("127.0.0.1",11434,timeout=90)
    try:
        c.request("GET" if body is None else "POST",route,None if body is None else json.dumps(body,ensure_ascii=False).encode("utf8"),{"Content-Type":"application/json","Connection":"close"})
        r=c.getresponse();raw=r.read(8*1024*1024+1)
        if r.status!=200 or len(raw)>8*1024*1024:raise ValueError("local_embedding_request_refused")
        out=json.loads(raw)
        if type(out) is not dict or out.get("error"):raise ValueError("local_embedding_request_refused")
        return out
    finally:c.close()


def meta(route):
    rows=_request(route).get("models")
    if type(rows) is not list:raise ValueError("embedding_model_metadata_invalid")
    matching=[r for r in rows if type(r) is dict and r.get("name",r.get("model"))==MODEL]
    if len(matching)!=1:raise ValueError("exact_embedding_model_not_found")
    row=matching[0]
    if not row.get("digest") or row.get("details",{}).get("format")!="gguf":raise ValueError("embedding_model_metadata_invalid")
    return row


def vector(row):
    if type(row) is not list or len(row)!=DIM or any(type(x) not in (int,float) or not math.isfinite(x) for x in row):raise ValueError("embedding_vector_invalid")
    norm=math.sqrt(sum(x*x for x in row))
    if not norm:raise ValueError("embedding_vector_invalid")
    return tuple(x/norm for x in row)


def score(a,b):return sum(x*y for x,y in zip(a,b,strict=True))


def run():
    installed=meta("/api/tags");show=_request("/api/show",{"model":MODEL})
    if "embedding" not in show.get("capabilities",[]):raise ValueError("embedding_capability_invalid")
    requests=0;vectors={};cpu=None;durations=[]
    def embed(texts):
        nonlocal requests,cpu
        if not 1<=len(texts)<=8:raise ValueError("embedding_batch_invalid")
        requests+=1;t=time.monotonic()
        raw=_request("/api/embed",{"model":MODEL,"input":list(texts),"truncate":False,"keep_alive":"5m","options":{"num_gpu":0,"num_ctx":1024}})
        durations.append(round((time.monotonic()-t)*1000,1))
        resident=meta("/api/ps")
        if resident.get("digest")!=installed["digest"] or resident.get("size_vram")!=0:raise ValueError("embedding_cpu_or_weight_unverified")
        cpu=True
        if raw.get("model")!=MODEL or type(raw.get("embeddings")) is not list or len(raw["embeddings"])!=len(texts):raise ValueError("embedding_response_invalid")
        return tuple(vector(row) for row in raw["embeddings"])
    for i in range(0,len(DOCS),8):
        group=DOCS[i:i+8]
        for (key,_),v in zip(group,embed([x[1] for x in group]),strict=True):vectors[key]=v
    qvec=embed([INSTRUCT+x[1] for x in QUERIES]);res=[]
    for (case,_,positive),v in zip(QUERIES,qvec,strict=True):
        ranked=sorted(((score(v,n),k) for k,n in vectors.items()),reverse=True)
        rank=next(i for i,(_,k) in enumerate(ranked,1) if k=="target")
        res.append({"case":case,"expected_target":positive,"target_rank":rank,"top1":ranked[0][1],"top1_score":round(ranked[0][0],4),
                    "top2_score":round(ranked[1][0],4),"top1_margin":round(ranked[0][0]-ranked[1][0],4),"target_score":round(ranked[rank-1][0],4)})
    # Positive retrieval rank is what this test measures. For a negative query,
    # a nearest vector always exists; it does NOT prove a memory or answer.
    return {"model":MODEL,"cpu_verified":cpu,"dimension":DIM,"requests":requests,"remoteProviderCalls":0,"realLlmCalls":0,
            "positive_top1":sum(x["expected_target"] and x["target_rank"]==1 for x in res),"positive_top3":sum(x["expected_target"] and x["target_rank"]<=3 for x in res),
            "positive_total":3,"batch_elapsed_ms":durations,"results":res,"note":"Vector retrieval ranks only; no claim about answer quality. Negative nearest vector and withdrawal require source guard."}


def main():
    parser=argparse.ArgumentParser();parser.add_argument("--allow-real-embedding-model",action="store_true",required=True);parser.parse_args()
    try:out=run()
    except (ValueError,OSError,http.client.HTTPException) as exc:
        print(json.dumps({"ok":False,"error":str(exc) if isinstance(exc,ValueError) else type(exc).__name__},ensure_ascii=False),flush=True);return 2
    print(json.dumps(out,ensure_ascii=False,indent=2),flush=True);return 0
if __name__=="__main__":raise SystemExit(main())

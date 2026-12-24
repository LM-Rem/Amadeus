"""Seeded, synthetic #212 recall, broad-query rejection and clean delta benchmark."""
from argparse import ArgumentParser
import json
from pathlib import Path
from random import Random
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import UUID

from amadeus.web_chat_withdrawal import init_candidate
from amadeus.web_memory_rag_amf2 import AMF2MemoryRAG
from amadeus.web_memory_incremental_index import AMF2IncrementalIndex
from amadeus.web_replica import _digest_json

SEED=212
GOLD=("琥珀刻度","麦穗胶片","杉木纹盒","晶簧碎片","黑曜云纹","星河锐齿")
ABSENT=("赤铅墨匣","乌金线轴","声锥芯片","重标弦套","紫色焊料","铜环底座")
CONTROL=("早安","谢谢","你好","在吗","最近","天气不错")
BODIES=("记录读数","常规记录","耗材整理","检查栏位","天气不错","在吗","早安","你好","谢谢","最近")

def event(seq,text,*,history=()):
    oid=str(UUID(int=seq))
    body={"answer":"はい。｜合成。","sources":[],"text":text,"withdrawn":[],"clipped_by":None,"history":list(history)}
    return dict(seq=seq,node="pc",op_id=oid,id=oid,action="chat",counter=0,
                modified_ms=1700000000000+seq,unstable=False,body=body,body_hash=_digest_json(body),
                request_hash=_digest_json(["chat",{"text":text}]))

def run(n=1000,seed=SEED):
    if type(n)is not int or not 0<=n<=100_000:raise ValueError("fixture_size")
    rng=Random(seed);gold={}
    # Anchor records first, then N distractions; no newest-page shortcut.
    with TemporaryDirectory(prefix="amadeus-index212-") as d:
        p=init_candidate(Path(d)/"synthetic","cloud");idx=AMF2IncrementalIndex(p);rag=AMF2MemoryRAG(p)
        try:
            buf=[]
            for seq in range(1,n+len(GOLD)+1):
                if seq<=len(GOLD):
                    k=GOLD[seq-1];s="当时留在架上的标记是"+k+"。";gold[k]=str(UUID(int=seq))
                else:
                    s=rng.choice(BODIES)+" "+str(seq)
                    if seq%10==0:s+=" "+rng.choice(GOLD)[:2]  # partial overlap, not the target
                buf.append(event(seq,s))
                if len(buf)==50 or seq==n+len(GOLD):p.store.ingest(buf);buf=[]
            t=perf_counter();built=idx.rebuild(mode="normal");build_s=perf_counter()-t
            results=[];warm=[];splits=0
            for k,op in gold.items():
                t=perf_counter();r=idx.search_report(rag,[k],mode="normal");warm.append((perf_counter()-t)*1000)
                results.append(bool(r.hits and r.hits[0].op_id==op))
                # All selected quote text truly contains both fragments.
                r=idx.search_report(rag,[k[2:]+" "+k[:2]],mode="normal")
                splits+=any(h.op_id==op for h in r.hits)
            missing=sum(bool(idx.search_report(rag,[k],mode="normal").hits) for k in ABSENT)
            greetings=sum(bool(idx.search_report(rag,[k],mode="normal").hits) for k in CONTROL)
            extra=event(n+len(GOLD)+1,"最后追加玄鸟测针。");p.store.ingest([extra]);t=perf_counter()
            after=idx.refresh(mode="normal");delta_ms=(perf_counter()-t)*1000
            latest=idx.search_report(rag,["玄鸟测针"],mode="normal")
            assert latest.hits[0].op_id==extra["op_id"] and all(results) and splits==len(GOLD) and not(missing or greetings)
            assert after["deltaRows"]==1 and after["documents"]==built["documents"]+1
            try:
                import resource
                peak=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,1)
            except ImportError:peak=None
            return {"seed":seed,"distractors":n,"exactTop1":sum(results),"reorderedAt5":splits,
                    "gold":len(gold),"absentFalseHits":missing,"nonRecallFalseHits":greetings,
                    "negativeQueries":len(ABSENT)+len(CONTROL),"buildSeconds":round(build_s,3),
                    "directMedianMs":round(median(warm),2),"appendMs":round(delta_ms,2),
                    "deltaRows":after["deltaRows"],"sqliteMiB":round(after["sqliteBytes"]/2**20,1),
                    "linuxPeakProcessMiB":peak}
        finally:idx.clear();rag.clear();p.stop()

if __name__=="__main__":
    args=ArgumentParser();args.add_argument("--distractors",nargs="+",type=int,default=[0,1000,100000])
    for count in args.parse_args().distractors:print(json.dumps(run(count),ensure_ascii=False),flush=True)

"""Local-only #202 size/quality benchmark. Creates then cleans an isolated AMF2 fixture."""
from argparse import ArgumentParser
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import UUID
import json

from amadeus.web_chat_withdrawal import init_candidate
from amadeus.web_memory_rag_amf2 import AMF2MemoryRAG
from amadeus.web_memory_retrieval_index import AMF2RetrievalIndex
from amadeus.web_replica import _digest_json

NEEDLES=("铂舟珐琅","雾塔紫徽章","声纹暗箱","瓷片微光","澄蓝静簧","琥珀刻度")


def populate(pair,n,profile='mixed'):
    if profile not in ('mixed','short'):raise ValueError('invalid_profile')
    truth={}
    points={1+(n-1)*i//(len(NEEDLES)-1):s for i,s in enumerate(NEEDLES)}
    batches=[];kinds=("桥面","传感器","工装","光路","夹具","量程","支架","测试台")
    for i in range(1,n+1):
        oid=str(UUID(int=i))
        text=("合成样本 "+str(i)+"：在"+kinds[i%8]+"记录三处读数，下一步比较样件温差。"
              if profile=="mixed" else "记录读数 "+str(i))
        if i in points:
            text+=" 本段唯一记号是"+points[i]+"。"
            truth[points[i]]=oid
        body={"answer":"です。｜合成。","sources":[],"text":text,"withdrawn":[],"clipped_by":None,"history":[]}
        batches.append(dict(seq=i,node="pc",op_id=oid,id=oid,action="chat",counter=0,
                           modified_ms=1700000000000+i,unstable=False,body=body,body_hash=_digest_json(body),
                           request_hash=_digest_json(["chat",{"text":text}])))
        if len(batches)==50 or i==n:pair.store.ingest(batches);batches=[]
    return truth


def run(n,profile='mixed'):
    if type(n) is not int or not 10000<=n<=100000:raise ValueError("synthetic_rows_10000_to_100000")
    with TemporaryDirectory(prefix="amadeus-index202-") as temp:
        pair=init_candidate(Path(temp)/"synthetic","cloud")
        try:
            t=perf_counter();truth=populate(pair,n,profile);setup=perf_counter()-t
            idx=AMF2RetrievalIndex(pair);t=perf_counter()
            stats=idx.rebuild(mode="normal");build=perf_counter()-t
            base=AMF2MemoryRAG(pair);baseline=0;hits=0;split_hits=0;warm=[];ranks=[]
            for q,oid in truth.items():
                one=base.search([q],mode="normal");baseline+=any(h.op_id==oid for h in one.hits)
                # Two reordered fragments, not the exact planted phrase.
                middle=len(q)//2
                shifted=idx.search([q[middle:]+" "+q[:middle]],mode="normal")
                split_hits+=any(h.op_id==oid for h in shifted.hits)
                for turn in range(3):
                    t=perf_counter();r=idx.search([q],mode="normal");warm.append((perf_counter()-t)*1000)
                    if turn==0:
                        ranks.append(next((j for j,h in enumerate(r.hits,1) if h.op_id==oid),0))
                        hits+=bool(ranks[-1])
            q=NEEDLES[0];t=perf_counter();r=base.search([q],mode="normal");pages=1
            while r.partial:r=base.search([q],mode="normal",cursor=r.cursor);pages+=1
            full_ms=(perf_counter()-t)*1000
            assert r.hits and r.hits[0].op_id==truth[q]
            assert not idx.search(["锆锭锶镍"],mode="normal").hits
            broad=idx.search(["记录读数"],mode="normal")
            assert hits==len(NEEDLES) and split_hits==len(NEEDLES) and broad.partial
            try:
                import resource
                peak=round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss/1024,1)  # Linux KiB
            except ImportError:peak=None
            return {"rows":n,"profile":profile,"splitKeywordAt5":split_hits,"linuxWholeProcessPeakMiB":peak,"fixtureSeconds":round(setup,3),"buildSeconds":round(build,3),**stats,
                    "goldQueries":len(NEEDLES),"rankAt5":ranks,"firstPageAt5":baseline,"indexedAt5":hits,
                    "warmMedianMs":round(median(warm),2),"warmMaxMs":round(max(warm),2),
                    "oldestFullScanPages":pages,"oldestFullScanMs":round(full_ms,2),
                    "broadReranked":broad.reranked,"broadPartial":broad.partial}
        finally:pair.stop()


if __name__=="__main__":
    ap=ArgumentParser();ap.add_argument("--rows",type=int,default=10000)
    ap.add_argument("--profile",choices=("mixed","short"),default="mixed")
    opt=ap.parse_args();print(json.dumps(run(opt.rows,opt.profile),ensure_ascii=False))

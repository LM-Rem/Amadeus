"""#223 fixed synthetic large component archive; no production DB or provider."""
from argparse import ArgumentParser
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import UUID,uuid4

from amadeus.web_memory_component_store import ComponentStore,_new_add,_event
from amadeus.web_memory_component_index import ComponentMemoryIndex

GOLD=("琥珀刻度","麦穗胶片","杉木纹盒","晶簧碎片","黑曜云纹","星河锐齿")
REPLY=("青莲杆尺","黛色铜钟","玉白电阻","赤石珠层","栗纹镜盒","夜航光栅")
NO=("未建磨砂阀","紫雾杠杆","晴空锥片","铜陵染料","你好！","天气不错。","谢谢")


def run(distractors):
    with TemporaryDirectory(prefix="amadeus-component-223-bench-") as root:
        p=Path(root);pair=str(uuid4())
        s=ComponentStore.initialize(p/"state.sqlite",p/"state.floor",pair=pair,node="cloud")
        idx=ComponentMemoryIndex.initialize(p/"index.sqlite",s)
        try:
            seq=0;batch=[];gold=[];reply=[]
            t=perf_counter()
            for i in range(distractors+len(GOLD)):
                op=str(UUID(int=i+1))
                seq+=1
                u,e=_new_add(pair,"pc",seq,"user",op,GOLD[i]+"在二号盒" if i<len(GOLD) else ("天气不错" if i%10==0 else "例行读数"),recorded_ms=1700000000000+seq)
                batch.append(e)
                seq+=1
                a,e=_new_add(pair,"pc",seq,"assistant",op,REPLY[i]+"是合成回复" if i<len(REPLY) else "合成回复",parents=(u,),recorded_ms=1700000000000+seq)
                batch.append(e)
                if i<len(GOLD):gold.append(u);reply.append(a)
                if len(batch)==64 or i+1==distractors+len(GOLD):
                    s.ingest(batch,authenticated_peer="pc",mode="normal");batch=[]
            source_s=perf_counter()-t
            t=perf_counter();built=idx.refresh(mode="normal");build_s=perf_counter()-t
            times=[];exact=0;role=0;split=0
            for i,q in enumerate(GOLD):
                t=perf_counter();r=idx.retrieve(q,mode="normal",roles=("user",));times.append((perf_counter()-t)*1000)
                exact+=r.refs[:1]==(gold[i],)
                role+=idx.retrieve(REPLY[i],mode="normal",roles=("assistant",)).refs[:1]==(reply[i],)
                split+=gold[i] in idx.retrieve(q[2:]+" "+q[:2],mode="normal",roles=("user",)).refs
            false=sum(bool(idx.retrieve(q,mode="normal").refs) for q in NO)
            u,a=s.append_turn(str(uuid4()),"最后追加羽白探针","はい。｜合成。",context=s.freeze([],mode="normal"),mode="normal")
            t=perf_counter();delta=idx.refresh(mode="normal");delta_ms=(perf_counter()-t)*1000
            assert idx.retrieve("羽白探针",mode="normal").refs[:1]==(u,)
            assert delta["deltaRows"]==2 and delta["rebuilds"]==built["rebuilds"]
            old=idx.retrieve(GOLD[0],mode="normal",roles=("user",))
            s.withdraw(str(uuid4()),"turn",gold[0].operation,mode="normal")
            assert not idx.retrieve(GOLD[0],mode="normal",roles=("user",)).refs
            assert not idx.retrieve(REPLY[0],mode="normal",roles=("assistant",)).refs
            assert idx.stats()["rebuilds"]==delta["rebuilds"]+1
            assert exact==role==split==len(GOLD) and not false
            return {"components":built["documents"],"distractorTurns":distractors,"exactTop1":exact,
                "assistantTop1":role,"splitAt5":split,"negativeQueries":len(NO),"false":false,
                "sourceIngestSeconds":round(source_s,3),"buildSeconds":round(build_s,3),"directMedianMs":round(median(times),2),
                "twoComponentAppendMs":round(delta_ms,2),"sqliteMiB":round(built["sqliteBytes"]/2**20,2),"externalCalls":0}
        finally:idx.close();s.close()


if __name__=="__main__":
    parser=ArgumentParser();parser.add_argument("--distractors",type=int,nargs="+",default=[0,1000,49994])
    for n in parser.parse_args().distractors:print(json.dumps(run(n)),flush=True)


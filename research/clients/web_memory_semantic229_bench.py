"""Run #229 deliberately synthetic quality/latency, no real model.

Fake vectors are assigned by fixture, including a deliberate false similarity.
Report retrieval quality separately from model accuracy (which is NOT tested).
"""
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter
from uuid import uuid4
from contextlib import nullcontext
import random

from amadeus.web_amf2_runtime import LocalAccess
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_memory_component_index import ComponentMemoryIndex
from amadeus.web_memory_semantic import LocalSemanticMemory,LoopbackEmbedding,_quantize,_similarity
from tests.test_web_memory_semantic229 import Fake,MODEL,DIGEST,DIM,GOLD,OTHER,JAPANESE,PARAPHRASE,NEGATIVE,MISLEADING,AMBIGUOUS


def record_ms(times,fn):
    t=perf_counter();out=fn();times.append((perf_counter()-t)*1000);return out


def metric(ts):
    return {"medianMs":round(median(ts),2),"p95Ms":round(sorted(ts)[max(0,(95*len(ts)+99)//100-1)],2)}


def run():
    fake=Fake()
    try:
        with TemporaryDirectory(prefix="amadeus-semantic-229-bench-") as root:
            p=Path(root);s=ComponentStore.initialize(p/"state",p/"state.floor",pair=str(uuid4()),node="cloud")
            lex=ComponentMemoryIndex.initialize(p/"index",s);a=LocalAccess("web",nullcontext)
            sem=LocalSemanticMemory(s,lex,LoopbackEmbedding(MODEL,DIGEST,DIM,port=fake.server.server_port),enabled=True)
            try:
                gold,_=s.append_turn(str(uuid4()),GOLD,"合成的答复。",context=s.freeze([],mode="normal"),mode="normal")
                s.append_turn(str(uuid4()),OTHER,"另一个合成答复。",context=s.freeze([],mode="normal"),mode="normal")
                lex.refresh(mode="normal")
                build=[]
                while not record_ms(build,lambda:sem.build_step(a,batch=2))["complete"]:pass
                lexical_times=[];hybrid_times=[];cases=[]
                for q,answer in (("玄鸟标片",gold),(JAPANESE,gold),(PARAPHRASE,gold),
                                  (NEGATIVE,None),(AMBIGUOUS,None),(MISLEADING,None)):
                    raw=record_ms(lexical_times,lambda:lex.retrieve(q,mode="normal",roles=("user",)))
                    hybrid=record_ms(hybrid_times,lambda:sem.retrieve(q,a,roles=("user",),include_semantic_only=True))
                    default=sem.retrieve(q,a,roles=("user",))
                    cases.append((answer,raw.refs,hybrid.refs,default.refs,hybrid.semantic_candidates))
                pos=[c for c in cases if c[0] is not None];neg=[c for c in cases if c[0] is None]
                counts={"positiveQueries":len(pos),"negativeQueries":len(neg),
                        "lexicalCorrect":sum(c[0] in c[1] for c in pos),"fusionCandidateCorrect":sum(c[0] in c[2] for c in pos),
                        "defaultVerifiedSelectionCorrect":sum(c[0] in c[3] for c in pos),
                        "lexicalFalse":sum(bool(c[1]) for c in neg),
                        "fusionCandidateFalse":sum(bool(c[2]) for c in neg),
                        "defaultSelectionFalse":sum(bool(c[3]) for c in neg)}
                assert counts=={"positiveQueries":3,"negativeQueries":3,"lexicalCorrect":1,"fusionCandidateCorrect":3,
                    "defaultVerifiedSelectionCorrect":1,"lexicalFalse":0,"fusionCandidateFalse":1,"defaultSelectionFalse":0},counts
                rng=random.Random(229);vectors=[_quantize([rng.uniform(-1,1) for _ in range(384)],384) for _ in range(4096)]
                scan=[]
                for _ in range(3):
                    query=_quantize([rng.uniform(-1,1) for _ in range(384)],384)
                    record_ms(scan,lambda:max(_similarity(query,v) for v in vectors))
                return {**counts,"lexical":metric(lexical_times),"fakeHttpFusion":metric(hybrid_times),
                        "fakeBuildBatch":metric(build),"quantized384x4096ScoreScan":metric(scan),
                        "vectorPayloadBytes":4096*384,"loopbackFakeEmbedRequests":len(fake.posts),
                        "realEmbeddingModels":0,"realLLM":0,"externalCalls":0}
            finally:sem.clear();lex.close();s.close()
    finally:fake.stop()


if __name__=="__main__":print(json.dumps(run()),flush=True)


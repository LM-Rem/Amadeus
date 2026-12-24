"""Only explicit, synthetic five-question end-to-end local semantic acceptance.

No real conversation, no model download or remote provider; both exact local
models must already be resident and embedding verified CPU. No query planner
LLM calls: isolate semantic retrieval contribution using the native runtime.
"""
import argparse,json,time,os
from shutil import copyfile
from contextlib import ExitStack,nullcontext
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from amadeus.web_amf2_runtime import LocalAccess
from amadeus.web_component_evidence_reply import ComponentEvidenceReply
from amadeus.web_component_lifetime import ComponentLifetime
from amadeus.web_component_multilingual_semantic import PersistentSemanticMemory,SemanticConfig
from amadeus.web_memory_component_index import ComponentMemoryIndex
from amadeus.web_memory_component_store import ComponentStore
from amadeus.web_memory_window import TokenBudget,local_counter
from .web_component_local_acceptance236 import CaptureLocal,CASES,MARK,_old_source
from .web_embedding_acceptance266 import MODEL as EMBEDDING,DOCS,meta

GEMMA="gemma4:12b-it-q4_K_M"


def run(*,targeted=False):
    cases=tuple(x for x in CASES if x[0] in ("japanese","no_evidence","withdrawn")) if targeted else CASES
    model=CaptureLocal(GEMMA)
    if not model.ready():return {"ok":False,"reason":"resident_local_model_required","realModelCalls":0}
    try:emb=meta("/api/ps");installed=meta("/api/tags")
    except (ValueError,OSError):return {"ok":False,"reason":"resident_embedding_required","realModelCalls":0}
    if emb.get("size_vram")!=0 or installed.get("digest")!=emb.get("digest"):
        return {"ok":False,"reason":"cpu_embedding_or_digest_unverified","realModelCalls":0}
    config=SemanticConfig(EMBEDDING,emb["digest"],1024,enabled=True,cpu=True,roles=("user",),max_vectors=128)
    results=[];indexed=0
    with TemporaryDirectory(prefix="amadeus-semantic-269-") as tmp:
        root=Path(tmp).resolve();base=root/"synthetic-baseline";base.mkdir(mode=0o700);pair=str(uuid4())
        t0=time.monotonic();access=LocalAccess("pc",nullcontext)
        # Build one identical, wholly synthetic baseline once. Copy only these
        # explicitly owned closed DB files into five separate case directories;
        # a response generated in one case cannot contaminate another.
        with ExitStack() as stack:
            store=ComponentStore.initialize(base/"native.db",base/"floor.db",pair=pair,node="pc");stack.callback(store.close)
            ix=ComponentMemoryIndex.initialize(base/"lexical.db",store);stack.callback(ix.close)
            source=_old_source(store)
            for key,txt in DOCS:
                if key=="target":continue
                store.append_turn(str(uuid4()),txt,"はい。｜合成干扰。",context=store.freeze((),mode="normal"),mode="normal")
            for n in range(28):
                store.append_turn(str(uuid4()),"独立合成观察 "+str(n),"はい。｜合成。",context=store.freeze((),mode="normal"),mode="normal")
            semantic=PersistentSemanticMemory(base/"semantic.sqlite3",store,ix,config,allow_create=True);stack.callback(semantic.close)
            for _ in range(8):
                st=semantic.build_step(access,batch=8);indexed+=st.get("added",0)
                if st.get("fallback") is not None:return {"ok":False,"reason":"embedding_index_unavailable","indexed":indexed,"realModelCalls":model.attempts,"results":results}
                if st.get("complete"):break
            if not semantic.stats().get("complete"):return {"ok":False,"reason":"embedding_index_incomplete","indexed":indexed,"realModelCalls":model.attempts,"results":results}
        index_ms=round((time.monotonic()-t0)*1000,1)
        for name,prompt,queries,expect,withdrawn in cases:
            case=root/name;case.mkdir(mode=0o700)
            for n in ("native.db","floor.db","semantic.sqlite3"):
                copyfile(base/n,case/n)
                if os.name=="posix":(case/n).chmod(0o600)
            with ExitStack() as stack:
                store=ComponentStore(case/"native.db",case/"floor.db",pair=pair,node="pc");stack.callback(store.close)
                ix=ComponentMemoryIndex.initialize(case/"lexical.db",store);stack.callback(ix.close)
                semantic=PersistentSemanticMemory(case/"semantic.sqlite3",store,ix,config);stack.callback(semantic.close)
                if withdrawn:
                    store.withdraw(str(uuid4()),"turn",source.operation,mode="normal")
                    # The ordinary semantic read will invalidate the copied source;
                    # no extra embedding of the retained identical components.
                budget=TokenBudget(model.model,count_tokens=local_counter(model.model,model))
                runtime=ComponentEvidenceReply(store,model,enabled=True,index=ix,lifetime=ComponentLifetime(store),budget=budget)
                runtime.bind_semantic(semantic,automatic=True)
                # Diagnostic observation of the SAME retrieval operation. No extra
                # query or embedding, no source IDs or history text in the report.
                retrieval_trace={};original_retrieve=semantic.retrieve
                def observed_retrieve(*args,**kwargs):
                    out=original_retrieve(*args,**kwargs)
                    candidates=list(out.semantic_candidates)
                    retrieval_trace.update({"target_candidate_rank":next((i for i,c in enumerate(candidates,1) if c.ref==source),None),
                        "target_candidate_score":next((round(c.similarity,4) for c in candidates if c.ref==source),None),
                        "candidate_scores":[round(c.similarity,4) for c in candidates[:5]],"target_selected_for_budget":source in out.refs,
                        "target_lexical":source in out.lexical_refs,"retrieval_fallback":out.fallback})
                    return out
                semantic.retrieve=observed_retrieve
                # Make the negative explicitly exercise retrieval, rather than treating
                # ordinary no-intent classification as a semantic-negative success.
                if name=="no_evidence":queries=("备用房间钥匙",)
                model.context=None;t1=time.monotonic()
                try:
                    receipt=runtime.generate(access,op_id=str(uuid4()),prompt=prompt,queries=queries,semantic_only_opt_in=bool(queries))
                    answer=runtime.answer(access,receipt["answer"])
                    actual=model.context.system_prompt+"\n"+"\n".join(x["content"] for x in model.context.history_messages)
                    parent=source in store.describe(receipt["answer"],mode="normal").parents
                    in_prompt=MARK in actual and parent;marker=MARK in answer
                    abstain=any(x in answer for x in ("没有足够","不知道","查不到","没有记录","无法确认","不能确认","没有找到相关信息","没有关于这个问题的相关数据","確認できない","分からない","記録がない","含まれていない","知らない","わからない","記憶には存在しない","記録の中には見当たらない"))
                    passed=(expect and in_prompt and marker) or (not expect and not in_prompt and not marker and abstain)
                    results.append({"case":name,"status":"pass" if passed else "manual_review","expected_source":expect,"target_in_prompt":in_prompt,
                                    "marker_in_answer":marker,"answer":answer,"semantic_state":receipt.get("semanticState"),"semantic_candidates":receipt.get("semanticCandidateCount",0),
                                    "index_ms":index_ms,"answer_elapsed_ms":round((time.monotonic()-t1)*1000,1),"ollama_reported":model.reported,"retrieval_trace":retrieval_trace})
                except (ValueError,RuntimeError,OSError) as exc:
                    results.append({"case":name,"status":"failed","error_type":type(exc).__name__,"index_ms":index_ms})
    return {"ok":all(x["status"]=="pass" for x in results),"results":results,"real_main_attempts":model.attempts,"indexed_synthetic_documents":indexed,"max_llm_attempts":len(cases),"llm_planner_attempts":0,"remoteProviderCalls":0}


def main():
    p=argparse.ArgumentParser();p.add_argument("--allow-real-local-semantic",action="store_true",required=True);p.add_argument("--targeted",action="store_true");a=p.parse_args()
    result=run(targeted=a.targeted);print(json.dumps(result,ensure_ascii=False,indent=2),flush=True);return 0 if result["ok"] else 1
if __name__=="__main__":raise SystemExit(main())

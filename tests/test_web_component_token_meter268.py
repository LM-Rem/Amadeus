"""Exact native-template contract, synthetic GGUF metadata/wire only."""
from contextlib import nullcontext
import copy
import ctypes
from importlib.machinery import ModuleSpec
import json
from pathlib import Path
import re
import sys
from tempfile import TemporaryDirectory
from threading import Event
from types import ModuleType,SimpleNamespace
from unittest import TestCase
from unittest.mock import patch
from uuid import uuid4

from amadeus.web_amf2_runtime import LoopbackModel
from amadeus.web_component_evidence_reply import ModelContext
from amadeus.web_component_token_meter import (
    MeterReview,ResidentTokenMeter,TEMPLATES,digest,fixture_budget,live_matches,render_chat,verify_assets,wire_messages)
from amadeus.web_memory_window import TokenBudget
from tests import test_pc_offline_dialogue as fakepc

VERSION="0.0.1-fixture"
SERIALIZER="gemma-merged-first-system-v1"

def simple_count(text,special=False):
    # Intentionally deterministic compressed synthetic multilingual tokenization,
    # not an estimate of actual Gemma/Qwen or a learned calibration ratio.
    return len(re.findall(r"<[^>]+>|[\u3400-\u9fff\u3040-\u30ff]{1,3}|[a-zA-Z0-9_]{1,4}|[^\n]|\n",text))+int(special)

def review_for(manifest="a"*64,gguf="b"*64,serializer=SERIALIZER):
    return MeterReview(fakepc.MODEL,manifest,gguf,digest(TEMPLATES[serializer].encode("utf8")),serializer,VERSION,VERSION,"c"*64)

def metadata(review):
    row={"name":review.model,"digest":review.manifest_sha,"details":{"format":"gguf"},"size":2000000}
    return {"tags":{"models":[dict(row)]},"resident":{"models":[dict(row)]},
            "show":{"template":TEMPLATES[review.serializer],"capabilities":["completion"],
                    "model_info":{"general.architecture":"fixture"}},"version":{"version":VERSION}}

def assets(root,*,extra=()):
    gguf=root/"fixture.gguf";gguf.write_bytes(b"GGUF"+b"SYNTHETIC"*150000)
    gb=gguf.read_bytes();gh=digest(gb);tb=TEMPLATES[SERIALIZER].encode("utf8")
    layers=[{"mediaType":"application/vnd.ollama.image.model","digest":"sha256:"+gh,"size":len(gb)},
            {"mediaType":"application/vnd.ollama.image.template","digest":"sha256:"+digest(tb),"size":len(tb)},*extra]
    manifest=root/"manifest.json";raw=json.dumps({"schemaVersion":2,"layers":layers},separators=(",",":")).encode("utf8")
    manifest.write_bytes(raw)
    return review_for(digest(raw),gh),manifest,gguf


class Meter(TestCase):
    def setUp(self):
        self.review=review_for();self.meta=metadata(self.review)
    def lease(self,count=simple_count):
        return fixture_budget(self.review,count,lambda:self.meta,self.review.manifest_sha)

    def test_known_exact_whole_serializer_multilingual_and_special_markers(self):
        msgs=wire_messages("指令！",({"role":"user","content":"写真🙂"},{"role":"assistant","content":"はい。｜好的。"}),"新问题？")
        gemma="<start_of_turn>user\n指令！\n\n写真🙂<end_of_turn>\n<start_of_turn>model\nはい。｜好的。<end_of_turn>\n<start_of_turn>user\n新问题？<end_of_turn>\n<start_of_turn>model\n"
        chatml="<|im_start|>system\n指令！<|im_end|>\n<|im_start|>user\n写真🙂<|im_end|>\n<|im_start|>assistant\nはい。｜好的。<|im_end|>\n<|im_start|>user\n新问题？<|im_end|>\n<|im_start|>assistant\n"
        self.assertEqual(render_chat(SERIALIZER,msgs),gemma)
        self.assertEqual(render_chat("chatml-literal-v1",msgs),chatml)
        used=[]
        def count(text,special):used.append((text,special));return simple_count(text,special)
        b=self.lease(count)
        self.assertEqual(b.headroom(msgs),4096-384-simple_count(gemma,True)-24)
        self.assertEqual(used,[(gemma,False),(gemma,True)])
        self.assertEqual(b.mode,"verified_template_native")
        self.assertTrue(b.fixture)

    def test_long_multilingual_counts_and_observations_do_not_calibrate(self):
        msgs=wire_messages("这是普通权限下的固定上下文。",(),"日中混合文本あいうえお"*500)
        b=self.lease();old=TokenBudget(self.review.model)
        self.assertLess(old.headroom(msgs),0)
        room=b.headroom(msgs)
        self.assertGreater(room,0)
        self.assertEqual(b.diagnostic(msgs,actual_prompt_eval_count=1131)["actual_prompt_eval_count"],1131)
        self.assertTrue(b.diagnostic(msgs,actual_prompt_eval_count=9000)["observation_exceeds_estimate"])
        self.assertEqual(b.headroom(msgs),room)
        self.meta["resident"]["models"][0]["digest"]="d"*64
        self.assertFalse(b.recheck(msgs))
        self.assertEqual(b.mode,"conservative_estimate")
        self.assertEqual(b.headroom(msgs),old.headroom(msgs))
        self.meta=metadata(self.review) # fallback sticky within this turn
        self.assertEqual(b.headroom(msgs),old.headroom(msgs))
        self.assertTrue(b.recheck(wire_messages("固定指令",(),"短问。")))

    def test_live_version_template_hidden_messages_and_changed_weights(self):
        self.assertTrue(live_matches(self.review,self.review.manifest_sha,self.meta))
        for name,mutate in (
                ("template",lambda m:m["show"].update(template=m["show"]["template"]+" ")),
                ("version",lambda m:m["version"].update(version="changed")),
                ("system",lambda m:m["show"].update(system="hidden")),
                ("messages",lambda m:m["show"].update(messages=[{"role":"assistant","content":"extra"}])),
                ("offline",lambda m:m["resident"].update(models=[])),
                ("remote",lambda m:m["show"].update(remote_host="external"))):
            with self.subTest(name=name):
                self.meta=metadata(self.review);mutate(self.meta)
                self.assertEqual(self.lease().mode,"conservative_estimate")
        self.meta=metadata(self.review)
        self.assertFalse(live_matches(self.review,"d"*64,self.meta))

    def test_counter_failure_and_unproven_message_shape_sticky_fallback(self):
        msgs=wire_messages("固定",(),"你好")
        b=self.lease(lambda text,special:False)
        self.assertEqual(b.headroom(msgs),TokenBudget(self.review.model).headroom(msgs))
        self.assertEqual(b.mode,"conservative_estimate")
        b=self.lease()
        bad=({"role":"system","content":"固定"},{"role":"user","content":"你好","images":[]})
        with self.assertRaisesRegex(ValueError,"unverified_chat_shape"):render_chat(SERIALIZER,bad)
        self.assertEqual(b.headroom(bad),TokenBudget(self.review.model).headroom(bad))
        self.assertEqual(b.mode,"conservative_estimate")
        with self.assertRaises(ValueError):MeterReview(fakepc.MODEL,"a"*64,"b"*64,"c"*64,"unknown",VERSION,VERSION,"d"*64)

    def test_explicit_assets_only_hash_layer_identity_and_hidden_layer_reject(self):
        root=Path(self.enterContext(TemporaryDirectory())).resolve()
        review,manifest,gguf=assets(root)
        with self.assertRaisesRegex(ValueError,"explicit_meter_asset_read_required"):
            verify_assets(review,None,None)
        proof=verify_assets(review,manifest,gguf,allow_weight_read=True)
        self.assertTrue(proof.current())
        with gguf.open("ab") as f:f.write(b"x")
        self.assertFalse(proof.current())
        with self.assertRaisesRegex(ValueError,"meter_layer_mismatch"):
            verify_assets(review,manifest,gguf,allow_weight_read=True)
        review,manifest,gguf=assets(root,extra=({"mediaType":"application/vnd.ollama.image.system",
            "digest":"sha256:"+"d"*64,"size":5},))
        with self.assertRaisesRegex(ValueError,"meter_unreviewed_layer"):
            verify_assets(review,manifest,gguf,allow_weight_read=True)


class NativeFixture(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.review,self.manifest,self.gguf=assets(self.root)
        self.server,_,_=self.enterContext(fakepc.fake(weights=True))
        self.server.digest=self.review.manifest_sha
        self.model=LoopbackModel(fakepc.MODEL)
        self.template=TEMPLATES[SERIALIZER];self.version=VERSION
        actual=self.model._backend._call
        def wire(path,data,*,cancel=None):
            if path=="/api/version":return {"version":self.version}
            doc=actual(path,data,cancel=cancel)
            if path=="/api/show":doc["template"]=self.template
            return doc
        self.enterContext(patch.object(self.model._backend,"_call",side_effect=wire))
        self.loaded=[];self.freed=[];self.tokenized=[]
        native=ModuleType("llama_cpp");native.__spec__=ModuleSpec("llama_cpp",loader=None);native.__version__=VERSION
        native.llama_token=ctypes.c_int32
        native.llama_model_default_params=lambda:SimpleNamespace(vocab_only=False,n_gpu_layers=35)
        def load(path,params):
            self.assertEqual(Path(path.decode("utf8")),self.gguf)
            self.assertTrue(params.vocab_only);self.assertEqual(params.n_gpu_layers,0)
            self.loaded.append(path);return object()
        native.llama_model_load_from_file=load
        native.llama_model_get_vocab=lambda p:object()
        native.llama_model_free=lambda p:self.freed.append(True)
        def tokenize(vocab,data,length,out,n,add_special,parse_special):
            self.assertTrue(parse_special);self.assertEqual(len(data),length)
            text=data.decode("utf8");self.tokenized.append((text,add_special))
            k=simple_count(text,add_special)
            if k>n:return -k
            for i in range(k):out[i]=i
            return k
        native.llama_tokenize=tokenize
        self.enterContext(patch.dict(sys.modules,{"llama_cpp":native}))

    def test_exact_fixture_native_vocabulary_no_request_until_actual_preexisting_serializer(self):
        with self.assertRaisesRegex(ValueError,"explicit_reviewed_meter_required"):
            with ResidentTokenMeter.open(self.model,self.review,self.manifest,self.gguf):pass
        self.assertEqual(self.loaded,[])
        with ResidentTokenMeter.open(self.model,self.review,self.manifest,self.gguf,allow_weight_read=True) as meter:
            b=meter.budget(self.model.weights());self.assertEqual(b.mode,"verified_template_native")
            self.assertEqual(self.server.calls,[])
            ctx=ModelContext("本机系统规则",({"role":"user","content":"前の記録"},{"role":"assistant","content":"答え。｜答案。"}),b.mode)
            prompt="测试多语解释🧪"
            expected=wire_messages(ctx.system_prompt,ctx.history_messages,prompt)
            self.assertTrue(b.recheck(expected))
            self.assertEqual(self.model.generate(ctx,prompt,Event(),history_ticket=self.review.manifest_sha),"こんにちは。｜你好。")
            self.assertEqual(tuple(self.server.calls[-1]["messages"]),expected)
            self.assertIn((render_chat(SERIALIZER,expected),True),self.tokenized)
            self.assertEqual(self.server.calls[-1]["options"],{"num_predict":320,"num_ctx":4096})
            self.template+=" "
            self.assertTrue(b.recheck(expected)) # short context safe under fallback
            self.assertEqual(b.mode,"conservative_estimate")
            self.assertEqual(meter.budget(self.model.weights()).mode,"conservative_estimate")
        self.assertEqual(len(self.loaded),1);self.assertEqual(self.freed,[True])

    def test_changed_template_fails_before_expensive_weight_read_or_native_open(self):
        self.template+=" "
        with patch("amadeus.web_component_token_meter.verify_assets",side_effect=AssertionError("must not read")):
            with self.assertRaisesRegex(ValueError,"meter_live_review_mismatch"):
                with ResidentTokenMeter.open(self.model,self.review,self.manifest,self.gguf,allow_weight_read=True):pass
        self.assertEqual(self.loaded,[]);self.assertEqual(self.server.calls,[])


    def test_actual_s5_dispatch_exact_then_same_revision_conservative_repack(self):
        from amadeus.web_amf2_runtime import LocalAccess
        from amadeus.web_component_daily import Daily
        from amadeus.web_component_persistent_host import persistent_host
        from amadeus.web_component_evidence_reply import ComponentEvidenceReply
        from amadeus.web_memory_component_store import ComponentStore
        sid=lambda:str(uuid4())
        store=ComponentStore.initialize(self.root/"native.db",self.root/"floor.db",pair=sid(),node="pc")
        self.addCleanup(store.close)
        for i in range(12):
            store.append_turn(sid(),"旧的合成完整讨论记录"+str(i)+"中文和日本語の資料"*20,"はい。｜知道了。",
                context=store.freeze((),mode="normal"),mode="normal")
        access=LocalAccess("pc",nullcontext);prompt="继续这项合成工作。"
        with ResidentTokenMeter.open(self.model,self.review,self.manifest,self.gguf,allow_weight_read=True) as meter:
            with self.assertRaisesRegex(ValueError,"matching_reviewed_token_meter_required"):
                ComponentEvidenceReply(store,self.model,budget=TokenBudget(self.model.model),token_meter=meter)
            with self.assertRaisesRegex(ValueError,"explicit_component_start_required"):
                with persistent_host(None,"synthetic-only-long-password",allow_start=True,synthetic_fixture=True,
                                     token_meters=(meter,)):pass
            daily=Daily(store,None,models=[self.model],token_meters=(meter,))
            self.addCleanup(daily.clear)
            self.assertTrue(daily.settings([self.model.model])["memory_token_meter"]["configured"])
            self.assertIs(daily.run.token_meter,meter)
            first=daily.run.generate(access,op_id=sid(),prompt=prompt)
            self.assertEqual(first["tokenMeter"]["mode"],"verified_template_native",first["tokenMeter"])
            self.assertEqual(first["tokenMeter"]["contextLimit"],4096)
            self.assertGreater(first["recent"],2)
            self.assertEqual(first["tokenMeter"]["estimatedInput"],
                             simple_count(render_chat(SERIALIZER,self.server.calls[-1]["messages"]),True)+24)
            original_probe=meter._probe;probes=[]
            def changed_at_dispatch():
                probes.append(True)
                if len(probes)==2:self.template+=" "
                return original_probe()
            with patch.object(meter,"_probe",side_effect=changed_at_dispatch):
                second=daily.run.generate(access,op_id=sid(),prompt=prompt)
            self.assertEqual(len(probes),2)
            self.assertEqual(second["tokenMeter"]["mode"],"conservative_estimate")
            self.assertEqual(second["tokenMeter"]["fallbackReason"],"identity_or_template_changed")
            self.assertLess(second["recent"],first["recent"])
            msgs=self.server.calls[-1]["messages"]
            self.assertGreater(TokenBudget(self.model.model).headroom(msgs),0)
            self.assertEqual(len(msgs),2+2*second["recent"])
            parents=store.describe(second["answer"],mode="normal").parents
            self.assertEqual(len(parents),1+2*second["recent"])
            self.assertEqual(msgs[-1]["content"],prompt)
            self.assertEqual(len(self.server.calls),2)

    def test_real_route_rejects_loose_counter_even_when_explicit_legacy_budget(self):
        from amadeus.web_component_evidence_reply import ComponentEvidenceReply
        from amadeus.web_memory_component_store import ComponentStore
        store=ComponentStore.initialize(self.root/"old.db",self.root/"old.floor",pair=str(uuid4()),node="pc")
        self.addCleanup(store.close)
        fake=TokenBudget(self.model.model,count_tokens=lambda text:1)
        run=ComponentEvidenceReply(store,self.model,budget=fake,enabled=True)
        self.assertEqual(run.budget.mode,"conservative_estimate")
        self.assertGreater(run.budget.count("很长内容"),1)
        with self.assertRaisesRegex(ValueError,"fixed_ollama_context_required"):
            ComponentEvidenceReply(store,self.model,budget=fixture_budget(self.review,simple_count,
                lambda:metadata(self.review),self.review.manifest_sha))

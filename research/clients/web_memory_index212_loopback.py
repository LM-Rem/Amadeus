"""#212+213 user HTTP entry, synthetic isolated data/model, no production config."""
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
import json
import secrets

from amadeus.web_memory_incremental_index import AMF2IncrementalIndex
from amadeus.web_chat_withdrawal import init_candidate
from .web_amf2_runtime213 import Browser,make_preview,serving
from .web_tls_fixture import make_test_pair


def smoke():
    with TemporaryDirectory(prefix="amadeus-index-212-https-") as t:
        p=Path(t);(p/"tls").mkdir();certs,_=make_test_pair(p/"tls")
        pair=init_candidate(p/"fixture","cloud");idx=AMF2IncrementalIndex(pair);pw=secrets.token_urlsafe(25)
        try:
            idx.rebuild(mode="normal")
            with serving(make_preview(pair,pw,certs["cert"],certs["key"],channel="web",index=idx)) as server:
                client=Browser(server,certs["ca"])
                def post(path,data):
                    code,body=client.post(path,data)
                    if code!=200:raise ValueError("unexpected_"+path+"_status_"+str(code))
                    return body
                post("login",{"password":pw,"device_name":"synthetic-index-212"})
                old=str(uuid4());post("chat",{"op_id":old,"text":"云纹扳手放在第四格。"})
                used=post("chat",{"op_id":str(uuid4()),"text":"请核对它的位置","queries":["云纹扳手"]})
                assert used["inputs"]>=1 and "第四格" in used["answer"] and idx.stats()["deltaRows"]==1
                post("withdraw",{"op_id":str(uuid4()),"target":old})
                # The owner session lifecycle erased the index; rebuild under the
                # new authority snapshot before requesting this now-deleted quote.
                idx.rebuild(mode="normal")
                cleared=post("chat",{"op_id":str(uuid4()),"text":"现在还能引用吗","queries":["云纹扳手"]})
                assert cleared["inputs"]==0 and "第四格" not in cleared["answer"]
                post("logout",{})
            return {"ok":True,"https":True,"indexPatched":1,"afterWithdrawInputs":0,"realModels":0,"externalCalls":0}
        finally:idx.clear();pair.stop()


if __name__=="__main__":print(json.dumps(smoke()))

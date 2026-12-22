"""Next-model compute adapter for the reviewed loopback-only generation. No production URL/Key fallback."""
from threading import Lock
from . import web_qwen38_text as codec
from .web_cloud_text import CloudTextBackend
from .web_successor_loopback import LoopbackTLS,one_request


class SuccessorText(CloudTextBackend):
    """A real ComputeWorker backend. Use only behind the model-specific current-input consent route."""
    voice=True

    def __init__(self,*,ledger,transport,workspace,region,model,timeout=8):
        from .web_successor_budget import SuccessorLedger
        if (type(ledger) is not SuccessorLedger or type(transport) is not LoopbackTLS or model!=codec.MODEL
             or workspace!="ws-fixture" or region!=codec.REGION or type(timeout) not in (int,float)
             or not .05<=timeout<=60):raise ValueError("explicit_successor_fixture_required")
        self.ledger,self.transport,self.workspace=ledger,transport,workspace
        self.timeout,self.slot=timeout,Lock()

    def models(self):return [codec.MODEL]

    def generate(self,model,prompt,cancel_event):
        req=codec.prepare(workspace=self.workspace,region=codec.REGION,model=model,current_text=prompt,consent=codec.CONSENT)
        def terminal(status,mime,raw,control):
            if status!=200 or mime.split(";",1)[0].strip().lower()!="application/json":
                raise ValueError("no_final_text_receipt")
            control.check();r=codec.review(raw)
            return r.answer,r.receipt,r.hold
        return one_request(ledger=self.ledger,target=req.target,path=codec.PATH,headers={
            "Content-Type":"application/json","Accept":"application/json"},body=req.body,transport=self.transport,
            decode=terminal,content_type="application/json",max_bytes=65536,timeout=self.timeout,cancel=cancel_event,slot=self.slot)

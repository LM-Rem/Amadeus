"""S5 local-weight execution through the existing authenticated outbound PC bridge.

Host must already bind the actual PC and authenticate bridge exchange. No provider
selection, connection/bootstrap, remote model or paid fallback here.
"""
from .web_amf2_runtime import LoopbackModel
from .web_pc_bridge import PCBridgeHub
from .web_memory_plan import local_model
from .web_memory_window import CONTEXT_LIMIT
from .web_voice import prepare


class ComponentBridgeModel(LoopbackModel):
    """Same frozen-local contract as a direct LoopbackModel, but brokered to the PC.

    Inheriting the local-weight gate means native ComponentEvidenceReply freezes the
    real worker instance/digest BEFORE reading any historical source. No ordinary
    legacy llm job can be created with this payload.
    """
    def __init__(self,hub,model):
        if not isinstance(hub,PCBridgeHub) or not local_model(model):
            raise ValueError("verified_component_bridge_required")
        self._hub=hub;self.model=model
        self.context_limit=CONTEXT_LIMIT

    def weights(self):
        return self._hub.history_window_ticket(self.model)

    def generate(self,ctx,prompt,cancel,*,history_ticket=None):
        if (history_ticket is None or cancel.is_set() or history_ticket!=self.weights()):
            raise ValueError("pc_model_offline")
        messages=[{"role":"system","content":ctx.system_prompt},*ctx.history_messages,
                  {"role":"user","content":prompt}]
        answer,face,motion=self._hub.run_llm_local_history(self.model,messages,cancel,
                                                        history_ticket=history_ticket)
        if cancel.is_set() or history_ticket!=self.weights():
            raise ValueError("pc_model_offline")
        prepare(answer)
        presentation=getattr(self,"presentation",None)
        if presentation is not None:presentation.record(answer,face,motion)
        return answer

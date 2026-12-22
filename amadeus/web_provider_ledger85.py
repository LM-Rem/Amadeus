"""Owner-supervised creation of an independent exposure ledger. No key, network, billing lookup or reset."""
import os
from . import web_provider_profile85 as profile,web_provider_service as gate
from .web_cost_reservation import CostLedger
from .web_soft_budget import SoftBudget,CONSENT
from .web_daily_provider85 import STRICT_DB,SOFT_DB


def create(state, declaration, *, opening_fen=None,opening_nano=None,previous_text=None,previous_tts=None):
    # Caller must hold the installation maintenance lock exclusively. Also exclude a currently active service.
    import fcntl
    state=gate.protected_dir(state,state=True)
    gate.startup_state(state)
    fd=os.open(state,os.O_RDONLY|os.O_NOFOLLOW|os.O_DIRECTORY)
    try:
        fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        profile.live(declaration)
        # Do not issue a second pot of money by creating an alternate mode for the same dedicated state.
        # Migration between financial regimes needs a separately reviewed joint reconciliation.
        if any(os.path.lexists(state/n) for n in (STRICT_DB,SOFT_DB)):profile.denied()
        if declaration.mode==profile.STRICT and (opening_nano,previous_text,previous_tts)==(None,None,None):
            CostLedger.create(state/STRICT_DB,opening_fen=opening_fen)
        elif declaration.mode in (profile.SOFT,profile.BOTH) and opening_fen is None:
            SoftBudget.create(state/SOFT_DB,yuan=declaration.cap_fen//100,origin="https://"+declaration.host,
                              consent=CONSENT,opening_nano=opening_nano,previous_text=previous_text,previous_tts=previous_tts)
        else:profile.denied()
    finally:os.close(fd)

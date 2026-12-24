"""Real synthetic local entry after the durable release selector, no installed paths.

OS protected-launcher/managed-key adapters and native empty exchange are fixture
boundaries. Actual signed peer mTLS, runtime lease, cold admission and browser
TLS listener/restart use the disposable host state.
"""
from contextlib import ExitStack,closing,contextmanager
from copy import deepcopy
from http.client import HTTPSConnection
import os,socket,ssl,sys
from pathlib import Path
from threading import Event,Thread,Timer
from unittest import TestCase,mock,skipUnless

from amadeus import web_component_formal_dual as f
from amadeus import web_component_formal_release_transition332 as r
from amadeus import web_component_release_host333 as host
from amadeus import web_component_release_install333 as install
from amadeus import web_component_operator_entry as entry
from amadeus.web_component_external_witness import ComponentExternalWitness
from amadeus.web_component_persistent_host import WitnessBoundStore,INDEX
from amadeus.web_memory_component_index import ComponentMemoryIndex
from research.clients.web_tls_fixture import make_test_pair
from tests import test_web_component_release_host333 as fx
from tests import test_web_component_release_install333 as metadata
from tools import component_release_boot333 as boot


def ports():
    with ExitStack() as s:
        xs=[s.enter_context(closing(socket.socket(socket.AF_INET,socket.SOCK_STREAM))) for _ in range(4)]
        for v in xs:v.bind(("127.0.0.1",0))
        return [v.getsockname()[1] for v in xs]


@skipUnless(os.name=="nt" or os.geteuid()!=0,"Linux runtime must be nonroot")
class ReleaseEntryWire333(TestCase):
    @classmethod
    def setUpClass(cls):
        fx.ReleaseHost333.setUpClass();cls.addClassCleanup(fx.ReleaseHost333.doClassCleanups)

    def test_real_signed_browser_restart_after_exact_two_applied_receipts(self):
        h=fx.ReleaseHost333("test_real_cold_scope_exact_selector_then_durable_node_receipt")
        self.addCleanup(h.doCleanups)
        browser_port,listen_port,peer_port,sync_port=ports()
        original=metadata.InstallReview333.inputs
        def exact_input(m):
            n=m.node;peer="cloud" if n=="pc" else "pc"
            m.new_pin["bootstrap_sha256"]=boot.h(b"distinct synthetic protected #333 launcher")
            for setup in (m.setup,m.next_setup):
                setup.update(listen_port=listen_port,peer_port=peer_port,
                             server_lane={k:str(v) for k,v in h.lanes[n][0].items()},
                             client_lane={k:str(v) for k,v in h.lanes[peer][1].items()})
            for config in (m.config,m.next_config):
                config["target"]["browser_port"]=browser_port
                config["sync"]["port"]=sync_port
            return original(m)
        with mock.patch.object(metadata.InstallReview333,"inputs",exact_input):
            h.setUp()
        with ExitStack() as st:
            st.enter_context(mock.patch.object(boot,"admin_batch",side_effect=lambda paths:list(paths)))
            st.enter_context(mock.patch.object(entry,"running_origins"))
            st.enter_context(mock.patch.object(entry,"credentials",h.creds))
            st.enter_context(mock.patch.object(sys.modules["__main__"],"__file__",str(boot.ROOT/boot.LAUNCHER),create=True))
            # Prepare real disposable browser cert and derived index; no
            # immutable business or ledger files are replaced.
            d=h.m.t/"browser-actual";d.mkdir()
            srv_cfg,_=make_test_pair(d)
            for k in ("cert","key"):
                Path(h.m.config["target"]["browser_"+k]).write_bytes(Path(srv_cfg[k]).read_bytes())
            local=h.files[h.node];remote=h.other;lremote=h.files[remote]
            (local["data"].parent/INDEX).unlink()
            lw=ComponentExternalWitness(local["witness"],h.pair)
            with closing(WitnessBoundStore(local["data"],local["floor"],pair=h.pair,node=h.node,witness=lw)) as ls:
                ComponentMemoryIndex.initialize(local["data"].parent/INDEX,ls).close()
            (local["data"].parent/INDEX).chmod(0o600)
            host.apply(*h.inputs,**h.kw)
            first=host.signed_applied_receipt(*h.inputs,**h.kw)
            with self.assertRaises(ValueError):
                f.FormalPeerLedger.open(local["peer"],local["peerfloor"],profile=h.profile,node=h.node)
            g=h.new.boot_grant["payload"]
            with r.ColdReleaseNode(h.profile,node=remote,data=lremote["data"],floor=lremote["floor"],witness=lremote["witness"],
                    ledger=lremote["peer"],ledger_floor=lremote["peerfloor"],config_sha256=h.g["config_sha256"][remote],
                    evidence_sha256=h.g["evidence_sha256"][remote],signer=h.signer(remote),fence_check=lambda:None,
                    old_release_sha256=h.m.old_pin["release_sha256"],new_release_sha256=h.m.new_pin["release_sha256"],
                    new_config_sha256=g["config_sha256"][remote],new_evidence_sha256=g["evidence_sha256"][remote]) as source:
                changed=source.apply(h.new,h.receipts,h.request,h.kw["approval"])
            rp=deepcopy(first["payload"]);rp.update(node=remote,sequence=changed["sequence"],applied_ms=f._now(),
                  location_sha256=h.receipts[remote]["payload"]["location_sha256"],
                  **h.kw["selector_approval"]["payload"]["nodes"][remote])
            second={"payload":rp,"signature":h.signer(remote)(host.applied_signature_input(rp))}
            selection={"format":boot.SELECTOR_FORMAT,"generation":1,"retired_generation":0,
                       "node":h.node,"pair":h.pair,"epoch":h.epoch,"request":h.request,
                       "retired_release_sha256":h.cmp["old_release_sha256"],"release_sha256":h.cmp["new_release_sha256"],
                       "old_pin_sha256":h.cmp["old_pin_sha256"],"new_pin_sha256":h.cmp["new_pin_sha256"],
                       "root_pin":h.anchor.pinned_sha256,"bootstrap_sha256":h.m.new_pin["bootstrap_sha256"]}
            root=h.m.t/"selector-proof";root.mkdir()
            for node,env in h.receipts.items():(root/(node+"-receipt333.json")).write_bytes(boot.canonical(env))
            for file,key in (("transition333.json","approval"),("selector-approval333.json","selector_approval"),
                             ("reviewed-evidence333.json","reviewed_evidence")):
                (root/file).write_bytes(boot.canonical(h.kw[key]))
            (root/(h.node+"-applied333.json")).write_bytes(boot.canonical(first))
            def run():return boot._run_internal(root,selection,h.inputs,h.m.review,install.review_install_pair,host,entry)
            with self.assertRaises(OSError):run()
            (root/(remote+"-applied333.json")).write_bytes(boot.canonical(second))
            # Start the real remote signed peer. Both native states are already
            # exactly settled, so the native exchange adapter only asserts the
            # signed recovery authority instead of transferring event bodies.
            rw=ComponentExternalWitness(lremote["witness"],h.pair)
            rs=st.enter_context(closing(WitnessBoundStore(lremote["data"],lremote["floor"],pair=h.pair,node=remote,witness=rw)))
            rl=f.FormalPeerLedger.open(lremote["peer"],lremote["peerfloor"],profile=h.new,node=remote)
            rg=f.FormalDualGate(rs,rw,rl,h.new,node_config_sha256=g["config_sha256"][remote],
                                prepared_evidence_sha256=g["evidence_sha256"][remote],signer=h.signer(remote),fence_check=lambda:None)
            st.callback(rg.close)
            server=entry.signed_listener(rg,h.lanes[remote][0],peer_port);st.callback(server.server_close)
            th=Thread(target=server.serve_forever,kwargs={"poll_interval":.02},daemon=True);th.start()
            st.callback(lambda:(server.shutdown(),th.join(5)))
            @contextmanager
            def settled_native(sync,spec,gate,lease):
                class Native:
                    def exchange(self):gate.require_recovery_lane()
                yield Native()
            st.enter_context(mock.patch.object(entry,"maintenance",settled_native))
            actual_browser=entry.internal_browser
            seen=[]
            for after_expiry in (False,True):
                stop=Event()
                @contextmanager
                def observe(*args,**kwargs):
                    with actual_browser(*args,**kwargs) as b:
                        context=ssl.create_default_context(cafile=str(srv_cfg["ca"]))
                        for path,status in (("/",200),("/api/state",401)):
                            with closing(HTTPSConnection("127.0.0.1",b.server_port,context=context,timeout=4)) as c:
                                c.request("GET",path);answer=c.getresponse();self.assertEqual(answer.status,status);answer.read()
                        seen.append(after_expiry)
                        stop.set()
                        yield b
                watchdog=Timer(60,stop.set);watchdog.daemon=True;watchdog.start()
                try:
                    with mock.patch.object(entry,"Event",return_value=stop),mock.patch.object(entry,"internal_browser",observe):
                        if not after_expiry:
                            self.assertEqual(run(),0)
                        else:
                            later=max(x["payload"]["observed_ms"] for x in h.receipts.values())+r.MAX_AGE+1
                            with mock.patch.object(f,"_now",return_value=later):
                                # Both endpoints' test clocks advance equally.
                                rg.clock=f._now
                                with self.assertRaises(ValueError):r.authorized(h.profile,h.new,h.receipts,h.request,h.kw["approval"])
                                self.assertEqual(run(),0)
                finally:watchdog.cancel();watchdog.join(2)
                self.assertTrue(stop.is_set())
            self.assertEqual(seen,[False,True])

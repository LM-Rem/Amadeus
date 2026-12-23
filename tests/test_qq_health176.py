import tempfile,time
from pathlib import Path
from unittest import TestCase
from amadeus import qq_runtime
from amadeus.qq_transport import QQTransport,QQGateway,_Closed
from tests.test_qq_transport166 import Clock,Stop,Wire,Frames,ready

class Health(TestCase):
 def test_private_status_and_staleness(self):
    with tempfile.TemporaryDirectory() as tmp:
      p=Path(tmp).resolve();qq_runtime._write_health(p,"ready")
      self.assertEqual(qq_runtime.read_health(p,now=time.time())["status"],"ready")
      self.assertEqual(qq_runtime.read_health(p,now=time.time()+91),{"status":"stale"})
      self.assertEqual(qq_runtime.read_health(p,enabled=False),{"status":"disabled"})
      self.assertNotIn("secret",(p/"qq-health.json").read_text())
      qq_runtime._write_health(p,"voice_sent",filename="qq-media-health.json")
      self.assertEqual(qq_runtime.read_health(p,now=time.time()+3600,filename="qq-media-health.json",historical=True)["status"],"voice_sent")
 def test_stable_ready_and_ack_resets_consecutive_retry_budget(self):
    clock=Clock();stop=Stop(clock);wire=Wire();states=[]
    t=QQTransport(owner_openid="owner",app_id="app",secret_source=lambda:"fake",request=wire.request,clock=clock)
    hello={"op":10,"d":{"heartbeat_interval":1000}}
    # First rapid failure uses the only retry; second reaches READY, observes
    # heartbeat ACK, remains stable, then gets one new retry. Third ends cleanly.
    class Stable(Frames):
      def read(self,timeout):
        if self.frames and self.frames[0]=="advance":
          self.frames.pop(0);self.clock.n+=61;raise _Closed(1006)
        return super().read(timeout)
    wire.queue=[Frames(clock,stop,[hello,_Closed(1006)]),Stable(clock,stop,[hello,ready(),None,{"op":11},"advance"]),Frames(clock,stop,[hello,{"op":0,"s":2,"t":"RESUMED","d":{}}])]
    g=QQGateway(t,connect=wire.connect,status_observer=states.append)
    self.assertEqual(g.run(self.fail,stop,max_reconnects=1),"stopped")
    self.assertEqual(len(wire.urls),3);self.assertEqual(stop.delays,[1,1]);self.assertEqual(states.count("ready"),2)

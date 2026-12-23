"""#124 real loopback HTTPS: concurrent identical questions must not share images."""
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPSConnection
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Lock
import base64
import json
import ssl
import time
import unittest
from uuid import uuid4, uuid5, NAMESPACE_URL

from amadeus import web_live_preview as preview
from research.clients.web_host_smoke import Client
from tests.test_web_transport import _serve


class ProductIntegration124(unittest.TestCase):
    def test_equal_questions_distinct_ordinary_jobs_and_private_lane(self):
        try: preview._find_openssl()
        except RuntimeError: self.skipTest("OpenSSL unavailable")
        with TemporaryDirectory(prefix="vision124-") as tmp:
            root=Path(tmp);ca,cert,key=preview._make_ca_and_leaf(root)
            pw="synthetic-124-password-"+uuid4().hex
            a=b"\xff\xd8\xff\xe0"+b"A"*200;b=b"\xff\xd8\xff\xe0"+b"B"*200
            seen=[];lock=Lock()
            def tx(url, method, headers, body, guard):
                doc=json.loads(body.decode());content=doc["messages"][-1]["content"]
                image=None
                if isinstance(content,list):
                    for x in content:
                        if x.get("type")=="image_url":image=base64.b64decode(x["image_url"]["url"].split(",",1)[1])
                with lock:seen.append(image)
                zh="甲图已收到。" if image==a else "乙图已收到。" if image==b else "没有收到图片。"
                reply={"ja":"テストしたわ。","zh":zh,"face":"smile"}
                return 200,"application/json",json.dumps({"choices":[{"message":{"content":json.dumps(reply)}}]}).encode()
            with preview.open_preview(root/"state",pw,cert,key,avatar_pack=root/"absent") as (srv,_),_serve(srv):
                srv.live_text._custom_transport=tx
                trusted=ssl.create_default_context(cafile=str(ca)); clients=[Client(srv.server_port,trusted) for _ in range(3)]
                for i,c in enumerate(clients):c.login(pw,f"fixture-{i}")
                clients[0].api("live/settings",{"llm":{"provider":"openai","model":"gpt-4o-mini","api_key":"sk-fixture-124"}})
                def stage(c,op,img,lane="ordinary"):
                    h=HTTPSConnection("127.0.0.1",srv.server_port,context=trusted, timeout=5)
                    try:
                        h.request("POST","/api/live/vision/frame",body=img,headers={"Cookie":c.cookie,"Origin":c.origin,"X-CSRF-Token":c.csrf,"Content-Type":"image/jpeg","X-Amadeus-Op":op,"X-Amadeus-Vision-Lane":lane})
                        res=h.getresponse();res.read();return res.status
                    finally:h.close()
                ops=[str(uuid4()) for _ in range(3)]
                self.assertEqual(stage(clients[0],ops[0],a),200)
                self.assertEqual(stage(clients[1],ops[1],b),200)
                data=lambda op:{"op_id":op,"text":"同一条测试问题","confirm_current_text":True}
                with ThreadPoolExecutor(3) as pool:
                    f0=pool.submit(clients[0].api,"current76/new",data(ops[0]));f1=pool.submit(clients[1].api,"current76/new",data(ops[1]));f2=pool.submit(clients[2].api,"live/private/new",data(ops[2]));
                    f0.result();f1.result();private_turn=f2.result()["turn"]
                deadline=time.monotonic()+12
                ordinary={str(uuid5(NAMESPACE_URL,"amadeus:w6:"+op+":assistant")):expected for op,expected in zip(ops[:2],["甲图已收到。","乙图已收到。"])}
                while time.monotonic()<deadline:
                    messages={m["id"]:m["text"] for m in clients[0].api("state")["messages"]}
                    private=clients[2].api("live/private/show",{"turn":private_turn})
                    if set(ordinary)<=set(messages) and private["status"]=="done":break
                    time.sleep(.08)
                for op,(mid,zh) in zip(ops,ordinary.items()):
                    self.assertIn(zh,messages[mid]);self.assertTrue(srv.live_meta.get_completed(op,messages[mid])["vision"])
                self.assertIn("没有收到图片。", "".join(p["zh"] for p in private["parts"]))
                self.assertFalse(private["meta"]["vision"])
                self.assertCountEqual(seen,[a,b,None]);self.assertEqual(srv.vision_frames.pending_count(),0)
                late=str(uuid4());self.assertEqual(stage(clients[0],late,a),200)
                clients[0].api("live/vision/clear",{"lane":"ordinary","op_id":late})
                self.assertEqual(stage(clients[0],late,a),400)
                self.assertEqual(srv.vision_frames.pending_count(),0)

if __name__=="__main__":unittest.main()

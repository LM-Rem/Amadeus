"""Memory Lab: isolated real TLS/owner boundary and complete synthetic interaction."""
from contextlib import closing
from http.client import HTTPSConnection
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from research.clients.web_tls_fixture import make_test_pair
from research.clients.web_amf2_runtime213 import Browser, serving
from research.clients.web_memory_lab225 import opened


class MemoryLab225(unittest.TestCase):
    def test_real_https_cert_origin_csrf_and_synthetic_lifecycle(self):
        with TemporaryDirectory(prefix="amadeus-test-lab225-") as tmp:
            root=Path(tmp).resolve();tls=root/"tls";tls.mkdir()
            sc,_=make_test_pair(tls)
            password="synthetic-225-unique-testing"
            with opened(root,password,sc["cert"],sc["key"]) as server, serving(server):
                browser=Browser(server,sc["ca"])
                with closing(HTTPSConnection("127.0.0.1",server.server_port,context=browser.ssl,timeout=5)) as c:
                    c.request("GET","/")
                    response=c.getresponse();html=response.read()
                    self.assertEqual(response.status,200)
                    self.assertIn("memory".encode(),html.lower())
                    self.assertIn("default-src 'none'",response.getheader("Content-Security-Policy"))
                self.assertEqual(browser.post("lab/state",{})[0],401)
                self.assertEqual(browser.post("login",{"password":password,"device_name":"lab-test"})[0],200)
                csrf=browser.headers["X-CSRF-Token"]
                browser.headers["X-CSRF-Token"]="x"*32
                self.assertEqual(browser.post("lab/state",{})[0],403)
                browser.headers["X-CSRF-Token"]=csrf
                browser.headers["Origin"]="https://example.invalid"
                self.assertEqual(browser.post("lab/state",{})[0],403)
                browser.headers["Origin"]=server.origin
                def do(action,**kw):
                    code,body=browser.post("lab/action",{"action":action,**kw})
                    self.assertEqual(code,200,body)
                    return body
                code,initial=browser.post("lab/state",{})
                self.assertEqual(code,200);self.assertTrue(initial["synthetic"])
                self.assertEqual(len(initial["agenda"]),2)
                self.assertEqual([p["label"] for p in initial["proposals"] if p.get("pending")],["preference"])
                found=do("ask",prompt="旧云纹扳手在什么位置？",query="旧云纹扳手")
                trace=found["reply"]["trace"]
                self.assertIn("raw",trace["groups"])
                self.assertIn("第四格",trace["messages"][0]["content"])
                self.assertGreater(trace["layers"]["rag"]["tokens"],0)
                self.assertEqual(trace["contextLimit"],trace["inputTokens"]+trace["headroom"]+trace["reserved"])
                revoked=do("withdraw",label="raw")
                self.assertEqual((revoked["reply"]["state"],revoked["reply"]["userState"]),("invalid","eligible"))
                self.assertNotIn("trace",revoked["reply"])
                self.assertNotIn("第四格",json.dumps(revoked,ensure_ascii=False))
                w=do("evict")
                self.assertIn("work",w["reply"]["trace"]["groups"])
                self.assertTrue(any(x.get("summary") for x in w["work"]["groups"]))
                old=do("age");self.assertEqual(old["ageDays"],366)
                q=do("recall",query="旧观测灯",allowed=True)["recall"]
                self.assertFalse(q["explicit"]["abstain"]);self.assertTrue(q["proactive"]["abstain"])
                q=do("recall",query="观测草图",allowed=True)["recall"]
                self.assertFalse(q["proactive"]["abstain"])
                q=do("recall",query="观测草图",allowed=False)["recall"]
                self.assertTrue(q["proactive"]["abstain"])
                do("age")
                # Permission withdrawal must invalidate an answer that really
                # depended on the grant. A concrete lexical lookup after #275
                # takes independent user originals first; that is NOT proof an
                # approval was used. Inspect actual prompt rows AND native refs.
                def preference_row(state):
                    return next(x for x in state["proposals"] if x["label"]=="preference")
                def preference_evidence(state):
                    system=state["reply"]["trace"]["messages"][0]["content"]
                    rows=[json.loads(line) for line in system.splitlines() if line.startswith("{")]
                    matches=[r for r in rows if r.get("quote")=="我一直喜欢拼图。"]
                    self.assertEqual(len(matches),1,rows);return matches[0]
                decision=do("approve",label="preference");grant=preference_row(decision)["grant"]
                source=decision["sources"]["preference"]["ref"]
                approved=do("ask",prompt="我的偏好是什么？",query="")
                self.assertEqual(approved["reply"]["state"],"eligible")
                self.assertEqual(preference_evidence(approved)["kind"],"有据已审核历史原话")
                self.assertIn(grant,approved["reply"]["trace"]["sourceRefs"])
                self.assertIn(source,approved["reply"]["trace"]["sourceRefs"])
                q=do("revoke",label="preference")
                self.assertEqual(preference_row(q)["grantState"],"invalid")
                self.assertEqual((q["reply"]["state"],q["reply"]["userState"]),("invalid","eligible"))
                self.assertNotIn("trace",q["reply"])
                self.assertEqual(q["sources"]["preference"]["state"],"eligible")
                # Now the distinct raw-only branch: revoke review authority,
                # keep the independently sourced original and its valid answer;
                # when that raw source itself is withdrawn, the answer must
                # disappear with cached prompt, and the new user question stays.
                do("reset")
                decision=do("approve",label="preference");grant=preference_row(decision)["grant"]
                source=decision["sources"]["preference"]["ref"]
                raw=do("ask",prompt="我的偏好是什么？",query="拼图")
                self.assertEqual(preference_evidence(raw)["kind"],"检索到的原文")
                self.assertIn(source,raw["reply"]["trace"]["sourceRefs"])
                self.assertNotIn(grant,raw["reply"]["trace"]["sourceRefs"])
                q=do("revoke",label="preference")
                self.assertEqual(preference_row(q)["grantState"],"invalid")
                self.assertEqual(q["reply"]["state"],"eligible")
                self.assertEqual(q["reply"]["ref"],raw["reply"]["ref"])
                self.assertEqual(q["sources"]["preference"]["state"],"eligible")
                removed=do("withdraw",label="preference")
                self.assertEqual((removed["reply"]["state"],removed["reply"]["userState"]),("invalid","eligible"))
                self.assertEqual(removed["sources"]["preference"]["state"],"invalid")
                self.assertNotIn("trace",removed["reply"])
                self.assertNotIn("我一直喜欢拼图。",json.dumps(removed,ensure_ascii=False))
                calendar=do("reschedule")
                self.assertEqual(calendar["agenda"][-1]["state"],"eligible")
                self.assertIn("2031-04-15",calendar["agenda"][-1]["text"])
                self.assertIn("2031-04-08",calendar["agenda"][0]["text"])
                reset=do("reset");self.assertEqual(reset["sources"]["raw"]["state"],"eligible")
                self.assertEqual(browser.post("logout",{})[0],200)
                self.assertEqual(browser.post("lab/state",{})[0],401)


if __name__=="__main__":unittest.main()

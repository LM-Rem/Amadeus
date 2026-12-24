"""Owner console view; real AMF1 store, exclusively synthetic fixtures and no transport."""
from pathlib import Path
import tempfile
from types import SimpleNamespace
from uuid import uuid4
import unittest

from amadeus import web_admin as admin, web_provider_service as gate


class Admin192(unittest.TestCase):
    def setUp(self):
        tmp=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.p=gate._Pair(tmp/"business.db","cloud")
        self.addCleanup(self.p.stop)
        self.private=False
        self.s=SimpleNamespace(replica=self.p,live_private=SimpleNamespace(private_present=lambda:self.private))
        self.aid=str(uuid4())
        self.agenda(self.aid)
        self.turn=str(uuid4())
        self.original="こんにちは。｜你好。\nお元気ですか？｜你好吗？"
        self.p.state("_computed_chat_with_sources",("qwen-flash",{"op_id":self.turn,"text":"核对合成管理台"},
                     self.original,((self.aid,"cloud",self.aid),)))

    def req(self,path,data):
        return admin.dispatch_memory(self.s,"/api/admin/"+path,data)

    def agenda(self,id):
        self.p.state("agenda",{"op_id":id,"title":"合成管理台","date":"2027-01-01"})

    def query(self):return self.req("memory/query",{"query":""})

    def source(self,rev):return self.req("memory/source",{"revision":rev,"origin":"cloud","op_id":self.turn})

    def change(self,r,remove=False):
        v={"revision":r["revision"],"id":self.aid,"expected_op":r["agenda"][0]["op_id"],
           "op_id":str(uuid4()),"confirm":"delete" if remove else "edit"}
        return v if remove else dict(v,title="合成会议",date="2027-01-10")

    def checked_error(self,status,fn):
        with self.assertRaises(admin.AdminError) as ctx:fn()
        self.assertEqual(ctx.exception.status,status)
        return ctx.exception.code

    def test_visible_complete_source_keeps_stored_line_breaks_and_version_only(self):
        r=self.query()
        self.assertEqual(r["agenda"][0]["linked_turns"][0]["op_id"],self.turn)
        s=self.source(r["revision"])
        self.assertEqual(s["original_answer"],self.original)
        self.assertEqual(s["sources"],[{"agenda_id":self.aid,"origin":"cloud","op_id":self.aid}])
        self.assertNotIn("body",s)
        self.assertEqual(self.req("status",{}),{"ready":True})

    def test_edit_and_delete_are_version_checked_existing_events_not_direct_db_writes(self):
        r=self.query()
        packet=self.change(r)
        reply=self.req("memory/agenda/edit",packet)
        self.assertEqual(reply["op_id"],packet["op_id"])
        self.checked_error(409,lambda:self.source(r["revision"]))
        newer=self.query()
        self.assertEqual(newer["agenda"][0]["current_date"],"2027-01-10")
        self.assertEqual(newer["agenda"][0]["original_date"],"2027-01-01")
        self.assertEqual([x["kind"] for x in newer["agenda"][0]["timeline"]],["created","revision"])
        self.checked_error(404,lambda:self.source(newer["revision"]))  # source changed, no stale answer
        self.checked_error(409,lambda:self.req("memory/agenda/edit",packet))
        self.req("memory/agenda/delete",self.change(newer,True))
        self.assertFalse(self.query()["agenda"])
        self.assertEqual(self.p.store.export(0)[-1]["action"],"delete")

    def test_wrong_version_and_reused_operation_rejected_even_at_current_revision(self):
        r=self.query()
        payload=self.change(r)
        self.checked_error(409,lambda:self.req("memory/agenda/edit",dict(payload,expected_op=str(uuid4()))))
        self.checked_error(409,lambda:self.req("memory/agenda/edit",dict(payload,op_id=self.turn)))
        self.checked_error(400,lambda:self.req("memory/agenda/edit",dict(payload,confirm=False)))
        self.checked_error(400,lambda:self.req("memory/agenda/edit",dict(payload,extra="value")))
        self.checked_error(400,lambda:self.req("memory/agenda/edit",dict(payload,date="tomorrow")))
        self.checked_error(400,lambda:self.req("memory/agenda/edit",dict(payload,revision=False)))
        self.assertEqual(self.query()["revision"],r["revision"])

    def test_no_creation_or_chat_deletion_through_agenda_form(self):
        r=self.query()
        p=self.change(r,True)
        self.checked_error(409,lambda:self.req("memory/agenda/delete",dict(p,id=self.turn)))
        self.checked_error(409,lambda:self.req("memory/agenda/delete",dict(p,id=str(uuid4()))))
        self.checked_error(404,lambda:self.req("memory/chat/delete",{"id":self.turn}))
        self.assertEqual(self.source(r["revision"])["user_text"],"核对合成管理台")

    def test_private_or_unavailable_manager_rejects_before_any_output_or_mutation(self):
        r=self.query()
        for val in (True,None,0):
            self.private=val
            for path,payload in (("status",{}),("memory/query",{"query":""}),
                                  ("memory/source",{"origin":"cloud","op_id":self.turn,"revision":r["revision"]}),
                                  ("memory/agenda/delete",self.change(r,True))):
                self.checked_error(403,lambda:self.req(path,payload))
        self.s.live_private=None
        self.checked_error(403,lambda:self.req("status",{}))

    def test_paging_scoped_to_revision(self):
        for n in range(24):
            self.p.state("chat",{"op_id":str(uuid4()),"text":"连续样本 "+str(n)})
        page=self.query()
        self.assertTrue(page["next_cursor"])
        following=self.req("memory/query",{"query":"","cursor":page["next_cursor"]})
        self.assertFalse(set(x["op_id"] for x in page["turns"])&set(x["op_id"] for x in following["turns"]))
        self.agenda(str(uuid4()))
        self.checked_error(409,lambda:self.req("memory/query",{"query":"","cursor":page["next_cursor"]}))

    def test_every_visible_agenda_is_reachable_by_stable_pages(self):
        ids={self.aid}
        for _ in range(26):
            a=str(uuid4());ids.add(a);self.agenda(a)
        r=self.req("memory/agendas",{})
        all_items=list(r["agenda"])
        first=r["next_cursor"]
        while r["next_cursor"]:
            r=self.req("memory/agendas",{"cursor":r["next_cursor"]})
            all_items.extend(r["agenda"])
        self.assertEqual(len(all_items),27)
        self.assertEqual({a["id"] for a in all_items},ids)
        self.assertEqual(next(a for a in all_items if a["id"]==self.aid)["linked_turns"][0]["op_id"],self.turn)
        self.agenda(str(uuid4()))
        self.checked_error(409,lambda:self.req("memory/agendas",{"cursor":first}))

    def test_assets_exact_and_controls_do_not_persist_secrets_or_render_raw_html(self):
        for route,mime in (("/admin","text/html"),("/admin.css","text/css"),("/admin.js","text/javascript")):
            typ,b=admin.asset(route)
            self.assertTrue(typ.startswith(mime))
            self.assertTrue(b)
        self.checked_error(404,lambda:admin.asset("/admin/../admin.js"))
        page=admin.asset("/admin")[1].decode()
        js=admin.asset("/admin.js")[1].decode()
        for label in ("普通记忆","检索与提议","人格与提示词","工具注册表","表情包","写入解锁"):
            self.assertIn(label,page)
        for text in ("innerHTML","eval(","localStorage","sessionStorage","console.log","https://","http://"):
            self.assertNotIn(text,js)
        self.assertIn('by("pw").value=""',js)
        self.assertIn('admin("unlock",{password:pass})',js)

"""Versioned chat deletion acceptance. Only fresh, synthetic isolated databases/loopback TLS."""
from contextlib import closing
from datetime import datetime,timedelta,timezone
from pathlib import Path
from types import SimpleNamespace
from unittest import TestCase, skipUnless
from unittest.mock import patch
from uuid import uuid4
import json,sqlite3,time
from tempfile import TemporaryDirectory

from amadeus import web, web_chat_withdrawal as w, web_provider_service as v1, web_live_context as memory, web_live_reflection as review, web_current_speech as voice
from amadeus.web_transport import TransportError
from tests.test_web_lan import _OPENSSL
from tests.test_web_private_pair import backup
from tests.test_web_private_tls import make_test_pair
from tests.test_web_transport import _serve


def op():return str(uuid4())
def write(p,text,answer,*,depth=6,key=None):
    oid=key or op();p.finish(p.prepare(text,max_turns=depth),oid,answer);return oid
def query(p):return memory.query_memory_evidence(p)["turns"]
def daily():
    d=datetime.now(timezone(timedelta(hours=8))).date().isoformat()
    return dict(action="review",mode="normal",start=d,end=d)


class Withdrawal(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory(prefix="amadeus-v2-chat140-")))
        self.a=w.init_candidate(self.root/"a","cloud");self.addCleanup(self.a.stop)

    def test_target_and_flat_transitive_inputs_and_frozen_abort(self):
        a=self.a; x=write(a,"唯一合成问","はい。｜合成绝不保留。"); same=write(a,"唯一合成问","いいえ。｜独立回答。",depth=0)
        y=write(a,"中段","はい。｜依赖合成绝不保留。");z=write(a,"尾段","はい。｜下游复述。",depth=1)
        f=a.prepare("在途问"); self.assertTrue(f.context.history_messages)
        v=review.handle(a,daily())
        sessions=SimpleNamespace(replica=a,compute=SimpleNamespace(turns={}))
        surface=voice.Current(sessions,None,None,None);t=voice.Turn("fake",z,time.monotonic()+20);surface.by_owner[t.owner]=t
        t.parts=surface.source(t)
        deletion=op();a.withdraw(deletion,x);a.withdraw(deletion,x)
        all_text=json.dumps(a.state()["messages"],ensure_ascii=False)
        for value in ("合成绝不保留","下游复述"):self.assertNotIn(value,all_text)
        for value in ("独立回答","中段","尾段"):self.assertIn(value,all_text)
        self.assertEqual(all_text.count("唯一合成问"),1)
        self.assertEqual({turn["op_id"] for turn in query(a)},{same})
        with self.assertRaisesRegex(ValueError,"stale_input_sources"):a.finish(f,op(),"はい。｜不该提交。")
        with self.assertRaises(web._Problem):surface.source(t)
        self.assertTrue(t.cancel.is_set())
        with self.assertRaisesRegex(ValueError,"stale_reflection"):
            review.handle(a,{**daily(),"action":"source","revision":v["revision"],"view":v["view"],"op_id":x})
        self.assertNotIn(x,review.handle(a,daily())["recommended"])
        ev={e["op_id"]:e for e in a.store.export(0)}
        self.assertIsNone(ev[x]["body"]);self.assertEqual(ev[y]["body"]["clipped_by"],x);self.assertEqual(ev[z]["body"]["clipped_by"],x)
        self.assertNotIn("合成绝不保留",json.dumps(ev,ensure_ascii=False))
        with self.assertRaisesRegex(ValueError,"ordinary_candidate_required"):a.withdraw(op(),same,mode="private")
        with self.assertRaisesRegex(ValueError,"candidate_frozen_context_required"):a.state("chat",dict(op_id=op(),text="bypass"))
        # New source-free generation after explicit withdrawal is allowed.
        write(a,"新话题","はい。｜新话题。",depth=0);a.rebuild_checked()
        with self.assertRaisesRegex(FileExistsError,"op_conflict"):a.withdraw(deletion,same)

    def test_replay_old_envelope_null_first_then_late_full_and_duplicate_on_both_nodes(self):
        a=self.a;b=w.init_candidate(self.root/"b","pc");self.addCleanup(b.stop)
        x=op();q="双端同操作";write(a,q,"はい。｜云端原答。",key=x);write(b,q,"はい。｜电脑原答。",key=x)
        original=a.store.export(0)
        b.withdraw(op(),x)
        # Direct store ingress in this test exercises below-network validation and cursor behavior.
        b.store.ingest(original);a.store.ingest(b.store.export(0));b.store.ingest(a.store.export(0));a._vector();b._vector()
        for p in (a,b):
            self.assertEqual(p.state()["messages"],[])
            with closing(p.store._open()) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM events WHERE action='chat' AND body IS NULL").fetchone()[0],2)
        snapshot=self.root/"b-original.sqlite3"
        dest=w.init_candidate(self.root/"dest","pc");self.addCleanup(dest.stop)
        dest.store.ingest(original);dest._vector();backup(dest.store.path,snapshot)
        dest.store.ingest(a.store.export(0));dest._vector() # SAME head/received, stronger redacted proof.
        dest.store.ingest(original);self.assertEqual(dest.rebuild_checked()["messages"],[])
        backup(snapshot,dest.store.path)
        with self.assertRaisesRegex(TransportError,"snapshot_rollback"):dest.state()
        with self.assertRaisesRegex(TransportError,"snapshot_rollback"):w.ChatPairV2(dest.store.path,"pc")

    def test_offline_peer_late_dependent_answer_never_revives_after_sync(self):
        a=self.a;b=w.init_candidate(self.root/"offline","pc");self.addCleanup(b.stop)
        original=write(a,"跨端待撤","はい。｜仅合成。")
        b.store.ingest(a.store.export(0));b._vector()
        prepared=b.prepare("独立追问")
        a.withdraw(op(),original)
        derived=op()
        # B has not received the deletion yet; it can still commit from its old view.
        b.finish(prepared,derived,"はい。｜旧源衍生的答复。")
        raw=b.store.export(0);self.assertIn("旧源衍生",json.dumps(raw,ensure_ascii=False))
        a.store.ingest(raw);a._vector()
        for p in (a,b):
            if p is b:p.store.ingest(a.store.export(0));p._vector()
            self.assertNotIn("旧源衍生",json.dumps(p.state(),ensure_ascii=False))
            self.assertNotIn(original,[r["op_id"] for r in query(p)])
            self.assertNotIn(derived,[r["op_id"] for r in query(p)])
        a.store.ingest(raw);self.assertNotIn("旧源衍生",json.dumps(a.rebuild_checked(),ensure_ascii=False))
        self.assertEqual(b.store.export(0)[0]["body"]["clipped_by"],original)

    def test_amf1_agenda_withdrawal_drops_old_speech_instead_of_server_error(self):
        a=v1._Pair(self.root/"old-speech.db","cloud");self.addCleanup(a.stop)
        agenda,old=op(),op()
        a.state("agenda",dict(op_id=agenda,title="合成日程",date="2027-01-02"))
        a.state("_computed_chat_with_sources",("fixture",dict(op_id=old,text="合成问题"),
                "はい。｜这是合成答复。",((agenda,"cloud",agenda),)))
        surface=voice.Current(SimpleNamespace(replica=a,compute=SimpleNamespace(turns={})),None,None,None)
        t=voice.Turn("test",old,time.monotonic()+10);surface.by_owner[t.owner]=t;t.parts=surface.source(t)
        a.state("delete",dict(op_id=op(),id=agenda))
        with self.assertRaises(web._Problem) as failure:surface.source(t)
        self.assertEqual(failure.exception.status,409);self.assertTrue(t.cancel.is_set())

    def test_legacy_denied_for_new_files_and_no_implicit_migration(self):
        a=self.a
        with self.assertRaisesRegex(ValueError,"not_replica_database"):v1._Pair(a.store.path,"cloud")
        with self.assertRaises(FileExistsError):w.init_candidate(self.root/"a","cloud")
        p=self.root/"old";p.mkdir();legacy=v1._Pair(p/"web-state.sqlite3","cloud");self.addCleanup(legacy.stop)
        with self.assertRaisesRegex(ValueError,"candidate_floor_required"):w.ChatPairV2(legacy.store.path,"cloud")
        for pair,env in ((a,legacy._envelope(0,0,0)),(legacy,a._envelope(0,0,0))):
            with self.assertRaisesRegex(TransportError,"peer_invalid"):pair.exchange(env)
        self.assertIsNone(a.ledger.current.peer);self.assertIsNone(legacy.ledger.current.peer)

    def test_id_namespace_gap_and_invalid_markers(self):
        a=self.a; aid=op();a.state("agenda",dict(op_id=aid,title="日程",date="2027-01-02"))
        with self.assertRaises(KeyError):a.withdraw(op(),aid)
        target=write(a,"独立问","はい。｜原答。");a.withdraw(op(),target)
        b=w.init_candidate(self.root/"b","pc");self.addCleanup(b.stop)
        ev=a.store.export(0)
        with self.assertRaisesRegex(ValueError,"cursor_gap"):b.store.ingest([ev[-1]])
        self.assertEqual(b.store.received(),0)
        with self.assertRaisesRegex(ValueError,"invalid_event"):b.store.ingest([{**ev[-1],"body":None}])
        b.store.ingest(list(reversed(ev)));self.assertFalse(b.state()["messages"]);self.assertEqual(b.state()["agenda"][0]["id"],aid)

    @skipUnless(_OPENSSL,"temporary local OpenSSL required")
    def test_actual_versioned_node_tls_and_old_peer_handshake_no_body(self):
        a=self.a; certdir=self.root/"cert";certdir.mkdir();sc,cl=make_test_pair(certdir,_OPENSSL)
        b=w.init_candidate(self.root/"b","pc");path=b.store.path;b.stop()
        x=write(a,"原问题040","はい。｜原答040。")
        legacy=v1._Pair(self.root/"legacy.db","cloud");self.addCleanup(legacy.stop)
        with _serve(legacy.listener(port=0,tls=sc)) as srv:
            bad=w.ChatPairV2(path,"pc",peer_port=srv.server_port,tls=cl);self.addCleanup(bad.stop)
            write(bad,"仅候选层","はい。｜不发旧端。",depth=0)
            with patch.object(bad,"_post_peer",wraps=bad._post_peer) as seen:
                with self.assertRaises(TransportError):bad.sync_once()
                self.assertEqual(len(seen.call_args_list),1);self.assertEqual(set(seen.call_args.args[0]),{"probe","identity","peer"})
            self.assertFalse(legacy.state()["messages"]);self.assertIsNone(bad.ledger.current.peer);bad.stop()
        with _serve(a.listener(port=0,tls=sc)) as srv:
            pc=w.ChatPairV2(path,"pc",peer_port=srv.server_port,tls=cl);self.addCleanup(pc.stop)
            for _ in range(3):pc.sync_once()
            self.assertIn(x,[r["op_id"] for r in query(pc)])
            pc.withdraw(op(),x)
            for _ in range(3):pc.sync_once()
            for node in (a,pc):
                self.assertNotIn("040",json.dumps(node.state()["messages"],ensure_ascii=False))
                self.assertNotIn(x,[r["op_id"] for r in query(node)])
                self.assertEqual(node.state()["sync"]["status"],"synced")

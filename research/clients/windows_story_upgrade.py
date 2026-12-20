"""P11 story migration and recovery across two verified installed Windows builds."""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from shutil import copyfile
import subprocess
import sys
from tempfile import TemporaryDirectory

from amadeus.windows_release import _chain


_CHILD = r"""
import json, os, sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0,str(Path.cwd()))
import amadeus
from amadeus.archive import digest
from amadeus.core import BEIJING, Chat, cli_store
from amadeus.providers import Mock

root=Path(sys.argv[1])
mode=sys.argv[2]
app=Path(os.environ["LOCALAPPDATA"])
assert app==Path(os.environ["APPDATA"])==root/"profiles"/Path.cwd().name
assert (root/".amadeus-preview-root").is_file()
assert Path.cwd().parent==root/"versions"
assert Path(amadeus.__file__).parent==Path.cwd()/"amadeus"
path=app/"Amadeus/p1.sqlite3"
scope="mock"
thu=int(datetime(2026,12,17,10,tzinfo=BEIJING).timestamp())
now=thu+7200
notebook="经历「灯塔」：完成了蓝色航标的合成验收"
original="明天有面试"

def send(chat,source):
    assert chat.send(source,lambda _:None)=="done"

if mode=="seed":
    assert not path.exists()
    with cli_store(path) as store:
        assert not store.db.execute("SELECT name FROM sqlite_master WHERE name IN ('favorites','note_labels')").fetchall()
        chat=Chat(store,Mock(0),"dual",clock=lambda:thu)
        send(chat,original)
        send(chat,notebook)
        original_id,=store.db.execute("SELECT id FROM turns WHERE question=?",(original,)).fetchone()
        control_id,=store.db.execute("SELECT id FROM turns WHERE question=?",(notebook,)).fetchone()
        snap=store.archive.export()
        print(json.dumps({"old_rows":2,"snapshot":snap.name,"original":original_id,"control":control_id}))
elif mode=="migrate":
    from amadeus.management import source_text
    from amadeus.mobile_agenda import Proposal,apply,marker
    from amadeus.reflection import diary
    from amadeus.review import review
    from amadeus import work_inbox
    old=json.loads(sys.argv[3])
    rid="3"*32
    with cli_store(path) as store:
        assert {r[0] for r in store.db.execute("SELECT name FROM sqlite_master WHERE name IN ('favorites','note_labels')")} == {"favorites","note_labels"}
        assert original in source_text(store,scope,old["original"])
        assert notebook in source_text(store,scope,old["control"])
        chat=Chat(store,Mock(0),"dual",clock=lambda:now)
        plan,=store.memory.agenda(scope,now)
        assert plan.key=="面试" and plan.due=="2026-12-18"
        work_inbox.set_enabled(store,scope,True)
        earlier=work_inbox.inspect(store,scope,now)
        assert earlier.agenda and earlier.agenda.due==plan.due and earlier.source_ids==(old["original"],)
        draft=Proposal(plan.key,plan.revision,plan.due,"2026-12-17",marker(old["original"]))
        assert apply(chat,rid,draft)=="applied"
        child="pocket-plan-"+rid
        assert store.db.execute("SELECT parent FROM quote_links WHERE child=?",(child,)).fetchone()==(old["original"],)
        assert "手机离线改期" in source_text(store,scope,child)
        assert apply(chat,rid,draft)=="duplicate"
        assert work_inbox.inspect(store,scope,now+3600).source_ids==(child,)
        assert any(x.key=="面试" and len(x.revisions)>=2 for x in review(store.memory,scope,now).topics)
        note=diary(store.db,scope,"kurisu-v3",now)
        assert any(src.label=="灯塔" for src in note.sources)
        store.memory.forget(scope,plan.key)
        assert not store.memory.agenda(scope,now)
        assert not work_inbox.inspect(store,scope,now+3600).has_item
        assert store.archive.verify()>=1
        print(json.dumps({"new_deltas":store.archive.verify(),"withdrawn_digest":digest(store.db).hex(),
                          "provenance":True,"initial_diary_review_work":True}))
elif mode=="recover":
    from amadeus.management import source_text
    from amadeus.reflection import diary
    from amadeus.review import review
    from amadeus import work_inbox
    old=json.loads(sys.argv[3]); migrated=json.loads(sys.argv[4])
    displaced=path.with_name("retained-migrated-fixture.sqlite3")
    assert path.is_file() and not displaced.exists()
    path.rename(displaced)
    with cli_store(path,recover=True) as store:
        store.timeline.build()
        assert digest(store.db).hex()==migrated["withdrawn_digest"]
        assert notebook in source_text(store,scope,old["control"])
        assert not store.timeline.find(scope,"面试")
        for missing in old["original"],"pocket-plan-"+"3"*32:
            try:
                source_text(store,scope,missing)
            except ValueError:
                pass
            else:
                raise AssertionError("removed source resurrected")
        note=diary(store.db,scope,"kurisu-v3",now)
        assert any(src.label=="灯塔" for src in note.sources)
        assert not any(x.key=="面试" for x in review(store.memory,scope,now).topics)
        assert not work_inbox.inspect(store,scope,now+3600).enabled
        work_inbox.set_enabled(store,scope,True)
        assert not work_inbox.inspect(store,scope,now+3600).has_item
        assert store.archive.verify()==migrated["new_deltas"]
        print(json.dumps({"recovered_old_snapshot_plus_latest_deltas":True,
                          "withdrawal_preserved":True,"diary_review_work_rebuilt":True}))
else:
    raise SystemExit("unknown fixture stage")
"""


def _json(stdout):
    return json.loads(next(line for line in reversed(stdout.splitlines()) if line.startswith("{")))


def run(manager, before, after):
    if os.name!="nt":
        raise RuntimeError("Windows current-user DPAPI verification only.")
    inputs=tuple(Path(item).absolute() for item in (manager,before,after))
    for f,suffix in zip(inputs,(".pyz",".zip",".zip"),strict=True):
        _chain(f)
        if not f.is_file() or f.suffix!=suffix:
            raise RuntimeError("Use actual trusted local portable manager and two source ZIPs.")
    temp=TemporaryDirectory(prefix="amadeus-story-builds-",delete=False)
    folder=Path(temp.name).resolve()
    root=folder/"installed"
    normal=folder/"ordinary-synthetic"
    sentinel=normal/"Amadeus/p1.sqlite3"
    sentinel.parent.mkdir(parents=True)
    sentinel.write_bytes(b"unrelated synthetic ordinary profile")
    first_hash=sha256(sentinel.read_bytes()).digest()
    env={**os.environ,"LOCALAPPDATA":str(normal),"APPDATA":str(normal)}
    base=[sys.executable,"-I","-B","-X","utf8"]
    manager_cmd=[*base,str(inputs[0]),"--root",str(root)]

    def execute(cmd,cwd,env):
        proc=subprocess.run(cmd,cwd=cwd,env=env,capture_output=True,encoding="utf-8",timeout=40)
        if proc.returncode:
            raise RuntimeError((proc.stderr or proc.stdout)[-1800:])
        return _json(proc.stdout)

    def manage(*args):
        return execute([*manager_cmd,*map(str,args)],folder,env)

    def child(version,op,*data):
        app=root/"profiles"/version
        return execute([*base,"-c",_CHILD,str(root),op,*map(json.dumps,data)],
                       root/"versions"/version,{**env,"APPDATA":str(app),"LOCALAPPDATA":str(app)})

    try:
        old,new=[manage("verify",f)["verified"] for f in inputs[1:]]
        assert old!=new
        for pack,version in zip(inputs[1:],(old,new),strict=True):
            assert manage("install",pack)["installed"]==version
        assert manage("activate",old)["active"]==old
        assert manage("launch","smoke")=={"synthetic_windows_tk":True,"history_rows":1}
        seed=child(old,"seed")
        print(json.dumps({"stage":"old_snapshot","original_rows":seed["old_rows"]}),flush=True)
        a=root/"profiles"/old/"Amadeus"
        b=root/"profiles"/new/"Amadeus"
        db="p1.sqlite3"
        names=(db,db+".recovery.sqlite3",db+".backups/changes.sqlite3",db+".backups/"+seed["snapshot"])
        prior={name:sha256((a/name).read_bytes()).digest() for name in names}
        assert manage("activate",new)["active"]==new
        assert manage("launch","smoke")=={"synthetic_windows_tk":True,"history_rows":1}
        assert not (b/db).exists()
        for name in names:
            target=b/name
            target.parent.mkdir(parents=True,exist_ok=True)
            copyfile(a/name,target)
        revised=child(new,"migrate",seed)
        print(json.dumps({"stage":"phone_revision_then_withdrawal", "delta_count":revised["new_deltas"]}),flush=True)
        saved=child(new,"recover",seed,revised)
        migrated_sha=sha256((b/db).read_bytes()).digest()
        # Pointer rollback only: never open a migrated or recovered DB with the old version.
        assert manage("activate",old)["active"]==old
        assert manage("status")=={"active":old,"installed":sorted([old,new])}
        assert all(sha256((a/name).read_bytes()).digest()==prior[name] for name in names)
        assert sha256((b/db).read_bytes()).digest()==migrated_sha
        assert sha256(sentinel.read_bytes()).digest()==first_hash
    except BaseException:
        print("Synthetic fixture retained:",folder,file=sys.stderr)
        raise
    else:
        assert folder.name.startswith("amadeus-story-builds-") and folder==Path(temp.name).absolute()
        temp.cleanup()
        return {**saved,"versions":[old,new,old],"installed_tk_smoke":2,
                "memory_schema_migrated":True,"pointer_only_rollback":True,"ordinary_and_old_profile_unchanged":True}


def main(argv=None):
    d=Path("build/windows-preview")
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manager",type=Path,default=d/"Amadeus-Manager-0.1.0-preview.106.pyz")
    p.add_argument("--before",type=Path,default=d/"Amadeus-0.1.0-preview.93.zip")
    p.add_argument("--after",type=Path,default=d/"Amadeus-0.1.0-preview.106.zip")
    args=p.parse_args(argv)
    print(json.dumps(run(args.manager,args.before,args.after)))
    return 0


if __name__=="__main__":
    raise SystemExit(main())


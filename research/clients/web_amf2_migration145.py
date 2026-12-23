"""Synthetic run only. No option to select a real database, rotate identities or publish a service."""
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4
from weakref import WeakKeyDictionary
from amadeus import web_provider_service as v1, web_chat_migration as migration


_OWNED=WeakKeyDictionary()


@dataclass(eq=False)
class Fixture:
    root:Path
    cloud:object
    pc:object
    expected:dict
    stopped:bool=False
    def settle(self):
        if self.stopped:raise ValueError("source_stopped")
        # Real AMF1 logical envelope/receipt exchange, without a socket.
        fn=self.pc._request; self.pc._request=self.cloud.exchange
        try:
            for _ in range(100):
                self.pc._round()
                if all(p.state()["sync"]["status"]=="synced" for p in (self.pc,self.cloud)):return
            raise ValueError("unsettled_pair")
        finally:self.pc._request=fn
    def stop(self):
        self.pc.stop();self.cloud.stop();self.stopped=True


def create_fixture(root):
    root=Path(root).absolute()
    if root.resolve()!=root:raise ValueError("synthetic_path_required")
    root.mkdir(mode=0o700);(root/"SYNTHETIC_145").write_text("isolated synthetic data only\n",encoding="ascii")
    (root/"legacy").mkdir(mode=0o700)
    values={}
    for n in ("cloud","pc"):
        d=root/"legacy"/n;d.mkdir(mode=0o700)
        values[n]=v1._Pair(d/(n+".db"),n)
    f=Fixture(root,values["cloud"],values["pc"],{n:p.store.identity() for n,p in values.items()})
    _OWNED[f]=(root,dict(f.expected),f.cloud,f.pc)
    return f


def _owned(f):
    return type(f) is Fixture and _OWNED.get(f)==(f.root,f.expected,f.cloud,f.pc)


def migrate_fixture(f,*,failpoint=None):
    if not _owned(f) or not f.stopped or not all(p.done.is_set() for p in (f.cloud,f.pc)):
        raise ValueError("both_sources_must_stop")
    return migration._migrate_stopped_fixture(f.root,f.expected,failpoint)


def open_migrated(f,node,**kw):
    if not _owned(f) or node not in migration.ROLES:raise ValueError("synthetic_path_required")
    return migration.MigratedPair(f.root/"candidate"/node/migration.v2._DB,node,
                                 external=f.root/"external"/"checkpoint.sqlite3",**kw)


def main():
    import sys
    if len(sys.argv)!=1:raise SystemExit("no arguments; synthetic rehearsal only")
    with TemporaryDirectory(prefix="amadeus-migration145-") as tmp:
        f=create_fixture(Path(tmp)/"trial");key=str(uuid4())
        try:
            f.cloud.state("chat",{"op_id":key,"text":"合成交接轮"});f.settle();f.stop();migrate_fixture(f)
            p=open_migrated(f,"cloud")
            try:
                assert p.legacy_source(key)["history_provenance"]=="unknown"
                p.withdraw(str(uuid4()),key,accept_unknown_collateral=True)
                try:p.legacy_source(key)
                except KeyError:pass
                else:raise AssertionError("withdrawal not enforced")
                print('{"ok":true,"synthetic":true,"archiveReviewed":true,"withdrawn":true,"realProviderCalls":0}')
            finally:p.stop()
        finally:f.stop()

if __name__=="__main__":main()

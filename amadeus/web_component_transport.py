"""Explicit loopback mTLS for the isolated direct-component protocol, no public routes.

Host must separately approve and bind both node identities. No automatic pairing,
background networking, model or actual deployment. Durable peer receipt supplements
the component store witness; restoring both witnesses still needs an external floor.
"""
from contextlib import closing
from http.server import BaseHTTPRequestHandler
from pathlib import Path
import sqlite3
import os
import stat
from threading import RLock

from . import web_memory_component_store as c
from . import web_private_tls as tls
from . import web_transport as wire
from .web_private_pair import _body

HOST="127.0.0.1"
ROUTE="/_private/amf2/components-v1/exchange"
CAP=24
APP=0x41435235
_FIELDS={"protocol","pair","node","head","received","events"}
_TLS_FIELDS={"ca","cert","key","peer_sha256"}


def _admit_tls(cfg):
    if type(cfg) is not dict or set(cfg)!=_TLS_FIELDS:
        raise ValueError("explicit_component_tls_required")
    return dict(cfg)


def _path(p):
    p=Path(p).absolute()
    if p.resolve()!=p:raise ValueError("component_receipt_path")
    if p.exists():
        s=p.lstat()
        if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1 or (os.name=="posix" and s.st_mode & 0o077):
            raise ValueError("component_receipt_path")
    return p


class PeerReceipt:
    @classmethod
    def initialize(cls,path,store):
        path=_path(path)
        if not isinstance(store,c.ComponentStore):raise ValueError("component_store_required")
        with path.open("xb"):pass
        if os.name=="posix":path.chmod(0o600)
        with closing(sqlite3.connect(path.as_uri()+"?mode=rw",uri=True)) as db,db:
            db.execute("PRAGMA application_id="+str(APP))
            db.execute("PRAGMA user_version=1")
            db.execute("CREATE TABLE receipt(k INTEGER PRIMARY KEY CHECK(k=1),pair TEXT,node TEXT,remote_head INTEGER,peer_ack INTEGER)")
            db.execute("INSERT INTO receipt VALUES(1,?,?,0,0)",(store.pair,store.node))
        return cls(path,store)

    def __init__(self,path,store):
        self.path=_path(path)
        self.store=store
        self._lock=RLock()
        self._file=self.path.stat().st_dev,self.path.stat().st_ino
        self.get()

    def _db(self,write=False):
        if (self.path.stat().st_dev,self.path.stat().st_ino)!=self._file:
            raise ValueError("component_receipt_replaced")
        db=sqlite3.connect(self.path.as_uri()+"?mode="+("rw" if write else "ro"),uri=True,timeout=1)
        try:
            if (db.execute("PRAGMA application_id").fetchone()[0]!=APP or
                    db.execute("PRAGMA user_version").fetchone()[0]!=1):
                raise ValueError("component_receipt_schema")
            if write:db.execute("BEGIN IMMEDIATE")
            row=db.execute("SELECT pair,node,remote_head,peer_ack FROM receipt WHERE k=1").fetchone()
            if not row or row[:2]!=(self.store.pair,self.store.node) or not all(
                    type(n) is int and 0<=n<=c.MAX_EVENTS for n in row[2:]):
                raise ValueError("component_receipt_binding")
            return db,row[2:]
        except BaseException:
            db.close();raise

    def get(self):
        with self._lock:
            db,floor=self._db()
            db.close()
            return floor

    def assess(self,head,ack,local):
        old_head,old_ack=self.get()
        if not (old_head<=head and old_ack<=ack and local["received"]<=head and ack<=local["head"]):
            raise ValueError("component_peer_rollback")

    def advance(self,head,ack):
        if any(type(n) is not int or not 0<=n<=c.MAX_EVENTS for n in (head,ack)):
            raise ValueError("component_receipt_watermark")
        with self._lock:
            db,floor=self._db(True)
            with closing(db),db:
                if head<floor[0] or ack<floor[1]:raise ValueError("component_peer_rollback")
                db.execute("UPDATE receipt SET remote_head=?,peer_ack=? WHERE k=1",(head,ack))


def _envelope(obj,store):
    if (type(obj) is not dict or set(obj)!=_FIELDS or obj["protocol"]!=c.PROTOCOL
            or obj["pair"]!=store.pair or obj["node"]!=store.peer
            or any(type(obj[k]) is not int or not 0<=obj[k]<=c.MAX_EVENTS for k in ("head","received"))
            or type(obj["events"]) is not list or len(obj["events"])>CAP):
        raise ValueError("component_peer_protocol")
    for event in obj["events"]:
        if type(event) is not dict or type(event.get("seq")) is not int or not 1<=event["seq"]<=obj["head"]:
            raise ValueError("component_peer_protocol")
    return obj


class ComponentLink:
    """Exactly one explicitly trusted peer; compare durable watermarks before accepting input."""
    def __init__(self,store,receipt):
        if not isinstance(store,c.ComponentStore) or not isinstance(receipt,PeerReceipt) or receipt.store is not store:
            raise ValueError("same_component_receipt_required")
        self.store,self.receipt=store,receipt
        self._single=RLock()

    def _offer(self,after):
        with self.store._lock:
            stat_=self.store.stats(mode="normal")
            if not 0<=after<=stat_["head"]:
                raise ValueError("component_cursor_ahead")
            packets=list(self.store.export(after,limit=CAP,mode="normal"))
            return {"protocol":c.PROTOCOL,"pair":self.store.pair,"node":self.store.node,
                    "head":stat_["head"],"received":stat_["received"],"events":packets}

    def _accept(self,obj):
        obj=_envelope(obj,self.store)
        with self.store._lock:
            local=self.store.stats(mode="normal")
            self.receipt.assess(obj["head"],obj["received"],local)
            if obj["events"]:
                self.store.ingest(obj["events"],authenticated_peer=self.store.peer,mode="normal")
            # An interruption before updating the local receipt leaves its floor lower,
            # never higher than the source ledger. Retrying identical native events is safe.
            self.receipt.advance(obj["head"],obj["received"])
        return obj

    def exchange(self,obj):
        """Called ONLY by a pinned authenticated cloud mTLS handler."""
        if self.store.node!="cloud":raise ValueError("cloud_component_listener_required")
        with self._single:
            accepted=self._accept(obj)
            return self._offer(accepted["received"])

    def listener(self,*,port,config):
        if self.store.node!="cloud":raise ValueError("cloud_component_listener_required")
        return tls.make_server(_handler(self),host=HOST,port=port,**_admit_tls(config))

    def sync_once(self,*,port,config):
        if self.store.node!="pc":raise ValueError("pc_component_client_required")
        with self._single:
            _,ack=self.receipt.get()
            request=self._offer(ack)
            raw=wire.dumps(request)
            if len(raw)>wire.WIRE_LIMIT:raise ValueError("component_packet_cap")
            with tls.connect(host=HOST,port=port,timeout=3,**_admit_tls(config)) as conn:
                conn.request("POST",ROUTE,body=raw,headers={"Content-Type":"application/json","Connection":"close"})
                with conn.getresponse() as answer:
                    if answer.status!=200:raise ValueError("component_peer_denied")
                    obj=_body(answer.headers,answer)
            accepted=self._accept(obj)
            local=self.store.stats(mode="normal")
            return {"head":local["head"],"received":local["received"],"peer_head":accepted["head"],
                    "peer_ack":accepted["received"],"settled":local["head"]==accepted["received"] and local["received"]==accepted["head"]}


def _handler(link):
    class Handler(BaseHTTPRequestHandler):
        server_version="AmadeusComponentPair"
        sys_version=""
        def log_message(self,*args):pass

        def _reply(self,status,obj):
            raw=wire.dumps(obj)
            if len(raw)>wire.WIRE_LIMIT:status,raw=409,wire.dumps({"error":"component_packet_cap"})
            self.close_connection=True
            self.send_response(status);self.send_header("Content-Type","application/json")
            self.send_header("Content-Length",str(len(raw)));self.send_header("Cache-Control","no-store")
            self.send_header("Connection","close");self.end_headers()
            if self.command!="HEAD":self.wfile.write(raw)
        def _reject(self,status):
            # On some TLS stacks an unread small request resets the response.
            sizes=self.headers.get_all("Content-Length",[])
            if (len(sizes)==1 and sizes[0].isdigit() and len(sizes[0])<=4 and int(sizes[0])<=4096
                    and not self.headers.get_all("Transfer-Encoding") and not self.headers.get_all("Expect")):
                self.rfile.read(int(sizes[0]))
            self._reply(status,{"error":"component_peer_denied"})
        def do_GET(self):return self._reject(404)
        do_HEAD=do_DELETE=do_PUT=do_PATCH=do_OPTIONS=do_GET
        def do_POST(self):
            if self.path!=ROUTE:return self._reject(404)
            if self.headers.get_all("Host",[])!=[f"{HOST}:{self.server.server_port}"] or any(
                self.headers.get_all(h) for h in ("Authorization","Cookie","Origin","Referer","Sec-Fetch-Site",
                    "Sec-Fetch-Mode","X-CSRF-Token","Forwarded","X-Forwarded-For","X-Forwarded-Host","X-Forwarded-Proto")):
                return self._reject(403)
            try:
                answer=link.exchange(_body(self.headers,self.rfile))
            except (ValueError,wire.TransportError,sqlite3.Error,OSError,TypeError,RecursionError):
                return self._reply(409,{"error":"component_peer_denied"})
            self._reply(200,answer)
    return Handler

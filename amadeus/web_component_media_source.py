"""Isolated typed image-source experiment. Never write an ordinary s5 text turn.

Exactly one explicitly confirmed metadata-free JPEG. Its user question and
assistant answer are encrypted with original confirmed bytes and immutable
source metadata. A different replica sees only fixed source metadata and
withdrawal events, NOT pixels, prompt, answer or arbitrary summary. No RAG,
cloud/actual model, camera, stream, production migration or live route.
"""
from base64 import b64decode, b64encode
from contextlib import closing, contextmanager
from dataclasses import asdict, dataclass, field
from hashlib import sha256
from http.server import BaseHTTPRequestHandler
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import subprocess
from threading import Event, Lock, RLock
from time import monotonic, time
from uuid import UUID, uuid4

from . import web_private_tls as tls, web_transport as wire, web_voice
from .web_private_pair import _body
from .web_component_perception import jpeg_frame, MAX_FRAME
from .web_store import _text

PROTOCOL = "amadeus-image-source-fixture-v1"
ROUTE = "/_private/amf2/image-source-fixture-v1/exchange"
CONSENT = "confirm-one-still-and-keep-source-bound-local-turn"
HOST = "127.0.0.1"
APP, WITNESS = 0x414D4931, 0x414D4957
MAX_PUBLISH, MAX_EVENTS, CAP = 64, 512, 16
MAX_ENVELOPE = 4*MAX_FRAME
HEX = re.compile(r"[0-9a-f]{64}\Z")


def _need(ok, code):
    if not ok:
        raise ValueError(code)


def _json(o):
    return json.dumps(o, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf8")


def _sha(x):
    return sha256(x).hexdigest()


def _uuid(x):
    try:
        if type(x) is str and str(UUID(x)) == x:
            return x
    except ValueError:
        pass
    raise ValueError("image_source_invalid_id")


def _path(path, *, exists=True):
    p = Path(path)
    _need(p.is_absolute() and p.resolve() == p and p.parent.is_dir(), "image_source_private_path")
    if os.name == "posix":
        _need(p.parent.stat().st_mode & 0o077 == 0, "image_source_private_path")
    if exists:
        s = p.lstat()
        _need(stat.S_ISREG(s.st_mode) and s.st_nlink == 1
              and not getattr(s,"st_file_attributes",0) & getattr(stat,"FILE_ATTRIBUTE_REPARSE_POINT",0)
              and (os.name != "posix" or s.st_mode & 0o077 == 0), "image_source_private_path")
    return p


def _ident(p):
    p = _path(p)
    s = p.stat()
    return s.st_dev, s.st_ino


def _create(path):
    p = _path(path, exists=False)
    os.close(os.open(p, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
    return p


class FixtureCMS:
    """Explicit fixture-only local CMS AES-256-GCM with RSA-OAEP SHA-256.

    The full plaintext goes through pipes, never a plaintext temporary file.
    Existing OpenSSL CLI; no new dependency, no certificate discovery, no
    network, no user key. Dedicated synthetic cert/key must be kept separate
    from vault/backup. Key rotation and OS protected key enrollment are future.
    """
    def __init__(self, openssl, cert, key, *, synthetic_fixture=False):
        _need(synthetic_fixture is True, "image_source_fixture_only")
        self.openssl = Path(openssl).resolve(strict=True)
        self.cert, self.key = _path(cert), _path(key)
        _need(self.cert != self.key and self.openssl.is_file()
              and all(1 <= p.stat().st_size <= 65536 for p in (self.cert,self.key)), "image_source_fixture_key_required")
        self.identity = _sha(self.cert.read_bytes())
        self._key_hash = _sha(self.key.read_bytes())

    def _run(self, raw, *, seal):
        _need(_sha(_path(self.cert).read_bytes()) == self.identity and _sha(_path(self.key).read_bytes()) == self._key_hash,
              "image_source_key_changed")
        _need(type(raw) is bytes and 0 < len(raw) <= MAX_ENVELOPE, "image_source_cipher_limit")
        command = [str(self.openssl), "cms", "-binary"]
        if seal:
            command += ["-encrypt","-aes-256-gcm","-outform","DER","-recip",str(self.cert),
                        "-keyopt","rsa_padding_mode:oaep","-keyopt","rsa_oaep_md:sha256"]
        else:
            command += ["-decrypt","-inform","DER","-recip",str(self.cert),"-inkey",str(self.key),"-passin","pass:"]
        try:
            out = subprocess.run(command, input=raw, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                 timeout=10, check=False)
            _need(out.returncode == 0 and 0 < len(out.stdout) <= MAX_ENVELOPE, "image_source_cipher_failed")
            return out.stdout
        except (OSError, subprocess.TimeoutExpired):
            raise ValueError("image_source_cipher_failed") from None

    def encrypt(self, raw):
        return self._run(raw, seal=True)

    def decrypt(self, raw):
        return self._run(raw, seal=False)


@dataclass(frozen=True)
class ImageRef:
    origin: str
    operation: str
    image_sha256: str
    payload_sha256: str
    width: int
    height: int
    recorded_ms: int
    channel: str

    def __post_init__(self):
        _uuid(self.operation)
        _need(self.origin in ("cloud","pc") and self.channel in ("web","pc")
              and all(type(x) is str and HEX.fullmatch(x) for x in (self.image_sha256,self.payload_sha256))
              and all(type(x) is int and 1 <= x <= 896 for x in (self.width,self.height))
              and type(self.recorded_ms) is int and 0 < self.recorded_ms <= 4_102_444_800_000,
              "image_source_invalid_ref")

    def summary(self):
        # Fixed metadata only, not a guessed caption or a current fact.
        return {"kind":"confirmed_still","role":"user","assistantRole":"assistant_generated",
                "origin":self.origin,"channel":self.channel,"recordedMs":self.recorded_ms,
                "width":self.width,"height":self.height,
                "imageSha256":self.image_sha256,
                "scope":"single_confirmed_frame_no_unseen_context"}


@dataclass(frozen=True, repr=False)
class ImageView:
    ref: ImageRef
    image: bytes
    user_text: str
    assistant_text: str

    @property
    def summary(self):
        return self.ref.summary()


def _ref(obj):
    _need(type(obj) is dict and set(obj) == set(ImageRef.__dataclass_fields__), "image_source_invalid_ref")
    return ImageRef(**obj)


def _event(obj, origin):
    _need(type(obj) is dict and set(obj) == {"origin","seq","id","kind","ref"}
          and obj["origin"] == origin and type(obj["seq"]) is int and 1 <= obj["seq"] <= MAX_EVENTS
          and obj["kind"] in ("image","withdraw"), "image_source_invalid_event")
    _uuid(obj["id"])
    ref = _ref(obj["ref"])
    if obj["kind"] == "image":
        _need(origin == ref.origin and obj["id"] == ref.operation, "image_source_invalid_event")
    return ref


def initialize_witness(path, pair, *, synthetic_fixture=False):
    _need(synthetic_fixture is True, "image_source_fixture_only")
    _uuid(pair)
    p = _create(path)
    with closing(sqlite3.connect(p)) as db,db:
        db.execute(f"PRAGMA application_id={WITNESS}")
        db.execute("PRAGMA user_version=1")
        db.execute("CREATE TABLE pair(id TEXT PRIMARY KEY)")
        db.execute("INSERT INTO pair VALUES(?)",(pair,))
        db.execute("CREATE TABLE marks(node TEXT PRIMARY KEY,head INTEGER NOT NULL,revision INTEGER NOT NULL,stamp TEXT NOT NULL)")
        db.execute("CREATE TABLE event_hashes(node TEXT,seq INTEGER,digest TEXT NOT NULL,PRIMARY KEY(node,seq)) WITHOUT ROWID")
    return p


class ImageSourceStore:
    """New two-node media protocol with a third metadata witness in this fixture.

    SQLite attached rollback-journal transaction updates business+witness before
    ACK. The witness is a separate private location, not a physical remote
    fault domain. Restoring it together with data is outside the demonstrated
    protection. No open-by-create, no reset or empty rebuild on mismatch.
    """
    @classmethod
    def initialize(cls,path,witness,cipher,*,pair,node,synthetic_fixture=False):
        _need(synthetic_fixture is True and type(cipher) is FixtureCMS and node in ("pc","cloud"),
              "image_source_fixture_only")
        _uuid(pair)
        w = _path(witness)
        p = _path(path, exists=False)
        _need(p.parent != w.parent and p.parent not in (cipher.cert.parent,cipher.key.parent),
              "image_source_separate_locations_required")
        p = _create(p)
        with closing(sqlite3.connect(p.as_uri()+"?mode=rw",uri=True,isolation_level=None)) as db:
            db.execute("ATTACH DATABASE ? AS witness",(w.as_uri()+"?mode=rw",))
            db.execute("BEGIN IMMEDIATE")
            cls._witness(db,pair)
            _need(db.execute("SELECT 1 FROM witness.marks WHERE node=?",(node,)).fetchone() is None,
                  "image_source_already_enrolled")
            db.execute(f"PRAGMA application_id={APP}")
            db.execute("PRAGMA user_version=1")
            db.execute("CREATE TABLE meta(pair TEXT,node TEXT,cert TEXT,head INTEGER,received INTEGER,"
                       "remote_head INTEGER,remote_ack INTEGER,revision INTEGER,stamp TEXT)")
            db.execute("CREATE TABLE events(origin TEXT,seq INTEGER,id TEXT,doc BLOB,PRIMARY KEY(origin,seq),UNIQUE(origin,id)) WITHOUT ROWID")
            db.execute("CREATE TABLE vault(op TEXT PRIMARY KEY,cipher BLOB NOT NULL) WITHOUT ROWID")
            m = (pair,node,cipher.identity,0,0,0,0,0)
            stamp = cls._digest(db,m)
            db.execute("INSERT INTO meta VALUES(?,?,?,?,?,?,?,?,?)",(*m,stamp))
            db.execute("INSERT INTO witness.marks VALUES(?,?,?,?)",(node,0,0,stamp))
            db.commit()
        return cls(p,w,cipher,pair=pair,node=node,synthetic_fixture=True)

    def __init__(self,path,witness,cipher,*,pair,node,synthetic_fixture=False):
        _need(synthetic_fixture is True and type(cipher) is FixtureCMS and node in ("pc","cloud"),
              "image_source_fixture_only")
        self.path,self.witness = _path(path),_path(witness)
        _need(self.path.parent != self.witness.parent, "image_source_separate_locations_required")
        self.pair,self.node,self.peer,self.cipher = _uuid(pair),node,"pc" if node=="cloud" else "cloud",cipher
        self._files = (_ident(self.path),_ident(self.witness))
        self._lock = RLock()
        with self._tx():
            pass

    @staticmethod
    def _witness(db,pair):
        _need(db.execute("PRAGMA witness.application_id").fetchone()==(WITNESS,)
              and db.execute("PRAGMA witness.user_version").fetchone()==(1,)
              and db.execute("SELECT id FROM witness.pair").fetchall()==[(pair,)],
              "image_source_witness_binding")

    @staticmethod
    def _digest(db,m):
        h=sha256(_json(list(m)))
        for origin,seq,id_,doc in db.execute("SELECT * FROM events ORDER BY origin,seq"):
            h.update(_json([origin,seq,id_,_sha(doc)]))
        for op,blob in db.execute("SELECT * FROM vault ORDER BY op"):
            h.update(_json([op,_sha(blob)]))
        return h.hexdigest()

    @contextmanager
    def _tx(self,write=False):
        with self._lock:
            try:
                _need((_ident(self.path),_ident(self.witness))==self._files,"image_source_file_replaced")
                with closing(sqlite3.connect(self.path.as_uri()+"?mode=rw",uri=True,isolation_level=None,timeout=3)) as db:
                    db.execute("ATTACH DATABASE ? AS witness",(self.witness.as_uri()+"?mode=rw",))
                    db.execute("PRAGMA trusted_schema=OFF")
                    db.execute("PRAGMA synchronous=FULL")
                    db.execute("PRAGMA witness.synchronous=FULL")
                    db.execute("PRAGMA secure_delete=ON")
                    _need(all(db.execute("PRAGMA "+name+"journal_mode").fetchone()==("delete",)
                              for name in ("","witness.")), "image_source_rollback_journal_required")
                    db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
                    self._witness(db,self.pair)
                    _need(db.execute("PRAGMA application_id").fetchone()==(APP,)
                          and db.execute("PRAGMA user_version").fetchone()==(1,),"image_source_schema")
                    rows=db.execute("SELECT * FROM meta").fetchall()
                    _need(len(rows)==1,"image_source_schema")
                    m=rows[0]
                    mark=db.execute("SELECT head,revision,stamp FROM witness.marks WHERE node=?",(self.node,)).fetchone()
                    _need(m[:3]==(self.pair,self.node,self.cipher.identity) and mark==(m[3],m[7],m[8])
                          and all(type(x) is int and 0<=x<=MAX_EVENTS for x in m[3:7])
                          and type(m[7]) is int and 0<=m[7]<=10**9
                          and m[6]<=m[3] and m[4]<=m[5]
                          and self._digest(db,m[:8])==m[8],"image_source_witness_rollback")
                    # Witness authenticates the exact source metadata for every
                    # local and already ingested event, not only scalar heads.
                    hashes={(n,s):h for n,s,h in db.execute("SELECT node,seq,digest FROM witness.event_hashes")}
                    known=list(db.execute("SELECT origin,seq,doc FROM events"))
                    _need(len([1 for n,s in hashes if n==self.node])==m[3]
                          and all(hashes.get((n,s))==_sha(doc) for n,s,doc in known),
                          "image_source_event_witness_mismatch")
                    yield db,m
                    if write and db.total_changes:
                        fresh=db.execute("SELECT * FROM meta").fetchone()
                        fields=(*fresh[:7],m[7]+1)
                        stamp=self._digest(db,fields)
                        db.execute("UPDATE meta SET revision=?,stamp=?",(fields[7],stamp))
                        db.execute("UPDATE witness.marks SET head=?,revision=?,stamp=? WHERE node=?",(fields[3],fields[7],stamp,self.node))
                    db.commit()
            except (OSError,sqlite3.Error,TypeError,IndexError) as exc:
                raise ValueError("image_source_unavailable") from None

    @staticmethod
    def _known(db):
        refs,dead={},set()
        for (doc,) in db.execute("SELECT doc FROM events ORDER BY origin,seq"):
            e=json.loads(doc)
            r=_ref(e["ref"])
            k=(r.origin,r.operation)
            if k in refs and refs[k]!=r:
                raise ValueError("image_source_conflicting_ref")
            refs[k]=r
            if e["kind"]=="withdraw":
                dead.add(k)
        return refs,dead

    def revision(self):
        with self._tx() as (_,m):
            return m[7]

    def _peer_head(self,db):
        row=db.execute("SELECT head FROM witness.marks WHERE node=?",(self.peer,)).fetchone()
        _need(row is not None and type(row[0]) is int and 0<=row[0]<=MAX_EVENTS,
              "image_source_peer_witness_unavailable")
        return row[0]

    def metadata(self):
        """Trusted owner inspection; remote metadata explicitly has no content."""
        with self._tx() as (db,m):
            refs,dead=self._known(db)
            pending=self._peer_head(db)!=m[4]
            return tuple({"ref":r,"deleted":k in dead,
                          "localMedia":r.origin==self.node and k not in dead and not pending,
                          "peerChangesPending":pending,
                          "proof":"local_envelope" if r.origin==self.node else "peer_metadata_only",
                          "summary":r.summary()} for k,r in refs.items())

    def _put(self,db,m,kind,id_,ref):
        _need(m[3]<MAX_EVENTS,"image_source_capacity")
        event={"origin":self.node,"seq":m[3]+1,"id":_uuid(id_),"kind":kind,"ref":asdict(ref)}
        _event(event,self.node)
        doc=_json(event)
        db.execute("INSERT INTO events VALUES(?,?,?,?)",(self.node,event["seq"],id_,doc))
        db.execute("INSERT INTO witness.event_hashes VALUES(?,?,?)",(self.node,event["seq"],_sha(doc)))
        db.execute("UPDATE meta SET head=head+1")

    def commit_confirmed(self,*,operation,image,prompt,answer,channel,recorded_ms,revision):
        """Trusted controller only; no existing s5 user/assistant/claim insertion."""
        op=_uuid(operation)
        w,h=jpeg_frame(image)
        prompt=_text(prompt,2000,"prompt",multiline=True)
        web_voice.prepare(answer)
        meta={"origin":self.node,"operation":op,"image_sha256":_sha(image),"width":w,"height":h,
              "recorded_ms":recorded_ms,"channel":channel}
        payload=_json({"source":meta,"image":b64encode(image).decode("ascii"),"user":prompt,"assistant":answer})
        ref=ImageRef(**meta,payload_sha256=_sha(payload))
        blob=self.cipher.encrypt(payload)
        with self._tx(write=True) as (db,m):
            refs,dead=self._known(db)
            _need(m[7]==revision,"image_source_stale_revision")
            _need((self.node,op) not in refs and sum(r.origin==self.node for r in refs.values())<MAX_PUBLISH
                  and m[3]<MAX_EVENTS-MAX_PUBLISH,"image_source_publication_limit_or_replay")
            db.execute("INSERT INTO vault VALUES(?,?)",(op,blob))
            self._put(db,m,"image",op,ref)
        return ref

    def read_local(self,ref):
        _need(type(ref) is ImageRef and ref.origin==self.node,"image_source_local_only")
        with self._tx() as (db,m):
            _need(self._peer_head(db)==m[4],"image_source_peer_changes_pending")
            refs,dead=self._known(db)
            k=(ref.origin,ref.operation)
            _need(refs.get(k)==ref and k not in dead,"image_source_withdrawn_or_unknown")
            row=db.execute("SELECT cipher FROM vault WHERE op=?",(ref.operation,)).fetchone()
            _need(row is not None,"image_source_missing_payload")
            plain=self.cipher.decrypt(row[0])
            _need(_sha(plain)==ref.payload_sha256,"image_source_payload_mismatch")
            obj=json.loads(plain)
            meta=asdict(ref);meta.pop("payload_sha256")
            _need(type(obj) is dict and set(obj)=={"source","image","user","assistant"} and obj["source"]==meta,
                  "image_source_payload_mismatch")
            jpeg=b64decode(obj["image"],validate=True)
            _need(_sha(jpeg)==ref.image_sha256 and jpeg_frame(jpeg)==(ref.width,ref.height),
                  "image_source_payload_mismatch")
            web_voice.prepare(obj["assistant"])
            return ImageView(ref,jpeg,_text(obj["user"],2000,"prompt",multiline=True),obj["assistant"])

    def withdraw(self,event_id,ref):
        _need(type(ref) is ImageRef,"image_source_invalid_ref")
        id_=_uuid(event_id)
        with self._tx(write=True) as (db,m):
            refs,dead=self._known(db)
            k=(ref.origin,ref.operation)
            _need(refs.get(k)==ref,"image_source_withdrawn_or_unknown")
            existing=db.execute("SELECT doc FROM events WHERE origin=? AND id=?",(self.node,id_)).fetchone()
            if existing:
                e=json.loads(existing[0])
                _need(e["kind"]=="withdraw" and _ref(e["ref"])==ref,"image_source_conflicting_event")
                return False
            if k in dead:
                return False
            self._put(db,m,"withdraw",id_,ref)
            if ref.origin==self.node:
                db.execute("DELETE FROM vault WHERE op=?",(ref.operation,))
            return True

    def offer(self,after):
        with self._tx() as (db,m):
            _need(type(after) is int and 0<=after<=m[3],"image_source_cursor")
            rows=db.execute("SELECT doc FROM events WHERE origin=? AND seq>? ORDER BY seq LIMIT ?",
                            (self.node,after,CAP))
            return {"protocol":PROTOCOL,"pair":self.pair,"node":self.node,"head":m[3],"received":m[4],
                    "events":[json.loads(r[0]) for r in rows]}

    def accept(self,obj,*,authenticated_peer):
        _need(type(obj) is dict and set(obj)=={"protocol","pair","node","head","received","events"}
              and obj["protocol"]==PROTOCOL and obj["pair"]==self.pair and obj["node"]==authenticated_peer==self.peer
              and all(type(obj[x]) is int and 0<=obj[x]<=MAX_EVENTS for x in ("head","received"))
              and type(obj["events"]) is list and len(obj["events"])<=CAP,"image_source_peer_denied")
        with self._tx(write=True) as (db,m):
            _need(max(m[4],m[5])<=obj["head"]<=self._peer_head(db) and m[6]<=obj["received"]<=m[3],"image_source_peer_rollback")
            refs,dead=self._known(db)
            received=m[4]
            prev=None
            for e in obj["events"]:
                now=_event(e,self.peer)
                seq=e["seq"]
                _need(seq<=obj["head"] and (prev is None or seq==prev+1),"image_source_peer_sequence")
                prev=seq
                proof=db.execute("SELECT digest FROM witness.event_hashes WHERE node=? AND seq=?",(self.peer,seq)).fetchone()
                _need(proof==(_sha(_json(e)),),"image_source_event_witness_mismatch")
                existing=db.execute("SELECT doc FROM events WHERE origin=? AND seq=?",(self.peer,seq)).fetchone()
                if seq<=received:
                    _need(existing is not None and existing[0]==_json(e),"image_source_peer_conflict")
                    continue
                _need(seq==received+1,"image_source_peer_sequence")
                k=(now.origin,now.operation)
                _need(refs.get(k,now)==now,"image_source_conflicting_ref")
                # Only two nodes exist, and a withdrawal is issued only after
                # the original publication is known. Reject fabricated references;
                # an existing withdrawal persists over replay of its source event.
                if e["kind"]=="withdraw":
                    _need(refs.get(k)==now,"image_source_unknown_withdrawal")
                refs[k]=now
                _need(sum(r.origin==now.origin for r in refs.values())<=MAX_PUBLISH,"image_source_peer_capacity")
                if e["kind"]=="withdraw":
                    dead.add(k)
                    if now.origin==self.node:
                        db.execute("DELETE FROM vault WHERE op=?",(now.operation,))
                db.execute("INSERT INTO events VALUES(?,?,?,?)",(self.peer,seq,e["id"],_json(e)))
                received=seq
            if (received,obj["head"],obj["received"])!=m[4:7]:
                db.execute("UPDATE meta SET received=?,remote_head=?,remote_ack=?",(received,obj["head"],obj["received"]))
            return {"head":m[3],"received":received,"peer_head":obj["head"],"peer_ack":obj["received"]}

    def peer_ack(self):
        with self._tx() as (_,m):
            return m[6]


class ImageSourceLink:
    """Fixed private mTLS metadata exchange; no media body route."""
    def __init__(self,store):
        _need(type(store) is ImageSourceStore,"image_source_fixture_only")
        self.store=store
        self._lock=RLock()

    def exchange(self,obj):
        with self._lock:
            _need(self.store.node=="cloud","image_source_peer_denied")
            self.store.accept(obj,authenticated_peer="pc")
            return self.store.offer(obj["received"])

    def listener(self,*,port,config):
        _need(self.store.node=="cloud" and type(config) is dict
              and set(config)=={"ca","cert","key","peer_sha256"},"image_source_peer_denied")
        link=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def _reply(self,status,obj):
                data=wire.dumps(obj)
                self.close_connection=True
                self.send_response(status)
                self.send_header("Content-Type","application/json")
                self.send_header("Content-Length",str(len(data)))
                self.send_header("Cache-Control","no-store")
                self.send_header("Connection","close")
                self.end_headers()
                if self.command!="HEAD":self.wfile.write(data)
            def _reject(self,status):
                sizes=self.headers.get_all("Content-Length",[])
                if len(sizes)==1 and sizes[0].isdigit() and len(sizes[0])<=4 and int(sizes[0])<=4096 and not self.headers.get_all("Transfer-Encoding"):
                    self.rfile.read(int(sizes[0]))
                self._reply(status,{"error":"image_source_peer_denied"})
            def do_GET(self):self._reject(404)
            do_HEAD=do_PUT=do_DELETE=do_PATCH=do_OPTIONS=do_GET
            def do_POST(self):
                if self.path!=ROUTE:return self._reject(404)
                if self.headers.get_all("Host",[])!=[f"{HOST}:{self.server.server_port}"] or any(
                        self.headers.get_all(h) for h in ("Origin","Cookie","Authorization","Referer",
                            "Forwarded","X-Forwarded-For","X-Forwarded-Host","X-Forwarded-Proto","X-CSRF-Token")):
                    return self._reject(403)
                try:answer=link.exchange(_body(self.headers,self.rfile))
                except (ValueError,TypeError,OSError,sqlite3.Error,wire.TransportError):
                    return self._reply(409,{"error":"image_source_peer_denied"})
                self._reply(200,answer)
        return tls.make_server(Handler,host=HOST,port=port,**config)

    def sync_once(self,*,port,config):
        _need(self.store.node=="pc" and type(config) is dict
              and set(config)=={"ca","cert","key","peer_sha256"},"image_source_peer_denied")
        with self._lock:
            obj=self.store.offer(self.store.peer_ack())
            with tls.connect(host=HOST,port=port,timeout=3,**config) as conn:
                conn.request("POST",ROUTE,body=wire.dumps(obj),
                             headers={"Content-Type":"application/json","Connection":"close"})
                with conn.getresponse() as res:
                    _need(res.status==200,"image_source_peer_denied")
                    answer=_body(res.headers,res)
            return self.store.accept(answer,authenticated_peer="cloud")


@dataclass(frozen=True,repr=False)
class ImageAccess:
    owner:str
    session:str
    channel:str
    guard:object
    permission_stamp:object
    confirmed:object
    mode:str="normal"
    route:str="pc_local"


@dataclass(frozen=True,repr=False)
class ImageReview:
    ticket:str
    operation:str
    image_sha256:str
    width:int
    height:int
    exact_prompt:str=field(repr=False)


class FixtureImageModel:
    """A labelled synthetic answer, not actual visual interpretation."""
    def generate(self,jpeg,prompt,cancel):
        jpeg_frame(jpeg)
        _need(not cancel.is_set(),"image_source_cancelled")
        return "合成画像ですね。｜这是一张合成图。"


class ImageSourceController:
    """Trusted host only. Private current perception remains in #246 RAM lane.

    Every image/answer read is owner-authorized and exact-source verified;
    never an unconstrained ordinary text result. Stage/confirm once, no
    filenames, capture streams, or default permission. The owner-facing
    approval must explicitly include keeping the source-bound image turn.
    """
    def __init__(self,store,*,owner,model,enabled=False,synthetic_fixture=False,clock=monotonic):
        _need(synthetic_fixture is True and type(store) is ImageSourceStore and type(model) is FixtureImageModel
              and type(owner) is str and 0<len(owner)<=128 and type(enabled) is bool and callable(clock),
              "image_source_fixture_only")
        self.store,self.owner,self.model,self.enabled,self.clock=store,owner,model,enabled,clock
        self._gate=RLock();self._slot=Lock();self._epoch=0;self._pending=None;self._active=None

    def invalidate(self,*,disable=False):
        with self._gate:
            self._epoch+=1;self._pending=None
            if disable:self.enabled=False
            if self._active:self._active.set()

    @contextmanager
    def _authorized(self,access,*,stamp=None,event=None,read=False):
        _need(type(access) is ImageAccess and access.owner==self.owner
              and type(access.session) is str and 0<len(access.session)<=128
              and access.mode=="normal" and access.channel in ("pc","web") and access.route=="pc_local"
              and all(callable(f) for f in (access.guard,access.permission_stamp,access.confirmed)),
              "image_source_ordinary_local_only")
        with access.guard(),self._gate:
            epoch=access.permission_stamp(access.owner)
            current=(self._epoch,access.session,access.channel,epoch)
            _need(self.enabled and (event is None or not event.is_set())
                  and (type(epoch) is str and 0<len(epoch)<=128 or type(epoch) is int and epoch>=0)
                  and (stamp is None or stamp==current),"image_source_not_authorized")
            yield current

    def prepare(self,access,*,operation,image,prompt,consent):
        _need(consent==CONSENT,"image_source_explicit_retention_required")
        op=_uuid(operation)
        w,h=jpeg_frame(image);words=_text(prompt,2000,"prompt",multiline=True)
        with self._authorized(access) as stamp:
            _need(not self._slot.locked(),"image_source_busy")
            _need(not any(m["ref"].origin==self.store.node and m["ref"].operation==op
                          for m in self.store.metadata()),"image_source_operation_used")
            r=ImageReview(uuid4().hex,op,_sha(image),w,h,words)
            self._pending=(r,image,stamp,self.store.revision(),self.clock()+30)
            return r

    def execute(self,access,review,*,cancel=None):
        _need(type(review) is ImageReview and self._slot.acquire(False),"image_source_busy_or_review_invalid")
        event=cancel if cancel is not None else Event()
        try:
            with self._authorized(access,event=event) as stamp:
                pending=self._pending
                self._pending=None
                _need(pending is not None and pending[0] is review and pending[2]==stamp,"image_source_review_required")
                _,jpeg,_,rev,expires=pending
                self._active=event
                _need(self.clock()<expires and access.confirmed(review) is True and self.store.revision()==rev,
                      "image_source_review_required")
            answer=self.model.generate(jpeg,review.exact_prompt,event)
            with self._authorized(access,stamp=stamp,event=event):
                _need(self.clock()<expires and access.confirmed(review) is True and self.store.revision()==rev,
                      "image_source_review_required")
                return self.store.commit_confirmed(operation=review.operation,image=jpeg,prompt=review.exact_prompt,
                            answer=answer,channel=access.channel,recorded_ms=int(time()*1000),revision=rev)
        finally:
            with self._gate:self._active=None
            self._slot.release()

    def view(self,access,ref):
        with self._authorized(access):
            return self.store.read_local(ref)

    def metadata(self,access):
        with self._authorized(access):
            return self.store.metadata()

    def withdraw(self,access,event_id,ref):
        # An authenticated ordinary owner may revoke even with generation OFF.
        _need(type(access) is ImageAccess and access.owner==self.owner and access.mode=="normal"
              and access.channel in ("web","pc") and callable(access.guard) and callable(access.permission_stamp),
              "image_source_ordinary_local_only")
        with access.guard(),self._gate:
            epoch=access.permission_stamp(access.owner)
            _need(type(epoch) is str and 0<len(epoch)<=128 or type(epoch) is int and epoch>=0,
                  "image_source_not_authorized")
            self.invalidate()
            return self.store.withdraw(event_id,ref)

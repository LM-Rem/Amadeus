"""Private, staged QQ sticker administration. No sending, live publication or credential edits."""
from base64 import b64decode, b64encode
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import sqlite3

from .qq_catalog_admin import (CatalogError, _dir, _id, _label, _load, _lock, _optional_stat,
                               _png, credentials_lock)
from .qq_media import StickerCatalog, _clean_jpeg, MAX_MEDIA
from .qq_runtime import read_config
from .web_live_context import VALID_FACES

_APP=0x414D5331


def _error(code):
    raise CatalogError(code)


def _canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":"))


def _parse_image(mime,data):
    if mime not in ("image/png","image/jpeg") or type(data) is not str or not 0<len(data)<=4*((MAX_MEDIA+2)//3):
        _error("invalid_sticker_upload")
    try:
        raw=b64decode(data,validate=True)
        if len(raw)>MAX_MEDIA:
            _error("invalid_sticker_upload")
        image=_png(raw) if mime=="image/png" else _clean_jpeg(raw)
        if len(image)>MAX_MEDIA:
            _error("sticker_too_large")
        return image
    except ImportError:
        _error("needs_installed_pillow_or_static_8bit_rgb_png")
    except (ValueError,OSError,TypeError):
        _error("invalid_sticker_upload")


class StickerAdmin:
    """Draft metadata and sanitized uploads only. Active QQ config is always read-only."""
    def __init__(self,state_dir,credentials_dir):
        self.state=_dir(state_dir)
        self.creds=_dir(credentials_dir)
        if self.state==self.creds or self.state in self.creds.parents or self.creds in self.state.parents:
            _error("state_and_credentials_must_be_separate")
        self.path=self.state/"admin-sticker-draft.sqlite3"

    def _active(self):
        manifest=_load(self.state/"stickers.json",16384,optional=True)
        labels=_load(self.state/"sticker-labels.json",32768,optional=True)
        cfg=read_config(self.creds/"qq-config.json")
        catalog=StickerCatalog(self.state/"qq-stickers",manifest)
        if type(labels) is not dict or len(labels)>64:
            _error("invalid_catalog_labels")
        for k,v in labels.items():
            if _id(k)!=k or _label(v)!=v:_error("invalid_catalog_labels")
        mapping=cfg["sticker_map"]
        digest=sha256(_canonical([manifest,labels,mapping]).encode("utf-8")).hexdigest()
        rows={k:{"label":labels.get(k,""),"faces":sorted(f for f,v in mapping.items() if v==k),
                 "source":"active"} for k in sorted(catalog.ids)}
        return digest,rows,catalog

    def _open(self,create=False):
        st=_optional_stat(self.path)
        if st is None:
            if not create:return None
            os.close(os.open(self.path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600))
            with closing(sqlite3.connect(self.path.as_uri()+"?mode=rw",uri=True)) as db,db:
                db.execute("PRAGMA application_id="+str(_APP))
                db.execute("PRAGMA user_version=1")
                db.execute("CREATE TABLE draft(k INTEGER PRIMARY KEY CHECK(k=1),base TEXT NOT NULL,rev INTEGER NOT NULL,rows TEXT NOT NULL)")
                db.execute("CREATE TABLE image(id TEXT PRIMARY KEY,pixels BLOB NOT NULL) WITHOUT ROWID")
        elif os.name=="posix" and st.st_mode&0o077:
            _error("unsafe_sticker_draft")
        db=sqlite3.connect(self.path.as_uri()+"?mode=rw",uri=True)
        try:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA synchronous=FULL")
            if db.execute("PRAGMA application_id").fetchone()!=(_APP,) or db.execute("PRAGMA user_version").fetchone()!=(1,):
                _error("unsafe_sticker_draft")
            return db
        except BaseException:
            db.close();raise

    @staticmethod
    def _current(db,base,active):
        record=db.execute("SELECT base,rev,rows FROM draft WHERE k=1").fetchone() if db is not None else None
        if not record:return "a:"+base,active,False,False,0
        oldbase,rev,enc=record
        rows=json.loads(enc)
        if type(rows) is not dict or len(rows)>32 or type(rev) is not int or rev<1:
            _error("unsafe_sticker_draft")
        for k,v in rows.items():
            _id(k)
            if type(v) is not dict or set(v)!={"label","faces","source"} or _label(v["label"])!=v["label"] or v["source"] not in ("active","draft") or type(v["faces"]) is not list or any(f not in VALID_FACES for f in v["faces"]):
                _error("unsafe_sticker_draft")
        return f"d:{oldbase}:{rev}",rows,True,oldbase!=base,rev

    @staticmethod
    def _list(revision,rows,pending,stale,active):
        public=lambda r:[{"id":k,"label":v["label"],"faces":v["faces"],"source":v["source"]} for k,v in sorted(r.items())]
        return {"revision":revision,"stickers":public(rows),"active":public(active),"pending":pending,
                "stale":stale,"conflict":stale,"faces":list(VALID_FACES),"publishAvailable":False}

    def handle(self,data):
        if type(data) is not dict or type(data.get("action")) is not str:
            _error("invalid_sticker_action")
        action=data["action"]
        allowed={"list":{"action"},"preview":{"action","id","view"},"add":{"action","revision","id","mime","data","label"},
                 "describe":{"action","revision","id","label"},"map":{"action","revision","id","face"},
                 "unmap":{"action","revision","face"},"discard":{"action","revision","confirm"},"remove":{"action","revision","id","confirm"}}
        if action=="preview" and set(data)=={"action","id"}:data={**data,"view":"draft"}
        if action not in allowed or set(data)!=allowed[action]:_error("invalid_sticker_action")
        # Decode before taking shared catalog lock; never use uploaded filenames or paths.
        pixels=_parse_image(data["mime"],data["data"]) if action=="add" else None
        with credentials_lock(self.creds),_lock(self.state,".qq-catalog.lock"):
            base,active,catalog=self._active()
            db=self._open(create=action not in ("list","preview"))
            try:
                if db is not None:db.execute("BEGIN IMMEDIATE")
                revision,rows,pending,stale,rev=self._current(db,base,active)
                if action=="list":return self._list(revision,rows,pending,stale,active)
                if action=="discard":
                    if not pending or data["revision"]!=revision or data["confirm"]!="discard":
                        _error("confirm_sticker_discard")
                    db.execute("DELETE FROM image")
                    db.execute("DELETE FROM draft")
                    db.commit()
                    return self._list("a:"+base,active,False,False,active)
                if action=="unmap":
                    hits=[k for k,v in rows.items() if data["face"] in v["faces"]]
                    if len(hits)!=1:_error("unknown_face_mapping")
                    sid=hits[0]
                else:sid=_id(data["id"])
                if action=="preview":
                    if data["view"] not in ("active","draft"):_error("invalid_sticker_view")
                    if data["view"]=="active":
                        if sid not in active:_error("unknown_sticker_id")
                        return {"mime":"image/png","data":b64encode(catalog.get(sid).data).decode("ascii")}
                    if stale:_error("sticker_draft_conflict")
                    if sid not in rows:_error("unknown_sticker_id")
                    if rows[sid]["source"]=="draft":
                        image=db.execute("SELECT pixels FROM image WHERE id=?",(sid,)).fetchone()
                        if not image:_error("unsafe_sticker_draft")
                        raw=_png(image[0])
                    else:raw=catalog.get(sid).data
                    return {"mime":"image/png","data":b64encode(raw).decode("ascii")}
                if stale or data["revision"]!=revision:_error("sticker_draft_conflict")
                rows={k:{**v,"faces":list(v["faces"])} for k,v in rows.items()}
                if action=="add":
                    if sid in rows or len(rows)>=32:_error("duplicate_id_or_catalog_full")
                    rows[sid]={"label":_label(data["label"]),"faces":[],"source":"draft"}
                    db.execute("INSERT INTO image VALUES(?,?)",(sid,pixels))
                elif sid not in rows:_error("unknown_sticker_id")
                elif action=="describe":rows[sid]["label"]=_label(data["label"])
                elif action in ("map","unmap"):
                    face=data["face"]
                    if face not in VALID_FACES:_error("invalid_face_mapping")
                    if action=="unmap":
                        if face not in rows[sid]["faces"]:_error("unknown_face_mapping")
                        rows[sid]["faces"].remove(face)
                    else:
                        for record in rows.values():
                            if face in record["faces"]:record["faces"].remove(face)
                        rows[sid]["faces"].append(face)
                        rows[sid]["faces"].sort()
                        if sum(len(v["faces"]) for v in rows.values())>10:_error("invalid_face_or_mapping_full")
                elif action=="remove":
                    if data["confirm"]!=sid:_error("confirm_sticker_removal")
                    del rows[sid]
                    db.execute("DELETE FROM image WHERE id=?",(sid,))
                next_rev=rev+1
                db.execute("INSERT INTO draft VALUES(1,?,?,?) ON CONFLICT(k) DO UPDATE SET rev=excluded.rev, rows=excluded.rows",
                           (base,next_rev,_canonical(rows)))
                db.commit()
                return self._list(f"d:{base}:{next_rev}",rows,True,False,active)
            finally:
                if db is not None:db.close()

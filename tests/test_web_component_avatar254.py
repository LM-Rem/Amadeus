"""Trusted role lease, pinned package and no stale browser-cache startup; synthetic only."""
from contextlib import nullcontext
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import re,json
from amadeus.web_amf2_runtime import LocalAccess
from amadeus.web_component_avatar import ComponentAvatar,FIXTURE,CONSENT,patch_live_js,_validate_pinned,_pins
from amadeus.web_daily_live import _live_ui_root
from amadeus.web_component_speech import patch_live_js as speech_ui

OWNER="a"*43
OTHER="b"*43


class Role(TestCase):
    def setUp(self):
        self.root=Path(self.enterContext(TemporaryDirectory())).resolve()
        self.path=self.root/"fixture.av86";self.path.write_bytes(FIXTURE);self.now=0
        self.digest=sha256(FIXTURE).hexdigest()
        self.role=ComponentAvatar(self.path,self.digest,fixture=True,clock=lambda:self.now)
        self.access=LocalAccess("pc",nullcontext)
        self.private=LocalAccess("pc",nullcontext,mode="private")
    def test_explicit_ordinary_session_permission_and_rotated_token(self):
        with self.assertRaises(ValueError):self.role.pack(OWNER,"z"*32,self.access)
        with self.assertRaises(ValueError):self.role.stage(OWNER,self.access)
        with self.assertRaises(ValueError):self.role.authorize(OWNER,self.private,CONSENT)
        with self.assertRaises(ValueError):self.role.authorize(OWNER,self.access,"none")
        grant=self.role.authorize(OWNER,self.access,CONSENT)
        raw,tag=self.role.pack(OWNER,grant["lease"],self.access)
        self.assertEqual((raw,tag),(FIXTURE,grant["etag"]))
        self.assertTrue(self.role.check(OWNER,grant["lease"],self.access)["ok"])
        with self.assertRaises(ValueError):self.role.pack(OTHER,grant["lease"],self.access)
        newer=self.role.authorize(OWNER,self.access,CONSENT)
        self.role.revoke(OWNER,grant["lease"])
        self.assertEqual(self.role.pack(OWNER,newer["lease"],self.access)[0],FIXTURE)
        self.role.revoke(OWNER)
        with self.assertRaises(ValueError):self.role.stage(OWNER,self.access)
    def test_expiry_logout_and_file_tamper_refuse_even_with_same_length(self):
        g=self.role.authorize(OWNER,self.access,CONSENT)
        self.now=11
        with self.assertRaises(ValueError):self.role.check(OWNER,g["lease"],self.access)
        g=self.role.authorize(OWNER,self.access,CONSENT)
        self.role.sweep([])
        with self.assertRaises(ValueError):self.role.pack(OWNER,g["lease"],self.access)
        g=self.role.authorize(OWNER,self.access,CONSENT)
        self.path.write_bytes(FIXTURE[:-1]+b"x")
        with self.assertRaises(ValueError):self.role.pack(OWNER,g["lease"],self.access)
        self.assertFalse(self.role._grants)
        self.path.write_bytes(FIXTURE)
        with self.assertRaises(ValueError):self.role.check(OWNER,g["lease"],self.access)
    def test_fixture_stage_hash_sandbox_and_real_parser_no_fixture_bypass(self):
        g=self.role.authorize(OWNER,self.access,CONSENT)
        page,policy=self.role.stage(OWNER,self.access)
        self.assertIn(b"Empty synthetic stage",page)
        code=re.search(b"<script>(.*?)</script>",page,re.S)[1]
        from base64 import b64encode
        self.assertIn("sha256-"+b64encode(sha256(code).digest()).decode(),policy)
        self.assertIn("connect-src 'none'",policy);self.assertIn("sandbox allow-scripts",policy)
        self.assertNotIn("allow-same-origin",policy);self.assertNotIn(b"fetch(",code)
        actual=ComponentAvatar(self.path,self.digest,fixture=False)
        with self.assertRaises(ValueError):actual.authorize(OWNER,self.access,CONSENT)
    def test_pinned_pack_exact_format_and_all_member_digests(self):
        pins=_pins();self.assertEqual((len(pins["model"]),len(pins["runtime"])),(30,3))
        doc={};a=bytearray(b"AMR86V1!"+bytes((33,0,0,0)))
        for group in ("model","runtime"):
            doc[group]={}
            for i in range(len(pins[group])):
                part=("fixture:"+group+str(i)).encode();name=f"{i:02}.bin"
                doc[group][name]=sha256(part).hexdigest();a+=len(part).to_bytes(4,"little")+part
        with patch("amadeus.web_component_avatar._pins",return_value=doc):
            _validate_pinned(bytes(a))
            for broken in (bytes(a)+b"x", bytes(a[:-1])+b"x",b"wrong"+bytes(a[5:])):
                with self.assertRaises(ValueError):_validate_pinned(broken)
    def test_browser_patch_removes_unverified_cache_autostart_and_keeps_voice_protocol(self):
        original=(_live_ui_root()/"live.js").read_bytes()
        secured=patch_live_js(speech_ui(original)).decode()
        start=secured.index("async function tryAutoLoadServerAvatar() {");end=secured.index("function closeStageFrame()",start)
        work=secured[start:end]
        self.assertNotIn("readAvatarCache(",work);self.assertNotIn("writeAvatarCache(",work)
        self.assertIn("X-Amadeus-Avatar-Lease",work);self.assertIn("crypto.subtle.digest",work)
        self.assertIn("/api/current76/stop",secured);self.assertIn("/api/live/avatar/check",secured)
        entry=secured[secured.index("function enterStage("):secured.index("// ---------- Event Wiring")]
        self.assertNotIn("tryAutoLoadServerAvatar()",entry);self.assertIn("clearAvatarCache()",entry)
        self.assertIn("if (document.hidden) { closeStageFrame()",secured)


class DailyRole(TestCase):
    @classmethod
    def setUpClass(cls):
        from amadeus.web_live_preview import _make_ca_and_leaf
        d=cls.enterClassContext(TemporaryDirectory());cls.ca,cls.cert,cls.key=_make_ca_and_leaf(d)
    def setUp(self):
        from amadeus.web_component_daily import preview
        self.root=Path(self.enterContext(TemporaryDirectory())).resolve()
        p=self.root/"fixture.av86";p.write_bytes(FIXTURE)
        self.avatar=ComponentAvatar(p,sha256(FIXTURE).hexdigest(),fixture=True)
        self.s=self.enterContext(preview("synthetic-only-role-254",self.cert,self.key,avatar_backend=self.avatar))
    def browser(self,login=True):
        from research.clients.web_amf2_runtime213 import Browser
        b=Browser(self.s,self.ca)
        if login:self.assertEqual(b.post("login",{"password":"synthetic-only-role-254","device_name":"empty-role-test"})[0],200)
        return b
    def request(self,b,path,headers=None):
        from contextlib import closing
        from http.client import HTTPSConnection
        h=dict(b.headers)
        if headers:h.update(headers)
        with closing(HTTPSConnection("127.0.0.1",self.s.server_port,context=b.ssl,timeout=7)) as conn:
            conn.request("GET",path,headers=h);r=conn.getresponse();body=r.read()
            return r.status,dict(r.getheaders()),body
    def post(self,b,path,data):
        status,out=b.post(path,data);self.assertEqual(status,200,out);return out
    def test_same_ordinary_session_real_https_pack_stage_then_private_logout(self):
        b=self.browser(False);self.assertEqual(self.request(b,"/api/live-avatar-pack")[0],401)
        b=self.browser();other=self.browser()
        code,h,_=self.request(b,"/");self.assertEqual(code,200)
        self.assertIn("frame-src 'self'",h["Content-Security-Policy"])
        self.assertNotIn("unsafe-eval",h["Content-Security-Policy"])
        self.assertEqual(self.request(b,"/live-stage-frame")[0],409)
        self.assertEqual(self.request(b,"/api/live-avatar-pack")[0],409)
        self.assertEqual(b.post("live/avatar/authorize",{"consent":"not-approved"})[0],409)
        grant=self.post(b,"live/avatar/authorize",{"consent":CONSENT})
        head={"X-Amadeus-Avatar-Lease":grant["lease"]}
        code,h,raw=self.request(b,"/api/live-avatar-pack",head);self.assertEqual((code,raw),(200,FIXTURE))
        self.assertEqual(h["ETag"],grant["etag"]);self.assertEqual(h["Cache-Control"],"no-store")
        code,h,body=self.request(b,"/live-stage-frame")
        self.assertEqual(code,200);self.assertIn(b"Empty synthetic stage",body)
        self.assertEqual(h["X-Frame-Options"],"SAMEORIGIN");self.assertIn("sandbox allow-scripts",h["Content-Security-Policy"])
        self.assertEqual(self.request(other,"/api/live-avatar-pack",head)[0],409)
        self.assertEqual(self.request(b,"/api/live-avatar-pack?path=other.av86",head)[0],404)
        self.assertEqual(self.request(b,"/api/live-avatar-pack",{**head,"X-Forwarded-For":"127.0.0.1"})[0],404)
        self.post(b,"live/private/mode",{"enabled":True})
        self.assertEqual(self.request(b,"/api/live-avatar-pack",head)[0],409)
        self.assertEqual(b.post("live/avatar/authorize",{"consent":CONSENT})[0],409)
        self.post(b,"live/private/mode",{"enabled":False})
        g=self.post(b,"live/avatar/authorize",{"consent":CONSENT})
        self.post(b,"logout",{})
        self.assertEqual(self.request(b,"/api/live-avatar-pack",{"X-Amadeus-Avatar-Lease":g["lease"]})[0],401)
        self.assertFalse(self.avatar._grants)
    def test_withdrawn_answer_pose_revoked_separately_and_replaced_pack_denied(self):
        from uuid import uuid4
        b=self.browser();g=self.post(b,"live/avatar/authorize",{"consent":CONSENT});lease=g["lease"]
        key=str(uuid4());self.post(b,"agenda",{"op_id":key,"title":"角色表情测试日程","date":"2027-08-01"})
        turn=self.post(b,"current76/new",{"op_id":str(uuid4()),"text":"回忆：角色表情测试日程","confirm_current_text":True})["turn"]
        self.assertTrue(self.post(b,"live/avatar/check",{"lease":lease,"turn":turn})["pose_current"])
        self.post(b,"delete",{"id":key,"op_id":str(uuid4())})
        self.assertFalse(self.post(b,"live/avatar/check",{"lease":lease,"turn":turn})["pose_current"])
        self.avatar.path.write_bytes(FIXTURE[:-1]+b"x")
        self.assertEqual(b.post("live/avatar/check",{"lease":lease,"turn":None})[0],409)
        self.avatar.path.write_bytes(FIXTURE)
        self.assertEqual(self.request(b,"/api/live-avatar-pack",{"X-Amadeus-Avatar-Lease":lease})[0],409)
        self.assertFalse(self.avatar._grants)
    def test_real_served_parent_js_no_cache_autostart(self):
        b=self.browser();code,_,raw=self.request(b,"/live.js");self.assertEqual(code,200)
        text=raw.decode();start=text.index("async function tryAutoLoadServerAvatar() {");end=text.index("function closeStageFrame()",start)
        self.assertNotIn("readAvatarCache(",text[start:end]);self.assertNotIn("writeAvatarCache(",text[start:end])
        self.assertIn("/api/live/avatar/check",text);self.assertIn("roleEpoch",text)

    def test_persistent_synthetic_host_accepts_only_empty_fixture_role(self):
        from uuid import uuid4
        import os
        from amadeus.web_component_persistent_host import NodeSpec,persistent_host,FORMAT,MARKER
        from amadeus.web_memory_component_store import ComponentStore
        from amadeus.web_memory_component_index import ComponentMemoryIndex
        from amadeus.web_component_external_witness import ComponentExternalWitness
        from research.clients.web_amf2_runtime213 import Browser
        root=self.root/"persistent";root.mkdir(mode=0o700)
        state,floor_dir,peer,peer_floor,third=(root/n for n in ("state","floor","peer","peer-floor","third"))
        for p in (state,floor_dir,peer,peer_floor,third):p.mkdir(mode=0o700)
        (state/"admin").mkdir(mode=0o700)
        pair=str(uuid4());floor=floor_dir/"native.floor";witness=third/"paired.witness"
        a=ComponentStore.initialize(state/"native.db",floor,pair=pair,node="pc")
        b=ComponentStore.initialize(peer/"native.db",peer_floor/"native.floor",pair=pair,node="cloud")
        try:
            idx=ComponentMemoryIndex.initialize(state/"search.db",a);idx.close()
            ComponentExternalWitness.initialize(witness,(a,b))
        finally:a.close();b.close()
        marker=state/MARKER;marker.write_text(json.dumps({"format":FORMAT,"pair":pair,"node":"pc","purpose":"synthetic-fixture"}),encoding="utf8")
        if os.name=="posix":
            for p in (state/"native.db",floor,state/"search.db",witness,marker,Path(self.key)):p.chmod(0o600)
        spec=NodeSpec(state,floor,witness,Path(self.cert),Path(self.key),pair,"pc")
        real=ComponentAvatar(self.avatar.path,self.avatar.digest)
        with self.assertRaisesRegex(ValueError,"explicit_component_avatar_required"):
            with persistent_host(spec,"synthetic-role-host-254",allow_start=True,synthetic_fixture=True,avatar_backend=real,mount_admin=False):pass
        avatar=ComponentAvatar(self.avatar.path,self.avatar.digest,fixture=True)
        with persistent_host(spec,"synthetic-role-host-254",allow_start=True,synthetic_fixture=True,avatar_backend=avatar,mount_admin=False) as s:
            browser=Browser(s,self.ca)
            self.assertEqual(browser.post("login",{"password":"synthetic-role-host-254","device_name":"synthetic"})[0],200)
            self.assertTrue(self.post(browser,"live/avatar/authorize",{"consent":CONSENT})["fixture"])
        self.assertFalse(avatar._grants)
        self.assertEqual(self.avatar.path.read_bytes(),FIXTURE)

"""Pure cross-platform plan validation. No real state/host or SSH."""
from unittest import TestCase
from pathlib import PurePosixPath,PureWindowsPath,Path
from tempfile import TemporaryDirectory
from hashlib import sha256
from uuid import uuid4
from copy import deepcopy
import json,subprocess,sys,os
from tools import component_deploy_plan305 as p
from amadeus import web_component_operator_host as o
from amadeus import web_component_legacy_fence283 as f
def digest(x):return sha256(x.encode()).hexdigest()
def fixture(node):
    pc=node=="pc";t=PureWindowsPath if pc else PurePosixPath
    h=t(r"C:\ProgramData\Amadeus-S5-Fake305" if pc else "/var/lib/amadeus-s5-fake305")
    ctrl=t(r"C:\Program Files\Amadeus-Control282" if pc else "/etc/amadeus-control282")
    slot=ctrl/"slots"/"fake" if pc else t("/opt/amadeus-s5/slots/fake")
    def tls(role):
        b=h/"tls"/role
        return {"ca":str(b/"ca.pem"),"cert":str(b/"certificate.pem"),"key":str(b/"private.key")}
    other="cloud" if pc else "pc"
    s=tls("admit-"+node+"-server");s["peer_sha256"]=digest("admit-"+node+"-client")
    c=tls("admit-"+other+"-client");c["peer_sha256"]=digest("admit-"+other+"-server")
    ni="native-pc-client" if pc else "native-cloud-server";nj="native-cloud-server" if pc else "native-pc-client"
    sy=tls(ni);sy.update(local_pin=digest(ni),peer_pin=digest(nj))
    roles={"browser-pc":("browser-pc",),"browser-cloud":("browser-cloud",),"native-sync":("native-cloud-server","native-pc-client"),
           "admit-pc":("admit-pc-server","admit-pc-client"),"admit-cloud":("admit-cloud-server","admit-cloud-client")}
    pins={k:{"ca_pin":digest(k+"-CA"),"leaf_pins":{r:digest(r) for r in rs}} for k,rs in roles.items()}
    b=tls("browser-"+node)
    return {"format":"amadeus-deploy-review-305-v1",
        "layout":{"format":"amadeus-deploy-layout-305-v1","node":node,"new_home":str(h),
                  "pc_user_home":r"C:\Users\synthetic" if pc else None,"legacy_units":[] if pc else sorted(f.UNITS),
                  **{k:str(uuid4()) for k in ("pair","epoch","freeze_decision")}},
        "cold_approval":str(uuid4()),"release":{"slot":str(slot),"archive":str(slot.parent/"fake.zip"),"sha256":digest("code"),"bootstrap_sha256":digest("boot")},
        "identity":{"root_public":str(ctrl/"root-public.json"),"root_pin":digest("root"),"device_identity":str(h/"identity"),
                    "openssl":str(t(r"C:\Tools\openssl.exe" if pc else "/usr/bin/openssl")),"openssl_sha256":digest("openssl")},
        "tls":{"node":node,"target":{"browser_cert":b["cert"],"browser_key":b["key"]},"browser_ca":b["ca"],"sync":sy,
               "setup":{"server_lane":s,"client_lane":c},"qq":{"lane" if pc else "peer_lane":s if pc else c},
               "pins":pins,"starts_service":False,"trust_installed":False},
        "review":{n:digest(n) for n in ("retirement_sha256","classification_sha256","selection_sha256")},
        "pc_model":"gemma4:12b-it-q4_K_M" if pc else None}
class Plan305(TestCase):
    def test_two_roles_exact_staging_and_disabled_features(self):
        for node in ("cloud","pc"):
            with self.subTest(node=node):
                source=fixture(node);l,markers,c,s,b,x=p.render(source)
                self.assertEqual(o.parse_config(c).obj,c)
                self.assertEqual(b["config_sha256"],p.hashobj(c));self.assertEqual(b["installation_sha256"],p.hashobj(s))
                self.assertEqual(c["target"]["browser_port"],p.PORTS[node+"_browser"])
                self.assertNotEqual(s["listen_port"],s["peer_port"])
                self.assertFalse(any(c["capabilities"]["memory"].values()));self.assertFalse(x["startup_granted"])
                self.assertEqual(set(markers),{"business"} if node=="pc" else {"business","qq"})
                self.assertTrue(all(json.loads(v)["epoch"]==l["epoch"] for v in markers.values()))
    def test_mismatch_alias_no_digest_never_renders(self):
        for node in ("cloud","pc"):
            d=fixture(node)
            for edit in (lambda d:d["review"].update(retirement_sha256="0"*64),
                         lambda d:d["tls"]["sync"].update(peer_pin=digest("incorrect")),
                         lambda d:d["release"].update(archive=d["release"]["slot"]+("\\x" if node=="pc" else "/x")),
                         lambda d:d["layout"].update(freeze_decision=d["layout"]["epoch"]),
                         lambda d:d["tls"].update(starts_service=True)):
                x=deepcopy(d);edit(x)
                with self.assertRaises(ValueError):p.render(x)
    def test_reviewed_caps_and_placeholder_examples(self):
        d=fixture("pc");cfg=p.render(d)[2]
        cfg["capabilities"]["memory"]["planner"]=True
        d["reviewed_capabilities"]=cfg["capabilities"]
        out=p.render(d);self.assertTrue(out[2]["capabilities"]["memory"]["planner"])
        self.assertFalse(out[-1]["startup_granted"])
        root=Path(__file__).resolve().parents[1]/"deploy"/"component305"
        for role in ("pc","cloud"):
            with self.assertRaises((ValueError,TypeError)):
                p.render(json.loads((root/(role+".review-input.example.json")).read_bytes()))
    def test_cli_writes_exact_new_staging_not_fixed_root(self):
        # Native Windows old temp roots can inherit broad ACLs; choose a
        # genuinely private temporary USERPROFILE child (same #300 path).
        with TemporaryDirectory(prefix="amadeus-plan-test305-",dir=Path.home().resolve() if os.name=="nt" else None) as t:
            base=Path(t).resolve()/"private";base.mkdir(mode=0o700);inp=base/"synthetic-input.json";inp.write_text(json.dumps(fixture("cloud")),encoding="utf8");os.chmod(inp,0o600)
            root=base/"amadeus-plan-305-test";args=[sys.executable,"-B","-X","utf8","-m","tools.component_deploy_plan305","render","--input",str(inp),"--out-new",str(root)]
            q=subprocess.run(args,capture_output=True,check=False);self.assertEqual(q.returncode,0,q.stdout+q.stderr)
            pin=json.loads((root/"trusted-install.reviewed.json").read_bytes());self.assertEqual(pin["config_sha256"],sha256((root/"operator.json").read_bytes()).hexdigest())
            self.assertEqual(pin["installation_sha256"],sha256((root/"installation.json").read_bytes()).hexdigest())
            before={x.name:x.read_bytes() for x in root.iterdir()}
            q=subprocess.run(args,capture_output=True,check=False);self.assertNotEqual(q.returncode,0)
            self.assertEqual(before,{x.name:x.read_bytes() for x in root.iterdir()})


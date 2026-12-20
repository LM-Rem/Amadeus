"""Exercise Linux lifecycle controller using a no-network synthetic worker, not P9."""
from hashlib import sha256
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from unittest import TestCase, skipUnless

SOURCE = Path(__file__).resolve().parents[1] / "deploy/p9-pilot/pilotctl.py"

INERT = """import json, pathlib, signal, sys, uuid
args=sys.argv[1:]
mode=args[0]
arg=lambda name:pathlib.Path(args[args.index(name)+1])
state=arg('--state')
def emit(**values):
    print(json.dumps({'production_ready':False,**values}),flush=True)
if mode=='init':
    state.mkdir()
    (state/'test-epoch').write_text(uuid.uuid4().hex)
    emit(initialized=True)
elif mode in ('preflight','serve'):
    if not arg('--config').exists() or not (state/'test-epoch').exists():
        emit(error='synthetic test requires config')
        raise SystemExit(3)
    if mode=='preflight':
        emit(preflight='passed')
    else:
        emit(ready='loopback-tls-pilot',host='127.0.0.1',port=49131,mode='p9-synthetic-tls-loopback')
        # Simulates the process handshake only. No TCP socket is opened.
        signal.pause()
elif mode=='backup':
    out=arg('--output')
    out.mkdir()
    (out/'test-epoch').write_bytes((state/'test-epoch').read_bytes())
    emit(backup={'events':0})
elif mode in ('verify-backup','rebuild'):
    old=arg('--backup')
    if (old/'test-epoch').read_bytes()!=(state/'test-epoch').read_bytes():
        emit(error='synthetic mismatched authority')
        raise SystemExit(3)
    if mode=='rebuild':
        out=arg('--output')
        out.mkdir()
        emit(rebuild={'inspection_only':True})
    else:
        emit(backup={'events':0})
"""


@skipUnless(sys.platform=="linux" and sys.version_info>=(3,13) and os.geteuid()!=0,
            "requires ordinary Linux Python 3.13+ for private FIFO supervisor")
class PilotOpsControlTest(TestCase):
    def test_fixture_lifecycle_cross_workspace_and_fail_closed(self):
        with TemporaryDirectory(prefix="ops-56-control-") as directory:
            base=Path(directory)
            package=base/"bundle"
            package.mkdir(mode=0o700)
            script=package/"pilotctl.py"
            helper_hash=sha256(INERT.encode()).hexdigest()
            # Only this disposable fixture replaces the known pilot SHA with a
            # no-network worker. The packaged application always pins #54.
            content=SOURCE.read_text(encoding="utf-8").replace(
                "ab4652671f3d4d738961b7753cfcc80b1c855ae07d9d293b110658ae8e91008a",helper_hash)
            script.write_text(content,encoding="utf-8")
            (package/"Amadeus-P9-Pilot.pyz").write_text(INERT,encoding="utf-8")
            (package/"README.md").write_text("synthetic supervisor fixture",encoding="utf-8")
            names=("pilotctl.py","Amadeus-P9-Pilot.pyz","README.md")
            manifest={"schema":1,"kind":"p9-pilot-ops-linux",
                      "files":{name:sha256((package/name).read_bytes()).hexdigest() for name in names}}
            (package/"manifest.json").write_text(json.dumps(manifest),encoding="ascii")

            def invoke(workspace,*args,expect=0):
                result=subprocess.run([sys.executable,"-I","-B",str(script),"--workspace",str(workspace),*args],
                                      cwd=base,text=True,capture_output=True,timeout=28)
                self.assertEqual(result.returncode,expect,(args,result.stdout,result.stderr))
                response=json.loads(result.stdout)
                self.assertIs(response["production_ready"],False)
                self.assertIs(response["ok"],expect==0)
                return response

            a,b=base/"fixture-a",base/"fixture-b"
            for workspace in (a,b):
                invoke(workspace,"init")
            try:
                invoke(a,"start",expect=3)  # missing config; no process retained
                self.assertFalse(invoke(a,"status")["running"])
                (a/"server"/"pilot.json").write_text("{}")
                (b/"server"/"pilot.json").write_text("{}")
                invoke(a,"preflight")
                self.assertTrue(invoke(a,"start")["running"])
                invoke(a,"start",expect=3)
                invoke(a,"backup","running",expect=3)
                self.assertFalse((a/"backups"/"running").exists())
                self.assertTrue(invoke(b,"start")["running"])
                self.assertFalse(invoke(a,"stop")["running"])
                self.assertTrue(invoke(b,"status")["running"],"separate actor remains up")
                self.assertEqual(invoke(a,"logs")["events"][-1],{"event":"stop"})
                invoke(b,"stop")
                invoke(a,"backup","current")
                invoke(a,"verify-backup","current")
                invoke(a,"rebuild","current","checked")
                shutil_copy = __import__("shutil").copytree
                shutil_copy(a/"backups"/"current",b/"backups"/"foreign")
                invoke(b,"rebuild","foreign","not-allowed",expect=3)
                self.assertFalse((b/"inspection"/"not-allowed").exists())
            finally:
                for workspace in (a,b):
                    invoke(workspace,"stop")


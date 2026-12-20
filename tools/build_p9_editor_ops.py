"""Generate only the fixed #64 editor Linux Ops package from audited #56 code."""
import argparse
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import re
import stat
from tempfile import TemporaryDirectory
from zipfile import ZIP_STORED, ZipFile, ZipInfo

if __package__:
    from .build_p9_editor_bundle import _directory, _read
else:
    from build_p9_editor_bundle import _directory, _read

ROOT = Path(__file__).resolve().parents[1]
FILENAME = "Amadeus-P9-Editor-Linux-Ops.zip"
EDITOR = "Amadeus-P9-Editor.pyz"
EDITOR_SHA256 = "e2bfee50ab1116bb13c9599240a60742dca41064a1ea1da93b696366d0b177b3"
CONTROLLER_SHA256 = "49fb40a4590dae45cde239f240d46b1870b27040edd5924b364cf59eb2ed3996"
KIND = "p9-editor-ops-linux"
SOURCES = {
    "pilotctl.py": "deploy/p9-pilot/pilotctl.py",
    EDITOR: "build/p9-editor-bundle/" + EDITOR,
    "README.md": "doc/P9-Linux改期运维.md",
}

CHECK = '    return bundle(root,"preflight","--config",root/"server"/"pilot.json","--state",root/"state")'
SERVE = '    args=bundle_args("serve","--config",root/"server"/"pilot.json","--state",root/"state")'
SCOPE_CONDITION = '                    or ready.get("mode")!=MODE or ready.get("production_ready") is not False'
EDITOR_CERT = '''def editor_material(root):
    path=root/"server"/"editor.pem"
    result=plain(path,stat.S_ISREG,own=True)
    if result.st_mode&0o022 or not 0<result.st_size<=64*1024:
        raise Refused("编辑证书必须是由本账号拥有、不可被其他账号改写的公证书文件。")
    return path


'''


def controller(source):
    if sha256(source).hexdigest()!=CONTROLLER_SHA256:
        raise ValueError("Reviewed #56 controller SHA-256 has changed")
    script = source.decode("utf-8").replace("\r\n","\n")
    substitutions = (
        ('BUNDLE = "Amadeus-P9-Pilot.pyz"', f'BUNDLE = "{EDITOR}"'),
        ('APPROVED = "ab4652671f3d4d738961b7753cfcc80b1c855ae07d9d293b110658ae8e91008a"', f'APPROVED = "{EDITOR_SHA256}"'),
        ('KIND = "p9-pilot-ops-linux"', f'KIND = "{KIND}"'),
        ('MARKER = ".p9-pilot-ops.json"', 'MARKER = ".p9-editor-ops.json"'),
        ('approved synthetic P9 pilot', 'approved synthetic P9 editor pilot'),
        ('#54', '#64'),
        ('def check(root):\n'+CHECK,
         EDITOR_CERT+'def check(root):\n'+CHECK[:-1]+',\n                  "--editor-cert",editor_material(root))'),
        (SERVE,SERVE[:-1]+',\n                     "--editor-cert",editor_material(root))'),
        (SCOPE_CONDITION,SCOPE_CONDITION+'\n                    or ready.get("scope")!="reschedule-appointment-v1"'),
        ('    removed = {"SSLKEYLOGFILE","PYTHONPATH","PYTHONHOME","PYTHONSTARTUP",',
         '    removed = {"SSLKEYLOGFILE","OPENSSL_CONF","OPENSSL_MODULES","SSL_CERT_FILE","SSL_CERT_DIR",\n'
         '               "PYTHONPATH","PYTHONHOME","PYTHONSTARTUP",'),
    )
    for before, after in substitutions:
        if script.count(before)!=1:
            raise ValueError("Reviewed supervisor anchor missing or ambiguous")
        script = script.replace(before,after,1)
    if any(legacy in script for legacy in ("Amadeus-P9-Pilot.pyz", "p9-pilot-ops-linux", ".p9-pilot-ops.json")):
        raise ValueError("Legacy pilot identity must not enter editor supervisor")
    result = script.encode("utf-8")
    compile(result,"pilotctl.py","exec")
    return result


def build(source, output, *, expected_bundle=EDITOR_SHA256):
    """Digest override is only for isolated builder tests, never CLI."""
    if not isinstance(expected_bundle,str) or not re.fullmatch(r"[a-f0-9]{64}",expected_bundle):
        raise ValueError("Invalid expected editor digest")
    source,output=_directory(source),_directory(output)
    target=output/FILENAME
    if os.path.lexists(target):
        raise FileExistsError(target)
    editor = _read(source/SOURCES[EDITOR])
    if sha256(editor).hexdigest()!=expected_bundle:
        raise ValueError("Reviewed #64 editor SHA-256 has changed")
    payload = {EDITOR: editor,
               "pilotctl.py": controller(_read(source/SOURCES["pilotctl.py"])),
               "README.md": _read(source/SOURCES["README.md"])}
    manifest = {"schema":1,"kind":KIND,"files":{name:sha256(data).hexdigest() for name,data in payload.items()}}
    payload["manifest.json"]=(json.dumps(manifest,sort_keys=True,separators=(",",":"))+"\n").encode("ascii")
    memory=BytesIO()
    with ZipFile(memory,"w",compression=ZIP_STORED) as archive:
        for entry,data in sorted(payload.items()):
            meta=ZipInfo(entry,(1980,1,1,0,0,0))
            meta.create_system=3
            meta.external_attr=(stat.S_IFREG|0o644)<<16
            archive.writestr(meta,data)
    with TemporaryDirectory(prefix=".editor-ops-",dir=output) as scratch:
        staged=Path(scratch)/FILENAME
        staged.write_bytes(memory.getvalue())
        os.link(staged,target)
    return target


def main(argv=None):
    argparse.ArgumentParser(description=__doc__).parse_args(argv)
    _directory(ROOT)
    base=ROOT/"build"
    folder=base/"p9-editor-ops"
    for directory in (base,folder):
        directory.mkdir(exist_ok=True)
        _directory(directory)
    print(build(ROOT,folder))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

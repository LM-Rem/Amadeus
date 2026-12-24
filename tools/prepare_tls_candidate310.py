"""Freeze a TLS preparation slot from the known #301 source release only.
No working-tree changes except the two explicitly reviewed source files enter the slot.
"""
from pathlib import Path
import hashlib,json
from tools import build_live_update301 as previous, build_live_update310 as current
ROOT=current.ROOT
BASE_SHA='975a7e01d94ea4c3190f48813ca8819a8b5a2e7f4a81c8a902ee36af17a7cded'
FILES={'tools/component_identity_workflow295.py':'3f7e660555d890a89348a991578fc0a2b1c3cb7afffd44e9a4c0df1e0b4035e2','tools/component_tls_workflow304.py':'b5446b1cf4938537babcf70bd7597e63cce08a6d4bfae33b0602cb6806050724'}
def main():
    root=ROOT/'build'/'product310'/'staged-source'
    root.parent.mkdir(parents=True,exist_ok=True)
    archive=ROOT/'build'/'product301'/BASE_SHA[:16]/previous.BUNDLE
    for name,expected in FILES.items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=expected: raise ValueError('reviewed_source_mismatch: '+name)
    if not root.exists():
        previous.verify(archive,BASE_SHA,extract=root)
        for name in FILES: (root/name).write_bytes((ROOT/name).read_bytes())
    for name,expected in FILES.items():
        if hashlib.sha256((root/name).read_bytes()).hexdigest()!=expected:raise ValueError('staged_source_mismatch: '+name)
    old=json.loads((ROOT/'deploy'/'product301'/'review301.json').read_text(encoding='utf8'))
    _,new=current.assemble(root)
    old_records={x['path']:x['sha256'] for x in old['manifest']['files']}
    new_records={x['path']:x['sha256'] for x in new['manifest']['files']}
    changed={n for n in set(old_records)|set(new_records) if old_records.get(n)!=new_records.get(n)}
    if changed!=set(FILES):raise ValueError('unplanned_staged_source_changes')
    review=current.DEFAULT_REVIEW
    current.freeze_review(root,review)
    sha=new['archive_sha256']
    f,d=current.build(root,review,ROOT/'build'/'product310'/sha[:16]/current.BUNDLE)
    print(json.dumps({'zip':str(f),'reviewedChanges':sorted(changed),**current.verify(f,d)}))
if __name__=='__main__':main()
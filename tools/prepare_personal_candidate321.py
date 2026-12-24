"""Prepare #321 from immutable #312 and independently reviewed exact source digests."""
import argparse
from pathlib import Path
import hashlib,json
from tools import build_live_update312 as previous, build_live_update321 as current
ROOT=current.ROOT
BASE_SHA='4a68a83b18e3d6938aca01d463473cfbba1231dcab3da0a8ee1fedcefada7631'

def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--review-additions',required=True,type=Path)
    p.add_argument('--staged-source',required=True,type=Path)
    p.add_argument('--review',default=current.DEFAULT_REVIEW,type=Path)
    args=p.parse_args(argv)
    files=json.loads(args.review_additions.read_text(encoding='utf-8'))
    replacements={'amadeus/web_component_operator_services.py','amadeus/web_component_operator_entry.py','tools/component_control_boot282.py'}
    if set(files)!=set(current.ADDITIONS)|replacements:raise ValueError('unplanned_review_member')
    for name,expected in files.items():
        if hashlib.sha256((ROOT/name).read_bytes()).hexdigest()!=expected:raise ValueError('reviewed_source_mismatch: '+name)
    root=args.staged_source.absolute();root.parent.mkdir(parents=True,exist_ok=True)
    archive=ROOT/'build'/'product312'/BASE_SHA[:16]/previous.BUNDLE
    if not root.exists():
        previous.verify(archive,BASE_SHA,extract=root)
        for name in files:
            with (root/name).open('wb' if name in replacements else 'xb') as f:f.write((ROOT/name).read_bytes())
    for name,expected in files.items():
        if hashlib.sha256((root/name).read_bytes()).hexdigest()!=expected:raise ValueError('staged_source_mismatch: '+name)
    old=json.loads((ROOT/'deploy'/'product312'/'review312.json').read_text(encoding='utf8'))
    _,candidate=current.assemble(root)
    old_records={x['path']:x['sha256'] for x in old['manifest']['files']}
    new_records={x['path']:x['sha256'] for x in candidate['manifest']['files']}
    changed={n for n in set(old_records)|set(new_records) if old_records.get(n)!=new_records.get(n)}
    if changed!=set(files):raise ValueError('unplanned_staged_source_changes')
    current.freeze_review(root,args.review)
    sha=candidate['archive_sha256']
    bundle,d=current.build(root,args.review,ROOT/'build'/'product321'/sha[:16]/current.BUNDLE)
    print(json.dumps({'zip':str(bundle),'reviewedChanges':sorted(changed),**current.verify(bundle,d)}))
if __name__=='__main__':main()
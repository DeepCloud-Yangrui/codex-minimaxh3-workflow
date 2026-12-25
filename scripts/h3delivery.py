"""Approve the exact post files, then publish a verified bundle into a new directory."""
import argparse
import json
from pathlib import Path
import shutil
import tempfile

import h3post as post
import h3review as review
from h3project import require

FILES = dict(silent='silent.mp4', graded='graded.mkv', subtitled='subtitled.mp4',
             srt='captions.srt', ass='captions.ass', av='av_candidate.mp4')


def create_manifest(directory, data):
    """Called once at render time. No amendment of a previously rendered directory."""
    outputs = {kind: post.sha(directory/name) for kind, name in FILES.items()
               if (directory/name).is_file()}
    record = dict(outputs=outputs, plan=post.sha(directory/'post.json'),
                  report=post.sha(directory/'post-report.json'),
                  source=data['input']['sha256'], av_picture=data.get('av_picture'))
    post.save(directory/'variants.json', record)


def proofs(ledger):
    return sorted((f.relative_to(ledger).as_posix(), post.sha(f))
                  for f in ledger.rglob('*.json') if f.is_file())


def inspect(folder, ledger, root, directory, kinds, audio=None):
    require(kinds and len(kinds)==len(set(kinds)) and set(kinds)<=FILES.keys(), 'Invalid or empty order')
    require(not audio or 'av' in kinds, 'Unexpected sound review')
    cuts, refs, missing = review.inspect(folder, ledger)
    require(not missing, 'Pending review: '+json.dumps(missing,ensure_ascii=False))
    review.check_sources(cuts,root)
    parts = post.load(directory/'variants.json')
    for attr, name in [('plan','post.json'), ('report','post-report.json')]:
        require(post.sha(directory/name)==parts[attr], 'Changed '+name)
    plan = post.load(directory/'post.json')
    report = post.load(directory/'post-report.json')
    digest = report['input']['sha256']
    require(digest==parts['source']==plan['picture_sha256'] and
            digest in [post.sha(folder/name) for name in ('reference.mkv','preview.mp4')],
            'Post belongs to another edit')
    picture = {k:cuts[k] for k in ('fps','width','height')}
    picture['frames'] = len(cuts['frames'])
    approved = {}
    for kind in kinds:
        name = FILES[kind]
        file = directory/name
        require(file.is_file() and not file.is_symlink() and
                post.sha(file)==parts['outputs'].get(kind), 'Missing or changed '+name)
        item = dict(file=name, sha256=parts['outputs'][kind], source=digest,
                    edit=cuts['edit_id'], project=cuts['project_id'], timeline=review.key(cuts),
                    format=picture, variant=kind)
        if kind in ('subtitled','av','silent','graded'):
            require(report[kind]['sha256']==item['sha256'], 'Render digest differs')
            item['grades'] = plan.get('grades',[])
            if kind == 'av':
                key = 'subtitled' if plan.get('burn') else 'silent'
                base = directory/FILES[key]
                require(parts.get('av_picture')==key and post.sha(base)==report[key]['sha256'],
                        'Wrong picture used for sound')
                require(audio and not report['missing_tracks'], 'Sound review missing')
                import h3sound
                item['sound'] = h3sound.verify(file,base,plan,report,audio,cuts)
            else:
                post.check(file, expected=picture)
            post.ff(*post.source(file),'-map','0','-f','null','-')
        if kind in ('ass','srt','subtitled') or kind=='av' and plan.get('burn'):
            item['captions'] = {k:plan.get(k) for k in ('font','font_size','captions','burn')}
        approved[kind] = item
    return approved


def decision(folder, ledger, root, directory, kinds, actor, evidence, audio=None, withdraw=False):
    require(actor.strip() and evidence.strip(), 'Need a reviewer and review notes')
    items = inspect(folder,ledger,root,directory,kinds,audio)
    return review.log(ledger/'deliveries',dict(kind='delivery',actor=actor,evidence=evidence,
                      value='withdraw' if withdraw else 'approve',
                      items={k:review.key(v) for k,v in items.items()}))


def publish(folder, ledger, root, directory, kinds, out, audio=None):
    before = proofs(ledger)
    items = inspect(folder,ledger,root,directory,kinds,audio)
    states = {}
    for path in sorted((ledger/'deliveries').glob('*.json')):
        rec = post.load(path)
        for k,v in rec['items'].items():
            states[k,v] = rec['value']
    for kind,item in items.items():
        require(states.get((kind,review.key(item)))=='approve','Not approved: '+kind)
    require(not out.exists(), 'Use a new release directory')
    out.parent.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.h3-',dir=out.parent) as tmp:
        package = Path(tmp)/'bundle'
        package.mkdir()
        for item in items.values():
            filename = item['file']
            shutil.copyfile(directory/filename, package/filename)
            require(post.sha(package/filename)==item['sha256'], 'Copy mismatch: '+filename)
        require(items==inspect(folder,ledger,root,directory,kinds,audio), 'Changed while copying')
        post.save(package/'release.json',dict(schema_version=1,items=items,evidence=before,
                                             plan_digest=post.sha(directory/'post.json'),
                                             report_digest=post.sha(directory/'post-report.json')))
        require(before==proofs(ledger) and not out.exists(), 'Approvals or destination changed')
        package.rename(out)
    return out/'release.json'


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('action', choices=['inspect','approve','withdraw','publish'])
    for key in ('folder','ledger','root','directory'):
        ap.add_argument(key,type=Path)
    ap.add_argument('kinds',nargs='+',choices=FILES)
    ap.add_argument('--audio',type=Path)
    ap.add_argument('--out',type=Path)
    ap.add_argument('--actor',default='')
    ap.add_argument('--evidence',default='')
    a = ap.parse_args()
    args = a.folder,a.ledger,a.root,a.directory,a.kinds
    audio = post.load(a.audio) if a.audio else None
    if a.action=='inspect':
        print(json.dumps(inspect(*args,audio),ensure_ascii=False,indent=2))
    elif a.action=='publish':
        require(a.out,'Provide --out')
        print(publish(*args,a.out,audio))
    else:
        print(decision(*args,a.actor,a.evidence,audio,a.action=='withdraw'))


def recut_requirements(old, new, before, after):
    """The old receipt remains immutable. New evidence binds the edit, stems and actual master."""
    from h3lock import key
    def evidence(cuts, data):
        return dict(cut=key(cuts),master=data.get('master_sha256'),stems=key(data.get('stems',[])),
                    plan=key(data.get('plan',{})),revision=data.get('revision'))
    a,b=evidence(old,before),evidence(new,after)
    changed=[name for name in a if a[name]!=b[name]]
    return dict(before=a,after=b,changed=changed,missing_master=not bool(b['master']),
                inherit_signoff=False,audio_ready=False,require_new_signoff=bool(changed))


if __name__=='__main__':
    main()

"""Run ONLY with v2.0.0 scripts on PYTHONPATH (see references/baseline.md).
Characterizes historical defects in disposable sandboxes. Not a release test.
"""
from copy import deepcopy
import json
from pathlib import Path
import subprocess
import tempfile

import h3edit as edit
import h3review as review
import h3project as project
import h3stats as stats
import studio


def replay(root):
    clip = root/'bars.mp4'
    subprocess.run(['ffmpeg','-v','error','-nostdin','-f','lavfi','-i',
                    'testsrc2=size=192x128:rate=24','-frames:v','39','-an',str(clip)],check=True)
    mapping = {'A':[dict(shot=str(1+i//20),localFrame=i%20) for i in range(60)]}
    sources = {'A':{str(i):clip.name for i in range(1,4)}}
    project.publish(root/'project', project.prepare(mapping,sources,root,'TestBars',24,192,128))
    cut = edit.from_project(root/'project',root,'before','A')
    folder, ledger = root/'initial', root/'ledger'
    edit.render(cut,root,folder)
    for kind in ('technical','visual','selection'):
        review.decision(folder,ledger,['all'],kind,'pass','test bars','fixture')
    before = {f.name:edit.sha(f) for f in ledger.iterdir()}

    def try_export(src, name):
        try:
            review.release(src,ledger,root,root/name)
        except ValueError:
            return False
        return (root/name/'release.json').is_file()

    out = dict(original=try_export(folder,'control'))
    patch = deepcopy(cut)
    patch['frames'][20]['source_frame'] = 1
    edit.render(patch,root,root/'changed')
    out['changed_pending'] = sorted(review.inspect(root/'changed',ledger)[2])
    out['changed'] = try_export(root/'changed','reject')
    edit.render(dict(cut,frames=cut['frames'][:40]),root,root/'trimmed')
    out['1_trimmed_export'] = try_export(root/'trimmed','tail')
    review.page(folder,folder,root/'view')
    (root/'view'/'pending.json').write_text(json.dumps([dict(frame=19,severity='block',text='stop')]))
    out['2_uncollected_export'] = try_export(folder,'uncaught')
    side = root/'candidate.srt'
    side.write_bytes(b'original')
    expected = edit.sha(side)
    side.write_bytes(b'changed')
    out['3_post_not_in_release'] = expected != edit.sha(side) and try_export(folder,'post')
    rows = [dict(shot_id='Shot24'+variant,take_id='batch',stage='video',status='success',
                 frames=39,fps=24) for variant in ('Motion','Images')]
    out['4_targets'] = stats.summarize(dict(tasks=rows))['target_shots']
    task = root/'S024.json'
    task.write_text(json.dumps(dict(prefix='S024',frames=73,planning_only=True)))
    try:
        studio.normalize(task)
    except ValueError as err:
        out['5_invalid'] = str(err)
    if before != {f.name:edit.sha(f) for f in ledger.iterdir()}:
        raise AssertionError('ledger changed')
    return out


if __name__ == '__main__':
    if hasattr(review,'confirm'):
        raise SystemExit('Use a clean v2.0.0 snapshot, not the upgraded scripts.')
    with tempfile.TemporaryDirectory() as temp:
        result = replay(Path(temp))
    print(json.dumps(result,sort_keys=True))
    if not (result['original'] and not result['changed'] and len(result['changed_pending']) == 3
            and result['1_trimmed_export'] and result['2_uncollected_export']
            and result['3_post_not_in_release'] and len(result['4_targets']) == 2
            and result.get('5_invalid') == 'video_prompt'):
        raise SystemExit('The baseline results differed. Inspect the records before continuing.')

"""Replay the actual edit against the shot contract. Machine suggestions never decide a shot."""
import argparse
from copy import deepcopy
from pathlib import Path

import h3action
import h3events
import h3review
from h3edit import load, must, save
from h3lock import key


def inspect_cut(cut, action, observations):
    sid = action['shot_id']
    frames = h3events.shot_frames(cut,sid)
    checks = observations.get('_checks', {})
    tracks = {}
    for name in ('seam','quality','space','story'):
        state = checks.get(name,'pending')
        must(state in ('pass','fail','pending','omitted'), 'Unknown state '+name)
        if state == 'omitted' and name not in checks.get('allowed_omissions', []):
            state = 'pending'
        if not all(h3events.nonempty(checks.get(k)) for k in ('actor','reason')):
            state = 'pending'
        tracks[name] = state
    tracks['length'] = 'pass' if len(frames)==action['frames'] else 'fail'
    profiles = []
    for step in h3action.assess(action,observations)['details']:
        note = observations.get(step['id']) or {}
        a,b = note.get('start'),note.get('end')
        item = dict(step, actor=note.get('actor'), observation=note.get('reason'),
                    regions=note.get('regions',[]), samples=[], visible_frames=0)
        profiles.append(item)
        if item['status']=='fail' and not all(h3events.nonempty(note.get(k)) for k in ('actor','reason')):
            item.update(status='pending',reason='Unconfirmed suggestion needs a reviewer')
        if type(a) is not int or type(b) is not int or not 0 <= a < b <= len(frames):
            if item['status']=='pass':
                item.update(status='pending',reason='Observation was trimmed away')
            continue
        window = frames[a:b]
        items = {(f['source_sha256'],f['source_frame']) for f in window}
        box = note.get('box')
        visible = (isinstance(box,list) and len(box)==4 and all(type(n) is int and n>=0 for n in box)
                   and min(box[2:])>0 and all(h3events.visibility(f,box)=='visible' for f in window))
        item.update(start=window[0]['frame'], end=window[-1]['frame']+1, box=box,
                    visible_frames=len(items) if visible else 0,
                    samples=[{k:window[j][k] for k in ('frame','take','source_sha256','source_frame')}
                             for j in sorted({0,len(window)//2,len(window)-1})])
        if item['status']=='pass':
            if not visible or not h3events.nonempty(note.get('reason')):
                item.update(status='pending',reason='Show the required region and evidence')
            elif len(items)!=len(window):
                item.update(status='pending',reason='Repeated frames cannot establish a full action')
            elif len({(f['source_sha256'],f['take']) for f in window})!=1 or any(
                    x['source_frame']>=y['source_frame'] for x,y in zip(window,window[1:])):
                item.update(status='pending',reason='Recheck crossing or reversed source interval')
    phase_states = {row['status'] for row in profiles}
    state = 'fail' if 'fail' in phase_states else 'pending' if 'pending' in phase_states else 'pass'
    tracks['action'] = state
    issues = [k for k,v in tracks.items() if v in ('pending','fail')]
    report = dict(shot_id=sid, edit_id=cut['edit_id'], cut_key=key(cut), action_digest=action['digest'],
                  start=frames[0]['frame'], end=frames[-1]['frame']+1, profiles=profiles, tracks=tracks,
                  action=state, ready=not issues, issues=issues, checks=deepcopy(checks),
                  blocked='fail' in tracks.values(), formal_approval=False,
                  next_steps=['核对原帧或补证','查看邻近取段','另行审核改拍'] if issues else [])
    return dict(report,evidence_digest=key(report))


def verify_trial(target,item,note,selected):
    """Strict option for a registered target. Rebuild observations and verify actual chosen indices."""
    cuts = note.get('action_cut')
    if not isinstance(cuts, dict) or not target.get('action'):
        return 'pending','Missing action cut'
    report = inspect_cut(cuts,target['action'],note.get('observations',{}))
    rows = h3events.shot_frames(cuts,target['action']['shot_id'])
    shot,take,attempt = item['key'].split('/')
    refs = [f for f in rows if f['take']==take and f['source_sha256']==item['sha256']]
    if (shot != report['shot_id'] or [f['source_frame'] for f in refs]!=selected
            or note.get('action_evidence') != report['evidence_digest']
            or any(f.get('attempt_id',attempt)!=attempt for f in refs)):
        return 'pending','Changed selected frames or action evidence'
    if report['ready']:
        return 'pass',note['reason']
    return ('fail' if report['blocked'] else 'pending'), ', '.join(report['issues'])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    for k in ('cut','actions','observations','out'):
        p.add_argument(k,type=Path)
    a=p.parse_args()
    cuts, actions, logs = load(a.cut), load(a.actions), load(a.observations)
    reports=[inspect_cut(cuts,action,logs.get(action['shot_id'],{})) for action in actions]
    must(len({r['shot_id'] for r in reports})==len(reports)>0,'Duplicate or empty action list')
    a.out.mkdir(exist_ok=False,parents=True)
    save(a.out/'review.json',reports)
    h3review.action_page(reports,a.out/'review.html')


if __name__=='__main__':
    main()

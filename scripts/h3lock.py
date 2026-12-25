"""Film-level snapshots kept in the reviewer ledger, independent of editable cuts."""
from collections import Counter
from itertools import groupby
import hashlib
import json

from h3edit import must


def key(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def normalized(row):
    """A content approval follows the selected source frame, not its timeline position."""
    return {k: v for k, v in row.items() if k != 'frame'}


def snapshot(cuts, hashes):
    frames = cuts['frames']
    must(len(frames) == len(hashes), 'Incomplete film snapshot')
    start = cuts.get('start', frames[0]['frame'])
    seq = cuts.get('sequence_id', '')
    positions, clips, counts = [], [], Counter()
    for (sequence, shot, label), rows in groupby(frames, lambda f: (
            f.get('sequence_id', seq), f['shot'], f.get('clip_id'))):
        counts[sequence, shot] += 1
        number = counts[sequence, shot]
        first = start + len(positions)
        for row in rows:
            index = len(positions)
            must(row['frame'] == start + index, 'gap in timeline')
            positions.append([key(normalized(row)), hashes[index]])
        clips.append(dict(shot=shot, sequence=sequence, occurrence=number,
                          clip_id=label or json.dumps([sequence, shot, number], ensure_ascii=False),
                          start=first, end=start+len(positions)))
    must(len({x['clip_id'] for x in clips}) == len(clips), 'duplicate clip_id')
    return dict(project=cuts['project_id'], sequence=seq, edit=cuts['edit_id'],
                width=cuts['width'], height=cuts['height'], fps=cuts['fps'],
                start=start, frames=len(frames), clips=clips, events=cuts.get('events', {}),
                mapping=key(cuts), positions=positions)


def differences(old, new):
    left = {c['clip_id']: c for c in old['clips']}
    right = {c['clip_id']: c for c in new['clips']}
    common = left.keys() & right.keys()
    order = [k for k in left if k in common] != [k for k in right if k in common]
    def content(snap, item):
        return snap['positions'][item['start']-snap['start']:item['end']-snap['start']]
    def edges(ss):
        return [f"{b['start']}/{a['shot']}-{b['shot']}" for a,b in zip(ss,ss[1:])]
    return dict(
        deleted=[s for k,s in left.items() if k not in common],
        added=[s for k,s in right.items() if k not in common],
        reordered=order,
        old_order=[x['shot'] for x in left.values()] if order else [],
        new_order=[x['shot'] for x in right.values()] if order else [],
        removed_cuts=sorted(set(edges(old['clips']))-set(edges(new['clips']))),
        added_cuts=sorted(set(edges(new['clips']))-set(edges(old['clips']))),
        changed=[dict(before=left[k], after=right[k]) for k in sorted(common)
                 if left[k]!=right[k] or content(old,left[k])!=content(new,right[k])],
        events={k:[old['events'].get(k),new['events'].get(k)]
                for k in sorted(old['events'].keys() | new['events'].keys())
                if old['events'].get(k) != new['events'].get(k)},
        delta=new['frames']-old['frames'],
        fields={k:[old[k],new[k]] for k in ('edit','sequence','start','fps','width','height')
                if old[k]!=new[k]})


def protection(old, new, interval):
    """Compare both sides of [a,b) after compensating for the changed duration."""
    must(all(old[k] == new[k] for k in ('project','start','width','height','fps')),
         'retime format mismatch')
    p = old['start']
    a,b = interval
    d = new['frames']-old['frames']
    must(p <= a < b <= p + old['frames'] and b+d > a, 'invalid retime range')
    matched, errors = [], []
    for i,(before,after) in enumerate(old['positions'], p):
        if a <= i < b:
            continue
        j = i if i < a else i+d
        source, rgb = new['positions'][j-p]
        matched.append([i,j])
        if (before,after) != (source,rgb):
            errors.append(dict(old=i, new=j, source_changed=before!=source, pixels_changed=after!=rgb))
    return dict(allowed=[a,b], replacement=[a,b+d], delta=d, frame_map=matched,
                review_from=a, review_tracks=['cuts','subtitles','audio'],
                checked_pixels=True, protected=len(matched), passed=not errors,
                violations=[x['new'] for x in errors], changes=errors)

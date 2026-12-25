"""Inspect a proposed cut without applying it or carrying over a final approval."""
import argparse
from collections import Counter
from pathlib import Path

import h3delivery
import h3edit as edit
import h3events
from h3lock import key, normalized
import h3notes
import h3review
import h3sound


def edges(cut):
    rows = cut['frames']
    def node(r):
        return r['shot'],r['take'],r['source_sha256'],r.get('clip_id')
    return {b['frame'] for a,b in zip(rows,rows[1:]) if node(a)!=node(b)}


def compare_events(old, new, records):
    left,right = (h3events.review_windows(c,records) for c in (old,new))
    rows = []
    for a,b in zip(left,right):
        move = None
        if a['samples'] and b['samples']:
            move = b['samples'][0]-a['samples'][0]
        rows.append(dict(event_id=a['event_id'], before=a, after=b, shift_samples=move,
                         recheck=a!=b or b['exact'] is None or move!=0,
                         hearing='pending', automatic_binding=False))
    return rows


def assess_change(old, new, events, tracks):
    """Events are source ranges, never locations inferred from a plan or a neighbouring gesture."""
    edit.compatible(old,new)
    before = tracks.get('old',{'plan':tracks})
    after = tracks.get('new',before)
    if 'old' in tracks or 'new' in tracks:
        edit.must('old' in tracks and 'new' in tracks, 'Both versions of post evidence required')
    a,b = old['frames'],new['frames']
    rate = old['fps']
    plan = dict(before.get('plan',{}),fps=rate)
    impact = h3events.impacted(old,new,events,plan)
    binding = h3delivery.recut_requirements(old,new,before,after)
    report = compare_events(old,new,events)
    summary, options = [], []
    changes = binding['changed']
    for row in report:
        if any(k in changes for k in ('revision','master','stems','plan')):
            row['recheck']=True
    for cut,title,requests in ((old,tracks.get('old_label','保留原剪'),0),
                               (new,tracks.get('new_label','候选剪法'),tracks.get('extra_requests','待核'))):
        edit.must(isinstance(title,str) and title.strip(), 'Missing option label')
        edit.must(requests=='待核' or type(requests) is int and requests>=0,'Invalid proposed requests')
        n=len(cut['frames'])
        options.append(dict(label=title, edit_id=cut['edit_id'], frames=n, seconds=n/rate,
                            extra_requests=requests, automatically_selected=False))
    removed = sorted(edges(old)-edges(new))
    added = sorted(edges(new)-edges(old))
    lost = Counter(key(normalized(r)) for r in a) - Counter(key(normalized(r)) for r in b)
    area = 0
    for step in report:
        if step['before']['frames'] and not step['after']['frames']:
            area+=1
    summary.append(f'原剪 {len(a)} 帧，候选 {len(b)} 帧，变化 {len(b)-len(a):+d} 帧。'
                   f'原画面不再按原样使用 {sum(lost.values())} 帧，丢失或无法唯一确认的事件 {area} 项。')
    summary.append(f'移除的切点 {removed}，新增或平移后的切点 {added}。')
    review = impact['post_review']
    summary.append(f'需复核的字幕和声音等关联项 {len(review)} 个，'
                   f'其中字幕 {sum(r["group"]=="captions" for r in review)} 条，'
                   f'声轨 {sum(r["group"]=="tracks" for r in review)} 条。')
    if changes:
        summary.append('版本变化后须重新核对回执与签收。旧版保留，静音与有声交付分别检查。')
    listening = h3sound.listening_gaps(after.get('dialogue',[]),after.get('heard',[]))
    notes = h3notes.recut_notes(old,new,tracks.get('notes',[]))
    return dict(old=key(old), new=key(new), delta=len(b)-len(a), lost_frames=sum(lost.values()),
                added_cuts=added, removed_cuts=removed, events=report, notes=notes, options=options,
                planned_events=plan.get('events',[]), post=impact, delivery=binding,
                listening=listening, summary=summary, requires_review=bool(changes) or
                any(r['recheck'] for r in report), formal_approval=False, selected_edit=old['edit_id'])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for field in ['old','new','events','tracks','out']:
        parser.add_argument(field,type=Path)
    a=parser.parse_args()
    report=assess_change(edit.load(a.old),edit.load(a.new),edit.load(a.events),edit.load(a.tracks))
    a.out.mkdir(exist_ok=False,parents=True)
    edit.save(a.out/'impact.json',report)
    h3review.recut_page(report,a.out/'options.html')


if __name__=='__main__':
    main()

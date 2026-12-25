"""Carry the last visible state across cuts, without inventing hidden evidence."""
import argparse
from copy import deepcopy
import csv
from html import escape
from pathlib import Path

from h3project import require,dump
from h3runplan import digest
from studio import read


def text(v):
    return isinstance(v,str) and bool(v.strip())


def _approval(a):
    return isinstance(a,dict) and text(a.get('reason')) and text(a.get('actor'))


def impact(report,changed):
    """Follow evidence dependencies only. A new independent observation starts a new chain."""
    order=[c['shot_id'] for c in report['cuts']]
    changed=set(changed)
    require(changed and changed<=set(order),'Unknown replacement shot')
    affected=set(changed)
    joins=set()
    for row in report['timeline']:
        if changed.intersection(row['lineage']):
            affected.add(row['shot_id'])
            if row.get('from_shot') and row['from_shot']!=row['shot_id']:
                a,b=order.index(row['from_shot']),order.index(row['shot_id'])
                joins.update(range(a,b))
    joins.update(i for i in range(len(order)-1) if changed.intersection(order[i:i+2]))
    return dict(shots=[s for s in order if s in affected],seams=[order[i:i+2] for i in sorted(joins)],
                intervals=[[s['start'],s['end']] for s in report['cuts'] if s['shot_id'] in affected],
                revision=report['revision'],approved=False)


def _compare(left,row,rule):
    if left is None:
        return 'observed','Initial visible evidence'
    if rule=='same_point' and (not left.get('point') or not row.get('point')
                               or left['point']!=row['point']):
        return 'pending','Different or missing physical point'
    if row['value']==left['value']:
        return 'pass','No observed change'
    if row['field']=='screen' and text(row.get('camera_change')):
        return 'pass','Screen coordinates changed with camera'
    if rule=='same_point':
        return 'pass','Observed change on the same physical point'
    transition=row.get('transition')
    if (_approval(transition) and transition.get('from')==left['value'] and transition.get('to')==row['value']
            and type(transition.get('frame')) is int and left['frame']<=transition['frame']<=row['frame']):
        return 'pass','Observed transition at frame '+str(transition['frame'])
    if rule=='may_omit' and _approval(row.get('omission')):
        return 'omitted','Approved omission, no contact frame implied'
    if rule=='must_show' or row['field']=='holder':
        return 'error','Required visible transition missing'
    return 'pending','Changed state needs review'


def trace_states(scene,cuts,observations):
    require(text(scene.get('revision')) and isinstance(cuts,list) and cuts,'Scene revision and cuts required')
    by_shot={}
    prev=None
    for cut in cuts:
        sid=cut['shot_id']
        require(text(sid) and sid not in by_shot and text(cut.get('source')) and
                type(cut.get('start')) is int and type(cut.get('end')) is int and
                0<=cut['start']<cut['end'] and (prev is None or prev==cut['start']),
                'Cuts must be unique, continuous and sourced')
        by_shot[sid]=cut
        prev=cut['end']
    seen=set()
    latest={}
    hidden={}
    events=[]
    issues=[]
    seams=[]
    for raw in sorted(observations,key=lambda x:x['frame']):
        sid,frame=raw['shot_id'],raw['frame']
        require(sid in by_shot and type(frame) is int and by_shot[sid]['start']<=frame<by_shot[sid]['end'],
                'Frame outside '+str(sid))
        entity,field=raw['entity'],raw['field']
        require(text(entity) and text(field),'Entity and field required')
        key=(entity,field)
        require((key,frame) not in seen,'Duplicate state at frame')
        seen.add((key,frame))
        rule=scene.get('rules',{}).get(field,'review')
        require(rule in ('review','must_show','may_omit','same_point'),'Unknown state rule')
        vis=raw.get('visibility','visible')
        require(vis in ('visible','partial','hidden','offscreen','unknown'),'Unknown visibility')
        source=by_shot[sid]['source']
        if raw.get('source') is not None:
            require(raw['source']==source,'Wrong source version')
        visible=vis=='visible' and raw.get('value') is not None and text(raw.get('actor'))
        independent=visible and raw.get('independent') is True
        previous=latest.get(key)
        origin=previous['shot_id'] if previous else None
        lineage=[] if independent or not previous else list(previous['lineage'])
        if sid not in lineage:
            lineage.append(sid)
        row=dict(deepcopy(raw),value=raw.get('value') if visible else None,visibility=vis,
                 source=source,from_shot=None if independent else origin,lineage=lineage,
                 revision=scene['revision'])
        if not visible:
            row.update(status='unknown',reason='No visible evidence')
            hidden[key]=row
            if raw.get('expected')=='hidden' and vis!='hidden':
                row.update(status='pending',reason=vis+' does not establish full occlusion')
        else:
            status,why=_compare(previous,row,rule)
            row.update(status=status,reason=why)
            hidden.pop(key,None)
            latest[key]=row
        events.append(row)
        if row['status'] in ('pending','error'):
            issues.append(dict(row,level=row['status']))
        if origin and origin!=sid:
            seams.append(dict(entity=entity,field=field,left=origin,right=sid,frame=frame,
                              status=row['status'],reason=row['reason']))
    for key,row in hidden.items():
        if row.get('required') or scene.get('rules',{}).get(key[1]) in ('must_show','same_point'):
            issues.append(dict(row,level='pending',reason='Missing visible result after occlusion'))
    for req in scene.get('requires',[]):
        sid=req['shot_id']
        require(sid in by_shot,'Unknown required shot')
        found=[row for row in events if row['shot_id']==sid and row['entity']==req['entity']
               and row['field']==req['field'] and row['status'] in ('pass','observed')
               and row['value']==req['value']]
        if not found:
            issues.append(dict(req,level='pending',frame=by_shot[sid]['start'],
                               reason='Missing required visible state'))
    result=dict(timeline=events,issues=issues,seams=seams,cuts=deepcopy(cuts),revision=scene['revision'],
                digest=digest([scene,cuts,observations]),formal_approval=False)
    result['impact']={sid:impact(result,[sid]) for sid in by_shot}
    return result


def page(report):
    fields=['frame','shot_id','source','entity','field','value','status','reason']
    def line(row):
        return '<tr>'+''.join('<td>'+escape(str(row.get(k,'')))+'</td>' for k in fields)+'</tr>'
    return ('<meta charset="utf-8"><style>body{font:16px sans-serif}td{padding:8px;border-bottom:1px solid #ccc}</style>'
            '<h1>跨镜状态复核</h1><table>'+line(dict(zip(fields,fields)))+
            ''.join(line(r) for r in report['timeline'])+'</table><h2>待查条件</h2><table>'+
            ''.join(line(r) for r in report['issues'])+'</table>')


def export(report,out):
    dump(out/'state-log.json',report)
    with (out/'seams.csv').open('x',encoding='utf-8-sig',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=['entity','field','left','right','frame','status','reason'])
        writer.writeheader()
        writer.writerows(report['seams'])
    with (out/'timeline.html').open('x',encoding='utf8') as f:
        f.write(page(report))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('manifest',type=Path)
    p.add_argument('out',type=Path)
    a=p.parse_args()
    export(trace_states(**read(a.manifest)),a.out)


def spatial_gaps(projection):
    """Report previsualization problems without creating observed real states."""
    return [dict(frame=row["frame"], reason=issue, review_only=True)
            for row in projection["rows"] for issue in row["issues"]]

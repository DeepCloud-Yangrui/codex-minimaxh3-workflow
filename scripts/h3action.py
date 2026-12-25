"""Compile observable action contracts. Review only the stated evidence layer."""
import argparse
from copy import deepcopy
from html import escape
import json
from pathlib import Path

from h3runplan import digest,unique
from h3project import require,ident,dump
from studio import read


def _text(value):
    return isinstance(value,str) and bool(value.strip())


def draft(shot):
    return dict(shot_id=shot['shot_id'],subject=shot.get('subject',''),goal=shot.get('purpose',''),
                beats=deepcopy(shot.get('action_beats',{})),phases=[],pending=True)


def compile_actions(shot,intent):
    sid=ident(shot.get('shot_id'))
    frames=shot.get('edit_frames',shot.get('end',0)-shot.get('start',0))
    require(type(frames) is int and frames>0,'edit_frames')
    require(isinstance(intent,dict) and not intent.get('pending'),'action pending')
    for field in ('subject','goal'):
        require(_text(intent.get(field)),'action.'+field)
    mode=intent.get('mode','show')
    require(mode in ('show','reaction','rewrite'),'action.mode')
    change=intent.get('change')
    if mode!='show' or change is not None:
        require(isinstance(change,dict) and all(_text(change.get(k)) for k in ('original','reason','new'))
                and change['new']==intent['goal']!=change['original'],'action.change')
    required=deepcopy(intent.get('phases'))
    require(isinstance(required,list) and required,'action.phases')
    nodes={}
    for i,row in enumerate(required):
        where=f'{sid}.phases[{i}].'
        require(isinstance(row,dict),where+'phase')
        label=row.get('id')
        require(_text(label) and label not in nodes,where+'id')
        nodes[label]=row
        for k in ('start','end','min_frames'):
            require(type(row.get(k)) is int,where+k)
        require(0<=row['start']<frames,where+'start')
        require(row['start']<row['end']<=frames,where+'end')
        require(0<row['min_frames']<=row['end']-row['start'],where+'min_frames')
        latest=row.setdefault('latest',frames-row['min_frames'])
        require(type(latest) is int and row['start']<=latest<=frames-row['min_frames'],where+'latest')
        unique(row.get('regions'),where+'regions')
        unique(row.setdefault('after',[]),where+'after',True)
        require(_text(row.get('result')),where+'result')
        require(row.setdefault('visibility','must_show') in ('must_show','may_omit'),where+'visibility')
    ordered=[]
    require(all(set(p['after'])<=nodes.keys() for p in required),'Unknown phases.after')
    while len(ordered)<len(required):
        ready=[k for k,p in nodes.items() if k not in ordered and set(p['after'])<=set(ordered)]
        require(ready,'phases.after cycle')
        ordered.extend(ready)
    for label,p in nodes.items():
        require(all(nodes[k]['end']<=p['start'] for k in p['after']),label+'.after timing')
    data=dict(shot_id=sid,frames=frames,subject=intent['subject'],goal=intent['goal'],
              mode=mode,change=deepcopy(change),phases=[nodes[k] for k in ordered])
    return dict(data,digest=digest(data))


def impact(old,new):
    if old==new:
        return []
    return ['first_frame','preview','take','cut','previous_seam','next_seam']


def assess(action,observations,*,layer='cut',seam=None,quality=None,length=None):
    require(layer in ('plan','preview','take','cut') and isinstance(observations,dict),'Review layer')
    require(digest({k:v for k,v in action.items() if k!='digest'})==action.get('digest'),
            'Changed action digest')
    details=[]
    observed={}
    for step in action['phases']:
        k=step['id']
        obs=observations.get(k) or {}
        start,end=obs.get('start'),obs.get('end')
        state,why='pending','Required stage not observed'
        if obs.get('unsupported') or obs.get('conflict'):
            state,why='fail','Contradictory support or action'
        elif obs.get('omitted'):
            if step['visibility']=='may_omit' and _text(obs.get('actor')) and _text(obs.get('reason')):
                state,why='omitted',obs['reason']
        elif not _text(obs.get('actor')):
            why='No reviewer'
        elif not isinstance(obs.get('regions'),list) or not set(step['regions'])<=set(obs['regions']):
            why='Missing region evidence'
        elif type(start) is not int or type(end) is not int or not 0<=start<end<=action['frames']:
            why='Missing or invalid local interval'
        else:
            observed[k]=(start,end)
            if any(name in observed and observed[name][1]>start for name in step['after']):
                state,why='fail','Wrong action order'
            elif obs.get('result')!=step['result']:
                why='Required terminal state not visible'
            elif end-start<step['min_frames'] or start>step['latest']:
                why='Insufficient duration or late start'
            else:
                state,why='pass','Observed'
        details.append(dict(id=k,status=state,reason=why))
    states={r['status'] for r in details}
    result='fail' if 'fail' in states else 'pending' if 'pending' in states else 'pass'
    return dict(layer=layer,action=result,seam=seam,quality=quality,length=length,details=details,
                missing=[r['id'] for r in details if r['status'] in ('pending','fail')],
                usable=layer=='cut' and result=='pass' and all(x is True for x in (seam,quality,length)),
                digest=action['digest'],formal_approval=False)


def trial(action,note,frames):
    if note.get('action_digest')!=action['digest'] or action['frames']!=frames:
        return 'pending','Changed action or target'
    report=assess(action,note.get('observations',{}),seam=True,quality=True,length=True)
    return report['action'],'Action stages: '+', '.join(report['missing'])


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('shot',type=Path)
    parser.add_argument('out',type=Path)
    parser.add_argument('--observations',type=Path)
    args=parser.parse_args()
    shot=read(args.shot)
    action=compile_actions(shot,shot['action']) if 'action' in shot else draft(shot)
    dump(args.out/'action-plan.json',action)
    if args.observations:
        result=assess(action,read(args.observations))
        dump(args.out/'review.json',result)
        body=''.join('<tr>'+''.join('<td>'+escape(str(v))+'</td>' for v in row.values())+'</tr>'
                     for row in result['details'])
        (args.out/'review.html').write_text('<meta charset="utf-8"><h1>动作复核</h1><table>'
            '<tr><th>阶段</th><th>结论</th><th>理由</th></tr>'+body+'</table>','utf8')

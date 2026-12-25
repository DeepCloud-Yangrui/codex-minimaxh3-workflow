"""Reviewable shot choices, with explicit temporal and screen-space assumptions."""
import argparse
from copy import deepcopy
from html import escape
import csv
from math import isfinite
from pathlib import Path

from h3assets import need
from h3handles import action_handles
from h3project import dump
from h3runplan import digest
from studio import read


def _point(p):
    need(isinstance(p,list) and len(p)==2 and all(type(x) in (int,float) and isfinite(x) for x in p),
         'Camera point must have two finite coordinates')
    return p


def side(axis,position):
    need(isinstance(axis,list) and len(axis)==2,'axis')
    a,b=map(_point,axis)
    need(a!=b,'Degenerate axis')
    x,y=_point(position)
    cross=(b[0]-a[0])*(y-a[1])-(b[1]-a[1])*(x-a[0])
    return 1 if cross>0 else -1 if cross<0 else 0


def direction(space,axis,pos):
    current=side(axis,pos)
    if 'previous_position' not in space:
        return 'uncompared'
    before=side(axis,space['previous_position'])
    if current==0 or before==0:
        return 'neutral'
    if current==before:
        return 'same'
    reset=space.get('neutral',{})
    if reset.get('reason') and side(axis,reset.get('position'))==0:
        return 'reestablished'
    return 'crossing'


def propose_shots(action,space,fps=24):
    """All windows use local edit coordinates. This does not request or steer inference."""
    need(digest({k:v for k,v in action.items() if k!='digest'})==action.get('digest'),
         'Recompile changed action')
    space=deepcopy(space)
    n=action['frames']
    sizing=action_handles(action,space,fps)
    issues=sizing.pop('issues')
    axis=space.get('axis',[[0,0],[1,0]])
    position=space.get('position',[0,1])
    status=direction(space,axis,position)
    if status=='crossing':
        issues.append('未交代越轴，请先用中性机位重建方向')
    safe=space.get('safe',[0,0,1,1])
    need(isinstance(safe,list) and len(safe)==4 and _point(safe[:2]) and _point(safe[2:]) and
         0<=safe[0]<safe[2]<=1 and 0<=safe[1]<safe[3]<=1,'Invalid safe area')
    motion=space.get('motion',[])
    need(isinstance(motion,list),'motion')
    locks={}
    windows=[]
    for phase in action['phases']:
        if phase['visibility']=='must_show':
            windows.append([phase['start'],phase['end']])
            for region in phase['regions']:
                locks[region]=max(locks.get(region,0),phase['end'])
    for region,point in space.get('points',{}).items():
        x,y=_point(point)
        if region in locks and not (safe[0]<=x<=safe[2] and safe[1]<=y<=safe[3]):
            issues.append(f'{region} 超出构图安全区')
    hold=0
    for move in motion:
        a,b=move.get('start'),move.get('end')
        need(type(a) is int and type(b) is int and 0<=a<b<=n and move.get('kind')
             and isinstance(move.get('hide',[]),list),'Invalid motion interval')
        for region in move.get('hide',[]):
            if locks.get(region,0)>a:
                hold=max(hold,locks[region])
                issues.append(f'{region} 提前出画，请延后运镜至第 {locks[region]} 帧或另切一镜')
    primary=dict(name=space.get('scale','medium'),motion=motion,requests=1,
                 consequence='核对主体、视线、动作终点和下一镜方向')
    alternatives=[dict(name='fixed',motion=[],requests=1,earliest_push=hold,
                       consequence='固定机位保住脸、肩膀和握点，等动作结束再推近'),
                  dict(name='insert',motion=[],requests=2,
                       consequence='另切动作细节，新增切点要重审方向、接缝与字幕')]
    report=dict(sizing,shot_id=action['shot_id'],frames=n,subject=action['subject'],goal=action['goal'],
                action_digest=action['digest'],axis=axis,axis_status=status,position=position,
                gaze=space.get('gaze','待标注'),safe=safe,motion=motion,required_windows=windows,
                primary=primary,alternatives=alternatives,issues=issues,approved=False,
                length_reason=space.get('length_reason'),dispatches=0)
    from h3pair import camera_options
    report['request_estimates']=camera_options(report)
    return dict(report,digest=digest(report))


def page(report):
    lines=[report['goal'],report['gaze'],*report['issues']]
    lines.extend(f"{r['name']} · 预计 {r['requests']} 次 · {r['consequence']}"
                 for r in [report['primary'],*report['alternatives']])
    return '<meta charset="utf-8"><h1>拍法与动作余量</h1>'+''.join(
        '<p>'+escape(str(line))+'</p>' for line in lines)


def export(report,out):
    dump(out/'camera.json',report)
    with (out/'turn-board.html').open('x',encoding='utf8') as f:
        f.write(page(report))
    with (out/'edit-map.csv').open('x',encoding='utf-8-sig',newline='') as f:
        w=csv.writer(f)
        w.writerow(['edit_frame','source_frame'])
        w.writerows(enumerate(report['source_frames']))


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('action',type=Path)
    p.add_argument('space',type=Path)
    p.add_argument('out',type=Path)
    p.add_argument('--fps',type=int,choices=[24,30],default=24)
    a=p.parse_args()
    export(propose_shots(read(a.action),read(a.space),a.fps),a.out)


def compare_lenses(scene, transforms, lenses):
    """Keep one motion sequence fixed while comparing framing and occlusion."""
    from h3space import project_scene
    return [project_scene(scene, lens, transforms) for lens in lenses]

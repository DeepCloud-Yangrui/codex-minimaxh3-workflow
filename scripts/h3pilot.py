"""Report readiness against a frozen pilot. Never send, approve, or modify the ledger."""
import argparse
from collections import Counter
import csv
import json
from pathlib import Path
import re

from h3study import verify
from h3project import dump,require
from studio import read


def decide_progress(study,trial,phase,unknown=(),hard=()):
    """'go' only permits requesting a release from h3gate. It is never a dispatch token."""
    plan=verify(study)['plan']
    groups=plan['groups']
    names=[g['id'] for g in groups]
    require(names==['G1','G2','G3'] and phase in names,'Unknown or unordered groups')
    require([len(g['shots']) for g in groups]==[3,4,5] and
            [g['min_pass'] for g in groups]==[2,5,9] and
            [g['after'] for g in groups]==[[],['G1'],['G2']],'Unexpected pilot thresholds')
    config=study['criteria']
    shots=plan['shots']
    require(len(shots)==config['denominator']==12 and config['first']==9,'Wrong denominator or goal')
    require(plan['video']<=16 and plan['images']<=24 and config['video_repairs']<=4 and
            config['extra_images']<=8 and plan.get('max_video_per_shot')==2,'Wrong allowance')
    index=names.index(phase)
    scope=[s for g in groups[:index+1] for s in g['shots']]
    first=trial['first_pass']
    require(set(first)==set(shots) and set(first.values())<={'pass','fail','pending','not_shot'}
            and trial['denominator']==len(shots) and trial['numerator']==list(first.values()).count('pass'),
            'Conflicting first-pass records')
    known=trial['available']
    require(set(known)<=set(shots),'Unknown usable shot')
    passed=[s for s in scope if first[s]=='pass']
    pending=[s for s in scope if first[s]=='pending']
    failed=[s for s in scope if first[s]=='fail']
    missing=[s for s in scope if not known.get(s)]
    unshot=[s for s in shots if first[s]=='not_shot']
    videos,images=trial['videos'],trial['images']
    require(all(type(v) is int and v>=0 for v in (videos,images)) and
            videos>=len(shots)-len(unshot),'Invalid debit count')
    remaining=[plan['video']-videos,plan['images']-images]
    require(remaining==[trial['remaining_video'],trial['remaining_images']],'Unreconciled balances')
    stops=[]
    holds=[]
    attempts=trial.get('attempts')
    per_shot=Counter()
    base_images=Counter()
    uncertain=list(unknown)
    image_need={s:plan['targets'][s]['images'] for s in shots}
    reserve_images=sum(image_need[s] for s in unshot)
    if attempts is not None:
        require(len({r['key'] for r in attempts})==len(attempts),'Repeated ledger rows')
        require([sum(r[k] for r in attempts) for k in ('video','images')]==[videos,images],
                'Missing or repeated charges')
        for row in attempts:
            sid=row['shot']
            require(sid in shots and row['key'].split('/')[0]==sid and
                    type(row['video']) is int and row['video'] in (0,1) and
                    type(row['images']) is int and 0<=row['images']<=2,'Invalid debit identity')
            if row['status'] not in ('success','failed') or not row.get('dispatched',True):
                uncertain.append(row['key'])
            if row['purpose']=='primary' and row['key'].split('/')[1]==plan['targets'][sid]['take']:
                base_images[sid]+=row['images']
            per_shot[sid]+=row['video']
        reserve_images=sum(max(0,n-base_images[s]) for s,n in image_need.items())
        if any(n>2 for n in per_shot.values()):
            stops.append('Per-shot video cap exceeded')
    reserved=[len(unshot),reserve_images]
    spare=[remaining[i]-reserved[i] for i in range(2)]
    shared=[max(0,videos-(len(shots)-len(unshot))),
            max(0,images-(sum(image_need.values())-reserve_images))]
    if study['mode']=='A':
        stops.append('Offline study')
    if hard:
        stops.append('Unresolved hard conflict')
    if min(spare)<0 or shared[0]>config['video_repairs'] or shared[1]>config['extra_images']:
        stops.append('Insufficient shared allowance after protecting primary shots')
    if len(failed)>len(shots)-config['first']:
        stops.append('Overall first-pass target impossible')
    cumulative=[]
    for group in groups[:index+1]:
        cumulative.extend(group['shots'])
        if sum(first[s]!='fail' for s in cumulative)<group['min_pass']:
            stops.append('First-pass threshold impossible for '+group['id'])
    if any(first[s]!='not_shot' for s in set(shots)-set(scope)):
        stops.append('Out-of-order group')
    waiting={k.split('/')[0] for k in trial.get('pending',[])}
    fixes=[s for s in failed if s in missing and s not in waiting]
    if len(fixes)>spare[0] or any(per_shot[s]>=2 for s in fixes):
        stops.append('Required repair cannot fit remaining allowance')
    if uncertain:
        holds.append('Reconcile original dispatch before any further work')
    if pending:
        holds.append('First-pass review pending')
    if any(s in unshot for s in scope):
        holds.append('Current group incomplete')
    if missing:
        holds.append('Current edit requires evidence or repair')
    if len(passed)<groups[index]['min_pass']:
        holds.append('First-pass minimum not yet verified')
    state='stop' if stops else 'hold' if holds else 'finished' if index==2 else 'go'
    return dict(phase=phase,state=state,next_group=names[index+1] if state=='go' else None,
                first_pass=len(passed),denominator=len(scope),global_denominator=len(shots),
                target=groups[index]['min_pass'],passed=passed,failed=failed,pending=pending,
                not_shot=unshot,missing=missing,reasons=stops+holds,unknown=uncertain,hard=list(hard),
                remaining=remaining,reserved=reserved,spare=spare,shared_used=shared,
                images=images,videos=videos,formal_approval=False,study=study['fingerprint'])


def capabilities(mode,proofs):
    """Gate optional evidence separately. Even a valid holdout only qualifies for review."""
    from h3pair import advice,numeric
    blind=proofs.get('blind',{})
    sound=proofs.get('sound',{})
    audience=proofs.get('audience',{})
    answers=audience.get('answers',[])
    pairs=proofs.get('pairs',[])
    enough=bool(mode=='C' and proofs.get('finished') is True and len(pairs)==9)
    wins=Counter()
    if enough:
        comparison=advice(pairs,'guide',['2D','3D'])
        enough=(comparison['pairs']==9 and comparison['trial']=='3D' and not comparison['conflicts']
                and Counter(x['shot'] for x in pairs)==Counter(dict(S006=3,S007=3,S009=3))
                and all(x.get('blind') is True and x.get('hard') is False and
                        all(numeric(x.get('labor',{}).get(r)) for r in ('2D','3D')) for x in pairs))
        wins.update(x['shot'] for x in pairs if x['winner']=='3D')
        enough=bool(enough and sum(n>=2 for n in wins.values())>=2 and
                    sum(x['labor']['3D'] for x in pairs)<=sum(x['labor']['2D'] for x in pairs))
    return dict(automatic_approval=False,automatic_alerts=False,
                holdout_review=(blind.get('thresholds_met') is True and
                                blind.get('eligible_for_review') is True and bool(blind.get('evidence'))),
                listened=(sound.get('authorized') is True and sound.get('listened') is True
                          and sound.get('lines')==2 and sound.get('aligned') is True
                          and bool(sound.get('evidence'))),
                audience=(audience.get('authorized') is True and audience.get('unbriefed') is True
                          and bool(audience.get('evidence')) and len(answers)==5
                          and all(len(row)==3 for row in answers)
                          and all(sum(v is True for v in column)>=4 for column in zip(*answers))),
                recommend_3d=enough)


def release_check(record):
    """Fail closed on incomplete receipts. This is a consistency check, not a remote operation."""
    commit=record.get('installed','')
    require(record.get('version')=='v2.3.0' and isinstance(commit,str) and re.fullmatch('[0-9a-f]{40}',commit)
            and commit==record.get('remote')==record.get('peeled'),'Missing or conflicting release version')
    require(record.get('mode') in ('A','B','C') and record.get('reconciled') is True,'Missing evidence')
    expected={f'T{i:02d}-{j}' for i in range(12) for j in range(1,6)}
    optional={'T07-5':'holdout_review','T08-5':'listened','T10-3':'pilot','T10-4':'recommend_3d',
              'T10-5':'audience'}
    rows=record['cases']
    require(set(rows)==expected and all(rows[k]=='pass' for k in expected-optional.keys()),'Mandatory cases')
    flags=capabilities(record['mode'],record.get('proofs',{}))
    pilot=record.get('pilot',{})
    flags['pilot']=record['mode']!='A' and pilot.get('state')=='finished' and pilot.get('phase')=='G3' and \
        pilot.get('first_pass',0)>=9 and pilot.get('denominator')==12 and not pilot.get('missing') and \
        not pilot.get('hard') and not pilot.get('unknown') and bool(pilot.get('evidence'))
    for case,feature in optional.items():
        require(rows[case] in ('pass','unverified','not_applicable','stopped','failed') and
                (rows[case]!='pass' or flags[feature]),'Unproven result '+case)
    if record['mode']!='A':
        require(rows['T10-3']=='pass' or (rows['T10-3'] in ('stopped','failed') and
                pilot.get('state')=='stop' and pilot.get('reasons') and pilot.get('evidence')
                and not pilot.get('unknown')),'Missing trial outcome')
    require(record.get('index_verified') is True and record.get('core_match') is True,'Installation mismatch')
    return dict(commit=commit,mandatory=55,conditional=5,flags=flags,formal_approval=False)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('study',type=Path)
    p.add_argument('report',type=Path)
    p.add_argument('phase',choices=['G1','G2','G3'])
    p.add_argument('out',type=Path)
    p.add_argument('--hard',action='append',default=[])
    a=p.parse_args()
    study,report=read(a.study),read(a.report)
    trial=dict(report['trial'],attempts=report['attempts'])
    result=decide_progress(study,trial,a.phase,report.get('unknown',()),a.hard)
    dump(a.out/'pilot.json',result)
    with (a.out/'pilot.csv').open('x',encoding='utf-8-sig',newline='') as f:
        writer=csv.writer(f)
        writer.writerow(['shot','first_pass','available','formal_approval'])
        for shot,state in trial['first_pass'].items():
            writer.writerow([shot,state,','.join(trial['available'].get(shot,[])),False])
    print(json.dumps(result,ensure_ascii=False))

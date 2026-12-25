"""Decide a group from current ledger evidence, both at reserve and before send."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3

import h3runplan as rp
from h3attempt import key
from h3project import identity, require
from h3trial import inventory
from h3trialrules import decide
from studio import read


def _open(path):
    return sqlite3.connect(Path(path).resolve().as_uri()+'?mode=rw',uri=True,timeout=30)


def _group(plan,name):
    matches=[g for g in plan['groups'] if g['id']==name]
    require(len(matches)==1,'Unknown group '+str(name))
    return matches[0]


def _scope(plan,name):
    related={name}
    for g in reversed(plan['groups']):
        if g['id'] in related:
            related.update(g['after'])
    return [g for g in plan['groups'] if g['id'] in related]


def _rows(plan,ledger,skip=()):
    checked,rows=inventory(Path(ledger))
    require(plan==checked,'Changed plan')
    rows=[r for r in rows if r['key'] not in skip]
    pending=[r['key'] for r in rows if r['status'] not in ('success','failed')]
    require(not pending,'Check unknown dispatches first: '+', '.join(pending))
    return rows


def _load(obj):
    if isinstance(obj,dict):
        return obj
    return read(Path(obj).resolve())


def _review(plan,name,rows,evidence,cut):
    scope=_scope(plan,name)
    ids={s for g in scope for s in g['shots']}
    result=decide(plan,rows,evidence,cut)
    missing=sorted(ids-set(result['available']))
    require(not missing,'Missing usable shots: '+', '.join(missing))
    for g in scope:
        selected={s for item in _scope(plan,g['id']) for s in item['shots']}
        require(sum(result['first_pass'][s]=='pass' for s in selected)>=g['min_pass'],
                'First-pass threshold not reached: '+g['id'])
    facts=[r for r in rows if r['shot'] in ids]
    targets={s:plan['targets'][s] for s in ids}
    policy={k:v for k,v in plan.items() if k not in ('groups','targets','revision','digest')}
    return rp.digest([policy,scope,targets,facts,evidence,cut])


def _dependencies(db,plan,name,rows):
    tokens={}
    for g in _scope(plan,name):
        parent=g['id']
        if parent==name:
            continue
        require(rp._table(db,'group_events'),'Predecessor group not released: '+parent)
        row=db.execute('SELECT rowid,data FROM group_events WHERE name=? ORDER BY rowid DESC LIMIT 1',
                       (parent,)).fetchone()
        require(row,'Group not released: '+parent)
        record=json.loads(row[1])
        require(record['action']=='grant','Group reopened: '+parent)
        proof=record['proof']
        expected={k:tokens[k] for k in proof['parents']}
        require(expected==proof['parents'],'Parent release changed')
        for field in ('evidence','cut'):
            if proof[field+'_file']:
                require(_load(proof[field+'_file'])==proof[field],'Review input changed')
        require(_review(plan,parent,rows,proof['evidence'],proof['cut'])==proof['fingerprint'],
                'Group evidence changed: '+parent)
        tokens[parent]=row[0]
    return tokens


def _event(db,plan,name,actor,reason,action,proof=None):
    require(isinstance(actor,str) and actor.strip() and isinstance(reason,str) and reason.strip(),
            'Provide operator and decision reason')
    db.execute("""CREATE TABLE IF NOT EXISTS group_events(
                name TEXT, data TEXT, stamp TEXT DEFAULT CURRENT_TIMESTAMP)""")
    record=dict(revision=plan['revision'],digest=plan['digest'],action=action,
                actor=actor,reason=reason,proof=proof)
    return db.execute('INSERT INTO group_events(name,data) VALUES(?,?)',
                      (name,json.dumps(record,allow_nan=False))).lastrowid


def grant(ledger,group,evidence,cut,actor,reason):
    """Release this completed group, without recording any content approval."""
    with closing(_open(ledger)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        plan=rp.writable(db)
        require(plan,'Missing registered plan')
        _group(plan,group)
        rows=_rows(plan,ledger)
        parents=_dependencies(db,plan,group,rows)
        ev,edit=_load(evidence),_load(cut)
        proof=dict(parents=parents,evidence=ev,cut=edit,
                   evidence_file=None if isinstance(evidence,dict) else str(Path(evidence).resolve()),
                   cut_file=None if isinstance(cut,dict) else str(Path(cut).resolve()),
                   fingerprint=_review(plan,group,rows,ev,edit))
        return _event(db,plan,group,actor,reason,'grant',proof)


def revoke(ledger,group,actor,reason):
    with closing(_open(ledger)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        plan=rp.current(db)
        require(plan,'Missing registered plan')
        _group(plan,group)
        return _event(db,plan,group,actor,reason,'revoke')


def _requirements(plan,rows):
    remaining={shot:[1,t['images']] for shot,t in plan['targets'].items()}
    for row in rows:
        sid=row['shot']
        if row.get('purpose')=='primary' and row['key'].split('/')[1]==plan['targets'][sid]['take']:
            if row['video']:
                remaining[sid][0]=0
            remaining[sid][1]=max(0,remaining[sid][1]-row['images'])
    return remaining


def explain_gate(plan,ledger,group):
    """Read-only preflight for a group. Actual job fields are checked again in reserve_batch."""
    reasons=[]
    pending=[]
    try:
        with closing(_open(ledger)) as db:
            db.execute('BEGIN')
            p=rp.writable(db)
            require(p and p==rp.validate_plan(plan),'Wrong plan or ledger')
            g=_group(p,group)
            rows=_rows(p,ledger)
            _dependencies(db,p,group,rows)
            remain=_requirements(p,rows)
            pending=[s for s in g['shots'] if remain[s][0]]
            require(sum(t['video'] for t in rows)<p['video'] or
                    sum(t['images'] for t in rows)<p['images'],'No remaining allowance')
    except (KeyError,ValueError,TypeError,OSError,sqlite3.Error) as error:
        reasons.append(str(error))
    return dict(allowed=not reasons,reasons=reasons,group=group,
                next_group=not reasons and bool(pending),pending=pending)


def preflight(db,plan,ledger,incoming,context,skip=()):
    """Called with BEGIN IMMEDIATE. Reject legacy or direct APIs for a registered ledger."""
    bound=any('_runplan' in src for src in context or [])
    if not plan:
        require(not bound,'No registered plan on this ledger')
        return None
    require(context and len(context)==len(incoming),'Use a bound packed batch')
    if rp._table(db,'registered_location'):
        active=db.execute('SELECT location FROM registered_location').fetchone()[0]
        require(Path(active).resolve()==Path(ledger).resolve(),'Use the active ledger, not a copy')
    rows=_rows(plan,ledger,skip)
    owner={s:g['id'] for g in plan['groups'] for s in g['shots']}
    gids=set()
    batch=[]
    for (who,v,n),src in zip(incoming,context):
        require(src.get('_runplan')==rp.binding(plan),'Wrong or stale runplan binding')
        require(identity(src['identity'])==identity(who),'Mismatched registered identity')
        shot=who['shot_id']
        require(shot in owner,'Unknown registered shot')
        gids.add(owner[shot])
        t=plan['targets'][shot]
        if who['purpose']=='primary':
            require(who['take_id']==t['take'],'Unexpected primary take')
        else:
            require(who['take_id']!=t['take'] and isinstance(src.get('reason'),str)
                    and src['reason'].strip(),'New alternative needs a distinct take and reason')
        if v and who['purpose']=='repair':
            require(any(r['video'] and r['shot']==shot and r['purpose']=='primary' for r in rows),
                    'Repair requires a primary attempt')
        batch.append(dict(video=v,images=n,key=key(who),shot=shot,purpose=who['purpose']))
    require(len(gids)==1,'Cannot mix groups')
    group=gids.pop()
    parents=_dependencies(db,plan,group,rows)
    remaining=_requirements(plan,rows+batch)
    for i,bucket in enumerate(['video','images']):
        used=sum(x[bucket] for x in rows+batch)
        hold=sum(v[i] for v in remaining.values())
        require(used+hold<=plan[bucket],'Insufficient '+bucket+' to protect remaining primary shots')
    limit=plan.get('max_video_per_shot')
    if limit is not None:
        require(type(limit) is int and limit>0 and
                all(sum(r['video'] for r in rows+batch if r['shot']==s)<=limit for s in owner),
                'Per-shot video limit reached')
    return dict(parents=parents,group=group,revision=plan['revision'],digest=plan['digest'])


def remember(db,rid,context,rows,state,request_sha):
    if not state:
        return
    db.execute('CREATE TABLE IF NOT EXISTS dispatch_gate(reservation TEXT PRIMARY KEY,data TEXT)')
    metadata=[{k:src[k] for k in ('_runplan','identity','reason') if k in src} for src in context]
    data=dict(sources=metadata,rows=rows,approval=state,request=request_sha)
    db.execute('INSERT INTO dispatch_gate VALUES(?,?)',(rid,json.dumps(data)))


def before_send(db,path,rid,batch):
    p=rp.writable(db)
    if not p:
        return
    require(rp._table(db,'dispatch_gate'),'Missing release')
    row=db.execute('SELECT data FROM dispatch_gate WHERE reservation=?',(rid,)).fetchone()
    require(row,'Missing release')
    saved=json.loads(row[0])
    from h3project import digest
    require(digest(Path(batch[0][4])/'request.zip')==saved['request'],'Packed request changed')
    now=preflight(db,p,path,saved['rows'],saved['sources'],[item[0] for item in batch])
    require(saved['approval']==now,'Group decision changed before dispatch')


if __name__=='__main__':
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('ledger',type=Path)
    ap.add_argument('group')
    ap.add_argument('--actor',required=True)
    ap.add_argument('--reason',required=True)
    ap.add_argument('--revoke',action='store_true')
    ap.add_argument('--reviews',type=Path)
    ap.add_argument('--cut',type=Path)
    a=ap.parse_args()
    if a.revoke:
        print(revoke(a.ledger,a.group,a.actor,a.reason))
    else:
        require(a.reviews and a.cut,'Provide --reviews and --cut')
        print(grant(a.ledger,a.group,a.reviews,a.cut,a.actor,a.reason))

"""Versioned shooting plans. Imports never upgrade a legacy database in place."""
import argparse
from contextlib import closing
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory

from h3project import ident, require
from h3ids import verified_attempt


def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,allow_nan=False,
                                     separators=(',',':')).encode()).hexdigest()


def unique(items, field, empty=False):
    require(isinstance(items,list) and (empty or items) and
            all(isinstance(v,str) and v.strip() for v in items) and
            len(set(items))==len(items),'Invalid '+field)


def validate_plan(plan):
    require(type(plan) is dict,'Expected a plan')
    p=deepcopy(plan)
    claimed=p.pop('digest',None)
    for name in ['project','sequence','ledger_id']:
        ident(p.get(name))
    for name,minimum in [('revision',1),('video',1),('images',0)]:
        require(type(p.get(name)) is int and p[name]>=minimum,'Invalid '+name)
    require(isinstance(p.get('authorization'),str) and p['authorization'].strip(),'Missing authorization')
    unique(p.get('shots'),'shots')
    shots=set(p['shots'])
    require(p['video']>=len(shots),'Insufficient video budget')
    require(isinstance(p.get('targets'),dict) and set(p['targets'])==shots,'Wrong targets')
    for shot,t in p['targets'].items():
        ident(shot)
        require(isinstance(t,dict) and t.get('take'),shot+' missing take')
        ident(t['take'])
        for key,minimum in [('frames',1),('images',0)]:
            require(type(t.get(key)) is int and t[key]>=minimum,shot+' invalid '+key)
        unique(t.get('events'),shot+' events',True)
    require(sum(t['images'] for t in p['targets'].values())<=p['images'],'Insufficient images')
    groups={}
    used=[]
    require(isinstance(p.get('groups'),list) and p['groups'],'Invalid groups')
    for g in p['groups']:
        require(isinstance(g,dict),'Invalid group')
        name=ident(g.get('id'))
        require(name not in groups,'Duplicate group id')
        groups[name]=g
        unique(g.get('shots'),name+' shots')
        used.extend(g['shots'])
        unique(g.get('after'),name+' after',True)
        g['after'].sort()
        g.setdefault('min_pass',0)
    require(len(used)==len(shots) and set(used)==shots,'Unknown or duplicate group shots')
    require(all(set(g['after'])<=groups.keys() for g in groups.values()),'Invalid group after')
    index={}
    while len(index)<len(groups):
        ready=[k for k,g in groups.items() if k not in index and set(g['after'])<=index.keys()]
        require(ready,'Group dependency cycle')
        for key in sorted(ready):
            g=groups[key]
            index[key]=set(g['shots']).union(*(index[x] for x in g['after']))
            require(type(g['min_pass']) is int and 0<=g['min_pass']<=len(index[key]),'Invalid min_pass')
    p['groups']=[groups[k] for k in index]
    checksum=digest(p)
    require(claimed is None or claimed==checksum,'Plan digest mismatch')
    return dict(p,digest=checksum)


def _table(db,name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(name,)).fetchone()


def current(db):
    if not _table(db,'runplans'):
        return None
    row=db.execute('SELECT data FROM runplans ORDER BY revision DESC LIMIT 1').fetchone()
    require(row,'Missing registered plan')
    item=validate_plan(json.loads(row[0]))
    _check_limits(db,item)
    return item


def _check_limits(db,p):
    old=json.loads(db.execute('SELECT data FROM plan WHERE id=1').fetchone()[0])
    require(all(old[k]==p[k] for k in ['project','sequence','images','video','shots']),
            'Wrong project, sequence, shots or limits')


def writable(db):
    plan=current(db)
    if plan:
        require(not db.execute('SELECT 1 FROM unresolved LIMIT 1').fetchone(),'Migration unresolved')
    return plan


def _install(db,p,migration=False):
    _check_limits(db,p)
    old=current(db)
    if old==p:
        return old
    if old:
        require(p['ledger_id']==old['ledger_id'] and p['revision']==old['revision']+1,
                'Wrong ledger_id or revision')
    else:
        require(migration or not db.execute('SELECT 1 FROM tasks LIMIT 1').fetchone(),
                'Migrate active ledgers on a copy')
    db.execute('CREATE TABLE IF NOT EXISTS runplans(revision INTEGER PRIMARY KEY, data TEXT)')
    db.execute('CREATE TABLE IF NOT EXISTS unresolved(attempt TEXT PRIMARY KEY, reason TEXT)')
    db.execute('INSERT INTO runplans VALUES(?,?)',(p['revision'],json.dumps(p,sort_keys=True)))
    return p


def binding(plan):
    p=validate_plan(plan)
    return {k:p[k] for k in ('ledger_id','revision','digest')}


def _location(db,path):
    location=str(Path(path).resolve())
    db.execute('CREATE TABLE IF NOT EXISTS registered_location(location TEXT)')
    old=db.execute('SELECT location FROM registered_location').fetchone()
    if old:
        require(old[0]==location,'Register a revision on the original ledger only')
    else:
        db.execute('INSERT INTO registered_location VALUES(?)',(location,))


def register(path,plan):
    p=validate_plan(plan)
    with closing(sqlite3.connect(Path(path).resolve().as_uri()+'?mode=rw',uri=True)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        _location(db,path)
        return _install(db,p)


def migrate_copy(old,plan,out):
    p=validate_plan(plan)
    old,out=Path(old).resolve(),Path(out).resolve()
    require(old!=out,'Never overwrite original')
    out.parent.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory(dir=out.parent) as tmp:
        temp=Path(tmp)/'copy.sqlite'
        with closing(sqlite3.connect(old.as_uri()+'?mode=ro',uri=True)) as src, \
                closing(sqlite3.connect(temp)) as db:
            src.backup(db)
            db.execute('PRAGMA journal_mode=DELETE')
            require(not _table(db,'runplans'),'Source already registered')
            rows=db.execute('SELECT * FROM tasks ORDER BY rowid').fetchall()
            fingerprint=digest([p,rows,db.execute('SELECT data FROM plan').fetchall()])
            if out.exists():
                with closing(sqlite3.connect(out.as_uri()+'?mode=ro',uri=True)) as previous:
                    require(_table(previous,'migration'),'Existing destination')
                    prior=json.loads(previous.execute('SELECT report FROM migration').fetchone()[0])
                    require(prior['source']==fingerprint and current(previous)==p and
                            previous.execute('SELECT * FROM tasks ORDER BY rowid').fetchall()==rows,
                            'Existing migration differs')
                    return prior
            with db:
                db.execute('BEGIN IMMEDIATE')
                _location(db,out)
                _install(db,p,True)
                conflicts=[]
                for key,shot,video,images,output,_ in rows:
                    require(type(images) is int and 0<=images<=2 and video in [0,1] and video+images,
                            'Invalid historical charge')
                    try:
                        verified_attempt(p,key,shot,video,Path(output))
                    except (ValueError,KeyError,TypeError,OSError,IndexError) as err:
                        db.execute('INSERT INTO unresolved VALUES(?,?)',(key,str(err)))
                        conflicts.append(key)
                count=db.execute('SELECT count(*) FROM tasks').fetchone()[0]
                video=p['video']-sum(row[2] for row in rows)
                images=p['images']-sum(row[3] for row in rows)
                require(count==len(rows) and min(video,images)>=0,'Invalid migration balance')
                result=dict(source=fingerprint,before=len(rows),after=count,conflicts=conflicts,
                            remaining_video=video,remaining_images=images,revision=p['revision'])
                db.execute('CREATE TABLE migration(report TEXT)')
                db.execute('INSERT INTO migration VALUES(?)',(json.dumps(result),))
            require(db.execute('PRAGMA integrity_check').fetchone()==('ok',),'Invalid copy')
        (os.rename if os.name=="nt" else os.link)(temp,out)  # atomic publication without replacing a concurrent import
        return result


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('ledger',type=Path)
    parser.add_argument('plan',type=Path)
    parser.add_argument('--copy',type=Path)
    args=parser.parse_args()
    plan=json.loads(args.plan.read_text(encoding='utf-8-sig'))
    print(json.dumps(migrate_copy(args.ledger,plan,args.copy) if args.copy else register(args.ledger,plan),
                     ensure_ascii=False))

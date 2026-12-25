"""Local production limits. Charge a request once before dispatch, never on fetch."""
import argparse
import json
from pathlib import Path
import sqlite3
from contextlib import closing
from datetime import datetime, timezone

from h3project import identity, require
from studio import prepare_jobs, launch


def connect(path):
    con = sqlite3.connect(path,timeout=30)
    con.execute("CREATE TABLE IF NOT EXISTS plan (id INTEGER PRIMARY KEY CHECK(id=1), data TEXT NOT NULL)")
    con.execute("""CREATE TABLE IF NOT EXISTS tasks (
        attempt TEXT PRIMARY KEY, shot TEXT, video INTEGER, images INTEGER, output TEXT, stamp TEXT)""")
    return con


def initialize(path, project, sequence, shots, video, images):
    require(project and sequence and shots and len(set(shots))==len(shots), 'Expected distinct shot IDs')
    require(type(video) is int and type(images) is int and video>=len(shots) and images>=0,'Invalid limits')
    plan=dict(project=project, sequence=sequence, shots=shots, video=video, images=images)
    with closing(connect(path)) as db, db:
        db.execute('INSERT INTO plan VALUES (1,?)',(json.dumps(plan),))


def summary(db):
    data=db.execute('SELECT data FROM plan').fetchone()
    require(data,'Initialize the production budget first')
    plan=json.loads(data[0])
    rows=db.execute('SELECT shot,video,images FROM tasks').fetchall()
    return dict(plan=plan, video=sum(v for _,v,_ in rows),images=sum(n for _,_,n in rows),
                pending=sorted(set(plan['shots'])-{s for s,v,_ in rows if v}))


def reserve(path, jobs, stage, out):
    prepared,_,identities,_=prepare_jobs(jobs)
    return reserve_prepared(path,prepared,identities,stage,out)


def reserve_prepared(path, jobs, identities, stage, out):
    require(jobs and stage in ('frames','all') and not out.exists(), 'Choose a new output folder')
    require(identities,'Add a project identity to every budgeted job')
    rows=[]
    for j,_ in jobs:
        ids=identities[j['prefix']]
        images={'first_frame':1,'first_last_frame':2,'existing_first_generate_last_frame':1}.get(j['mode'],0)
        require(stage=='all' or images>0,'No requested image in this job')
        rows.append((ids, int(stage=='all'),images))
    return reserve_batch(path,rows,out)


def reserve_batch(path, rows, out):
    """Reserve a batch with remote assets. Callers verify the compiled identity again at dispatch."""
    require(rows and not Path(out).exists(), 'Use a new batch output')
    with closing(connect(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        plan=summary(db)['plan']
        for who,v,n in rows:
            require(type(v) is int and type(n) is int and v in (0,1) and 0<=n<=2 and v+n>0,
                    'Invalid attempt count')
            who=identity(who)
            shot=who['shot_id']
            require((who['project_id'],who['sequence_id'])==(plan['project'],plan['sequence']) and
                    shot in plan['shots'],'Wrong production or shot')
            key = '/'.join([shot,who['take_id'],who['attempt_id']])
            require(not db.execute('SELECT 1 FROM tasks WHERE attempt=?',(key,)).fetchone(),
                    'Already reserved, check receipt and fetch first: '+key)
            db.execute('INSERT INTO tasks VALUES (?,?,?,?,?,?)',
                       (key,shot,v,n,str(out.resolve()),datetime.now(timezone.utc).isoformat()))
        result=summary(db)
        require(result['images']<=plan['images'],'Image limit reached')
        require(result['video']+len(result['pending'])<=plan['video'],
                'Video limit reached, including remaining shots')
    return result


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('ledger',type=Path)
    sub=ap.add_subparsers(dest='cmd',required=True)
    p=sub.add_parser('init')
    for name in ('project','sequence'):
        p.add_argument('--'+name,required=True)
    for name in ('video','images'):
        p.add_argument('--'+name,required=True,type=int)
    p.add_argument('shots',nargs='+')
    sub.add_parser('status')
    p=sub.add_parser('run')
    p.add_argument('jobs',type=Path,nargs='+')
    p.add_argument('--out',type=Path,required=True)
    p.add_argument('--stage',choices=['frames','all'],default='all')
    p.add_argument('--parallel',type=int,choices=range(1,9),default=4)
    p.add_argument('--gpus',nargs='+',type=int,choices=range(8),default=[])
    p.add_argument('--detach',action='store_true')
    args=ap.parse_args()
    if args.cmd=='init':
        initialize(args.ledger,args.project,args.sequence,args.shots,args.video,args.images)
    elif args.cmd=='run':
        args.film=False
        def charge(jobs,identities,stage,out):
            print(reserve_prepared(args.ledger,jobs,identities,stage,out),flush=True)
        launch(args,before_dispatch=charge)
        return
    with closing(connect(args.ledger)) as db:
        print(json.dumps(summary(db),ensure_ascii=False))


if __name__=='__main__':
    main()

"""Local production limits. Charge a request once before dispatch, never on fetch."""
import argparse
import json
from pathlib import Path
import sqlite3
import zipfile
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
    from h3runplan import current
    active=current(db)
    if active:
        plan=active
    return dict(plan=plan, video=sum(v for _,v,_ in rows),images=sum(n for _,_,n in rows),
                pending=sorted(set(plan['shots'])-{s for s,v,_ in rows if v}))


def reserve(path, jobs, stage, out):
    prepared,_,identities,_=prepare_jobs(jobs)
    return reserve_prepared(path,prepared,identities,stage,out)


def _debit(job, stage, who):
    """Validate the invariant used by worker.render and count actual prompt slots."""
    slots={'first_frame':(True,False), 'first_last_frame':(True,True),
           'existing_first_generate_last_frame':(False,True),
           'existing_first_frame':(False,False), 'existing_first_last_frame':(False,False),
           'ref2va':(False,False)}
    active=(bool(job.get('image_prompt')),bool(job.get('last_image_prompt')))
    require(stage in ('frames','all') and slots.get(job.get('mode'))==active,
            'Unexpected packed charge mode or prompt slots')
    require(stage=='all' or any(active),'No requested image in this job')
    return identity(who),int(stage=='all'),sum(active)


def _packed_rows(staged,tag,rows,packed):
    """The archive, receipt, local metadata and proposed debit must agree exactly."""
    import h3attempt
    from studio import read
    from h3project import digest
    path=staged/'request.zip'
    archive=digest(path)
    receipt=read(staged/'receipt.json')
    local=read(staged/'local-inputs.json')
    verified=[]
    sources=[]
    with zipfile.ZipFile(path) as z:
        require(len(z.namelist())==len(set(z.namelist())) and 'batch.json' in z.namelist(),
                'Duplicate ZIP path or missing packed batch')
        batch=json.loads(z.read('batch.json'))
        require(receipt.get('budgeted') is True and receipt.get('tag')==tag==batch.get('batch_id')
                and all(receipt.get(k)==v for k,v in batch.items()),'Wrong packed batch receipt')
        names=batch['names']
        ids=batch['identities']
        require(len(names)==len(rows)==len(set(names)) and set(names)==set(local)==set(ids),
                'Wrong packed batch members')
        for name,(who,video,images) in zip(names,rows):
            job=json.loads(z.read(name+'/job.json'))
            src=local[name]['job']
            require(job.get('prefix')==name and job['mode']==src.get('mode','first_frame')
                    and identity(src['identity'])==ids[name],'Wrong packed job identity or mode')
            expected=_debit(job,batch['stage'],ids[name])
            require(type(video) is int and type(images) is int and
                    expected==(identity(who),video,images),'Wrong packed charge or task identity')
            sources.append(src)
            verified.append(expected)
    require(h3attempt.recipes(path,ids,batch['stage'])==packed and digest(path)==archive,
            'Wrong packed recipe')
    return verified,sources,archive


def reserve_prepared(path, jobs, identities, stage, out, packed=None, tag=None, staged=None):
    require(jobs and stage in ('frames','all') and not out.exists(), 'Choose a new output folder')
    require(identities,'Add a project identity to every budgeted job')
    rows=[]
    for j,_ in jobs:
        rows.append(_debit(j,stage,identities[j['prefix']]))
    return reserve_batch(path,rows,out,packed,tag,staged)


def failed_attempt(db, who, video):
    """Retry requires a recovered failure matching the original task and batch."""
    from studio import read
    previous = who['retry_of']
    key = '/'.join((who['shot_id'],who['take_id'],previous))
    row = db.execute('SELECT output,video FROM tasks WHERE attempt=?',(key,)).fetchone()
    require(row and row[1]==video,'Retry requires a preceding attempt in this stage')
    path = Path(row[0])
    require((path/'receipt.json').is_file() and (path/'tasks.json').is_file(),
            'Uncertain dispatch. Check status and fetch task records first')
    tag = read(path/'receipt.json')['tag']
    fields = ('project_id','sequence_id','shot_id','take_id')
    matches = [r for r in read(path/'tasks.json')['tasks'] if r.get('batch_id')==tag and
               r.get('attempt_id')==previous and all(r.get(k)==who[k] for k in fields)]
    require(len(matches)==1 and matches[0].get('status')=='failed' and
            matches[0].get('purpose','primary')==who['purpose'],
            'Retry requires a recorded failure for this take')
    import h3attempt
    record=matches[0]
    require(record.get('stage',('all' if video else 'frames'))==('all' if video else 'frames'),
            'Retry stage mismatch')
    h3attempt.update(db,key,record,tag)
    return key


def reserve_batch(path, rows, out, packed=None, tag=None, staged=None):
    """Reserve a batch with remote assets. Callers verify the compiled identity again at dispatch."""
    require(rows and not Path(out).exists(), 'Use a new batch output')
    require(Path(path).is_file(),'Initialize the production budget first')
    with closing(connect(path)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        import h3attempt
        from uuid import uuid4
        rid=uuid4().hex
        h3attempt.schema(db)
        from h3runplan import writable
        registered=writable(db)
        import h3gate
        sources=None
        archive=None
        if staged:
            rows,sources,archive=_packed_rows(Path(staged),tag,rows,packed)
        approval=h3gate.preflight(db,registered,path,rows,sources)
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
            if 'retry_of' in who:
                prior=failed_attempt(db,who,v)
                db.execute('CREATE TABLE IF NOT EXISTS retries (previous TEXT PRIMARY KEY, next TEXT UNIQUE)')
                require(not db.execute('SELECT 1 FROM retries WHERE previous=?',(prior,)).fetchone(),
                        'Previous attempt already retried. Check status before trying again')
                db.execute('INSERT INTO retries VALUES (?,?)',(prior,key))
            db.execute('INSERT INTO tasks VALUES (?,?,?,?,?,?)',
                       (key,shot,v,n,str(out.resolve()),datetime.now(timezone.utc).isoformat()))
            h3attempt.insert(db,who,v,packed,rid,plan.get('revision'),tag)
        h3gate.remember(db,rid,sources,rows,approval,archive)
        result=summary(db)
        result['reservation_id']=rid
        require(result['images']<=plan['images'],'Image limit reached')
        require(result['video']+len(result['pending'])<=plan['video'],
                'Video limit reached, including remaining shots')
    return result


class LedgerCharge:
    def __init__(self,ledger):
        self.ledger=Path(ledger).resolve()
        require(self.ledger.is_file(),'Initialize the production budget first')

    def __call__(self,jobs,identities,stage,out,staged):
        import h3attempt
        from studio import read,save
        receipt=read(staged/'receipt.json')
        packed=h3attempt.recipes(staged/'request.zip',identities,stage)
        state=reserve_prepared(self.ledger,jobs,identities,stage,out,packed,receipt['tag'],staged)
        save(staged/'reservation.json',dict(ledger=str(self.ledger),reservation_id=state['reservation_id']))
        print(json.dumps(state,ensure_ascii=False),flush=True)
        return state


def charge_dispatch(ledger):
    return LedgerCharge(ledger)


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
    p.add_argument('--reuse',action='append',type=Path,default=[])
    p.add_argument('--detach',action='store_true')
    args=ap.parse_args()
    if args.cmd=='init':
        initialize(args.ledger,args.project,args.sequence,args.shots,args.video,args.images)
    elif args.cmd=='run':
        args.film=False
        launch(args)
        return
    require(args.ledger.is_file(),'Initialize the production budget first')
    with closing(connect(args.ledger)) as db:
        print(json.dumps(summary(db),ensure_ascii=False))


if __name__=='__main__':
    main()

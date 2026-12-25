"""A batch is charged once before send. A timeout is not evidence of failure."""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import zipfile

from h3project import identity, require
from studio import read


def key(who):
    return '/'.join(who[k] for k in ('shot_id','take_id','attempt_id'))


def recipes(path,identities,stage):
    """Match worker.py's recipe hash over job parameters and exact packed bytes."""
    result={}
    with zipfile.ZipFile(path) as z:
        code={x:hashlib.sha256(z.read(x)).hexdigest() for x in ['worker.py','stills.py']}
        for name,who in identities.items():
            job=json.loads(z.read(name+'/job.json'))
            data={k:v for k,v in job.items() if k!='prefix'}
            h=hashlib.sha256(json.dumps(data,sort_keys=True).encode())
            root=name+'/input/'
            for item in sorted(z.namelist()):
                if item.startswith(root) and item!=root:
                    h.update(item[len(root):].encode())
                    h.update(hashlib.sha256(z.read(item)).digest())
            result[key(who)]=dict(recipe=h.hexdigest(),stage=stage,code=code)
    return result


def schema(db):
    db.execute("""CREATE TABLE IF NOT EXISTS dispatches(
        attempt TEXT PRIMARY KEY, reservation TEXT, recipe TEXT, state TEXT, purpose TEXT,
        predecessor TEXT, revision INTEGER, details TEXT)""")
    db.execute("""CREATE TABLE IF NOT EXISTS debit_events(
        reservation TEXT, attempt TEXT, state TEXT, note TEXT, stamp TEXT DEFAULT CURRENT_TIMESTAMP)""")
    db.execute("""CREATE TABLE IF NOT EXISTS voided(
        reservation TEXT, attempt TEXT, history TEXT, PRIMARY KEY(reservation,attempt))""")


def log(db,rid,k,state,note):
    db.execute('INSERT INTO debit_events(reservation,attempt,state,note) VALUES(?,?,?,?)',
               (rid,k,state,note))


def classify_attempt(job,packed,prior):
    """The execution stage is part of the root, unlike the caller's attempt number."""
    who=identity(job)
    if who.get('retry_of'):
        predecessor='/'.join([who['shot_id'],who['take_id'],who['retry_of']])
        parent=next((p for p in prior if p['key']==predecessor),None)
        require(parent and parent['state']=='failed','Retry needs recorded failure')
        require(not parent.get('predecessor'),'Only one retry per root')
        require(parent['purpose']==who['purpose'],'Retry changed purpose')
        require(parent.get('packed')==packed,'Changed recipe requires a different take')
        return 'retry',predecessor
    require(not prior,'Same take already used, specify retry_of or a different take. Preserve remaining shots')
    return who['purpose'],None


def insert(db,who,video,packed,rid,revision,tag=None):
    """Run after inserting the debit, inside the same immediate transaction."""
    k=key(who)
    prior=[]
    for old,state,purpose,previous,details in db.execute("""
            SELECT t.attempt,d.state,d.purpose,d.predecessor,d.details FROM tasks t
            LEFT JOIN dispatches d ON d.attempt=t.attempt
            WHERE t.shot=? AND t.video=? AND t.attempt!=?""",(who['shot_id'],video,k)):
        if old.rsplit('/',1)[0]==k.rsplit('/',1)[0]:
            info=json.loads(details) if details else {}
            prior.append(dict(key=old,state=state,purpose=purpose,predecessor=previous,
                              packed=info.get('packed')))
    config=packed[k] if packed is not None else None
    kind,predecessor=classify_attempt(who,config,prior)
    details=json.dumps(dict(kind=kind,packed=config,tag=tag),sort_keys=True)
    state='reserved' if packed is not None else 'sent'
    db.execute('INSERT INTO dispatches VALUES(?,?,?,?,?,?,?,?)',
               (k,rid,(config or {}).get('recipe'),state,who['purpose'],predecessor,revision,details))
    log(db,rid,k,state,details)


def batch(db,rid):
    return db.execute("""SELECT d.attempt,d.state,d.predecessor,d.details,t.output,t.shot,t.video,t.images
                      FROM dispatches d JOIN tasks t ON d.attempt=t.attempt
                      WHERE d.reservation=?""",(rid,)).fetchall()


def _open(ledger):
    return sqlite3.connect(Path(ledger).resolve().as_uri()+'?mode=rw',uri=True,timeout=30)


def inspect(ledger,rid):
    with closing(_open(ledger)) as db:
        rows=batch(db,rid)
        if rows:
            return [dict(key=r[0],state=r[1],details=json.loads(r[3]),output=r[4]) for r in rows]
        return [dict(key=k,state='void',history=json.loads(h)) for k,h in
                db.execute('SELECT attempt,history FROM voided WHERE reservation=?',(rid,))]


def mark_sent(ledger,rid):
    """Commit uncertainty before any external operation. Repeating a send is forbidden."""
    with closing(_open(ledger)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        rows=batch(db,rid)
        require(rows and all(r[1]=='reserved' for r in rows),'Stale reservation')
        import h3gate
        h3gate.before_send(db,ledger,rid,rows)
        db.execute("UPDATE dispatches SET state='sent' WHERE reservation=?",(rid,))
        for r in rows:
            log(db,rid,r[0],'sent','Check receipt before retry')


def void_unsent(ledger,rid,actor,reason):
    """No code may dispatch until mark_sent commits. Preserve all voided records separately."""
    require(actor.strip() and reason.strip(),'Actor and reason required')
    with closing(_open(ledger)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        rows=batch(db,rid)
        require(rows and all(r[1]=='reserved' for r in rows),'Only never-sent reservations can be voided')
        for k,state,previous,details,out,shot,v,n in rows:
            require(not (Path(out)/'tasks.json').exists(),'Found a task receipt, investigate')
            debit=db.execute('SELECT * FROM tasks WHERE attempt=?',(k,)).fetchone()
            full=db.execute('SELECT * FROM dispatches WHERE attempt=?',(k,)).fetchone()
            history=json.dumps(dict(debit=debit,dispatch=full,actor=actor,reason=reason))
            db.execute('INSERT INTO voided VALUES(?,?,?)',(rid,k,history))
            if previous:
                db.execute('DELETE FROM retries WHERE previous=? AND next=?',(previous,k))
            db.execute('DELETE FROM tasks WHERE attempt=?',(k,))
            db.execute('DELETE FROM dispatches WHERE attempt=?',(k,))
            log(db,rid,k,'void',history)


def update(db,k,task,tag):
    """Match the original batch and packed image/parameter fingerprint if provided."""
    row=db.execute('SELECT reservation,state,recipe,purpose,details FROM dispatches WHERE attempt=?',
                   (k,)).fetchone()
    require(row,'Legacy retry without verified execution chain')
    rid,state,recipe,purpose,details=row
    data=json.loads(details)
    require(data['tag'] in (None,tag) and task['batch_id']==tag,'Wrong dispatch batch')
    require(task.get('purpose','primary')==purpose,'Wrong purpose')
    if task.get('recipe_sha256') and recipe:
        require(task['recipe_sha256']==recipe,'Receipt recipe mismatch')
    status=task['status']
    require(status in ('success','failed') and state in ('sent',status),'Conflicting outcome')
    if status!=state:
        db.execute('UPDATE dispatches SET state=? WHERE attempt=?',(status,k))
        log(db,rid,k,status,tag)


def reconcile(receipt,ledger):
    """Read only verified outcomes for this folder. Repeated fetches are idempotent."""
    folder=Path(receipt).resolve()
    if folder.is_file():
        folder=folder.parent
    tag=read(folder/'receipt.json')['tag']
    tasks=read(folder/'tasks.json')['tasks']
    with closing(_open(ledger)) as db, db:
        db.execute('BEGIN IMMEDIATE')
        plan=json.loads(db.execute('SELECT data FROM plan').fetchone()[0])
        rows=dict(db.execute('SELECT attempt,video FROM tasks WHERE output=?',(str(folder),)))
        require(rows and len(rows)==len(tasks),'Wrong output or count')
        for task in tasks:
            who=identity(task)
            k=key(who)
            require(k in rows and (who['project_id'],who['sequence_id'])==
                    (plan['project'],plan['sequence']),'Wrong task')
            require(task['stage']==('all' if rows.pop(k) else 'frames'),'Wrong task stage')
            update(db,k,task,tag)
    return len(tasks)


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('ledger',type=Path)
    p.add_argument('folder',type=Path)
    a=p.parse_args()
    print(reconcile(a.folder,a.ledger))

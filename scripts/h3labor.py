"""Record human work against a specific production attempt, with a correction trail."""
import argparse
from contextlib import closing
import json
import math
from pathlib import Path
import sqlite3
import time

from h3ids import execution, unique
from studio import read, require


PHASES = ('筛图','修图','审片','剪辑','返工')


def history(db):
    return [dict(row) for row in db.execute('SELECT * FROM records ORDER BY id')]


def replay(rows):
    sessions, open_by_actor = {}, {}
    for row in rows:
        who, step = row['actor'], row['action']
        require(isinstance(who,str) and who.strip() and math.isfinite(row['stamp']), 'Missing actor/time')
        if step=='start':
            require(who not in open_by_actor, 'Stop the running timer first')
            require(row['phase'] in PHASES and row['id'] not in sessions, 'Invalid session')
            open_by_actor[who] = row['id']
            sessions[row['id']] = dict(actor=who,task=row['task'],phase=row['phase'],start=row['stamp'],
                                       stop=None,minutes=None,corrections=[])
        else:
            session = sessions.get(row['session'])
            require(session and session['actor']==who, 'Check operator and start ID')
            if step=='stop':
                require(open_by_actor.get(who)==row['session'] and row['stamp']>=session['start'],
                        'Not running or clock moved backwards')
                del open_by_actor[who]
                session.update(stop=row['stamp'],minutes=(row['stamp']-session['start'])/60)
            else:
                value = row['minutes']
                require(step=='correct' and session['stop'] is not None and
                        type(value) in (int,float) and math.isfinite(value) and value>=0 and
                        isinstance(row['reason'],str) and row['reason'].strip(),
                        'Correct a closed session with total minutes and a reason')
                session['corrections'].append(dict(before=session['minutes'],after=value,
                                                   stamp=row['stamp'],reason=row['reason']))
                session['minutes'] = value
    return sessions


def key(row):
    return '/'.join((*execution(row),row['batch_id']))


def record(path, actor, action, task=None, phase=None, session=None, minutes=None, reason=None, clock=time.time):
    require(action in ('start','stop','correct'),'Unexpected action')
    require(action=='start' or path.is_file(),'Missing timer file')
    with closing(sqlite3.connect(path,timeout=30)) as db, db:
        db.row_factory=sqlite3.Row
        db.execute('BEGIN IMMEDIATE')
        db.execute("""CREATE TABLE IF NOT EXISTS records (
            id INTEGER PRIMARY KEY, stamp REAL NOT NULL, actor TEXT, action TEXT,
            task TEXT, phase TEXT, session INTEGER, minutes REAL, reason TEXT)""")
        entry = db.execute('INSERT INTO records VALUES (NULL,?,?,?,?,?,?,?,?)',
                           (clock(),actor,action,key(task) if task else None,phase,session,minutes,reason))
        sessions = replay(history(db))
        return entry.lastrowid, sessions[entry.lastrowid if action=='start' else session]


def attach(records, path):
    """Do not modify the returned receipts or sum a recorded total twice."""
    with closing(sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        db.row_factory=sqlite3.Row
        sessions = replay(history(db))
    work = {key(row):dict(row) for row in unique(records['tasks'])}
    by_shot, running = {}, []
    for sid,item in sessions.items():
        task = work.get(item['task'])
        require(task is not None and not task.get('reused'),'Timer references another or missing task')
        require(task.get('manual_minutes') is None,'Task already has a manual total')
        if item['stop'] is None:
            running.append(sid)
            continue
        table = by_shot.setdefault(task['shot_id'],{})
        for summary in (table,task.setdefault('manual_phases',{})):
            name = item['phase']
            summary[name] = summary.get(name,0)+item['minutes']
    for task in work.values():
        if task.get('manual_phases'):
            task['manual_minutes'] = sum(task['manual_phases'].values())
    report = dict(sessions=sessions,by_shot=by_shot,running=running)
    return dict(records,tasks=[work[key(r)] for r in records['tasks']]),report


def main():
    ap=argparse.ArgumentParser(description=__doc__)
    ap.add_argument('path',type=Path)
    ap.add_argument('--actor',required=True)
    cmd=ap.add_subparsers(dest='action',required=True)
    start=cmd.add_parser('start')
    start.add_argument('tasks',type=Path)
    start.add_argument('prefix')
    start.add_argument('phase',choices=PHASES)
    cmd.add_parser('stop').add_argument('session',type=int)
    fix=cmd.add_parser('correct')
    fix.add_argument('session',type=int)
    fix.add_argument('minutes',type=float)
    fix.add_argument('--reason',required=True)
    args=vars(ap.parse_args())
    if args['action']=='start':
        items = unique(read(args.pop('tasks'))['tasks'])
        prefix = args.pop('prefix')
        found = [row for row in items if row.get('prefix')==prefix]
        require(len(found)==1,'Use tasks.json from a single batch and a unique prefix')
        args['task'] = found[0]
    print(json.dumps(record(**args),ensure_ascii=False))


if __name__=='__main__':
    main()

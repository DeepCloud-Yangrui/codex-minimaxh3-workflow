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


PHASES = ('筛图','修图','审片','剪辑','返工','试拍','修订')


def history(db):
    return [dict(row) for row in db.execute('SELECT * FROM records ORDER BY id')]


def replay(rows):
    sessions, open_by_actor, clocks = {}, {}, {}
    for row in rows:
        who, step, now = row['actor'], row['action'], row['stamp']
        require(isinstance(who,str) and who.strip() and math.isfinite(now), 'Missing actor/time')
        require(now >= clocks.get(who, now), 'Clock moved backwards or overlapping actor time')
        clocks[who] = now
        if step=='start':
            require(who not in open_by_actor, 'Stop the running timer first')
            require(row['phase'] in PHASES and row['id'] not in sessions, 'Invalid session')
            open_by_actor[who] = row['id']
            sessions[row['id']] = dict(actor=who, task=row['task'], phase=row['phase'], start=now,
                                       active=now, intervals=[], cancelled=None,
                                       stop=None, minutes=None, corrections=[])
            continue
        sid = row['session']
        item = sessions.get(sid)
        require(item and item['actor']==who and not item['cancelled'], 'Check operator and start ID')
        if step in ('cancel', 'correct'):
            reason = row['reason']
            require(isinstance(reason,str) and reason.strip(), 'Need a reason')
            if step == 'correct':
                value = row['minutes']
                require(item['stop'] is not None and type(value) in (int,float)
                        and math.isfinite(value) and value>=0, 'Correct a closed session only')
                item['corrections'].append(dict(before=item['minutes'], after=value, stamp=now, reason=reason))
                item['minutes'] = value
            else:
                item['cancelled'] = dict(stamp=now, reason=reason)
                if open_by_actor.get(who) == sid:
                    del open_by_actor[who]
            continue
        if step == 'resume':
            require(item['active'] is None and item['stop'] is None and who not in open_by_actor,
                    'Resume only a paused session after stopping other active work')
            item['active'] = now
            open_by_actor[who] = sid
            continue
        require(step in ('pause', 'stop') and item['stop'] is None, 'Invalid action for closed session')
        if item['active'] is not None:
            require(open_by_actor.get(who) == sid, 'Not running')
            item['intervals'].append([item['active'], now])
            item['active'] = None
            del open_by_actor[who]
        else:
            require(step == 'stop', 'Already paused')
        if step=='stop':
            item.update(stop=now, minutes=sum(b-a for a,b in item['intervals'])/60)
    return sessions


def key(row):
    return '/'.join((*execution(row),row['batch_id']))


def record(path, actor, action, task=None, phase=None, session=None, minutes=None, reason=None, clock=time.time):
    require(action in ('start','stop','pause','resume','correct','cancel'),'Unexpected action')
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
    by_shot, running, cancelled = {}, [], []
    for sid,item in sessions.items():
        if item['cancelled']:
            cancelled.append(sid)
            continue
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
    report = dict(sessions=sessions,by_shot=by_shot,running=running,cancelled=cancelled)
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
    for name in ('pause','resume','stop'):
        cmd.add_parser(name).add_argument('session',type=int)
    cancel=cmd.add_parser('cancel')
    cancel.add_argument('session',type=int)
    cancel.add_argument('--reason',required=True)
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

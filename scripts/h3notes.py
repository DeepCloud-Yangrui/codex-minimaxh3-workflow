"""Offline review sessions, complete receipts and append-only issue history."""
from datetime import datetime, timezone
import re
import uuid

from h3edit import load, must, save
from h3lock import key, snapshot


def _now():
    return datetime.now(timezone.utc).isoformat()


def _events(ledger, project):
    for path in sorted((ledger/'notes').glob('*.json')):
        event = load(path)
        if event['project'] == project:
            yield event


def _append(ledger, kind, project, **payload):
    out = ledger/'notes'
    out.mkdir(parents=True, exist_ok=True)
    now = datetime.now(timezone.utc)
    path = out/(now.strftime('%Y%m%dT%H%M%S%f')+'-'+uuid.uuid4().hex+'.json')
    save(path, dict(type=kind, project=project, recorded=now.isoformat(), **payload))
    return path


def _read(folder):
    from h3review import checked
    cuts, hashes = checked(folder)
    return cuts, hashes, key(snapshot(cuts, hashes))


def open_session(folder, ledger, actor, scope='all'):
    """Register first. Even a reviewer who found nothing must return a receipt."""
    must(actor.strip() and scope.strip(), 'Session reviewer and scope required')
    cuts, _, version = _read(folder)
    session = dict(session=uuid.uuid4().hex, project=cuts['project_id'], edit=cuts['edit_id'],
                   version=version, actor=actor, scope=scope)
    _append(ledger, 'open', session['project'], session=session)
    return session


def receipt(session, notes):
    identity = {k:session[k] for k in ('session','project','edit','version')}
    return dict(identity, count=len(notes), notes=notes)


def _state(ledger, project):
    sessions, returned, issues, records = {}, {}, {}, []
    for event in _events(ledger, project):
        records.append(key(event))
        if event['type'] == 'open':
            s = event['session']
            sessions[s['session']] = s
        elif event['type'] == 'received':
            report = event['report']
            sid = report['session']
            must(sid in sessions and sid not in returned, 'Missing or duplicate review session')
            returned[sid] = report
            for note in report['notes']:
                uid = note['id']
                must(uid not in issues,'Duplicate issue ID')
                issues[uid] = dict(note, session=sid, source=event['sources'][uid],
                                   edit=report['edit'], history=[])
        elif event['type'] == 'update':
            issue = issues[event['issue']]
            must(event['previous'] == issue['status'], 'Concurrent issue update, inspect history')
            issue['status'] = event['status']
            issue['history'].append(event)
        else:
            raise ValueError('Unrecognized review history entry')
    return sessions, returned, issues, records


def evidence(cuts, hashes, frame):
    must(type(frame) is int, 'Integer timeline frame required')
    i = frame-cuts['start']
    must(0 <= i < len(hashes), 'Outside reviewed frame range')
    row = cuts['frames'][i]
    return [frame, row['shot'], row['take'], row['source_frame'], hashes[i]]


def reopen_states(report,replaced):
    """Return a review scope only. Reopening an actual receipt remains explicit."""
    from h3state import impact
    return impact(report,replaced)


def sound_draft(cuts, hashes, projection, event_id, track):
    """An empty review draft, never a receipt or an automatic decision."""
    from h3events import verified_frame
    frame = verified_frame(cuts,projection,event_id)
    record = next(r for r in projection['records'] if r['event_id']==event_id)
    must(type(track) is int and track>0, 'Track required')
    return dict(id=uuid.uuid4().hex,part='声音',status='pending',severity='',note='',
                evidence=evidence(cuts,hashes,frame),sound=dict(track=track,event_id=event_id,
                cut_key=key(cuts),record=record))


def _validate_note(note, cuts, hashes):
    must(isinstance(note,dict) and isinstance(note.get('id'),str) and
         re.fullmatch('[a-zA-Z0-9_-]{1,96}',note['id']), 'Issue ID required')
    must(note.get('status') == 'pending' and note.get('severity') in ('阻断','建议'),
         'Review severity or initial state invalid')
    must(isinstance(note.get('part'), str) and isinstance(note.get('note'),str)
         and note['note'].strip(), 'Review note required')
    ev = note.get('evidence')
    must(isinstance(ev,list) and len(ev)==5 and ev == evidence(cuts,hashes,ev[0]),
         'Wrong frame, source or picture digest')
    if 'sound' in note:
        from h3events import project_events, verified_frame
        link = note['sound']
        must(isinstance(link,dict) and link.get('cut_key')==key(cuts) and
             type(link.get('track')) is int and link['track']>0 and isinstance(link.get('record'),dict),
             'Sound note needs its original edit and track')
        projection = project_events(cuts,[link['record']])
        must(verified_frame(cuts,projection,link.get('event_id'))==ev[0], 'Sound note frame changed')
    row = cuts['frames'][ev[0]-cuts['start']]
    return row['source_sha256']


def ingest(folder, ledger, report):
    """Import one complete receipt. Reject every item if one does not match."""
    cuts, hashes, version = _read(folder)
    project = cuts['project_id']
    sessions, returned, issues, _ = _state(ledger, project)
    try:
        must(isinstance(report,dict), 'Old pending notes need preview and a registered session')
        sid = report.get('session')
        must(isinstance(sid,str) and sid in sessions, 'Unknown session')
        session = sessions[sid]
        must(session['version']==version and all(report.get(k)==session[k] for k in
             ('project','edit','version')), 'Wrong project, edit or version')
        notes = report.get('notes')
        must(isinstance(notes,list) and type(report.get('count')) is int and
             report['count']==len(notes), 'Incomplete receipt')
        if sid in returned:
            must(returned[sid] == report, 'Conflicting receipt, reopen in a new session')
            return dict(session=sid, duplicate=True, imported=0)
        sources = {}
        for note in notes:
            source = _validate_note(note, cuts, hashes)
            uid = note['id']
            must(uid not in sources and uid not in issues, 'Conflicting issue ID '+uid)
            sources[uid] = source
    except ValueError as exc:
        root = ledger/'quarantine'
        root.mkdir(parents=True,exist_ok=True)
        save(root/(uuid.uuid4().hex+'.json'),dict(error=str(exc), report=report, recorded=_now()))
        raise
    _append(ledger, 'received', project, report=report, sources=sources)
    return dict(session=sid, duplicate=False, imported=len(notes))


def _effective(issue, cuts, version):
    """The most recent fix, verification or exception only covers its own edit."""
    if issue['status'] in ('review','resolved','accepted'):
        latest = issue['history'][-1]
        if not version or latest.get('version') != version or latest.get('edit') != cuts['edit_id']:
            return 'recheck'
    return issue['status']


def pending(cuts, ledger, version=None):
    sessions, returned, issues, records = _state(ledger, cuts['project_id'])
    blocking = {'session/'+sid: ['receipt missing', s['actor'], s['edit']]
                for sid,s in sessions.items() if sid not in returned}
    for uid, issue in issues.items():
        state = _effective(issue,cuts,version)
        if issue['severity']=='阻断' and state not in ('resolved','accepted'):
            blocking['issue/'+uid] = [state,issue['edit'],issue['note']]
    return blocking, key(records) if records else None


def status(folder, ledger):
    cuts, _, version = _read(folder)
    sessions, returned, issues, _ = _state(ledger,cuts['project_id'])
    for item in issues.values():
        item['status'] = _effective(item,cuts,version)
        item['suggested_frames'] = [
            f['frame'] for f in cuts['frames']
            if f['source_sha256']==item['source'] and f['source_frame']==item['evidence'][3]]
        if item.get('sound'):
            from h3events import project_events
            projected = project_events(cuts,[item['sound']['record']])['events'][0]
            item['suggested_frames'] = projected['positions']
            item['visibility'] = projected['status']
    return dict(sessions=sessions, receipts=list(returned), issues=issues,
                pending=pending(cuts,ledger,version)[0])


def update(folder, ledger, uid, action, actor, evidence_text, reason=''):
    cuts, _, version = _read(folder)
    project = cuts['project_id']
    issues = _state(ledger,project)[2]
    must(uid in issues and actor.strip() and evidence_text.strip(),
         'Known issue, reviewer and evidence required')
    previous = issues[uid]['status']
    current = _effective(issues[uid],cuts,version)
    # Preserve the previous recorded state for append-only history replay.
    verify_from = ('review','recheck') if previous=='resolved' else ('review',)
    choices = {
        'fixed': (('pending','reopened','recheck'),'review'),
        'verify': (verify_from,'resolved'),
        'accept-exception': (('pending','reopened','review','recheck'),'accepted'),
        'reopen': (('review','resolved','accepted','recheck'),'reopened')}
    must(action in choices and current in choices[action][0], 'Invalid issue transition')
    if action == 'accept-exception':
        must(reason.strip(), 'Explicit user exception and reason required')
    return _append(ledger, 'update', project, issue=uid, previous=previous, action=action,
                   status=choices[action][1], actor=actor, evidence=evidence_text,
                   reason=reason, version=version, edit=cuts['edit_id'])


def preview_legacy(folder, raw):
    """Show matches without treating old pending JSON as a signed receipt."""
    cuts, hashes, _ = _read(folder)
    must(isinstance(raw,list),'Expected legacy notes array')
    result = []
    for row in raw:
        try:
            must(row['project']==cuts['project_id'] and row['edit']==cuts['edit_id'],'Other edit')
            _validate_note(dict(row,id='preview'),cuts,hashes)
            state = 'matched-needs-confirmation'
        except (ValueError, KeyError, TypeError):
            state = 'missing-or-stale-evidence'
        result.append(dict(note=row, preview=state))
    return result

def recut_notes(old, new, notes):
    """List review targets without writing a decision into either ledger."""
    from h3lock import normalized
    def frame(cuts,n):
        i=n-cuts['start']
        if 0<=i<len(cuts['frames']):
            return normalized(cuts['frames'][i])
    items=[]
    for note in notes:
        n=note['frame']
        must(type(n) is int and frame(old,n) is not None,'Unknown original note frame')
        keep=frame(old,n)==frame(new,n)
        items.append(dict(id=note['id'],frame=n,source_unchanged=keep,
                          action='check binding' if keep else 'reopen', approved=False))
    return items

"""Read-only cost reconciliation. Missing acknowledgements and blank time records remain unknown."""
import argparse
from collections import defaultdict
import csv
from pathlib import Path

from h3edit import load, save
from h3ids import execution_ref, unique
from h3stats import coverage, count, ratio, seconds, stamp
from h3trial import cost_inventory
from studio import require


FIELDS = ('gpu_seconds', 'queue_seconds', 'download_seconds', 'manual_minutes')


def aggregate(rows):
    timed = [r for r in rows if r['started'] is not None and r['ended'] is not None]
    span = None
    if timed and len(timed) == len(rows):
        span = round(max(r['ended'] for r in timed)-min(r['started'] for r in timed), 6)
    timing = {k:coverage([r[k] for r in rows]) for k in FIELDS}
    for c in timing.values():
        if c['known_sum'] is not None:
            c['known_sum'] = round(c['known_sum'], 6)
    gpu = timing['gpu_seconds']
    return dict(attempts=len(rows), images=sum(r['images'] for r in rows),
                image_jobs=sum(not r['video'] for r in rows), video=sum(r['video'] for r in rows),
                failures=sum(r['status'] == 'failed' for r in rows),
                retries=sum(r['retry'] for r in rows),
                repairs=sum(r['repair'] for r in rows),
                timing=timing, elapsed_seconds=span,
                gpu_seconds=gpu['known_sum'] if gpu['complete'] else None)


def subtotal(rows, field):
    grouped = defaultdict(list)
    for row in rows:
        grouped[row[field]].append(row)
    return {key:aggregate(group) for key, group in sorted(grouped.items())}


def compare(current, prior):
    """Use the actual current shot scope on both sides. No extrapolation to the previous film."""
    require(current['project_id'] == prior['project_id'], 'Wrong project in comparison')
    shots = {}
    for shot, data in current['by_shot'].items():
        old = prior['by_shot'].get(shot, {})
        a, b = old.get('gpu_seconds'), data['gpu_seconds']
        delta = round(b-a, 6) if None not in (a,b) else None
        shots[shot] = dict(previous_gpu_seconds=a, current_gpu_seconds=b, delta_gpu_seconds=delta)
    totals = {}
    for k in ('previous_gpu_seconds','current_gpu_seconds','delta_gpu_seconds'):
        amounts = [item[k] for item in shots.values()]
        totals[k] = round(sum(amounts), 6) if amounts and None not in amounts else None
    return dict(by_shot=shots, **totals)


def usage_report(records, sources, tasks, summary, notes):
    success = {execution_ref(row): row for row in tasks if
               row['status'] == 'success' and row.get('stage') != 'frames'}
    total = sum(count(r['frames'], 'generated', 1) for r in success.values())
    rates = {count(r['fps'], 'source fps', 1) for r in success.values()}
    usage = dict(generated=total, entered=None, selected=None, pending_frames=None,
                 trial_all=None, trial_entered=None, formal_rate=None,
                 formal_gpu_seconds_per_second=None, withheld=[])
    reasons = usage['withheld']
    if not sources:
        reasons.append('missing_frame_map')
        return usage
    require((sources['project_id'], sources['sequence_id']) ==
            (summary['project_id'], summary['sequence_id']), 'Wrong cut scope')
    source_frames = sources['frames']
    require(source_frames, 'Empty frame map')
    picked, pending = defaultdict(set), 0
    first = source_frames[0]['frame']
    for n, row in enumerate(source_frames, first):
        require(row['frame'] == n and row['origin'] in ('current', 'unknown', 'archive'), 'Bad map order')
        if row['origin'] != 'current':
            continue
        ref = row['execution']
        item = success.get(ref)
        require(item and row['source_sha256'] == item.get('source_sha256')
                and row['source_fps'] == item['fps'] and row['take'] == item['take_id']
                and row['shot'] == item['shot_id'] and count(row['source_frame'], 'frame') < item['frames'],
                'Source does not match charged task')
        picked[ref].add(row['source_frame'])
        key = '/'.join((item['shot_id'], item['take_id'], item['attempt_id']))
        review = notes.get(key)
        if review:
            require(review.get('actor') and review.get('reason') and review['sha256'] == row['source_sha256']
                    and review['decision'] in ('pass','fail','pending'), 'Review mismatch '+key)
            start, stop = review['range']
            require(type(start) is int and type(stop) is int and 0 <= start < stop <= item['frames'],
                    'Bad review range')
            if review['decision'] != 'pass' or not start <= row['source_frame'] < stop:
                pending += 1
        elif item.get('review') != 'approved':
            pending += 1
    entered = sum(success[ref]['frames'] for ref in picked)
    selected = sum(map(len, picked.values()))
    require(sources['usage'] == dict(generated=total, entered=entered, selected=selected), 'Source totals differ')
    usage.update(entered=entered, selected=selected, pending_frames=pending,
                 trial_all=ratio(selected, total), trial_entered=ratio(selected, entered))
    if not sources['complete'] or not sources['media_checked'] or any(r['origin']=='unknown' for r in source_frames):
        reasons.append('unverified_source')
    if records.get('delivery_confirmed') is not True or records.get('edit_id') != sources.get('edit_id') \
            or not records.get('edit_id'):
        reasons.append('no_matching_final_approval')
    if pending or any(success[ref].get('review') != 'approved' for ref in picked):
        reasons.append('pending_selected_take')
    if summary['unresolved'] or summary['gpu_seconds'] is None or summary['labor']['running']:
        reasons.append('incomplete_tasks')
    if len(rates) > 1:
        reasons.append('mixed_source_rates')
    if records.get('delivery_frames') != len(source_frames) or records.get('delivery_fps') not in (24,30):
        reasons.append('unverified_delivery_duration')
    if not reasons:
        usage.update(formal_rate=usage['trial_all'],
                     formal_gpu_seconds_per_second=summary['gpu_seconds']*records['delivery_fps']/len(source_frames))
    return usage


def reconcile_costs(tasks, ledger, sources=None, labor=None, *, prior=None, reviews=None):
    """Use identified receipt objects plus a read-only quota DB or (plan, inventory) tuple."""
    if isinstance(tasks, list):
        tasks = dict(tasks=tasks)
    plan, debits = cost_inventory(ledger)
    raw = tasks['tasks']
    sessions = dict(running=[], cancelled=[])
    if labor is not None:
        from h3labor import attach
        tasks, sessions = attach(tasks, Path(labor))
    submitted = unique(tasks['tasks'])
    receipts = {}
    for task in submitted:
        require((task['project_id'], task['sequence_id']) == (plan['project'], plan['sequence']),
                'Receipt belongs to another project or sequence')
        key = '/'.join((task['shot_id'], task['take_id'], task['attempt_id']))
        require(key in debits and not task.get('reused'), 'Uncharged receipt '+key)
        receipts[key] = task
    rows, unresolved = [], []
    for key, charge in debits.items():
        task = receipts.get(key, {})
        state = charge['status']
        require(state in ('success','failed','missing','pending','unknown'), 'Bad debit status')
        if task:
            require(task['stage'] == ('all' if charge['video'] else 'frames'), 'Wrong charged stage '+key)
            if charge.get('batch'):
                require(charge['batch']==task['batch_id'], 'Wrong batch '+key)
            if charge.get('sha256'):
                require(charge['sha256']==task.get('source_sha256'), 'Receipt hash changed '+key)
            if state in ('success','failed'):
                require(state==task['status'], 'Different receipt state '+key)
        if not task or state not in ('success','failed'):
            unresolved.append(key)
        # Do not invent durations for an unconfirmed attempt even if a local task copy exists.
        evidence = task if state in ('success','failed') else {}
        queued, start, end = (stamp(evidence.get(k)) for k in ('queued','started','ended'))
        require(None in (queued,start) or queued <= start, 'Negative queue '+key)
        require(None in (start,end) or start <= end, 'Negative execution '+key)
        gpu = seconds(evidence.get('gpu_seconds'), 'gpu_seconds')
        if gpu is None and None not in (start,end):
            gpu = end-start
        rows.append(dict(key=key, shot=charge['shot'], batch=charge.get('batch') or task.get('batch_id') or '?',
                         status=state, video=charge['video'], images=charge['images'],
                         retry=bool(task.get('retry_of')), repair=task.get('purpose')=='repair',
                         started=start, ended=end, gpu_seconds=gpu,
                         queue_seconds=start-queued if None not in (queued,start) else
                         seconds(evidence.get('queue_seconds'), 'queue_seconds'),
                         download_seconds=seconds(evidence.get('download_seconds'), 'download_seconds'),
                         manual_minutes=seconds(task.get('manual_minutes'), 'manual_minutes')))
    summary = dict(project_id=plan['project'], sequence_id=plan['sequence'], **aggregate(rows),
                   duplicate_downloads=len(raw)-len(submitted)+tasks.get('duplicate_downloads',0),
                   by_shot=subtotal(rows, 'shot'), by_batch=subtotal(rows, 'batch'),
                   by_stage={k:aggregate([r for r in rows if r['video']==flag])
                             for k,flag in [('video',1),('frames',0)]},
                   rows=rows, unresolved=unresolved, labor=sessions,
                   missing={k:[r['key'] for r in rows if r[k] is None] for k in FIELDS})
    if sessions['running']:
        summary['timing']['manual_minutes']['complete'] = False
    summary['usage'] = usage_report(tasks, sources, submitted, summary, reviews or {})
    if prior is not None:
        summary['comparison'] = compare(summary, prior)
    return summary


def write_report(report, out):
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    save(out/'costs.json', report)
    for key in ('missing', 'labor', 'usage'):
        save(out/(key+'.json'), report[key])
    save(out/'balance.json', {k:report[k] for k in
                              ('images','image_jobs','video','failures','retries','repairs',
                               'duplicate_downloads','unresolved')})
    with (out/'costs.csv').open('x', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['镜头','出图任务','图片张数','视频次数','执行失败','重试','修复','累计占卡秒',
                         '首末跨度秒','有人工记录的任务','人工分钟已知和','上次同镜占卡秒','变化秒'])
        comparison = report.get('comparison', {})
        for shot, data in list(report['by_shot'].items())+[('合计', report)]:
            before = comparison if data is report else comparison.get('by_shot',{}).get(shot,{})
            hours = data['timing']['manual_minutes']
            writer.writerow([shot, data['image_jobs'], data['images'], data['video'], data['failures'],
                             data['retries'], data['repairs'], data['gpu_seconds'], data['elapsed_seconds'],
                             hours['known'], hours['known_sum'], before.get('previous_gpu_seconds'),
                             before.get('delta_gpu_seconds')])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('records', type=Path)
    parser.add_argument('--ledger', type=Path, required=True)
    for name in ('sources','labor','prior','reviews'):
        parser.add_argument('--'+name, type=Path)
    parser.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    report = reconcile_costs(load(args.records), args.ledger, load(args.sources) if args.sources else None,
                             args.labor, prior=load(args.prior) if args.prior else None,
                             reviews=load(args.reviews) if args.reviews else None)
    write_report(report, args.out)


if __name__ == '__main__':
    main()

"""Freeze blind predictions without labels. Only verified raw scans can be recommended for review."""
import argparse
from collections import Counter
from copy import deepcopy
from pathlib import Path
import re

import h3edit as edit
import h3watch as watch
from h3edit import must

RULE = dict(per_kind=5, minimum=16, minimum_per_kind=3, max_false=2)


def policy():
    return dict(limits=RULE, scorer=edit.sha(Path(__file__)), detector=edit.sha(Path(watch.__file__)))


def split(clips, excluded):
    """Origin is the stable root family, never the name of a crop or a re-encode."""
    must(excluded and all(isinstance(k,str) and k.strip() for k in excluded), 'Need development exclusions')
    names, families, hashes = set(), set(), set()
    for c in clips:
        must(set(c) <= {'sample', 'origin', 'sha', 'held_out_real', 'config'}, 'Label or extra metadata')
        name, origin, sha = c['sample'], c['origin'], c['sha']
        must(all(isinstance(k,str) and k.strip() == k and k for k in (name,origin,sha)), 'Empty sample')
        must(re.fullmatch('[0-9a-f]{64}',sha) and not {origin,sha}.intersection(excluded)
             and name not in names and origin not in families and sha not in hashes, 'Duplicate or leaked family')
        names.add(name)
        families.add(origin)
        hashes.add(sha)
    return names


def freeze_predictions(clips, runs, excluded, answer_digest):
    """Suitable for boundary fixtures. A plain dict of predictions never counts as real evidence."""
    must(split(clips,excluded)==runs.keys(), 'Missing or extra predictions')
    must(re.fullmatch('[a-f0-9]{64}',answer_digest), 'Need sealed answer digest')
    raw = deepcopy(dict(clips=clips,excluded=excluded,runs=runs,answer_digest=answer_digest,policy=policy()))
    return dict(raw, freeze=watch.digest(raw))


def score_holdout(labels, frozen_predictions):
    """One predefined event window per independent family. No automatic approval."""
    fixed = deepcopy(frozen_predictions)
    signature = fixed.pop('freeze')
    must(signature == watch.digest(fixed) and fixed['policy'] == policy(), 'Changed predictions or rules')
    must(watch.digest(labels) == fixed['answer_digest'], 'Answers do not match the frozen key')
    samples = split(fixed['clips'],fixed['excluded'])
    must(len(labels) == len(samples) and samples == {r['sample'] for r in labels}, 'One window per origin')
    result = watch.score(labels,fixed['runs'])
    counts = Counter((r['kind'],r['problem']) for r in labels)
    enough = all(counts[k,b] == RULE['per_kind'] for k in watch.KINDS for b in (True,False))
    for item in result['cases']:
        if item['problem'] and item['unknown'] and item['result']=='hit':
            for table in [result['totals'], result['by_kind'][item['kind']]]:
                table['hit']-=1
                table['miss']+=1
            item['result']='miss'
    passed = (enough and result['totals']['hit'] >= RULE['minimum']
              and all(t['hit'] >= RULE['minimum_per_kind'] for t in result['by_kind'].values())
              and result['totals']['false_alarm'] <= RULE['max_false']
              and not any(c['unknown'] and not c['problem'] for c in result['cases']))
    result.update(enough=enough, thresholds_met=passed, eligible_for_review=False,
                  default_enabled=False, automatic_approval=False, freeze=signature,
                  misses=[c['sample'] for c in result['cases'] if c['result']=='miss'],
                  false_alarms=[c['sample'] for c in result['cases'] if c['result']=='false_alarm'],
                  unjudged=[c['sample'] for c in result['cases'] if c['unknown']])
    return result


def scan_blind(samples, excluded, answer_digest, reviewers, out):
    """Two independent labelers escrow a single adjudicated answer digest before this step."""
    must(len(set(reviewers))==len(reviewers)==2 and all(isinstance(r,str) and r.strip() for r in reviewers),
         'Need two independent labelers')
    must(all(set(s)<= {'sample','origin','movie','config','held_out_real'} for s in samples),
         'Remove answer metadata before scanning')
    lock = watch.seal(samples,[dict(sample=s['sample']) for s in samples],excluded,reviewers[0])
    lock.update(answer_sha256=answer_digest, reviewers=reviewers, policy=policy())
    clips = [dict(c,sample=k) for k,c in lock['clips'].items()]
    split(clips,excluded)
    must(re.fullmatch('[a-f0-9]{64}',answer_digest), 'Need answer digest')
    watch.scan(lock,samples,out)
    raw = edit.load(out/'raw-scan.json')
    frozen = freeze_predictions(clips,raw['runs'],excluded,answer_digest)
    edit.save(out/'lock.json',lock)
    edit.save(out/'frozen.json',frozen)


def grade_blind(folder, labels):
    """Recheck every original machine artifact. A changed rule or label requires a new split."""
    lock, frozen = edit.load(folder/'lock.json'), edit.load(folder/'frozen.json')
    raw = edit.load(folder/'raw-scan.json')
    must(lock['policy']==policy() and raw['runs']==frozen['runs'], 'Changed lock or raw run')
    expected = [dict(c,sample=k) for k,c in lock['clips'].items()]
    must(expected==frozen['clips'] and lock['excluded']==frozen['excluded'], 'Changed sample manifest')
    watch.grade(lock,folder,labels)
    for sample, item in raw['runs'].items():
        ev = edit.load((folder/item['evidence']).with_name('evidence.json'))
        trace = ev['watch']
        unknown = [[p['frame'],trace['probes'][p['probe']]['end'],p['part']] for p in trace['pending']]
        must(item['unknown']==unknown and item['length']==len(ev['rows']), 'Changed missing-window evidence')
    result = score_holdout(labels,frozen)
    result['eligible_for_review'] = result['thresholds_met'] and all(
        c['held_out_real'] is True for c in expected)
    return result


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='cmd', required=True)
    scan = sub.add_parser('scan')
    for k in ['samples','excluded','out']:
        scan.add_argument(k,type=Path)
    scan.add_argument('--answer-digest', required=True)
    scan.add_argument('--reviewers',nargs=2,required=True)
    grade = sub.add_parser('grade')
    for k in ['folder','answers','out']:
        grade.add_argument(k,type=Path)
    a = p.parse_args()
    if a.cmd=='scan':
        scan_blind(edit.load(a.samples),edit.load(a.excluded),a.answer_digest,a.reviewers,a.out)
    else:
        edit.save(a.out,grade_blind(a.folder,edit.load(a.answers)))


if __name__=='__main__':
    main()

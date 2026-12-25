"""Reconcile a mixed cut with explicitly admitted prior shoots. Never bill an old frame twice."""
import argparse
from collections import Counter, defaultdict
from copy import deepcopy
import csv
from fractions import Fraction
import json
from pathlib import Path
import re

import h3edit as edit
from h3edit import must
from h3ids import execution_ref, unique


def catalog_index(cuts, current, archive):
    project = cuts['project_id']
    sequence = cuts.get('sequence_id', cuts.get('sequence'))
    must(sequence, 'Need target sequence_id')
    seen, candidates, originals = set(), defaultdict(list), {}
    for index, catalog in enumerate([current, *archive['catalogs']]):
        must(not index or all(catalog.get(k) for k in ('project_id', 'sequence_id')), 'Unidentified catalog')
        pair = ((catalog['project_id'], catalog['sequence_id']) if index
                else (catalog.get('project_id', project), catalog.get('sequence_id', sequence)))
        must(pair not in seen, 'Duplicate catalog or current sequence')
        seen.add(pair)
        if index == 0:
            must(pair == (project, sequence), 'Incorrect current project or sequence')
        elif project != pair[0]:
            permit = catalog.get('permit', {})
            must(permit.get('target') == project and all(isinstance(permit.get(k), str)
                 and permit[k].strip() for k in ('evidence', 'actor')), 'Cross-project permission required')
        for row in unique(catalog['tasks']):
            must((row['project_id'], row['sequence_id']) == pair, 'Foreign receipt in catalog')
            if row['status'] != 'success' or row.get('stage', 'all') == 'frames':
                continue
            must(not row.get('reused'), 'Need original execution rather than secondary reuse')
            ref = execution_ref(row)
            digest = row.get('source_sha256')
            must(isinstance(digest, str) and re.fullmatch('[a-f0-9]{64}', digest), 'Missing source digest '+ref)
            must(all(type(row.get(k)) is int and row[k] > 0 for k in ('fps', 'frames')), 'Missing metadata '+ref)
            candidates[row['shot_id'], row['take_id'], digest].append(ref)
            originals[ref] = dict(row, origin='archive' if index else 'current')
    return candidates, originals


def asset_problem(root, asset, cache):
    key = asset['source'], asset['source_sha256']
    if key not in cache:
        path = (root/key[0]).resolve()
        if not (path.is_relative_to(root) and path.is_file()):
            cache[key] = 'missing/escaped '+key[0]
        elif edit.sha(path) != key[1]:
            cache[key] = 'digest changed '+key[0]
        else:
            cache[key] = None
    return cache[key]


def resolve_sources(cuts, current, archive, root=None, sizes=None):
    """Metadata-only without root. Full media probing at render and release via h3edit.check_sources."""
    edit.validate(cuts)
    candidates, originals = catalog_index(cuts, current, archive)
    blocked = set(archive.get('revoked', []))
    bindings = archive.get('bindings', {})
    must(isinstance(bindings, dict) and all(isinstance(v, str) and v for v in bindings.values()),
         'Invalid bindings')
    directory = Path(root).resolve(strict=True) if root is not None else None
    matches, issues, segments, cache = [], [], [], {}
    used = defaultdict(set)
    counts = Counter()
    last = None
    for frame in cuts['frames']:
        n, name = frame['frame'], frame['source']
        shot, take = frame['shot'], frame['take']
        digest, num, fps = frame['source_sha256'], frame['source_frame'], frame['source_fps']
        options = candidates.get((shot, take, digest), [])
        if name in bindings:
            options = [r for r in options if r == bindings[name]]
        ref = options[0] if len(options) == 1 else None
        reason = None
        if not ref:
            reason = 'ambiguous executions' if options else 'unmapped shot/take/digest or binding'
        elif ref in blocked:
            reason = 'revoked '+ref
        elif originals[ref]['fps'] != fps or num >= originals[ref]['frames']:
            reason = 'wrong source rate or frame out of bounds'
        if not reason and directory is not None:
            for asset in [frame, *frame['layers']]:
                reason = asset_problem(directory, asset, cache)
                if reason:
                    break
        if not reason and sizes is not None:
            if sizes[name][3] != originals[ref]['frames']:
                reason = 'receipt length differs from actual media'
        if reason:
            issues.append(dict(frame=n, shot=shot, take=take, source=name, reason=reason))
            origin = 'unknown'
        else:
            origin = originals[ref]['origin']
            used[ref].add(num)
        counts[origin] += 1
        key = (name, shot, take, ref, origin)
        if key != last:
            segments.append(dict(start=n, stop=n+1, shot=shot, take=take, source=name,
                                 execution=ref, origin=origin))
            last = key
        segments[-1]['stop'] = n+1
        matches.append(dict(frame=n, shot=shot, take=take, origin=origin, execution=ref, source=name,
                            source_sha256=digest, source_frame=num, source_fps=fps,
                            crop=frame['crop'], scale=frame['scale'], layers=frame['layers']))
    edges = [s['start'] for s in segments[1:]]
    affected = [dict(start=s['start'], stop=s['stop'], seams=[e for e in (s['start'], s['stop']) if e in edges])
                for s in segments if s['origin'] == 'unknown']
    generated = {k: v['frames'] for k, v in originals.items() if v['origin'] == 'current'}
    selected = sum(len(used[k]) for k in generated if k in used)
    entered = sum(v for k, v in generated.items() if k in used)
    reused = sum((Fraction(len(v), originals[k]['fps']) for k, v in used.items() if k not in generated), Fraction())
    return dict(project_id=cuts['project_id'], sequence_id=cuts.get('sequence_id', cuts.get('sequence')),
                edit_id=cuts['edit_id'], frames=matches, issues=issues, complete=not issues,
                media_checked=directory is not None, affected=affected,
                shots=len({f['shot'] for f in matches}), segments=segments, cuts=edges,
                current=counts['current'], archive=counts['archive'], unknown=counts['unknown'],
                archive_new_charges=0, reused_seconds=float(reused),
                usage=dict(generated=sum(generated.values()), entered=entered, selected=selected),
                executions={k:dict(origin=originals[k]['origin'], selected=len(v),
                                   original_gpu_seconds=originals[k].get('gpu_seconds'))
                            for k, v in used.items()})


def export_report(report, out):
    out = Path(out)
    out.mkdir(exist_ok=False, parents=True)
    with (out/'lineage.csv').open('x', newline='', encoding='utf-8-sig') as stream:
        writer = csv.DictWriter(stream, fieldnames=list(report['frames'][0]))
        writer.writeheader()
        for row in report['frames']:
            writer.writerow({k:json.dumps(v, ensure_ascii=False) if isinstance(v, list) else v
                             for k, v in row.items()})
    edit.save(out/'lineage.json', report)
    edit.save(out/'segments.json', {k:report[k] for k in ('segments', 'cuts', 'shots', 'affected')})
    edit.save(out/'usage.json', report['usage'])
    edit.save(out/'conflict.json', report['issues'])


def check_registry(cuts, root, sizes):
    item = cuts['source_registry']
    must(edit.safe(item['source']), 'Invalid registry location')
    root = Path(root).resolve(strict=True)
    must(not asset_problem(root, item, {}), 'Missing or changed source registry')
    db = edit.load(root/item['source'])
    report = resolve_sources(cuts, db['current'], db['archive'], sizes=sizes)
    must(report['complete'], 'Unresolved lineage: '+str(report['issues'][:1]))
    return report


def bind_registry(cuts, root, relative):
    """Attach to a fresh copy before rendering. A changed catalog requires review again."""
    must(edit.safe(relative), 'Unsafe registry location')
    path = (Path(root)/relative).resolve(strict=True)
    must(path.is_relative_to(Path(root).resolve()), 'Escaped registry')
    result = deepcopy(cuts)
    result['source_registry'] = dict(source=relative, source_sha256=edit.sha(path))
    edit.check_sources(result, root)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('cuts', type=Path)
    parser.add_argument('--root', required=True, type=Path)
    parser.add_argument('--registry', required=True, help='Reviewed registry relative to source root')
    parser.add_argument('--out', required=True, type=Path)
    opt = parser.parse_args()
    cuts = edit.load(opt.cuts)
    must(edit.safe(opt.registry), 'Unsafe registry path')
    path = (opt.root/opt.registry).resolve(strict=True)
    must(path.is_relative_to(opt.root.resolve()), 'Escaped registry')
    digest = edit.sha(path)
    source = edit.load(path)
    report = resolve_sources(cuts, source['current'], source['archive'], opt.root)
    export_report(report, opt.out)
    must(report['complete'], 'Lineage incomplete. Inspect conflict.json before binding')
    result = bind_registry(cuts, opt.root, opt.registry)
    must(result['source_registry']['source_sha256'] == digest, 'Registry changed during audit')
    edit.save(opt.out/'bound-cuts.json', result)


if __name__ == '__main__':
    main()

"""Read-only legacy import, source verification and append-only project versions."""
import argparse
import hashlib
import json
import os
import re
import shutil
import tempfile
from pathlib import Path, PureWindowsPath

from studio import read, require


def ident(value):
    require(isinstance(value, str) and re.fullmatch('[a-zA-Z0-9_-]{1,64}', value)
            and not PureWindowsPath(value).is_reserved(), f'Bad ID {value}')
    return value


JOB_IDS = ('project_id', 'sequence_id', 'shot_id', 'take_id', 'attempt_id')


def identity(values):
    """Only portable job identifiers go into the batch request."""
    require(isinstance(values, dict), 'identity must be an object')
    ids = {k: ident(values.get(k)) for k in JOB_IDS}
    purpose = values.get('purpose', 'primary')
    require(purpose in ('primary', 'comparison', 'repair'), 'unknown take purpose')
    ids['purpose'] = purpose
    if 'retry_of' in values:
        ids['retry_of'] = ident(values['retry_of'])
        require(ids['retry_of'] != ids['attempt_id'], 'retry cannot refer to itself')
    return ids


def child(root, name):
    root = Path(root).resolve()
    win = PureWindowsPath(name)
    require(bool(win.parts) and not win.anchor and '..' not in win.parts and
            not any(':' in part for part in win.parts), f'Unsafe path {name}')
    target = root.joinpath(*win.parts).resolve()
    require(target.is_relative_to(root) and target != root, f'Outside root {name}')
    return target


def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1048576), b''):
            h.update(block)
    return h.hexdigest()


def dump(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('x', encoding='utf8') as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def numbered(shot):
    text = str(shot).removeprefix('S')
    require(text.isdigit(), f'Expected numeric shot, got {shot}')
    return f'S{int(text):03}'


def prepare(maps, names, source, project_id, fps, width, height, seq='Q01'):
    ident(seq)
    ident(project_id)
    require(fps in (24, 30) and width > 0 and height > 0, 'delivery format')
    require(maps and set(maps) == set(names), 'source groups missing or extra')
    require(len(set(k.lower() for k in maps)) == len(maps), 'duplicate take ID')
    basis = None
    assets, shots, seen = [], {}, {}
    for key, rows in maps.items():
        ident(key)
        layout = [numbered(row['shot']) for row in rows]
        require(layout and (basis is None or layout == basis), f'{key}: timeline mismatch')
        basis = layout
        group = {numbered(i): p for i, p in names[key].items()}
        require(len(group) == len(names[key]) and set(group) == set(layout), f'{key}: duplicate/missing shot')
        for pos, row in enumerate(rows):
            sid = layout[pos]
            i = row['localFrame']
            require(type(i) is int and i >= 0, f'{sid}: invalid source frame')
            if sid not in shots:
                shots[sid] = dict(schema_version=1, shot_id=sid, frame_space='timeline',
                                  start=pos, end=pos, takes={}, status='unreviewed')
            shot = shots[sid]
            if key not in shot['takes']:
                path = child(source, group[sid])
                require(path.is_file(), f'{sid}/{key}: missing {group[sid]}')
                if path not in seen:
                    seen[path] = digest(path)
                rec = dict(shot_id=sid, take_id=key, role='source', path=group[sid],
                           sha256=seen[path], bytes=path.stat().st_size)
                assets.append(rec)
                shot['takes'][key] = dict(**rec, source_frames=[])
            take = shot['takes'][key]
            require(pos == shot['start']+len(take['source_frames']), f'{sid}: noncontiguous, split sequence')
            take['source_frames'].append(i)
            shot['end'] = pos+1
    ids = list(shots)
    paths = []
    for j, sid in enumerate(ids):
        shots[sid].update(prev=ids[j-1] if j else None, next=ids[j+1] if j+1 < len(ids) else None)
        paths.append(dict(shot_id=sid, path=f'sequences/{seq}/shots/{sid}/v001/shot.json'))
    project = dict(schema_version=1, project_id=project_id, fps=fps, width=width, height=height,
                   sequence=seq, frames=len(basis), shots=paths)
    return project, shots, assets


def publish(out, data):
    project, shots, assets = data
    out = Path(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    files = {'project.json': project, **{r['path']: shots[r['shot_id']] for r in project['shots']}}
    index = ''.join(json.dumps(a, ensure_ascii=False)+'\n' for a in assets)
    if out.exists():
        for name, obj in files.items():
            require(read(child(out, name)) == obj, f'Changed {name}, use a new version')
        require(child(out, 'source/index.jsonl').read_text(encoding='utf8') == index,
                'Changed index, use a new version')
        return 'unchanged'
    with tempfile.TemporaryDirectory(dir=out.parent) as tmp:
        stage = Path(tmp)/'new'
        for name, obj in files.items():
            dump(stage/name, obj)
        (stage/'source').mkdir()
        (stage/'source/index.jsonl').write_text(index, encoding='utf8')
        stage.rename(out)
    return 'created'


def verify(out, source):
    project = read(child(out, 'project.json'))
    require(project['schema_version'] == 1, 'Unsupported version')
    index = [json.loads(x) for x in child(out, 'source/index.jsonl').read_text(encoding='utf8').splitlines()]
    lookup = {(r['shot_id'], r['take_id']): r for r in index}
    require(len(lookup) == len(index), 'duplicate index')
    errors = []
    cursor = 0
    for spec in project['shots']:
        shot = read(child(out, spec['path']))
        sid = spec['shot_id']
        require(shot['shot_id'] == sid and cursor == shot['start'] < shot['end'], f'{sid} cut')
        cursor = shot['end']
        for key, take in shot['takes'].items():
            rec = lookup.pop((sid, key), None)
            require(rec and all(take.get(k) == v for k, v in rec.items())
                    and len(take['source_frames']) == cursor-shot['start'], f'{sid}/{key} metadata')
            p = child(source, rec['path'])
            if not p.is_file() or digest(p) != rec['sha256']:
                errors.append(f"{sid}/{key}: {'missing' if not p.is_file() else 'changed'} {p.name}")
    require(not lookup and cursor == project['frames'], 'orphan source or wrong length')
    require(not errors, '\n'.join(errors))
    return dict(shots=len(project['shots']), frames=cursor, sources=len(index))


def freeze(root, rel, dest):
    """Freeze only explicit inputs. Different roles may share content."""
    source = child(root, rel)
    sha = digest(source)
    target = child(dest, 'inputs/'+sha)
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        with source.open('rb') as src, target.open('xb') as dst:
            shutil.copyfileobj(src, dst)
    require(digest(target) == sha, 'Asset changed while copying')
    return dict(source=rel, frozen='inputs/'+sha, sha256=sha)


def main():
    parser = argparse.ArgumentParser()
    p = parser.add_subparsers(dest='action', required=True)
    imp = p.add_parser('import')
    imp.add_argument('mapping', type=Path)
    imp.add_argument('names', type=Path)
    imp.add_argument('--id', required=True)
    imp.add_argument('--seq', default='Q01')
    imp.add_argument('--fps', type=int, required=True)
    imp.add_argument('--width', type=int, required=True)
    imp.add_argument('--height', type=int, required=True)
    imp.add_argument('--dry-run', action='store_true')
    check = p.add_parser('check')
    for cmd in (imp, check):
        cmd.add_argument('--root', type=Path, required=True)
        cmd.add_argument('--out', type=Path, required=True)
    a = parser.parse_args()
    if a.action == 'import':
        data = prepare(read(a.mapping), read(a.names), a.root, a.id, a.fps, a.width, a.height, a.seq)
        if a.dry_run:
            print(json.dumps(data[0], ensure_ascii=False, indent=2))
            return
        print(publish(a.out, data))
    print(verify(a.out, a.root))


if __name__ == '__main__':
    main()

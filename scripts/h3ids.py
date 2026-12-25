"""Offline migration of explicitly mapped legacy runs. No inference from filenames."""
import argparse
import hashlib
import json
from pathlib import Path

from h3project import ident, identity, dump, JOB_IDS
from studio import read, require


def execution(row):
    values = identity(row)
    ident(row.get("batch_id"))
    return tuple(values[k] for k in JOB_IDS)


def verified_attempt(plan,key,shot,video,folder):
    """Resolve a historical debit only against its own receipt and finished task."""
    tag=read(folder/'receipt.json')['tag']
    matches=[]
    for task in read(folder/'tasks.json')['tasks']:
        if task.get('batch_id')!=tag:
            continue
        project,sequence,s,t,a=execution(task)
        if ((project,sequence,s)==(plan['project'],plan['sequence'],shot)
                and '/'.join([s,t,a])==key and task['stage']==('all' if video else 'frames')):
            matches.append(task)
    require(len(matches)==1 and matches[0]['status'] in ('failed','success'),
            'Unknown historical task '+key)
    task=matches[0]
    require(task.get('purpose') and shot in plan['targets'],'Missing purpose or target')
    if video and task['status']=='success':
        from h3project import child,digest
        movie=child(folder,ident(task['prefix']))/'take.mp4'
        require(digest(movie)==task['source_sha256'],'Changed historical source')
    return task


def execution_ref(row):
    """The batch is part of a portable cross-catalog reference."""
    return "/".join((*execution(row), row["batch_id"]))


def unique(tasks):
    """Repeated downloads are equal, a new batch with a reused attempt ID is not."""
    attempts = {}
    for row in tasks:
        key = execution(row)
        require(attempts.setdefault(key, row) == row, f"Conflicting execution {key}")
    return list(attempts.values())


def mapped(record_sets, mapping):
    """Pairs are (legacy batch name, legacy shot prefix). Require evidence for every pair."""
    source, pairs, conflicts, output, reverse = {}, {}, [], [], []
    for data in record_sets:
        for row in data["tasks"]:
            require("attempt_id" not in row, "Already identified")
            key = (row["take_id"], row["shot_id"])
            if source.setdefault(key, row) != row:
                conflicts.append(f"Conflicting source {key}")
    for entry in mapping:
        key = (entry["batch_id"], entry["prefix"])
        if key in pairs or key not in source:
            conflicts.append(f"Ambiguous or unused mapping {key}")
        pairs[key] = entry
    for key, raw in source.items():
        entry = pairs.get(key)
        if not entry or not isinstance(entry.get("evidence"), str) or not entry["evidence"].strip():
            conflicts.append(f"Needs mapping and evidence {key}")
            continue
        batch, prefix = key
        try:
            data = identity(entry)
            for k in ("project_id", "sequence_id"):
                require(k not in raw or raw[k] == data[k], f"Inconsistent {k} {key}")
            new = dict(raw, **data, batch_id=ident(batch), prefix=prefix)
            if entry.get("source_sha256"):
                require(raw.get("source_sha256", entry["source_sha256"]) == entry["source_sha256"],
                        f"Source digest mismatch {key}")
                new["source_sha256"] = entry["source_sha256"]
            output.append(new)
            reverse.append(dict(**data, batch_id=batch, prefix=prefix, evidence=entry["evidence"]))
        except ValueError as err:
            conflicts.append(str(err))
    try:
        unique(output)
        require(len({(t["project_id"], t["sequence_id"]) for t in output}) <= 1,
                "Use one mapping file per project and sequence")
    except ValueError as err:
        conflicts.append(str(err))
    data = dict(tasks=output, reverse=reverse, conflicts=conflicts, source_count=len(source))
    encoded = json.dumps(data, sort_keys=True, allow_nan=False).encode()
    return dict(**data, preview_id=hashlib.sha256(encoded).hexdigest())


def migrate(records, mapping, out, approved=None):
    data = mapped(records, mapping)
    if approved is not None:
        require(approved == data["preview_id"], "Preview changed. Review again.")
        require(data["tasks"] and not data["conflicts"], "Resolve all conflicts before import")
        from h3stats import summarize
        report = summarize(data)
    out.mkdir(exist_ok=False, parents=True)
    dump(out/"preview.json", data)
    if approved is not None:
        dump(out/"tasks.json", dict(schema_version=2, tasks=data["tasks"]))
        dump(out/"reverse.json", data["reverse"])
        dump(out/"report.json", report)
    return data


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("records", nargs="+", type=Path)
    parser.add_argument("--map", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--approve", help="Reviewed preview_id to export a new copy")
    args = parser.parse_args()
    result = migrate([read(p) for p in args.records], read(args.map), args.out, args.approve)
    print(result["preview_id"], "conflicts:", len(result["conflicts"]))
    if result["conflicts"]:
        raise SystemExit(2)

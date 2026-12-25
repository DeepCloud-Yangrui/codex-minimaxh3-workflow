"""Read-only inventory of a shot experiment and its selected source frames."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path

from h3edit import validate, probe
from h3ids import unique
from h3project import require
from studio import read


def digest(path):
    h = hashlib.sha256()
    with path.open("rb") as src:
        for block in iter(lambda: src.read(1048576), b""):
            h.update(block)
    return h.hexdigest()


def inventory(root, data, cuts):
    """List files by execution identity. No implicit discovery or fallback to another take."""
    root = root.resolve(strict=True)
    validate(cuts)
    seen, videos, counts = {}, {}, Counter()
    for rec in unique(data["sources"]):
        key = tuple(rec[k] for k in ("project_id","sequence_id","shot_id","take_id","attempt_id"))
        require(key[:2] == (cuts["project_id"], cuts["sequence_id"]), "Wrong project/sequence")
        path = (root / rec["file"]).resolve()
        require(path.is_relative_to(root) and path.is_file(), "Missing or external file: "+rec["file"])
        actual = digest(path)
        require(actual == rec["sha256"], "Changed file: "+rec["file"])
        kind = rec["kind"]
        require(kind in ("image", "video"), "Unknown source type")
        seen["/".join(key)] = actual
        counts[kind] += 1
        if kind == "video":
            w,h,fps,n = probe(path)
            require((fps,n) == (rec["fps"],rec["frames"]), "Unexpected duration: "+rec["file"])
            k = (key[2],key[3],actual)
            require(k not in videos, "Ambiguous identical take; select one execution")
            videos[k] = (n, fps, w, h)
            counts["generated"] += n
            if rec["purpose"] == "primary":
                counts["primary"] += n
    selected, used, ranges = set(), {}, []
    for row in cuts["frames"]:
        shot = row["shot"]
        for item in [row] + row["layers"]:
            key = (shot,item.get("take",row["take"]),item["source_sha256"])
            require(key in videos, "No matching source: "+shot)
            n,fps,w,h = videos[key]
            file = (root / item["source"]).resolve()
            if file not in used:
                require(file.is_relative_to(root) and file.is_file(), "Missing selected file: "+str(file))
                used[file] = digest(file)
            require(used[file] == key[2], "Source mismatch: "+shot)
            require(0 <= item["source_frame"] < n and item["source_fps"] == fps, "Invalid frame: "+shot)
            x,y,cw,ch = item["crop"]
            require(x+cw <= w and y+ch <= h, "Crop exceeds source")
        k = (shot,row["take"],row["source_sha256"])
        selected.add((k[2],row["source_frame"]))
        if not ranges or ranges[-1]["shot"] != shot:
            ranges.append(dict(shot=shot, start=row["frame"], end=row["frame"]))
        ranges[-1]["end"] += 1
    counts.update(selected_unique=len(selected), edit=len(cuts["frames"]), cuts=len(ranges)-1)
    return dict(schema_version=1, counts=dict(counts), sources=seen, segments=ranges,
                frame_map_sha256=hashlib.sha256(json.dumps(cuts,sort_keys=True).encode()).hexdigest(),
                observations=data.get("observations",[]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    for field in ("root","manifest","cuts"):
        ap.add_argument(field,type=Path)
    args = ap.parse_args()
    print(json.dumps(inventory(args.root,read(args.manifest),read(args.cuts)),ensure_ascii=False,indent=2))

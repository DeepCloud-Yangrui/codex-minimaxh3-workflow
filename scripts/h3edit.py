"""Replay explicit source indices. No retiming by interpolation or implicit frame rates."""
import argparse
import csv
import hashlib
import itertools
import json
import re
import shutil
import subprocess as sp
from copy import deepcopy
from fractions import Fraction
from pathlib import Path, PureWindowsPath

ORDER = ["crop", "scale", "layers"]
FORMAT = ("schema_version", "project_id", "fps", "width", "height")
COLUMNS = ("frame", "shot", "take", "source", "source_sha256", "source_fps",
           "source_frame", "crop", "scale", "layers", "order")


def load(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def save(path, obj):
    with Path(path).open("x", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2, allow_nan=False)


def must(ok, why):
    if not ok:
        raise ValueError(why)


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def safe(s):
    p = PureWindowsPath(s)
    return bool(p.parts) and not p.anchor and ".." not in p.parts and ":" not in s


def integers(values, size):
    return (isinstance(values, list) and len(values) == size and
            all(type(x) is int and x >= 0 for x in values))


def validate(cuts):
    must(cuts["schema_version"] == 1, "unsupported cuts version")
    must(cuts["fps"] in (24, 30) and type(cuts["fps"]) is int, "fps must be 24 or 30")
    must(cuts["project_id"] and cuts["edit_id"], "missing project/edit ID")
    size = [cuts["width"], cuts["height"]]
    must(integers(size, 2) and all(n and n % 2 == 0 for n in size), "even width and height required")
    must(integers([cuts["start"]], 1) and cuts["frames"], "empty or invalid range")
    sources = {}
    for n, row in enumerate(cuts["frames"], cuts["start"]):
        label = f'{row.get("shot", "?")} F{n}: '
        must(all(k in row for k in COLUMNS), label + "missing field")
        must(row["frame"] == n and type(row["frame"]) is int, label + "gap, duplicate or out of order")
        must(row["shot"] and row["take"], label + "missing shot/take")
        must(integers([row["source_frame"]], 1), label + "invalid source index")
        must(type(row["source_fps"]) is int and row["source_fps"] > 0, label + "invalid source fps")
        crop = row["crop"]
        must(integers(crop, 4) and min(crop[2:]) > 0, label + "invalid crop")
        must(integers(row["scale"], 2) and row["scale"] == size, label + "invalid scale")
        must(row["order"] == ORDER and isinstance(row["layers"], list), label + "invalid layer order")
        for a in [row, *row["layers"]]:
            path, digest = a["source"], a["source_sha256"]
            must(safe(path) and re.fullmatch(r"[0-9a-f]{64}", digest), label + "unsafe path or digest")
            must(sources.setdefault(path, digest) == digest, label + "source hash conflict")
            if a is not row:
                must(set(a) == {"source", "source_sha256"}, label + "unknown repair layer fields")
    return cuts


def compatible(old, new):
    validate(old)
    validate(new)
    must(all(old[k] == new[k] for k in FORMAT), "project or format mismatch")


def bounds(c):
    return c["start"], c["start"] + len(c["frames"])


def from_project(directory, root, edit_id, take, overrides=None):
    """Turn a versioned project into a cuts manifest without changing any pick."""
    from h3project import child, verify
    verify(directory, root)
    project_info = load(child(directory, "project.json"))
    cuts = {k: project_info[k] for k in FORMAT}
    cuts.update(edit_id=edit_id, frames=[], start=0)
    picks, sizes = dict(overrides or {}), {}
    for record in project_info["shots"]:
        shot = load(child(directory, record["path"]))
        sid = shot["shot_id"]
        key = picks.pop(sid, take)
        must(key in shot["takes"], f"{sid}: missing take {key}")
        candidate = shot["takes"][key]
        name = candidate["path"]
        if name not in sizes:
            sizes[name] = probe(child(root, name))
        w, h, rate, count = sizes[name]
        for i, n in enumerate(candidate["source_frames"], shot["start"]):
            must(type(n) is int and 0 <= n < count, f"{sid} F{i}: source index")
            cuts["frames"].append(dict(frame=i, shot=sid, take=key, source=name,
                source_sha256=candidate["sha256"], source_fps=rate, source_frame=n,
                crop=[0, 0, w, h], scale=[cuts["width"], cuts["height"]], layers=[], order=ORDER))
    must(not picks, f"unknown shots {list(picks)}")
    return validate(cuts)


def replace(old, patch, a, b, edit_id, retime=False):
    """Replace [a,b) from a complete edit or an isolated patch starting at a."""
    compatible(old, patch)
    p, q = bounds(old)
    x, y = bounds(patch)
    must(p <= a < b <= q and x <= a < y, "invalid replacement range")
    must(edit_id != old["edit_id"], "use a new edit ID")
    if retime:
        must(x == a, "retime requires an isolated patch at the replacement start")
    else:
        must(y >= b and ((x, y) == (p, q) or (x, y) == (a, b)),
             f'{old["frames"][a-p]["shot"]} F{a}: fixed-length patch must cover [{a},{b}) exactly')
    middle = patch["frames"][a-x:None if retime else b-x]
    delta = len(middle) - (b - a)
    tail = old["frames"][b-p:]
    changes = dict(parent=old["edit_id"], patch=patch["edit_id"], interval=[a, b], delta=delta)
    if delta:
        changes["subtitle_shift"] = {"from_frame": b, "by_frames": delta, "review_crossing": [a, b]}
        changes["audio_shift"] = deepcopy(changes["subtitle_shift"])
        changes["shifted_cuts"] = [
            {"shot": row["shot"], "old": row["frame"], "new": row["frame"] + delta}
            for i, row in enumerate(tail) if i == 0 or row["shot"] != tail[i-1]["shot"]]
    rows = [*old["frames"][:a-p], *middle, *(dict(r, frame=r["frame"] + delta) for r in tail)]
    return validate(deepcopy(dict(old, edit_id=edit_id, frames=rows, change=changes)))


def compare(old, new, allow=None, old_hashes=None, new_hashes=None):
    compatible(old, new)
    p, q = bounds(old)
    must((p, q) == bounds(new), "different lengths require a retime report")
    a, b = allow if allow is not None else (p, p)
    must(p <= a <= b <= q, "invalid allowed range")
    visual = old_hashes is not None or new_hashes is not None
    if visual:
        for table in (old_hashes, new_hashes):
            must(isinstance(table, list) and len(table) == q - p and
                 all(re.fullmatch(r"[0-9a-f]{64}", s) for s in table), "incomplete frame hashes")
    diff = []
    for i, (left, right) in enumerate(zip(old["frames"], new["frames"])):
        fields = sorted(k for k in left.keys() | right.keys() if left.get(k) != right.get(k))
        if visual and old_hashes[i] != new_hashes[i]:
            fields.append("pixels")
        if fields:
            diff.append(dict(frame=i+p, shot=left["shot"], fields=fields, protected=not a <= i+p < b))
    bad = [r["frame"] for r in diff if r["protected"]]
    return dict(allowed=[a, b], protected=q-p-(b-a), checked_pixels=visual,
                passed=not bad, violations=bad, changes=diff)


def compare_shifted(old, new, allow, old_hashes, new_hashes):
    """Always check mapping and lossless pixels for duration-changing edits."""
    from h3lock import snapshot, protection
    compatible(old, new)
    for c, table in ((old, old_hashes), (new, new_hashes)):
        must(isinstance(table, list) and len(table) == len(c['frames']) and
             all(re.fullmatch(r"[0-9a-f]{64}", h) for h in table), "incomplete frame hashes")
    return protection(snapshot(old, old_hashes), snapshot(new, new_hashes), allow)


def probe(path):
    data = json.loads(sp.check_output(["ffprobe", "-v", "error", "-count_frames",
                                       "-show_streams", "-of", "json", str(path)]))
    streams = [v for v in data["streams"] if v["codec_type"] == "video"]
    must(len(streams) == 1, "one video required: " + str(path))
    v = streams[0]
    must(Fraction(v["r_frame_rate"]) == Fraction(v["avg_frame_rate"]), "variable source rate")
    rate = Fraction(v["avg_frame_rate"])
    must(rate.denominator == 1, "integer frame rate required")
    return v["width"], v["height"], int(rate), int(v["nb_read_frames"])


def check_sources(cuts, root):
    root = Path(root).resolve(strict=True)
    files, sizes = {}, {}
    for row in validate(cuts)["frames"]:
        label = f'{row["shot"]} F{row["frame"]}: '
        for asset in [row, *row["layers"]]:
            name = asset["source"]
            if name not in files:
                path = (root / name).resolve()
                must(path.is_relative_to(root) and path.is_file(), label + "missing or escaped " + name)
                must(sha(path) == asset["source_sha256"], label + "changed " + name)
                files[name] = path
        name = row["source"]
        if name not in sizes:
            sizes[name] = probe(files[name])
        w, h, rate, count = sizes[name]
        must(rate == row["source_fps"] and row["source_frame"] < count, label + "source fps or frame")
        x, y, cw, ch = row["crop"]
        must(x + cw <= w and y + ch <= h, label + "crop outside source")
    if "source_registry" in cuts:
        from h3sources import check_registry
        check_registry(cuts, root, sizes)
    return files, sizes


FF = ["ffmpeg", "-nostdin", "-v", "error", "-xerror", "-n"]


def decode(path, width, height, limit):
    cmd = FF + ["-noautorotate", "-i", str(path), "-map", "0:v:0", "-an", "-frames:v", str(limit),
                "-fps_mode", "passthrough", "-pix_fmt", "rgb24", "-f", "rawvideo", "-"]
    with sp.Popen(cmd, stdout=sp.PIPE) as process:
        try:
            n = width * height * 3
            for i in range(limit):
                data = process.stdout.read(n)
                must(len(data) == n, f"truncated {path.name} at source frame {i}")
                yield data
            must(process.wait() == 0, "decode failed")
        finally:
            if process.poll() is None:
                process.kill()


def pixels(cuts, files, sizes):
    from PIL import Image
    for source, group in itertools.groupby(cuts["frames"], key=lambda r: r["source"]):
        rows = list(group)
        w, h, _, _ = sizes[source]
        # Retain only selected frames still needed for repeats and reversals.
        last = {r["source_frame"]: i for i, r in enumerate(rows)}
        cache, pos = {}, -1
        stream = decode(files[source], w, h, max(last)+1)
        try:
            for i, row in enumerate(rows):
                n = row["source_frame"]
                while pos < n:
                    data = next(stream)
                    pos += 1
                    if pos in last:
                        cache[pos] = data
                rgb = cache[n] if last[n] > i else cache.pop(n)
                x, y, cw, ch = row["crop"]
                size = tuple(row["scale"])
                if row["crop"] == [0, 0, w, h] and size == (w, h) and not row["layers"]:
                    yield rgb
                    continue
                image = Image.frombytes("RGB", (w, h), rgb).crop((x, y, x+cw, y+ch))
                image = image.resize(size, Image.Resampling.LANCZOS)
                for layer in row["layers"]:
                    with Image.open(files[layer["source"]]) as overlay:
                        must(overlay.mode == "RGBA" and overlay.size == size,
                             f'{row["shot"]} F{row["frame"]}: expected full canvas RGBA layer')
                        image = Image.alpha_composite(image.convert("RGBA"), overlay).convert("RGB")
                yield image.tobytes()
            next(stream, None)
        finally:
            stream.close()


def write_map(cuts, out):
    save(out/"cuts.json", cuts)
    with (out/"map.csv").open("x", newline="", encoding="utf-8-sig") as f:
        csv_out = csv.writer(f)
        csv_out.writerow(["project_id", "edit_id", "fps", *COLUMNS])
        for row in cuts["frames"]:
            csv_out.writerow([cuts["project_id"], cuts["edit_id"], cuts["fps"], *(
                json.dumps(row[k], ensure_ascii=False) if isinstance(row[k], list) else row[k]
                for k in COLUMNS)])


def project(cuts, out, gsap=None):
    if not gsap:
        from finish import GSAP
        gsap = GSAP
    assets = out/"assets"
    assets.mkdir()
    shutil.copyfile(gsap, assets/"gsap.min.js")
    fps, w, h = cuts["fps"], cuts["width"], cuts["height"]
    total = len(cuts["frames"]) / fps
    clips, start = [], 0
    for i, (_, group) in enumerate(itertools.groupby(cuts["frames"], key=lambda r: r["shot"])):
        count = sum(1 for _ in group)
        key = f"clip{i:03d}"
        # Each clip is a self-contained media file, including every hand-picked repeat.
        sp.run(FF + ["-ss", f"{start/fps:.12f}", "-i", str(out/"preview.mp4"),
                     "-frames:v", str(count), "-an", "-c:v", "copy", str(assets/(key+".mp4"))], check=True)
        must(probe(assets/(key+".mp4")) == (w, h, fps, count), key + " media failed")
        clips.append(f'<video class="clip" id="{key}" data-start="{start/fps:.12f}" '
                     f'data-duration="{count/fps:.12f}" data-track-index="0" '
                     f'src="assets/{key}.mp4" muted playsinline preload="auto"></video>')
        start += count
    tags = "\n".join(clips)
    (out/"index.html").write_text(f'''<!doctype html><html lang="zh"><head><meta charset="utf-8">
<meta name="viewport" content="width={w},height={h}"><title>逐镜精剪</title>
<script src="assets/gsap.min.js"></script><style>
*{{margin:0}}html,body,main,video{{width:{w}px;height:{h}px;overflow:hidden}}
main{{position:relative}}video{{position:absolute;inset:0}}</style></head><body>
<main data-composition-id="edit" data-start="0" data-duration="{total:.12f}" data-width="{w}" data-height="{h}">
{tags}
</main><script>
window.__timelines=window.__timelines||{{}};
const tl=gsap.timeline({{paused:true}});
tl.to({{}},{{duration:{total:.12f},ease:"none"}});
window.__timelines.edit=tl;
</script></body></html>''', encoding="utf-8")


def render(cuts, root, out, gsap=None):
    files, sizes = check_sources(cuts, root)
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    write_map(cuts, out)
    w, h, fps = cuts["width"], cuts["height"], cuts["fps"]
    count = len(cuts["frames"])
    master, preview = out/"reference.mkv", out/"preview.mp4"
    cmd = FF + ["-f", "rawvideo", "-pixel_format", "rgb24", "-video_size", f"{w}x{h}",
                "-framerate", str(fps), "-i", "-", "-an", "-c:v", "ffv1", "-pix_fmt", "bgr0", str(master)]
    hashes = []
    with sp.Popen(cmd, stdin=sp.PIPE) as process:
        for rgb in pixels(cuts, files, sizes):
            process.stdin.write(rgb)
            hashes.append(hashlib.sha256(rgb).hexdigest())
        process.stdin.close()
        must(process.wait() == 0, "FFV1 write failed")
    must(probe(master) == (w, h, fps, count), "lossless count or rate mismatch")
    actual = [hashlib.sha256(rgb).hexdigest() for rgb in decode(master, w, h, count)]
    must(hashes == actual, "lossless pixel mismatch")
    save(out/"frames.json", hashes)
    # Intra-only preview enables stream-copy cuts without seeking to a prior GOP.
    sp.run(FF + ["-i", str(master), "-an", "-c:v", "libx264", "-g", "1", "-crf", "15",
                 "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(preview)], check=True)
    must(probe(preview) == (w, h, fps, count), "preview count or rate mismatch")
    report = dict(fps=fps, frames=count, seconds=count/fps, visual_review="pending",
                  reference_sha256=sha(master), preview_sha256=sha(preview),
                  mapping_sha256=sha(out/"cuts.json"), frames_sha256=sha(out/"frames.json"),
                  reference_verified=True, editor="pending")
    try:
        project(cuts, out, gsap)
        report["editor"] = "generated_unverified"
    except (OSError, ValueError, sp.CalledProcessError) as exc:
        report.update(editor="needs_repair", reason=str(exc))
    save(out/"report.json", report)
    return report


def verified_hashes(directory):
    """Recheck the exact files bound to the reference before using its frame hashes."""
    directory = Path(directory)
    report = load(directory/"report.json")
    must(report["reference_verified"] is True, "unverified reference")
    for name, key in (("cuts.json", "mapping"), ("reference.mkv", "reference"),
                      ("frames.json", "frames")):
        must(sha(directory/name) == report[key+"_sha256"], "changed " + name)
    return load(directory/"frames.json")


def restore(cuts, edit_id):
    must(edit_id and edit_id != cuts["edit_id"], "use a new edit ID")
    return validate(deepcopy(dict(cuts, edit_id=edit_id, change={"restored_from": cuts["edit_id"]})))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="cmd", required=True)
    for operation in ("build", "validate", "render", "replace", "restore", "compare"):
        parser = sub.add_parser(operation)
        if operation == "build":
            parser.add_argument("project", type=Path)
            parser.add_argument("--root", type=Path, required=True)
            parser.add_argument("--id", required=True)
            parser.add_argument("--take", required=True)
            parser.add_argument("--picks", type=Path)
            parser.add_argument("--out", type=Path, required=True)
            continue
        parser.add_argument("cuts", type=Path)
        if operation == "validate":
            parser.add_argument("--root", type=Path)
        if operation in ("render", "restore", "replace"):
            parser.add_argument("--root", required=True, type=Path)
            parser.add_argument("--out", required=True, type=Path)
        if operation in ("restore", "replace"):
            parser.add_argument("--id", required=True)
        if operation == "replace":
            parser.add_argument("patch", type=Path)
            parser.add_argument("--range", nargs=2, type=int, required=True)
            parser.add_argument("--retime", action="store_true")
        if operation == "compare":
            parser.add_argument("other", type=Path)
            parser.add_argument("--allow", nargs=2, type=int)
            parser.add_argument("--out", type=Path)
            parser.add_argument("--mapping-only", action="store_true")
    args = p.parse_args()
    if args.cmd == "build":
        picks = load(args.picks) if args.picks else None
        save(args.out, from_project(args.project, args.root, args.id, args.take, picks))
        return
    cuts = validate(load(args.cuts))
    if args.cmd == "validate":
        if args.root:
            check_sources(cuts, args.root)
        print("valid", len(cuts["frames"]), "sources_checked", bool(args.root))
        return
    if args.cmd == "compare":
        data = [] if args.mapping_only else [verified_hashes(f.parent) for f in (args.cuts, args.other)]
        if data:
            must(args.cuts.name == args.other.name == "cuts.json", "use rendered cuts.json")
        other = load(args.other)
        if bounds(cuts) != bounds(other):
            must(args.allow and data, "variable length requires --allow and verified lossless renders")
            result = compare_shifted(cuts, other, args.allow, *data)
        else:
            result = compare(cuts, other, args.allow, *data)
        if args.out:
            save(args.out, result)
        print(json.dumps(result, ensure_ascii=False))
        raise SystemExit(0 if result["passed"] else 1)
    if args.cmd == "replace":
        cuts = replace(cuts, load(args.patch), *args.range, args.id, args.retime)
    if args.cmd == "restore":
        cuts = restore(cuts, args.id)
    check_parent = args.cmd in ("replace", "restore")
    if check_parent:
        must(args.cuts.name == "cuts.json", "replace or restore from rendered cuts.json")
        old_pixels = verified_hashes(args.cuts.parent)
    report = render(cuts, args.root, args.out)
    print(json.dumps(report, ensure_ascii=False))
    if check_parent:
        old = load(args.cuts)
        method = compare_shifted if bounds(old) != bounds(cuts) else compare
        result = method(old, cuts, getattr(args, "range", None),
                         old_pixels, verified_hashes(args.out))
        save(args.out/"comparison.json", result)
        must(result["passed"], f'changed protected frames {result["violations"]}')
    if report["editor"] == "needs_repair":
        raise SystemExit(2)


if __name__ == "__main__":
    main()

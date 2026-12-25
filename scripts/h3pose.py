"""Optional orthographic blocking with clean guide exports. No rendering service required."""
import argparse
import math
from pathlib import Path

from PIL import Image, ImageColor, ImageDraw

from h3edit import integers, load, must, save, sha
from h3project import ident


def remap(points, source, target, mapping=None):
    """Map source pose times to output indices, preserving both endpoints on a full stretch."""
    must(all(type(n) is int and n >= 2 for n in (source, target)), "invalid duration")
    must(points and all(type(i) is int and 0 <= i < source for i in points)
         and sorted(set(points)) == points, "unordered, repeated or missing source poses")
    if mapping is None:
        result = [(2*p*(target-1)+source-1)//(2*(source-1)) for p in points]
    else:
        # Explicit [source, target] rows allow callers to disambiguate repeated source frames.
        must(all(integers(r, 2) and r[0] < source and r[1] < target for r in mapping),
             "invalid explicit frame map")
        must([r[0] for r in mapping] == points, "missing, repeated or reordered mapped event")
        result = [r[1] for r in mapping]
    must(sorted(set(result)) == result, "pose collision or order conflict")
    return result


def vector(p):
    must(isinstance(p, list) and len(p) == 3 and all(type(x) in (int, float) and math.isfinite(x)
                                                      for x in p), "invalid 3D point")
    return p


def projection(scene, pose, view, use_depth):
    """Render spheres and round-ended cylinders in assumed units, with an optional depth buffer."""
    w, h = scene["size"]
    center, scale = vector(view["center"]), view["scale"]
    must(type(scale) in (int, float) and math.isfinite(scale) and scale > 0, "invalid camera scale")
    az, el = map(math.radians, view["angle"] if use_depth else [0, 0])
    # When elevation is zero, the camera looks along +Y and Z points up.
    c, s, ce, se = math.cos(az), math.sin(az), math.cos(el), math.sin(el)

    def xyz(p):
        x, y, z = [(x-y)*scale for x, y in zip(vector(p), center)]
        return w/2+c*x+s*y, h/2+s*se*x-c*se*y-ce*z, s*ce*x-c*ce*y+se*z

    image = Image.new("RGB", (w, h), scene.get("background", "#10232c"))
    pen = ImageDraw.Draw(image)
    if use_depth:
        import numpy as np
        rgba = np.array(image)
        owner = np.zeros((h, w), dtype=np.int32)
        zbuf = np.full((h, w), -np.inf)

    def capsule(a, b, r, color, number):
        x, y, z = a
        u, v, t = b[0]-x, b[1]-y, b[2]-z
        if not use_depth:
            pen.line((x, y, x+u, y+v), fill=color, width=max(1, round(2*r)))
            for cx, cy, _ in (a, b):
                pen.ellipse((cx-r, cy-r, cx+r, cy+r), fill=color)
            return
        left, right = max(0, math.floor(min(x, b[0])-r)), min(w, math.ceil(max(x, b[0])+r+1))
        top, bottom = max(0, math.floor(min(y, b[1])-r)), min(h, math.ceil(max(y, b[1])+r+1))
        if left >= right or top >= bottom:
            return
        yy, xx = np.mgrid[top:bottom, left:right]
        # Maximize the front surface of the swept sphere along the segment.
        length2 = u*u + v*v
        if length2:
            k = ((xx-x)*u+(yy-y)*v)/length2
            dist2 = (xx-x-k*u)**2+(yy-y-k*v)**2
            k += t*np.sqrt(np.maximum(0, r*r-dist2)/(length2*(length2+t*t)))
            k = np.clip(k, 0, 1)
        else:
            k = int(t > 0)
        dx, dy = xx-x-k*u, yy-y-k*v
        surface = r*r - dx*dx - dy*dy
        dz = np.sqrt(np.maximum(0, surface))
        znear = z + k*t + dz
        block = np.s_[top:bottom, left:right]
        hit = (surface >= 0) & (znear > zbuf[block])
        zbuf[block][hit] = znear[hit]
        owner[block][hit] = number
        light = .66+.34*np.clip((-.32*dx-.50*dy+.80*dz)/r, 0, 1)
        rgba[block][hit] = (light[hit, None]*np.array(color)).astype("uint8")

    names = ["background"]
    for number, obj in enumerate(pose["objects"], 1):
        tag = ident(obj["id"])
        must(tag not in names, "duplicate object ID")
        names.append(tag)
        color = ImageColor.getrgb(obj["color"])
        radius = obj["radius"] * scale
        must(len(color) == 3 and radius > 0 and math.isfinite(radius), "invalid color or radius")
        coords = [xyz(p) for p in obj["points"]]
        must(coords, "empty object")
        for a, b in zip(coords, coords[1:] or coords):
            capsule(a, b, radius, color, number)
    visible = None
    if use_depth:
        image = Image.fromarray(rgba)
        counts = np.bincount(owner.ravel(), minlength=len(names))
        visible = {n: int(counts[k]) for k, n in enumerate(names) if k}
    probes = {}
    for label, point in pose.get("probes", {}).items():
        x, y, _ = xyz(point)
        x, y = round(x), round(y)
        front = None
        if use_depth:
            front = names[int(owner[y, x])] if 0 <= x < w and 0 <= y < h else "offscreen"
        probes[label] = dict(xy=[x, y], front=front)
    return image, visible, probes


def render(scene, out, fallback=False):
    must(integers(scene["size"], 2) and all(32 <= x <= 4096 for x in scene["size"]), "invalid canvas")
    times = [p["frame"] for p in scene["poses"]]
    remap(times, scene["frames"], scene["frames"])
    try:
        if not fallback:
            import numpy
    except ImportError:
        fallback = True
    views = scene["views"][:1] if fallback else scene["views"]
    keys = [ident(v["id"]).lower() for v in views]
    must(keys and len(set(keys)) == len(keys), "duplicate or missing camera")
    out = Path(out)
    out.mkdir(parents=True, exist_ok=False)
    (out/"clean").mkdir()
    result = dict(size=scene["size"], frames=scene["frames"], mode="2D" if fallback else "3D",
                  purpose="planning", approved=False, views=views, checks=[])
    sw = 420
    sh = round(sw * scene["size"][1]/scene["size"][0])
    sheet = Image.new("RGB", (sw*len(views), (sh+28)*len(times)), "#122533")
    pen = ImageDraw.Draw(sheet)
    for i, pose in enumerate(scene["poses"]):
        must(pose["objects"], "empty pose")
        for j, view in enumerate(views):
            pic, visible, probes = projection(scene, pose, view, not fallback)
            filename = f"clean/{view['id']}-{pose['frame']}.png"
            pic.save(out/filename)
            result["checks"].append(dict(frame=pose["frame"], camera=view["id"], image=filename,
                                         sha256=sha(out/filename), pixels=visible, probes=probes))
            tile = pic.resize((sw, sh), Image.Resampling.LANCZOS)
            draw = ImageDraw.Draw(tile)
            for pt in probes.values():
                x, y = (round(c*sw/scene["size"][0]) for c in pt["xy"])
                draw.ellipse((x-6, y-6, x+6, y+6), outline="#ffd978", width=2)
            x0, y0 = sw*j, (sh+28)*i
            sheet.paste(tile, (x0, y0+28))
            pen.text((x0+8, y0+7), f"F{pose['frame']:04}   {view['id']}   {result['mode']}   REVIEW ONLY",
                     fill="#ebf8f6")
    sheet.save(out/"review.png")
    save(out/"scene.json", scene)
    save(out/"checks.json", result)
    return result


def compiled_draft(raw, choice, guides, out):
    """Keep the original lock intact. Change the recipe, never the emitted job."""
    import h3compile
    lock, ids = raw["_compiled"], raw["identity"]
    root, sid = Path(lock["root"]).resolve(), ids["shot_id"]
    must(out.resolve().is_relative_to(root), "write a new trial folder inside the project")
    spec = h3compile.load(root, lock["spec"])
    opts = spec["shots"][sid]
    alternative = ident(choice["take_id"])
    must(alternative.casefold() != ids["take_id"].casefold(), "choose a different take ID")
    opts.update(take_id=alternative, attempt_id=ident(choice["attempt_id"]), purpose="comparison")
    opts.pop("retry_of", None)
    spec.get("selected", {}).pop(sid, None)
    for row, guide in zip(choice["selected"], guides):
        opts.setdefault("bindings", []).append(dict(slot="guide", asset_id=row["asset_id"],
            version=row["version"], parts=row["parts"], frame_idx=guide["frame_idx"]))
    out.mkdir(parents=True, exist_ok=False)
    specfile = out/"guided-spec.json"
    save(specfile, spec)
    key = specfile.resolve().relative_to(root).as_posix()
    result = h3compile.prepare(root, lock["board"], key, lock["confirmation"])[sid]
    must(result["status"] == "confirm" and "fingerprint" in result,
         result.get("reason", "review the new recipe and guide asset"))
    before = {k:v for k,v in raw.items() if k not in ("identity", "_compiled", "guides")}
    after = {k:v for k,v in result["job"].items() if k not in ("identity", "guides")}
    must(before == after and result["job"]["guides"] == guides,
         "the registered guide or another input differs from the approved pose")
    h3compile.recheck(raw)
    save(out/"trial.json", dict(choice=choice, submitted=False, status="confirm",
         original=lock, spec=key, shot=sid, fingerprint=result["fingerprint"], guides=guides))


def trials(folder, job, choice, out):
    """Prepare two local variants and preflight both. Never queue either one."""
    from studio import normalize
    folder, job, out = map(Path, (folder, job, out))
    report = load(folder/"checks.json")
    must(report["mode"] == "3D", "2D fallback is review only")
    must(choice.get("confirmed") is True and choice["actor"].strip() and choice["purpose"].strip(),
         "explicit actor, purpose and pose confirmation required")
    raw = load(job)
    # normalize also rechecks every upstream dependency of an existing compiled input.
    must(raw["mode"] in ("existing_first_frame", "existing_first_last_frame") and not raw.get("guides"),
         "use a fixed first frame and a plain input")
    spec, _ = normalize(job.resolve())
    must([spec["width"], spec["height"]] == choice["size"] == report["size"], "size mismatch")
    selected = choice["selected"]
    must(1 <= len(selected) <= 16, "choose 1-16 poses")
    inputs = [x["frame"] for x in selected]
    method = choice["timing"]
    must(method in ("stretch", "map"), "specify stretch or map")
    must(("mapping" in choice) == (method == "map"), "mapping required only for explicit timing")
    timing = choice.get("mapping")
    must(method != "map" or isinstance(timing, list), "explicit frame map required")
    indices = remap(inputs, report["frames"], spec["frames"], timing)
    guides = []
    for x, i in zip(selected, indices):
        must(0 < i < spec["frames"]-1, "guide cannot replace first or last frame")
        view = ident(choice["camera"])
        name = f"clean/{view}-{x['frame']}.png"
        match = [r for r in report["checks"] if r["frame"] == x["frame"] and r["camera"] == view]
        must(len(match) == 1 and x["image"] == match[0]["image"] == name, "choose a clean pose")
        p = (folder/name).resolve()
        must(p.is_relative_to(folder.resolve()) and sha(p) == x["sha256"] == match[0]["sha256"],
             "changed pose or digest")
        guides.append(dict(image=str(p), frame_idx=i))
    if "_compiled" in raw:
        compiled_draft(raw, choice, guides, out)
        return guides
    for field in ("first_frame_image", "last_frame_image"):
        if raw.get(field):
            raw[field] = str((job.parent/raw[field]).resolve())
    # Trial artifacts must not inherit a production take ID or retry record.
    raw.pop("identity", None)
    raw.update(prefix="Plain", guides=[])
    out.mkdir(parents=True, exist_ok=False)
    save(out/"Plain.json", raw)
    save(out/"Guided.json", dict(raw, prefix="Guided", guides=guides))
    left, _ = normalize(out/"Plain.json")
    right, _ = normalize(out/"Guided.json")
    must(dict(left, guides=right["guides"], prefix="Guided") == right, "unexpected trial difference")
    save(out/"trial.json", dict(choice=choice, mapped_frames=indices, submitted=False,
                                plain_sha256=sha(out/"Plain.json"), guided_sha256=sha(out/"Guided.json")))
    return guides


def interpolate_pose(keys, frame):
    """Smooth step on each segment, holding the end points."""
    if frame <= keys[0][0]:
        return tuple(keys[0][1:])
    for left, right in zip(keys, keys[1:]):
        if frame <= right[0]:
            t = (frame-left[0])/(right[0]-left[0])
            t = t*t*(3-2*t)
            return tuple(round(a+(b-a)*t, 5) for a,b in zip(left[1:],right[1:]))
    return tuple(keys[-1][1:])


def perspective(scene, lens, transforms):
    """Use calibrated world coordinates where available, keeping pose() orthographic."""
    from h3space import project_scene
    return project_scene(scene, lens, transforms)


def source_anchors(frame_map, local_indices, frames):
    """Map through the actual cut, never deduplicate or move collided poses."""
    if len(local_indices)>16:
        raise ValueError("Too many guides")
    out=[]
    for local in local_indices:
        if type(local) is not int or not 0<=local<len(frame_map):
            raise ValueError("局部帧号越界")
        original=frame_map[local]
        if type(original) is not int or not 0<original<frames-1:
            raise ValueError("引导点必须位于底片内部")
        if out and original<=out[-1]:
            raise ValueError("原帧撞帧或倒序，重新选帧")
        out.append(original)
    return out


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    r = sub.add_parser("render")
    r.add_argument("scene", type=Path)
    r.add_argument("out", type=Path)
    r.add_argument("--fallback", action="store_true")
    t = sub.add_parser("trials")
    t.add_argument("folder", type=Path)
    t.add_argument("job", type=Path)
    t.add_argument("choice", type=Path)
    t.add_argument("out", type=Path)
    args = p.parse_args()
    if args.action == "render":
        render(load(args.scene), args.out, args.fallback)
    else:
        trials(args.folder, args.job, load(args.choice), args.out)
    print(args.out)

"""Opt-in local contour probes. The ordinary evidence export never enables them."""
import argparse
import hashlib
import json
from pathlib import Path

from PIL import Image, ImageChops, ImageStat
import h3edit as edit
from h3edit import must

KINDS = ("grip", "reappear", "space", "order")


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"),
                                     allow_nan=False).encode()).hexdigest()


def number(row, key, default, low, high):
    v = row.get(key, default)
    must(type(v) is int and low <= v <= high, "invalid " + key)
    return v


class Contour:
    """Follow a distinctive colour near its previous box, never across a gap."""
    def __init__(self, image, spec):
        x, y, w, h = spec["xywh"]
        must(edit.integers(spec["xywh"], 4) and min(w, h) >= 2 and
             x+w <= image.width and y+h <= image.height, "invalid probe")
        self.rect = x, y, x+w, y+h
        sample = ImageStat.Stat(image.crop(self.rect)).median
        self.color = spec.get("rgb", sample)
        must(edit.integers(self.color, 3) and max(self.color) <= 255, "invalid colour")
        self.tolerance = number(spec, "tolerance", 36, 1, 100)
        self.search = number(spec, "search", 12, 1, 128)
        self.initial = None
        # An entirely uniform patch and border cannot locate an object.
        padded = image.crop((max(0,x-3), max(0,y-3), min(image.width,x+w+3),
                             min(image.height,y+h+3)))
        self.uniform = all(high-low < 5 for low, high in padded.getextrema())

    def step(self, image):
        if self.uniform:
            return None
        left, top, right, bottom = self.rect
        margin = 0 if not self.initial else self.search
        x, y = max(0, left-margin), max(0, top-margin)
        crop = image.crop((x, y, min(image.width, right+margin),
                           min(image.height, bottom+margin)))
        # Intersect three channel ranges. Do not follow a single surviving pixel.
        ref = Image.new("RGB", crop.size, tuple(self.color))
        r, g, b = ImageChops.difference(crop, ref).split()
        dist = ImageChops.lighter(r, ImageChops.lighter(g, b))
        mask = dist.point([255 if v <= self.tolerance else 0 for v in range(256)])
        box = mask.getbbox()
        if not box:
            return None
        a, b, c, d = box
        width, height = c-a, d-b
        area = mask.histogram()[255]
        if area < 4 or area < width*height*.06:
            return None
        if self.initial is None:
            self.initial = width, height, area
        else:
            # A zoom, merged objects, occlusion or a second similarly coloured
            # region can be ambiguous. Stop this trace instead of extrapolating.
            if any(not .65 <= cur/orig <= 1.45 for cur, orig in
                   zip((width, height, area), self.initial)):
                return None
        self.rect = x+a, y+b, x+c, y+d
        return self.rect


def gap(a, b):
    return max(0, b[0]-a[2], a[0]-b[2], b[1]-a[3], a[1]-b[3])


def signal(probe, rects, state):
    """All thresholds are expressed in the inspected picture's pixels."""
    kind = probe["kind"]
    prop = rects["prop"]
    eps = number(probe, "gap", 2, 0, 256)
    if kind in ("grip", "reappear"):
        point = rects["hand"]
        if gap(prop, point) > eps:
            return "重现后握点与道具分离" if kind == "reappear" else "握点与道具分离"
        side = probe.get("side")
        if side:
            must(side in ("left", "right"), "expected screen side")
            anchor = rects.get("handle", point)
            dx = anchor[0]+anchor[2]-prop[0]-prop[2]
            if (side == "left" and dx > eps*2) or (side == "right" and dx < -eps*2):
                return "重现位置与设定侧不符" if kind == "reappear" else "握点或把手与设定侧不符"
    elif kind == "space":
        if "screen" in rects:
            screen = rects["screen"]
            if screen[2]-screen[0] < prop[2]-prop[0]:
                return "前景窄于道具，无法验证同尺度完整遮挡"
        elif not state.get("checked"):
            state["checked"] = True
            if rects["table"][1]-prop[3] < number(probe, "minimum", 8, 1, 4096):
                return "起幅下落空间不足"
    else:
        carrier = gap(prop, rects["giver"]) <= eps
        support = gap(prop, rects["receiver"]) <= eps
        if carrier and support:
            state["shared"] = True
        if not carrier and not state.get("shared"):
            return "未见双方共同支撑就已松手"


def observe(images, rows, probes):
    """Each probe restarts from explicitly marked boxes, including reappearances."""
    must(isinstance(probes, list) and probes and rows, "no probe")
    start = rows[0]["frame"]
    pending, alerts, traces = [], [], []
    for p in probes:
        must(p["kind"] in KINDS and p["part"].strip() and p["targets"], "invalid probe")
        must(type(p["start"]) is int and type(p["end"]) is int and
             start <= p["start"] < p["end"] <= start+len(rows), "invalid interval")
        required = {"grip": {"hand"}, "reappear": {"hand"},
                    "space": {"screen"} if "screen" in p["targets"] else {"table"},
                    "order": {"giver", "receiver"}}
        must((required[p["kind"]] | {"prop"}) <= p["targets"].keys(), "missing target")
        traces.append(dict(frames=[], status="active"))
    states = [{} for _ in probes]
    count = 0
    for i, image in enumerate(images):
        row = rows[i]
        count += 1
        f = row["frame"]
        key = row["shot"], row.get("segment_id"), row["take"]
        for j, p in enumerate(probes):
            tr, state = traces[j], states[j]
            if not p["start"] <= f < p["end"] or tr["status"] != "active":
                continue
            meta = dict(kind=p["kind"], part=p["part"], frame=f, shot=row["shot"],
                        source_frame=row["source_frame"], probe=j)
            if f == p["start"]:
                state["key"] = key
                state["tracks"] = {k: Contour(image, spec) for k, spec in p["targets"].items()}
            if key != state["key"]:
                tr["status"] = "cut"
                pending.append(dict(meta, reason="遇到切点，下一镜需重新框选"))
                continue
            boxes = {k: item.step(image) for k, item in state["tracks"].items()}
            lost = [k for k, b in boxes.items() if b is None]
            if lost:
                tr["status"] = "lost"
                pending.append(dict(meta, reason="区域丢失或比例变化，请重新框选", lost=lost))
                continue
            tr["frames"].append(dict(frame=f, xyxy=boxes))
            reason = signal(p, boxes, state)
            if reason and reason != state.get("last"):
                alerts.append(dict(meta, reason=reason))
            state["last"] = reason
            if f == p["end"]-1:
                tr["status"] = "observed"
    must(count == len(rows), "missing frames")
    return dict(alerts=alerts, pending=pending, traces=traces, automatic_approval=False)


def inspect(path, cuts, probes):
    size = cuts["width"], cuts["height"]
    rows = cuts["frames"]
    def images():
        for i, rgb in enumerate(edit.decode(path, *size, len(rows))):
            must(hashlib.sha256(rgb).hexdigest() == rows[i]["sha256"], "input changed")
            yield Image.frombytes("RGB", size, rgb)
    result = observe(images(), rows, probes)
    result.update(mode="assisted", input_sha256=edit.sha(path), probes=probes,
                  rules=edit.sha(Path(__file__)))
    return result


def score(cases, runs):
    """Independent one-to-one scoring. Windows may not overlap for one target."""
    by_kind = {k: dict(hit=0, miss=0, false_alarm=0, quiet=0) for k in KINDS}
    seen, used, results = {}, set(), []
    for c in cases:
        sample, kind, part = c["sample"], c["kind"], c["part"]
        a, b, bad = c["start"], c["end"], c["problem"]
        run = runs[sample]
        must(kind in KINDS and part.strip() and type(bad) is bool and
             type(a) is int and type(b) is int and 0 <= a < b <= run["length"], "bad answer")
        prev = seen.setdefault(sample, [])
        must(all(b <= u or v <= a for u, v in prev), "duplicate or overlapping answer")
        prev.append((a, b))
        hits = [i for i, event in enumerate(run["alerts"])
                if (sample, i) not in used and a <= event["frame"] < b and
                (not bad or (event["part"] == part and event["kind"] == kind))]
        if hits:
            used.update((sample, i) for i in hits)
        unknown = any(start < b and end > a and target == part
                      for start, end, target in run["unknown"])
        outcome = ("hit" if bad else "false_alarm") if hits else ("miss" if bad else "quiet")
        by_kind[kind][outcome] += 1
        results.append(dict(c, result=outcome, unknown=unknown, extra=len(hits[1:])))
    totals = {k: sum(row[k] for row in by_kind.values()) for k in by_kind["space"]}
    def positive(x):
        return x["hit"]+x["miss"]
    def normal(x):
        return x["false_alarm"]+x["quiet"]
    enough = all(positive(x) >= 5 and normal(x) >= 5 for x in by_kind.values())
    quality = (enough and totals["hit"]*5 >= positive(totals)*4 and
               totals["false_alarm"]*10 <= normal(totals) and
               all(x["hit"]*5 >= positive(x)*3 for x in by_kind.values()))
    return dict(totals=totals, by_kind=by_kind, cases=results, enough=enough,
                thresholds_met=quality, unassigned=sum(len(x["alerts"]) for x in runs.values())-len(used),
                unknown=sum(x["unknown"] for x in results))


def seal(samples, answers, excluded, actor):
    """Keep the key outside the lock. A local lock is not a signature."""
    must(samples and answers and actor.strip() and isinstance(excluded, list)
         and all(isinstance(x, str) and x.strip() for x in excluded), "empty holdout")
    hashes, clips = set(), {}
    for s in samples:
        name, origin = s["sample"], s["origin"]
        cfg = edit.load(s["config"])
        must(origin.strip() and origin not in excluded and name.strip() and
             name not in clips and "watch" in cfg and not cfg.get("events"), "invalid sample")
        sha = edit.sha(Path(s["movie"]))
        must(sha not in hashes, "duplicate sample")
        hashes.add(sha)
        clips[name] = dict(sha=sha, config=digest(cfg), origin=origin,
                           held_out_real=s.get("held_out_real") is True)
    must(set(clips) == {x["sample"] for x in answers}, "answer set mismatch")
    return dict(schema=1, clips=clips, actor=actor, rules=edit.sha(Path(__file__)),
                excluded=excluded, answer_sha256=digest(answers))


def scan(lock, samples, out):
    import h3evidence as ev
    must(lock["rules"] == edit.sha(Path(__file__)), "rules changed")
    out.mkdir(parents=True, exist_ok=False)
    runs = {}
    for num, s in enumerate(samples):
        name = s["sample"]
        clip = lock["clips"][name]
        cfg = edit.load(s["config"])
        must(name not in runs and digest(cfg) == clip["config"] and
             clip["origin"] == s["origin"], "sample changed")
        folder = out/str(num)
        result = ev.extract(Path(s["movie"]), folder, dict(cfg, sha256=clip["sha"]), trial=True)
        watch = result["watch"]
        unknown = [(item["frame"], watch["probes"][item["probe"]]["end"], item["part"])
                   for item in watch["pending"]]
        runs[name] = dict(alerts=watch["alerts"], unknown=unknown, length=len(result["rows"]),
                          evidence=str(num)+"/index.html", evidence_sha256=edit.sha(folder/"evidence.json"))
    must(runs.keys() == lock["clips"].keys(), "missing sample")
    edit.save(out/"raw-scan.json", dict(lock=digest(lock), runs=runs))


def grade(lock, folder, answers):
    raw = edit.load(folder/"raw-scan.json")
    must(raw["lock"] == digest(lock) and digest(answers) == lock["answer_sha256"],
         "lock or answers changed")
    must(raw["runs"].keys() == lock["clips"].keys(), "missing run")
    reviewed = {}
    for name, result in raw["runs"].items():
        path = (folder/result["evidence"]).with_name("evidence.json").resolve()
        must(path.is_relative_to(folder.resolve()) and edit.sha(path) == result["evidence_sha256"],
             "evidence changed")
        ev = edit.load(path)
        watch = ev["watch"]
        probes = watch["probes"]
        must(watch["rules"] == lock["rules"] and watch["input_sha256"] == lock["clips"][name]["sha"]
             and result["alerts"] == watch["alerts"], "scan changed")
        reviewed[name] = dict(alerts=watch["alerts"], length=len(ev["rows"]),
                              unknown=[(q["frame"], probes[q["probe"]]["end"], q["part"])
                                       for q in watch["pending"]])
        for c in answers:
            if c["sample"] == name:
                must(any(p["kind"] == c["kind"] and p["part"] == c["part"]
                         and p["start"] <= c["start"] and c["end"] <= p["end"] for p in probes),
                     "window outside trial")
    result = score(answers, reviewed)
    # Historical locks remain readable. Only the strict split and frozen-run checks in
    # h3holdout.grade_blind can recommend a new detector for human review.
    independent = False
    # A lost trace is not affirmative evidence of a correct normal prediction.
    unresolved = any(r["unknown"] and not r["problem"] for r in result["cases"])
    result.update(mode="assisted", eligible_for_review=independent and
                  result["thresholds_met"] and not unresolved, default_enabled=False)
    return result


def review(folder, index, action, actor, reason):
    """Triage a detector suggestion only. It cannot approve or close a film issue."""
    path = folder/"evidence.json"
    key = edit.sha(path)
    report = edit.load(path)["watch"]
    must(report and actor.strip() and reason.strip(), "missing session, actor or reason")
    items = report["alerts"] + report["pending"]
    must(0 <= index < len(items), "unknown suggestion")
    entries = folder/"triage"
    entries.mkdir(exist_ok=True)
    files = sorted(entries.glob("*.json"))
    previous = "pending"
    for entry in files:
        item = edit.load(entry)
        must(item["evidence_sha256"] == key, "report changed, start a new session")
        if item["index"] == index:
            previous = item["action"]
    allowed = ("accept", "dismiss") if previous in ("pending", "reopen") else ("reopen",)
    must(action in allowed, "reopen before revising a decision")
    edit.save(entries/f"{len(files):07}.json", dict(
        evidence_sha256=key, index=index, suggestion=items[index], action=action,
        actor=actor, previous=previous, reason=reason))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    for label, fields in (("seal", ("samples","answers","excluded","out")),
                          ("scan", ("lock","samples","out")),
                          ("grade", ("lock","folder","answers","out"))):
        command = sub.add_parser(label)
        for field in fields:
            command.add_argument(field, type=Path)
        if label == "seal":
            command.add_argument("--actor", required=True)
    queue = sub.add_parser("review")
    queue.add_argument("folder", type=Path)
    queue.add_argument("index", type=int)
    queue.add_argument("action_name", choices=("accept", "dismiss", "reopen"))
    queue.add_argument("--actor", required=True)
    queue.add_argument("--reason", required=True)
    a = parser.parse_args()
    if a.action == "review":
        review(a.folder, a.index, a.action_name, a.actor, a.reason)
    elif a.action == "seal":
        edit.save(a.out, seal(edit.load(a.samples), edit.load(a.answers), edit.load(a.excluded), a.actor))
    elif a.action == "scan":
        scan(edit.load(a.lock), edit.load(a.samples), a.out)
    else:
        edit.save(a.out, grade(edit.load(a.lock), a.folder, edit.load(a.answers)))


if __name__ == "__main__":
    main()

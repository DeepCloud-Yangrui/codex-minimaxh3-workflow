"""Keep planned, observed and reviewed action times separate from edit positions."""
import argparse
from collections import defaultdict
from copy import deepcopy
from pathlib import Path
import re

from PIL import Image, ImageChops, ImageStat

import h3edit as edit
from h3edit import load, must, save
from h3evidence import crop_box
from h3lock import key
from h3project import identity


def nonempty(s):
    return isinstance(s, str) and bool(s.strip())


def validate(record):
    identity(record)
    must(nonempty(record.get("event_id")), "事件需要唯一编号")
    must(re.fullmatch("[a-f0-9]{64}", record.get("source_sha256", "")), "缺少底片摘要")
    must(record.get("stage") in ("planned", "candidate", "verified"), "未知的事件状态")
    must(nonempty(record.get("evidence")), "缺少判断依据")
    a, b = record.get("start"), record.get("end")
    must(type(a) is type(b) is int and 0 <= a < b, "请给出底片帧区间 [start,end)")
    box = record.get("box")
    must(edit.integers(box, 4) and min(box[2:]) > 0, "请标出底片区域 x,y,w,h")
    if record["stage"] == "verified":
        must(nonempty(record.get("actor")), "缺少实际复核人")
    return record


def plan_record(task, event, event_id, source_sha256, box):
    """Use one event from h3compile.timing, retaining its planned status."""
    n = event["source_frame"]
    return validate(dict(identity(task), event_id=event_id, stage="planned",
                         source_sha256=source_sha256, box=list(box), start=n, end=n+1,
                         evidence="分镜计划，尚未在底片核实"))


def visibility(row, box):
    x, y, w, h = row["crop"]
    a, b, cw, ch = box
    if a >= x+w or b >= y+h or a+cw <= x or b+ch <= y:
        return "outside"
    if a < x or b < y or a+cw > x+w or b+ch > y+h:
        return "partial"
    return "review_layers" if row["layers"] else "visible"


def project_events(cuts, records, root=None):
    """Map from the untrimmed source. Never substitute a nearest frame or approval."""
    edit.validate(cuts)
    must(isinstance(records, list), "请提供事件列表")
    sizes = edit.check_sources(cuts, root)[1] if root is not None else {}
    index = defaultdict(list)
    for row in cuts["frames"]:
        sig = (row["shot"], row["take"], row["source_sha256"])
        index[sig].append(row)
    results, ids, legacy = [], set(), {}
    for item in records:
        r = validate(item)
        uid = r["event_id"]
        must(uid not in ids, "同一份清单不能重复事件编号 "+uid)
        ids.add(uid)
        must(cuts["project_id"] == r["project_id"], "事件与剪辑项目不一致")
        sig = (r["shot_id"], r["take_id"], r["source_sha256"])
        hits = []
        for row in index.get(sig, []):
            seq = row.get("sequence_id", cuts.get("sequence_id"))
            if seq is not None and seq != r["sequence_id"]:
                continue
            attempt = row.get("attempt_id")
            if attempt is not None and attempt != r["attempt_id"]:
                continue
            if seq is None or attempt is None:
                tag = (r["sequence_id"], r["attempt_id"])
                must(legacy.setdefault((sig, seq, attempt), tag) == tag,
                     "旧剪辑缺少场次或尝试编号，不能将同一底片归到多个任务")
            if sizes:
                w, h, _, n = sizes[row["source"]]
                must(r["end"] <= n and crop_box({"xywh": r["box"]}, (w, h)),
                     uid+" 事件或局部框超出底片")
            if r["start"] <= row["source_frame"] < r["end"]:
                hits.append(dict(frame=row["frame"], source_frame=row["source_frame"],
                                 visibility=visibility(row, r["box"])))
        visible = [hit["frame"] for hit in hits if hit["visibility"] == "visible"]
        if not hits:
            vis = "not_selected"
        elif len(visible) == len(hits):
            vis = "visible"
        elif len(set(h["visibility"] for h in hits)) == 1:
            vis = hits[0]["visibility"]
        else:
            vis = "mixed"
        if vis != "visible":
            status = vis
        elif r["end"]-r["start"] > 1:
            status = "interval"
        elif len(hits) != 1:
            status = "multiple"
        else:
            status = r["stage"]
        results.append(dict(deepcopy(r), matches=hits, positions=visible, visibility=vis, status=status))
    return dict(schema_version=1, cut_key=key(cuts), edit_id=cuts["edit_id"], fps=cuts["fps"],
                records=deepcopy(records), events=results)


def verified_frame(cuts, report, event_id):
    """Rebuild before use. A review note cannot select a hidden or repeated occurrence."""
    must(isinstance(report, dict) and key(project_events(cuts, report.get("records"))) == key(report),
         "剪辑或事件发生变化，请重新核对")
    result = next((e for e in report["events"] if e["event_id"] == event_id), None)
    must(result is not None and result["status"] == "verified", "需要人工核实且唯一可见的动作帧")
    return result["positions"][0]


def event_anchor(take, record, name):
    """Return a copy with a native h3pair anchor. Do not copy final timeline coordinates."""
    r = validate(record)
    must(r["stage"] == "verified" and r["start"]+1 == r["end"], "需要已核实的单帧")
    must(nonempty(name) and all(take[k] == r[k+"_id"] for k in ("project","sequence","shot","take"))
         and take["sha256"] == r["source_sha256"] and
         take.get("attempt_id", r["attempt_id"]) == r["attempt_id"], "候选与事件不一致")
    out = deepcopy(take)
    out.setdefault("anchors", {})[name] = r["start"]
    out.setdefault("actual_events", {})[name] = deepcopy(r)
    return out


def inspect_source(path, hint, out, radius=8):
    """Export the marker and its neighbours, ranking local motion only as a search aid."""
    r = validate(hint)
    must(edit.sha(path) == r["source_sha256"], "底片发生变化")
    w, h, _, n = edit.probe(path)
    box = crop_box({"xywh": r["box"]}, (w,h))
    must(box and r["end"] <= n and type(radius) is int and 0 <= radius <= 120, "框选或事件超出范围")
    first, last = max(0, r["start"]-radius), min(n, r["end"]+radius)
    out.mkdir(parents=True, exist_ok=False)
    rows, previous = [], None
    for i, rgb in enumerate(edit.decode(path, w, h, last)):
        if i < first:
            continue
        area = Image.frombytes("RGB", (w,h), rgb).crop(box)
        image = f"region-{i}.png"
        area.save(out/image)
        grey = area.convert("L")
        delta = None if previous is None else round(
            ImageStat.Stat(ImageChops.difference(previous,grey)).mean[0], 4)
        rows.append(dict(frame=i, image=image, delta=delta))
        previous = grey
    # A peak can be a cut or camera motion. Never infer contact from it.
    peaks = sorted((x for x in rows if x["delta"]), key=lambda x: -x["delta"])
    guesses = []
    for row in peaks:
        f = row["frame"]
        if any(abs(f-x["peak"]) <= 2 for x in guesses):
            continue
        proposal = dict(identity(r), stage="candidate", event_id=r["event_id"]+"-motion-"+str(f),
                        start=max(first,f-1), end=min(last,f+2), peak=f, box=r["box"],
                        source_sha256=r["source_sha256"], evidence="局部亮度变化，需检查接触关系")
        guesses.append(proposal)
        if len(guesses) == 3:
            break
    result = dict(marker=r, observations=rows, candidates=guesses)
    save(out/"evidence.json",result)
    return result


def impacted(old, new, records, plan):
    """Compare actual edits, including equal-length recuts and moving boundaries."""
    import h3post
    from h3lock import differences, snapshot
    edit.compatible(old,new)
    a, b = (project_events(c,records) for c in (old,new))
    todo = [x["event_id"] for x,y in zip(a["events"],b["events"]) if x != y]
    left, right = old["frames"], new["frames"]
    diffs = differences(snapshot(old,[key(f) for f in left]),snapshot(new,[key(f) for f in right]))
    edit_info = new.get("change", {})
    delta = len(right)-len(left)
    outline = []
    if delta and edit_info.get("parent")==old["edit_id"] and edit_info.get("delta")==delta:
        outline = h3post.affected(plan, edit_info["interval"][1], delta)
    # A bounded edit can still alter events, captions or tracks inside the replaced range.
    before = {f["frame"]:f for f in left}
    after = {f["frame"]:f for f in right}
    changed = {k for k in before.keys()|after.keys() if before.get(k)!=after.get(k)}
    local = []
    for group in ("captions","tracks","face_boxes","grades","events","cuts"):
        for number, obj in enumerate(plan.get(group, []), 1):
            if group in ("cuts","events"):
                f = obj["frame"] if isinstance(obj,dict) else obj
                affected = f in changed or (group=="cuts" and f-1 in changed)
            else:
                affected = any(obj["start"]<=f<obj["end"] for f in changed)
            if affected:
                local.append(dict(group=group,line=number))
    return dict(old=a["cut_key"], new=b["cut_key"], changed_events=todo, post_shift=outline,
                post_review=local, film=diffs, requires_review=a["cut_key"]!=b["cut_key"])


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    sub=parser.add_subparsers(dest="mode",required=True)
    scan=sub.add_parser("scan")
    scan.add_argument("source",type=Path)
    scan.add_argument("marker",type=Path)
    scan.add_argument("--radius",type=int,default=8)
    scan.add_argument("--out",type=Path,required=True)
    apply=sub.add_parser("map")
    apply.add_argument("cuts",type=Path)
    apply.add_argument("records",type=Path)
    apply.add_argument("--root",type=Path,required=True)
    apply.add_argument("--out",type=Path,required=True)
    apply.add_argument("--previous",type=Path)
    apply.add_argument("--post",type=Path)
    args=parser.parse_args()
    if args.mode=="scan":
        inspect_source(args.source,load(args.marker),args.out,args.radius)
    else:
        cuts,records=load(args.cuts),load(args.records)
        result=project_events(cuts,records,args.root)
        impact=None
        if args.previous:
            old=load(args.previous)
            edit.check_sources(old,args.root)
            impact=impacted(old,cuts,records,load(args.post) if args.post else {})
        else:
            must(not args.post,"--post requires --previous")
        args.out.mkdir(parents=True,exist_ok=False)
        save(args.out/"events.json",result)
        if impact is not None:
            save(args.out/"impact.json",impact)


def shot_frames(cuts, shot):
    """A phase window is relative to one contiguous narrative shot, even across internal edits."""
    selected=[r for r in edit.validate(cuts)['frames'] if r['shot']==shot]
    must(selected and selected[-1]['frame']-selected[0]['frame']+1==len(selected),
         'Missing or disjoint narrative shot '+shot)
    return selected


def review_windows(cuts, records):
    """A complete contiguous interval can be a search range but never an inferred exact point."""
    from h3post import sample_window
    report = project_events(cuts,records)
    result = []
    for item in report['events']:
        hits = item['matches']
        positions = item['positions']
        sources = [r['source_frame'] for r in hits]
        start = cuts['start']
        selected = [cuts['frames'][n-start] for n in positions]
        reason = None
        if not hits or item['visibility']!='visible':
            reason=item['visibility']
        elif (len(sources) != item['end']-item['start']
              or any(value != item['start']+i for i,value in enumerate(sources))):
            reason='missing, repeated or retimed source'
        elif positions != list(range(positions[0],positions[0]+len(positions))) or len({
                (r['source'], r.get('clip_id')) for r in selected})!=1:
            reason='crossed a splice'
        elif any(r['source_fps'] != cuts['fps'] for r in selected):
            reason='different source rate'
        window = [positions[0],positions[-1]+1] if reason is None else None
        samples = (sample_window(window[0]-start,window[1]-start,cuts['fps']) if window else None)
        exact = positions[0] if window and item['status']=='verified' else None
        result.append(dict(event_id=item['event_id'], role=item.get('role'), stage=item['stage'],
                           status=item['status'], frames=window, samples=samples, exact=exact,
                           source=[item['start'],item['end']], reason=reason, positions=positions,
                           evidence=item['evidence'], actor=item.get('actor')))
    return result


if __name__=="__main__":
    main()

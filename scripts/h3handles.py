"""Plan H3 handles or propose a protected same-source recut. Never dispatch or select."""
import argparse
from copy import deepcopy
from pathlib import Path

import h3assets
import h3compile
import h3edit as edit
import h3events
import h3stats
from h3edit import load, must, save


ROUTES = {
    "face": ("单首帧", "先看表情变化，避免尾图提前固定反应"),
    "endpoint": ("单首帧与双端对照", "落点固定，检查到达前有没有提前完成动作"),
    "contact": ("单首帧", "先看接触与支撑，如动作失败可另试已核对的姿势"),
    "continue": ("续接上镜", "必须由编译器核对已选底片的实际末帧，撤回后重新审核"),
    "identity": ("简化首帧", "多人物身份不稳定时可单独评估全参考方案"),
    "still": ("静止首帧", "静态尾镜允许不额外预留动作余量"),
}


def required(intervals, limit):
    must(isinstance(intervals, list), "请给出保留区间数组")
    result = set()
    for pair in intervals:
        must(isinstance(pair, list) and edit.integers(pair, 2) and pair[0] < pair[1] <= limit,
             "必须保留的底片帧超界或为空")
        result.update(range(*pair))
    return result


def handles(frames, fps=24, lead=6, trail=6, keep=None, available=None):
    """Margins and keep intervals are source frames. Frame conversion belongs to h3compile."""
    must(type(fps) is int and fps in (24,30) and type(frames) is int and frames > 0 and
         edit.integers([lead, trail], 2), "目标、帧率或前后余量无效")
    length = 1+(frames-1)*24//fps
    size = length+lead+trail
    legal = next((k for k in range(39,346,17) if k >= size), None)
    must(legal is not None, f"需要 {size} 帧，超过 345 帧，请拆镜或重新安排动作")
    m = legal if available is None else available
    must(type(m) is int and m in range(39,346,17) and m >= size, "现有生成长度不足或不合法")
    protect = required([] if keep is None else keep, m)
    shot = dict(edit_frames=frames, gen_frames=m)
    starts = []
    for i in range(lead, m-length-trail+1):
        table = h3compile.timing(shot, {"source_in":i}, fps, [])
        if protect.issubset(table["source_frames"]):
            starts.append(i)
    must(starts, "没有可完整保留动作的起点，请重排或拆镜")
    center = min(starts, key=lambda i:abs((i-lead)-(m-length-trail-i)))
    picks = h3compile.timing(shot, {"source_in":center}, fps, [])["source_frames"]
    return dict(edit_frames=frames, fps=fps, source_length=length, required=size,
                minimum=legal, gen_frames=m, starts=starts, source_in=center, source_frames=picks,
                actual_lead=center, actual_trail=m-1-picks[-1], keep=keep or [])


def action_handles(action,space,fps):
    """Calculate the minimum legal take and bind each action to unique native frames."""
    n=action["frames"]
    lead,trail=space.get("lead",6),space.get("trail",6)
    result=handles(n,fps,lead,trail,keep=space.get("keep"),available=space.get("gen_frames"))
    if result["gen_frames"]>result["minimum"]:
        why=space.get("length_reason")
        must(isinstance(why,str) and why.strip(),"Longer take requires length_reason")
    if "source_frames" in space:
        picks=h3compile.timing(dict(edit_frames=n,gen_frames=result["gen_frames"]),
                               {"map":space["source_frames"]},fps,[])["source_frames"]
        must(picks==sorted(picks) and picks[0]>=lead and picks[-1]+trail<result["gen_frames"],
             "Recheck handles for source_frames")
        must(required(result["keep"],result["gen_frames"]).issubset(picks),"Missing protected frames")
        result.update(source_frames=list(picks),source_in=picks[0],starts=[picks[0]],
                      source_length=picks[-1]-picks[0]+1,actual_lead=picks[0],
                      actual_trail=result["gen_frames"]-1-picks[-1])
    issues=[]
    mapping={}
    for stage in action["phases"]:
        selected=result["source_frames"][stage["start"]:stage["end"]]
        mapping[stage["id"]]=selected
        if stage["visibility"]!="must_show":
            continue
        if len(set(selected)) < (stage["min_frames"]*24+fps-1)//fps:
            issues.append(stage["id"]+" 缺少足够独立动作帧")
        if any(set(selected).intersection(mapping[k]) for k in stage["after"]):
            issues.append(stage["id"]+" 与前置动作重复使用同一源帧，需另核分界")
    return dict(result,issues=issues,phase_sources=mapping)


def plan(board, spec, requests):
    """Return new copies, preserving the source recipe and existing manual maps."""
    board, spec = deepcopy(board), deepcopy(spec)
    fps = board.get("fps", 24)
    by_id = {s["shot_id"]:s for s in board["shots"]}
    must(isinstance(requests, dict) and requests, "请列出要规划的镜头")
    dependencies, errors = h3compile.dependencies(deepcopy(by_id), spec["shots"])
    must(not errors, f"先解决拍摄依赖 {errors}")
    items = {}
    for sid, req in requests.items():
        must(sid in by_id and sid in spec["shots"], f"{sid} 缺分镜或拍摄参数")
        shot, opt = by_id[sid], spec["shots"][sid]
        must("map" not in opt, f"{sid} 有逐帧表，请单独复核，不能覆盖")
        kind = req["kind"]
        must(kind in ROUTES, f"{sid} 未知拍法")
        upstream = opt.get("continue_from") or shot.get("continue_from")
        must(bool(upstream) == (kind=="continue"), f"{sid} 续拍须与 continue_from 一致")
        margin = 0 if kind=="still" else 6
        n = shot["edit_frames"] if "edit_frames" in shot else shot["end"]-shot["start"]
        prior = shot.get("gen_frames")
        must(prior is None or (type(prior) is int and prior in range(39,346,17)), "旧生成长度无效")
        opts = dict(lead=req.get("lead", margin), trail=req.get("trail", margin), keep=req.get("keep"))
        # Never silently shorten a previously longer recipe.
        size = handles(n, fps, opts["lead"], opts["trail"])["minimum"]
        item = handles(n, fps, **opts, available=max(prior or 0, size))
        shot["gen_frames"] = item["gen_frames"]
        opt["source_in"] = item["source_in"]
        method, reason = ROUTES[kind]
        first = bool(upstream or shot.get("inputs", {}).get("first"))
        last = bool(shot.get("inputs", {}).get("last"))
        slots = {b["slot"] for b in opt.get("bindings", [])}
        images = (int(not first and not (slots & {"first","ref2va"})) +
                  int(bool(shot.get("last_image_prompt")) and not last and "last" not in slots))
        items[sid] = dict(item, route=method, reason=reason, original=prior,
                          extra_frames=item["gen_frames"]-prior if prior is not None else None,
                          one_run=dict(h3=1, images=images), upstream=upstream)
    affected = set(items)
    while True:
        more = {k for k,v in dependencies.items() if affected.intersection(v)}-affected
        if not more:
            break
        affected.update(more)
    for k in affected:
        spec.get("selected", {}).pop(k, None)
    return board, spec, dict(shots=items, planning_only=True, submitted=0, recheck=sorted(affected),
                             one_run=dict(h3=len(items), images=sum(v["one_run"]["images"] for v in items.values())),
                             note="仅按当前输入估一轮。替代拍法、失败和重试另计。新配方须重新编译与复核。")


def segment(cuts, shot):
    rows = [r for r in cuts["frames"] if r["shot"] == shot]
    must(rows and len(rows) == rows[-1]["frame"]-rows[0]["frame"]+1, "需要唯一且连续的镜头片段")
    return dict(cuts, frames=rows, start=rows[0]["frame"])


def recut(old, recipe, *, records=None, post=None, root=None):
    """A different duration requires explicit retime and a distinct edit ID."""
    edit.validate(old)
    records = [] if records is None else records
    sid = recipe["shot"]
    base = segment(old, sid)
    rows = base["frames"]
    head = rows[0]
    a, b = edit.bounds(base)
    must(recipe.get("reason", "").strip(), "说明为什么试剪")
    must(recipe["source_sha256"] == head["source_sha256"], "底片摘要不匹配")
    def const(row):
        return {k:v for k,v in row.items() if k not in ("frame","source_frame")}

    must(head["source_fps"] == 24 and not head["layers"] and all(const(r)==const(head) for r in rows),
         "自动试剪仅支持固定裁框的单一 24 fps 底片，动态裁框和修补层请另备逐帧表")
    start, n = recipe["source_in"], recipe.get("edit_frames", b-a)
    must(type(start) is int and type(n) is int and 0 <= start < 345 and 0 < n <= 432, "试剪帧号无效")
    delta = n-(b-a)
    must(not delta or recipe.get("retime") is True, "改时长请明确 retime 再重锁")
    source = h3compile.timing(dict(edit_frames=n,gen_frames=345),
                              dict(source_in=start), old["fps"], [])["source_frames"]

    keep = required(recipe.get("keep", []), 345)
    must(keep or recipe.get("keep_events") or recipe.get("still") is True, "先标出必须保留的动作区间")
    must(keep.issubset(source), "试剪会截断必须保留的动作")
    patch = dict(base, edit_id=recipe["edit_id"]+"-segment",
                 frames=[dict(head, frame=a+i, source_frame=f) for i, f in enumerate(source)])
    new = edit.replace(old, patch, a, b, recipe["edit_id"], retime=bool(delta))
    mapped = h3events.project_events(new, records, root)
    by_id = {r["event_id"]:r for r in mapped["events"]}
    for uid in recipe.get("keep_events", []):
        item = by_id.get(uid)
        must(item and item["shot_id"]==sid and item["stage"]=="verified", "必留事件缺失或未经核实")
        kept = {m["source_frame"] for m in item["matches"] if m["visibility"]=="visible"}
        must(set(range(item["start"], item["end"])).issubset(kept), "关键事件被切掉、裁掉或遮挡")
    selected = h3stats.lookup_cuts(new)[sid, head["take"]]["selected_frames"]
    must(selected==source, "取帧表与新剪辑不一致")
    impact = h3events.impacted(old, new, records, post or {})
    impact.update(shot=sid, reason=recipe["reason"], source_frames=selected,
                  old_frames=[r["source_frame"] for r in rows], delta=delta,
                  review_edges=[a, a+n], requires_relock=True, post_supplied=post is not None,
                  status="pending", release_approved=False, submitted=0)
    return new, impact


def preview(root, old, new, recipe, records, out):
    """Two local lossless extracts for h3pair. Keep all verification attached to the sources."""
    import h3pair
    sid = recipe["shot"]
    info = dict(project=old["project_id"], sequence=old.get("sequence_id") or "local",
                shot=sid, variable="只比较同一底片的取帧", kind="节奏")
    takes = []
    for route, cuts in (("原剪",old), ("试剪",new)):
        part = segment(cuts,sid)
        target = out/("normal" if not takes else "revision")
        edit.render(part, root, target)
        path = target/"reference.mkv"
        manifest = h3events.project_events(part, records)
        anchors = {}
        for e in manifest["events"]:
            if e["status"] == "verified":
                anchors[e["event_id"]] = h3events.verified_frame(part, manifest, e["event_id"])-part["start"]
        takes.append(dict(info, path=str(path.resolve()), route=route, take=route, sha256=edit.sha(path),
                          reviewed=False, blockers=[], edit_anchors=anchors))
    # A review copy may request neither. It cannot promote a rendered extract to a production take.
    save(out/"comparison.json", dict(info, takes=takes))
    h3pair.compare(dict(info, takes=takes), out/"compare", edit_anchors=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="mode", required=True)
    plan_parser = sub.add_parser("plan")
    plan_parser.add_argument("root", type=Path)
    plan_parser.add_argument("board")
    plan_parser.add_argument("spec")
    plan_parser.add_argument("requests", type=Path)
    cut = sub.add_parser("recut")
    cut.add_argument("root", type=Path)
    cut.add_argument("cuts", type=Path)
    cut.add_argument("recipe", type=Path)
    cut.add_argument("--records", type=Path)
    cut.add_argument("--post", type=Path)
    cut.add_argument("--preview", action="store_true")
    for action in (plan_parser,cut):
        action.add_argument("out", type=Path)
    args = parser.parse_args()
    if args.mode == "plan":
        board = h3assets.read_project(args.root, args.board)
        revised, spec, report = plan(board, h3assets.load(args.root,args.spec),load(args.requests))
        args.out.mkdir(parents=True, exist_ok=False)
        save(args.out/"board.json", revised)
        save(args.out/"spec.json", spec)
        save(args.out/"handles.json", report)
    else:
        cuts, recipe = load(args.cuts), load(args.recipe)
        post = load(args.post) if args.post else None
        records = load(args.records) if args.records else []
        new, impact = recut(cuts, recipe, records=records, post=post, root=args.root)
        args.out.mkdir(parents=True, exist_ok=False)
        save(args.out/"cuts.json", new)
        save(args.out/"impact.json", impact)
        if args.preview:
            preview(args.root, cuts, new, recipe, records, args.out)
    print(args.out)


if __name__ == "__main__":
    main()

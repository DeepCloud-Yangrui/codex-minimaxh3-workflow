"""Compile reviewed shots into ordinary H3 JSON files. Local planning only, never queues jobs."""
import argparse
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import subprocess as sp
import tempfile

from PIL import Image

import h3assets as assets
from h3assets import need, digest, local, load
import h3plan
import h3beats
from h3project import ident, identity
import studio


GENERATION = {"width", "height", "video_steps", "image_steps", "video_seed", "image_seed",
              "last_image_seed", "backend", "prefix"}
PICTURES = {"first": "first_frame_image", "last": "last_frame_image", "reference": "reference_image"}


class Waiting(ValueError):
    pass


class Clarify(ValueError):
    pass


def checksum(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True, allow_nan=False).encode()).hexdigest()


def timing(shot, option, fps, events):
    n, m = shot["edit_frames"], shot["gen_frames"]
    need(type(m) is int and 39 <= m <= 345 and (m-5)%17 == 0, "生成长度应为 39–345 内的 17k+5")
    start = option.get("source_in", 0)
    need(type(start) is int and start >= 0, "起点须为非负整数")
    need("map" not in option or "source_in" not in option, "不能同时提供逐帧映射和起点")
    picks = option.get("map", [start+i*24//fps for i in range(n)])
    need(isinstance(picks, list) and len(picks)==n and all(type(i) is int and 0<=i<m for i in picks),
         "取帧越界或长度不符，请增加生成长度或确认逐帧映射")
    return dict(edit_fps=fps, edit_frames=n, gen_fps=24, gen_frames=m, source_frames=picks,
                events=[dict(e, source_frame=picks[e["frame"]]) for e in events])


def tail(root, sid, selected, upstream):
    """Check actual last pixels, not just the name of a still."""
    from finish import probe
    item = selected.get(sid, {})
    if not (item.get("approved") is True and item.get("evidence") and upstream.get("fingerprint") and
            item.get("fingerprint")==upstream["fingerprint"] and
            item.get("take_id")==upstream["job"]["identity"]["take_id"]):
        raise Waiting(f"等 {sid} 当前版本选版和实际底片")
    movie = local(root, item["movie"])
    need(digest(movie)==item["movie_sha256"], f"{sid} 底片摘要变化")
    image = local(root, item["path"])
    need(image.name.lower()=="end.png" and digest(image)==item["sha256"], f"{sid} 必须是已核对的 end.png")
    w,h,n = probe(movie)
    job = upstream["job"]
    need((w,h,n)==(job["width"],job["height"],job["frames"]), f"{sid} 底片规格不符")
    raw = sp.check_output(["ffmpeg","-nostdin","-v","error","-xerror","-i",str(movie),"-an",
                           "-vf",f"select=eq(n\\,{n-1})","-frames:v","1","-pix_fmt","rgb24",
                           "-f","rawvideo","-"])
    with Image.open(image) as im:
        need(im.size==(w,h) and im.convert("RGB").tobytes()==raw, f"{sid} 与实际最后一帧不同")
    return dict(kind="actual", selected=True, path=item["path"], sha256=item["sha256"],
                source=item["movie"], index=n-1)


def attach(root, shot, catalog, bindings):
    """Bind slots and ordered Ref2VA references to exact catalog versions."""
    refs, guides, provenance = [], [], []
    by_id = {}
    inputs = shot.setdefault("inputs", {})
    for row in bindings:
        entry = assets.reference(row, catalog)
        key, version = entry["asset_id"], entry["version"]
        need(by_id.setdefault(key, version)==version, f"{key} 版本冲突")
        slot = row["slot"]
        allowed = entry.get("allowed_uses")
        need((allowed is None or (isinstance(allowed,list) and slot in allowed)) and
             slot not in entry["exclude"] and "送入模型" not in entry["exclude"], f"{key} 禁止用于 {slot}")
        path = local(root, entry["path"])
        provenance.append(dict(binding=row, asset=entry))
        if slot=="ref2va":
            rule = row["rule"]
            need(isinstance(rule,str) and rule.strip(), f"{key} 未给参考规则")
            ref = dict(path=str(path), role=entry["role"], rule="仅参考"+"、".join(row["parts"])+"。"+rule)
            for k in ("events","allow_truncate"):
                if k in row:
                    ref[k] = row[k]
            refs.append(ref)
        elif slot=="guide":
            guides.append(dict(image=str(path), frame_idx=row["frame_idx"]))
        else:
            need(slot in PICTURES and slot not in inputs, f"{key} 未知用途或重复 {slot}")
            inputs[slot] = dict(path=entry["path"], sha256=entry["sha256"])
    return refs, guides, provenance


def make_job(root, shot, spec, opt, context, catalog, dep_info):
    sid = shot["shot_id"]
    ids = identity(dict(project_id=spec["project_id"], sequence_id=spec["sequence_id"],
                        shot_id=sid, take_id=opt["take_id"], attempt_id=opt["attempt_id"],
                        **{k:opt[k] for k in ("purpose","retry_of") if k in opt}))
    allowed = GENERATION | {"take_id","attempt_id","purpose","retry_of","video_prompt",
                            "guide_link","bindings","source_in","map","depends_on","continue_from","constraints","reason"}
    need(set(opt) <= allowed, f"{sid} 未知字段 {sorted(set(opt)-allowed)}，请核对")
    beats = shot["action_beats"]
    text = [shot[k] for k in ("purpose","scale","camera","gaze","motion","margin")]
    text += [beats[k] for k in ("prepare","drive","contact","recover")]
    text += [context["scene"].get("description"), context["director"].get("color"), opt.get("constraints")]
    draft = "。".join(str(v).strip("。") for v in text if v)
    job = dict(identity=ids, prefix=opt.get("prefix", "Shot_"+sid), fps=24,
               video_prompt=opt.get("video_prompt", draft), frames=shot["gen_frames"],
               width=opt.get("width",context["width"]), height=opt.get("height",context["height"]))
    job.update({k:v for k,v in opt.items() if k in GENERATION})
    if "runplan" in spec:
        job["_runplan"]=spec["runplan"]
    if "reason" in opt:
        job["reason"]=opt["reason"]
    if "guide_link" in opt:
        from h3guidelink import pin
        job["_guide_link"]=pin(local(root,opt["guide_link"]))
    bindings = opt.get("bindings", [])
    for ref in shot.get("refs", []):
        if ref.get("audit_only") is True:
            continue
        matches = [b for b in bindings if (b["asset_id"],b["version"])==(ref["asset_id"],ref["version"])]
        if not matches:
            raise Clarify(f'{ref["asset_id"]} 要用于哪个输入？仅供审片时指定 audit_only')
        need(all(set(b["parts"]) <= set(ref["parts"]) for b in matches),
             f'{ref["asset_id"]} 绑定超出分镜已核对部位')
    refs, guides, provenance = attach(root, shot, catalog, bindings)
    if refs:
        need(not any([shot["inputs"], guides, shot.get("continue_from"), shot.get("locked"),
                      shot.get("image_prompt"), shot.get("last_image_prompt")]), "多参考与首尾图或引导图冲突")
        job.update(mode="ref2va", refs=refs)
    else:
        if shot.get("continue_from"):
            previous = shot["continue_from"]
            dep_info[previous]["tail"] = tail(root, previous, spec.get("selected",{}), dep_info[previous])
            previous_shots = {previous: dict(views=dict(end=dep_info[previous]["tail"]))}
        else:
            previous_shots = {}
        route = h3plan.route(root, shot, previous_shots)
        job.update(mode=route["mode"], guides=guides)
        for name, obj in route["inputs"].items():
            job[PICTURES[name]] = str(local(root, obj["path"]))
        for k in ("image_prompt","last_image_prompt"):
            if k in shot:
                job[k] = shot[k]

    with tempfile.TemporaryDirectory() as scratch:
        source = Path(scratch)/"draft.json"
        studio.save(source, job)
        wire, files = studio.normalize(source)
    file_ids = {}
    for name,path in files.items():
        sha = file_ids[name] = digest(path)
        if path.suffix.lower() != ".mp4":
            with Image.open(path) as im:
                im.verify()
        for entry in context["assets"]:
            asset_path = (root / entry["path"]).resolve()
            if entry["sha256"]==sha or asset_path==path:
                key = entry["asset_id"]
                need(entry["sha256"]==sha, f"{key} 文件摘要变化")
                need(entry["status"]=="usable" and "送入模型" not in entry["exclude"],
                     f"{key} 资产未获模型使用许可")
                need(any(pair["asset"]==entry for pair in provenance), f"{key} 请显式绑定版本、用途和部位")
    return dict(job=job, draft=draft, prompt_changed=draft!=job["video_prompt"],
                inputs=file_ids, references=provenance, compiled_prompt=wire["video_prompt"])


def dependencies(boards, choices):
    deps, bad = {}, {}
    prev = None
    for sid,shot in boards.items():
        opt = choices.get(sid, {})
        links = shot.get("depends_on", [])
        new_links = opt.get("depends_on", [])
        if not all(isinstance(v,list) and all(isinstance(i,str) for i in v) for v in (links,new_links)):
            bad[sid] = "请把生产依赖写成镜号数组"
            deps[sid] = []
        else:
            deps[sid] = list(dict.fromkeys(links+new_links))
        cont = opt.get("continue_from", shot.get("continue_from"))
        if cont:
            if shot.get("continue_from", cont)!=cont or cont!=prev:
                bad[sid] = "续拍必须接紧邻上一镜，不能替换原有依赖"
            else:
                shot["continue_from"] = cont
                if cont not in deps[sid]:
                    deps[sid].append(cont)
        for key in deps[sid]:
            if key not in boards:
                bad[sid] = f"缺前置 {sid} → {key}"
        prev = sid
    return deps, bad

def prepare(root, board, specname, confirmation=None):
    root = Path(root).resolve()
    source = assets.read_project(root, board)
    spec = load(root, specname)
    confirmed = load(root, confirmation) if confirmation else {}
    need(isinstance(confirmed,dict), "确认文件须为镜号和指纹的对应表")
    choices = spec["shots"]
    fps = source.get("fps",24)
    need(fps in (24,30), "剪辑帧率须为 24 或 30")
    boards = {ident(x["shot_id"]):deepcopy(x) for x in source["shots"]}
    need(len({k.casefold() for k in boards})==len(boards), "镜号大小写冲突")
    need(not (set(choices)-set(boards)), "拍摄单中有分镜外镜号")
    entries = assets.rows(root,source.get("assets",[]))
    catalog, invalid = {}, {}
    for entry in entries:
        key = entry["asset_id"],entry["version"]
        need(key not in catalog and key not in invalid, f"资产版本重复 {key}")
        try:
            catalog.update(assets.registry(root,[entry]))
        except (ValueError,OSError) as e:
            invalid[key] = str(e)
    source["assets"] = list(catalog.values())
    # Let the original director check all facts. Resolve production inputs later, per shot.
    report = h3plan.analyze(root,source,route_fn=lambda *args:dict(depends_on=[]))
    unsafe = h3beats.unsafe_pixels(root, source, report["coverage"])
    scenes = {sc["scene_id"]:sc for sc in report["scenes"]}
    deps, ambiguous = dependencies(boards, choices)
    notes = {sid:[issue for issue in report["issues"] if issue["shot_id"]==sid] for sid in boards}
    events = assets.rows(root,source.get("events",[]))
    result = {}

    def compile_one(sid, trail):
        if sid in trail:
            raise Clarify("循环依赖 "+" → ".join(trail+[sid]))
        if sid in result:
            return result[sid]
        row = dict(shot_id=sid, depends_on=deps[sid], notes=notes[sid])
        try:
            if sid in ambiguous:
                raise Clarify(ambiguous[sid])
            upstream = {}
            for key in deps[sid]:
                prior = compile_one(key,trail+[sid])
                if prior["status"]!="ready":
                    if "循环依赖" in prior.get("reason",""):
                        raise Clarify(prior["reason"])
                    raise Waiting(f"等 {key} 补齐并确认")
                chosen = spec.get("selected",{}).get(key,{})
                if (chosen.get("approved") is not True or not chosen.get("evidence") or
                    chosen.get("fingerprint")!=prior["fingerprint"] or
                    chosen.get("take_id")!=prior["job"]["identity"]["take_id"]):
                    raise Waiting(f"等 {key} 当前任务的选版证据")
                movie = local(root,chosen["movie"])
                need(digest(movie)==chosen["movie_sha256"], f"{key} 底片摘要变化")
                upstream[key] = dict(fingerprint=prior["fingerprint"], job=prior["job"], selection=chosen)
            shot = boards[sid]
            baseline = deepcopy(shot)
            opt = choices.get(sid)
            need(isinstance(opt,dict), f"{sid} 缺拍摄参数")
            if source.get("managed") or "intent" in shot:
                import h3intent
                row["intent"] = h3intent.check(shot,opt)
            contact_log = [line for line in report["events"]
                           if line["event"]["shot_id"] == sid and
                           ("support" in line["event"] or "support" in line["before"])]
            if contact_log:
                row["continuity"] = contact_log
            refs = shot.get("refs",[])+opt.get("bindings",[])
            for ref in refs:
                pair = ref["asset_id"],ref["version"]
                if pair in invalid:
                    raise ValueError(f"{pair} {invalid[pair]}")
            h3beats.guard_bindings(root, opt.get("bindings", []), catalog, unsafe)
            issues = [e["reason"] for e in notes[sid] if e["level"] in ("error","pending")]
            need(not issues,"，".join(issues))
            seen = {k:assets.frame(root,v)["sha256"] for k,v in shot.get("views",{}).items()}
            if "edit_frames" not in shot:
                shot["edit_frames"] = shot["end"]-shot["start"]
            if "action" in shot:
                from h3action import compile_actions
                row["action"]=compile_actions(shot,shot["action"])
                row["action_windows"]=h3beats.action_windows(row["action"])
            row["timing"] = timing(shot,opt,fps,[e for e in events if e["shot_id"]==sid])
            context = dict(scene=scenes[shot["scene_id"]],director=report["director"],
                           assets=entries,width=source.get("width",896),height=source.get("height",384))
            row.update(make_job(root,shot,spec,opt,context,catalog,upstream))
            if "intent" in row:
                import h3first
                gate = row["gate"] = h3first.inspect(shot,row)
                need(not gate.get("issues"), "，".join(gate.get("issues",[])))
                if gate["status"]=="pending":
                    raise Clarify("请重新核对首图和裁切并记录 first_review")
                row["job"]["_managed"] = dict(video=gate["video"])
            row["fingerprint"] = checksum(dict(row=row,board=baseline,view_digests=seen,
                upstream=upstream,scene=context["scene"],director=context["director"]))
            if confirmed.get(sid)!=row["fingerprint"]:
                raise Clarify("请重新确认已变更的分镜、任务或素材" if sid in confirmed else "请确认提示和输入")
            row["status"]="ready"
        except (ValueError, OSError, KeyError, TypeError, sp.CalledProcessError) as exc:
            state = "waiting" if isinstance(exc,Waiting) else "confirm" if isinstance(exc,Clarify) else "missing"
            row.update(status=state, reason=f"{sid} {exc}")
        result[sid] = row
        return row

    for sid in boards:
        compile_one(sid,[])
    return {sid:result[sid] for sid in boards}


def recheck(job):
    """Called before validation or dispatch. Old copies must not bypass a changed selection."""
    lock = job["_compiled"]
    need("_runplan" not in job or isinstance(job["_runplan"],dict),"拍摄计划标识有误")
    sid = job["identity"]["shot_id"]
    entries = prepare(lock["root"],lock["board"],lock["spec"],lock["confirmation"])
    row = entries.get(sid,{})
    need(row.get("status")=="ready" and row.get("fingerprint")==lock["fingerprint"]
         and row["job"]=={k:v for k,v in job.items() if k!="_compiled"},
         f"{sid} 任务或依赖已变化，重新编译并确认")


def build(root, board, spec, out, confirm=None):
    root = Path(root).resolve()
    rows = prepare(root,board,spec,confirm)
    ready = [r for r in rows.values() if r["status"]=="ready"]
    names = [r["job"]["prefix"].casefold() for r in ready]
    need(len(set(names))==len(names), "就绪任务前缀冲突")
    out.mkdir(exist_ok=False,parents=True)
    for r in ready:
        lock = dict(root=str(root),board=board,spec=spec,confirmation=confirm,fingerprint=r["fingerprint"])
        key = r["shot_id"]
        assets.write(out/(key+".json"), dict(r["job"],_compiled=lock))
    routes = {r["shot_id"]:r for r in ready}
    batches, blocked = h3plan.batches(routes)
    need(not blocked, "依赖未就绪")
    from h3continuity import changes
    diff = changes(rows, load(root, confirm) if confirm else {})
    assets.write(out/"schedule.json",dict(planning_only=True, submitted=0, shots=rows, review_changes=diff,
                                          ready=list(routes), batches=batches))
    assets.write(out/"review.json",{k:v["fingerprint"] for k,v in rows.items() if v.get("fingerprint")})
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root",type=Path)
    parser.add_argument("board")
    parser.add_argument("--spec",required=True)
    parser.add_argument("--confirm")
    parser.add_argument("--out",type=Path,required=True)
    args = parser.parse_args()
    report = build(args.root,args.board,args.spec,args.out,args.confirm)
    for sid,row in report.items():
        print(sid,row["status"],row.get("reason",""))
    return 0 if all(r["status"]=="ready" for r in report.values()) else 2


if __name__=="__main__":
    raise SystemExit(main())

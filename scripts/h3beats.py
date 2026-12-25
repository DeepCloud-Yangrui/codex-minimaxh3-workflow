"""Exact-frame pose rehearsal. No pose, review or preview decision is a selected take."""
from hashlib import sha256
from html import escape
from pathlib import Path

from PIL import Image, ImageChops, ImageOps, ImageStat

from h3assets import frame, load, local, need, rows


ORDER = {
    "still": ("start",),
    "expression": ("start", "peak", "end"),
    "smile": ("start", "smile", "end"),
    "nod": ("start", "dip", "return"),
    "handoff": ("prepare", "contact", "hold", "release", "end"),
    "action": ("start", "peak", "end"),
}
LABELS = dict(start="起始", peak="变化", end="结束", prepare="准备", contact="接触",
              hold="托稳", release="松手", dip="低头", smile="微笑", missing="占位",
              **{"return": "回正"})
SOURCES = {"image", "sketch", "marked", "pose", "placeholder"}


def action_windows(action):
    """Parallel windows in final edit coordinates, never inferred from held poses."""
    return [{k:p[k] for k in ("id","start","end","min_frames","regions")}
            for p in action["phases"] if p["visibility"]=="must_show"]


def sequence(shot):
    """Return intervals in edit frames. Do not invent an intermediate pose."""
    n = shot["edit_frames"]
    perf = shot.get("performance")
    if perf is None:
        views = shot.get("views", {})
        keys = [k for k in ("start", "peak", "end") if views.get(k)] or ["missing"]
        return [dict(phase=k, frames=(i+1)*n//len(keys)-i*n//len(keys),
                     image=views.get(k), source_kind="image" if views.get(k) else "placeholder")
                for i, k in enumerate(keys) if (i+1)*n//len(keys) > i*n//len(keys)]
    need(isinstance(perf, dict) and perf.get("kind") in ORDER, "请填写表演类型")
    poses = perf.get("poses")
    need(isinstance(poses, list) and poses, "请明确分配每个姿势的来源和时长")
    seen = []
    required = ORDER[perf["kind"]]
    for p in poses:
        need(isinstance(p, dict) and type(p.get("frames")) is int and p["frames"] > 0,
             "节拍长度应为正整数")
        need(p.get("phase") in required and p["phase"] not in seen, "未知或重复的表演阶段")
        seen.append(p["phase"])
        kind = p.get("source_kind", "image")
        need(kind in SOURCES and bool(p.get("image")) == (kind != "placeholder"),
             "节拍必须列出图源，缺图请显式写 placeholder")
        need(type(p.get("insert", False)) is bool, "insert 只能填布尔值")
        need(not p.get("label") or isinstance(p["label"], str), "姿势说明须为文本")
        if kind == "pose":
            need(isinstance(p.get("checks"), str) and p.get("camera"), "空间示意缺 checks 和 camera")
    need(seen == [v for v in required if v in seen], "表演次序不成立，交接必须先托稳再松手")
    need(sum(p["frames"] for p in poses) == n, "表演时长与原镜不等，请另建剪辑版本")
    return poses


def three_views(shot):
    """Bridge one/five-pose shots to the legacy three-view continuity strip."""
    if not shot.get("performance"):
        return shot
    poses = sequence(shot)
    selected = (poses[0], poses[len(poses)//2], poses[-1])
    derived = {name: p["image"] for name, p in zip(("start", "peak", "end"), selected)
               if p.get("image")}
    return dict(shot, views=derived)


def pixels(root, ref):
    info = frame(root, ref)
    with Image.open(local(root, info["path"])) as im:
        src = ImageOps.exif_transpose(im).convert("RGB")
    key = sha256(f"{src.width}x{src.height}:".encode()+src.tobytes()).hexdigest()
    return info, key, src.resize((64, 64), Image.Resampling.LANCZOS)


def pose_mode(root, pose, info):
    checks = load(root, pose["checks"])
    mode = checks["mode"]
    need(mode in ("2D", "3D"), "空间预演模式未知")
    matches = [r for r in checks["checks"] if r["camera"] == pose["camera"] and
               r["sha256"] == info["sha256"] and
               local(root, str(Path(pose["checks"]).parent/r["image"])) == local(root, info["path"])]
    need(matches, "缺少该机位的预演图或摘要不匹配，不能标作已核")
    return mode


def review_only(entry):
    """Review flags travel with a declared image, even after a rename."""
    return (entry.get("review_only") or entry.get("annotated") or
            entry.get("role") in ("marked", "review", "说明图", "标注图") or
            entry.get("source_kind") in ("marked", "placeholder") or
            entry.get("source_kind") == "sketch" and entry.get("checked") is not True or
            Path(entry.get("path", "")).name.lower() == "review.png")


def coverage(root, shot, start=0):
    perf = shot.get("performance") or {}
    poses = sequence(shot)
    kind = perf.get("kind", "legacy")
    required = ORDER.get(kind, ())
    missing = [name for name in required if not any(p["phase"] == name for p in poses)]
    cursor, known, result, cuts, notes = start, {}, [], set(), []
    for p in poses:
        phase = p["phase"]
        src = p.get("source_kind", "image")
        row = dict(phase=phase, label=p.get("label") or LABELS[phase], start=cursor,
                   end=cursor+p["frames"], source_kind=src, insert=p.get("insert", False))
        if row["insert"]:
            cuts.update((cursor, row["end"]))
        if src == "placeholder":
            notes.append(f'{row["label"]}缺素材，仅占位')
        else:
            info, key, thumb = pixels(root, p["image"])
            row.update(image=info, pixels=key, review_only=bool(review_only(p) or review_only(info)))
            if src == "pose":
                mode = pose_mode(root, p, info)
                row.update(mode=mode, camera=p["camera"], angle_verified=False)
                if mode == "2D":
                    row["review_only"] = True
                    notes.append("二维降级，仅看排位，其他角度未核")
            if src == "marked":
                notes.append("标注图只在说明版显示，干净版留空")
            if key in known:
                row["repeat_of"] = known[key][0]
                notes.append(f'{row["label"]}复用{LABELS[row["repeat_of"]]}的画面')
            else:
                for old, prior in known.values():
                    delta = ImageStat.Stat(ImageChops.difference(prior, thumb)).mean
                    if sum(delta)/3 <= 3:
                        row["near"] = old
                        notes.append(f'{row["label"]}与{LABELS[old]}相近，保留细微表演待复看')
                        break
                known[key] = phase, thumb
        result.append(row)
        cursor = row["end"]
    cuts.difference_update((start, cursor))
    if cuts:
        notes.append("新增切点待重审 " + "、".join(f"F{x}" for x in sorted(cuts)))
    if missing:
        notes.append("缺少" + "、".join(LABELS[p] for p in missing))
    choice = perf.get("choice", {})
    need(isinstance(choice, dict) and choice.get("status", "pending") in ("pending", "adopt", "reject"),
         "预演只可待审、采纳或退回")
    if choice.get("status", "pending") != "pending":
        need(choice.get("reason") and choice.get("reviewer"), "预演选择须留原因和复核人")
    if perf.get("replaces"):
        need(perf["replaces"] != shot.get("purpose") and choice.get("reason"),
             "改表演须同步修改镜头目的并记录理由")
    if kind in ("smile", "nod"):
        need(perf.get("intent") == shot.get("purpose") and perf.get("intent") and
             (kind != "smile" or "点头" not in perf["intent"]), "表演变化须同步修改意图和镜头目的")
    understand = perf.get("understand") or (shot.get("purpose") if kind == "legacy" else "")
    incomplete = not all((shot.get("cause"), shot.get("reaction"), understand))
    if incomplete:
        notes.append("待补观众需要看懂的变化、触发或反应")
    limited = (kind == "legacy" or incomplete or missing or len(known) < len(poses)
               or any(r["source_kind"] == "marked" for r in result))
    stage = "构图预演" if limited else ("静止构图" if kind == "still" else "动作预演待看")
    return dict(shot_id=shot["shot_id"], kind=kind, scope=stage, start=start, end=cursor,
                understand=understand, cause=shot.get("cause"), reaction=shot.get("reaction"),
                gaze=shot.get("gaze"), poses=result, distinct=len(known), missing=missing,
                new_cuts=sorted(cuts), notes=notes, choice=choice or dict(status="pending"),
                performance_verified=False, take_selected=False)


def unsafe_pixels(root, data, report):
    blocked = {p["pixels"] for item in report.values() for p in item["poses"] if p.get("review_only")}
    for entry in rows(root, data.get("assets", [])):
        if review_only(entry) and Path(entry["path"]).suffix.lower() not in (".mp4", ".mov", ".webm"):
            blocked.add(pixels(root, entry["path"])[1])
    return blocked


def guard_bindings(root, bindings, catalog, blocked):
    for binding in bindings:
        entry = catalog[binding["asset_id"], binding["version"]]
        is_video = Path(entry["path"]).suffix.lower() in (".mp4", ".mov", ".webm")
        need(not review_only(entry) and (is_video or not blocked or
             pixels(root, entry["path"])[1] not in blocked), "说明图、二维降级或未核草图只能预演")


def protect_inputs(root, data, report):
    """Reject direct inputs matching a known marked or unreviewed pose, including re-encoded PNGs."""
    blocked = unsafe_pixels(root, data, report)
    for shot in data["shots"]:
        for name, ref in shot.get("inputs", {}).items():
            info = {"path": ref} if isinstance(ref, str) else ref
            if review_only(info) or (blocked and pixels(root, ref)[1] in blocked):
                yield shot["shot_id"], f"{name} 是说明图、二维降级或未核草图，只能预演"


def summary(items):
    out = ['<h2>动作覆盖</h2><p>先看干净版，再核对事件与视线。预演采纳不等于选片。</p>']
    for item in items.values():
        out.append(f'<article><b>{escape(item["shot_id"])} · {item["scope"]}</b>')
        out.append("<p>" + " → ".join(escape(str(item[k] or "待补"))
                                      for k in ("cause", "understand", "reaction")) + "</p>")
        out.append(f'<p>视线　{escape(str(item["gaze"] or "待补"))}</p>')
        for row in item["poses"]:
            out.append(f'<small>F{row["start"]}–{row["end"]-1}　{escape(row["label"])}　'
                       f'{row["end"]-row["start"]} 帧　{row["source_kind"]}　'
                       f'{escape(row.get("image", {}).get("path", "缺素材"))}</small>')
        out.extend(f'<p>{escape(note)}</p>' for note in item["notes"])
        choice = item["choice"]
        status = {"adopt":"预演采纳", "reject":"退回", "pending":"待审"}[choice.get("status", "pending")]
        out.append(f'<p>{status}　{escape(str(choice.get("reason", "")))}</p>')
        out.append("</article>")
    return "".join(out)


def reject_preview(path):
    """Rehearsal frames have provenance in their PNG metadata even after a rename."""
    if Path(path).suffix.lower() in ('.png', '.jpg', '.jpeg', '.webp'):
        with Path(path).open("rb") as stream:
            if stream.read(8) != b"\x89PNG\r\n\x1a\n":
                return
        with Image.open(path) as im:
            need(not im.info.get("h3_review_only"), "预演图未核准，不能直接进入任务包")


def visible_run(sequence, region_names, start, end, cut):
    """Longest contiguous span inside the cut with all required landmarks visible."""
    best = run = 0
    for row in sequence[max(start, cut[0]):min(end, cut[1])]:
        run = run + 1 if set(region_names) <= set(row["visible"]) else 0
        best = max(best, run)
    return best

"""Offline checks on declared continuity. No frame is approved by these checks."""
import argparse
import hashlib
import html
import json
from pathlib import Path, PureWindowsPath

from PIL import Image, ImageOps


def need(value, why):
    if not value:
        raise ValueError(why)


def local(root, name):
    need(isinstance(name, str) and name and ":" not in name and
         not PureWindowsPath(name).anchor and ".." not in PureWindowsPath(name).parts,
         f"仅允许项目相对路径 {name}")
    path = (root / name).resolve(strict=True)
    need(path.is_relative_to(root.resolve()) and path.is_file(), f"项目外引用 {name}")
    return path


def load(root, name):
    text = local(root, name).read_text(encoding="utf-8-sig")
    if name.lower().endswith(".jsonl"):
        return [json.loads(line) for line in text.splitlines() if line.strip()]
    return json.loads(text)


def write(path, data):
    with path.open("x", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2, allow_nan=False)


def rows(root, spec):
    if isinstance(spec, str):
        spec = load(root, spec)
    if isinstance(spec, dict):
        spec = [spec]
    need(isinstance(spec, list), "清单需要数组、对象或项目下的 JSON / JSONL")
    result = [load(root, x) if isinstance(x, str) else x for x in spec]
    need(all(isinstance(x, dict) for x in result), "记录应为对象")
    return result


def read_project(root, manifest):
    plan = load(root, manifest)
    project = load(root, "project.json") if (root / "project.json").exists() else {}
    inputs = rows(root, plan.get("shots", project.get("shots", [])))
    shots = []
    known = set()
    for row in inputs:
        base = load(root, row["path"]) if "path" in row else {}
        shot = {**base, **row}
        key = shot["shot_id"]
        need(isinstance(key, str) and key.strip() and key not in known
             and key == base.get("shot_id", key), f"镜头编号重复或不匹配 {key}")
        known.add(key)
        shots.append(shot)
    need(shots, "缺少分镜")
    return {**project, **plan, "shots": shots}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def frame(root, value):
    if isinstance(value, str):
        value = {"path": value}
    need(isinstance(value, dict), "图像引用须有 path")
    path = local(root, value["path"])
    sha = digest(path)
    if "sha256" in value:
        need(sha == value["sha256"], f"画面摘要变化 {value['path']}")
    kind = value.get("kind", "draft")
    need(kind in ("draft", "actual"), f"画面类型错误 {kind}")
    if kind == "actual":
        need(value.get("source") and type(value.get("index")) is int and value["index"] >= 0,
             f"实帧需要注明来源和从零起的帧号 {value['path']}")
    return {**value, "kind": kind, "sha256": sha}


def inside(point):
    return (isinstance(point, list) and len(point) == 2 and
            all(type(x) in (int, float) and 0 <= x <= 1 for x in point))


def registry(root, spec):
    versions = {}
    for x in rows(root, spec):
        key = x["asset_id"], x["version"]
        need(all(isinstance(v, str) and v.strip() for v in key) and key not in versions,
             f"资产编号和版本重复或为空 {key}")
        need(all(isinstance(x[k], list) for k in ("allowed", "exclude"))
             and not set(x["allowed"]).intersection(x["exclude"]), f"部位标记冲突 {key}")
        need(x.get("role") and x.get("source") and x.get("status"), f"缺少资产用途、来源或状态 {key}")
        path = local(root, x["path"])
        need(x["sha256"] == digest(path), f"资产摘要变化 {key} {x['path']}")
        versions[key] = x
    return versions


def reference(row, catalog):
    """Fail closed on any unverified reference or unsupported part."""
    key = row["asset_id"], row["version"]
    need(key in catalog, f"找不到资产版本 {key}")
    x = catalog[key]
    need(x["status"] == "usable" and x["source"] not in ("unknown", "未知"), f"来源或状态待确认 {key}")
    need(isinstance(row.get("parts"), list) and row["parts"], f"未指定参考部位 {key}")
    bad = set(row["parts"]) - set(x["allowed"])
    need(not bad, f"{key} 禁止参考或尚未核对的部位 {sorted(bad)}")
    return x


def advance(previous, event):
    state = _advance(previous, event)
    if "support" in previous or "support" in event:
        from h3continuity import extend
        return extend(previous, event, state)
    return state


def _advance(previous, event):
    """Pure state transition. A rejected observation never replaces the last valid record."""
    state = dict(previous)
    action = event["action"]
    anchor = state.get("location")
    old = state.get("owner"), state.get("hand")
    owner, hand = event.get("owner"), event.get("hand")
    location = event.get("location")
    if "point" in event:
        need(inside(event["point"]), "接触点应在归一化画幅内")
    if action in ("occluded", "offscreen"):
        state["visibility"] = action
        return state
    if action in ("release", "throw", "put_down"):
        need((not owner or owner == old[0]) and (not hand or hand == old[1]),
             f"松手者与上次握持 {old} 不一致")
    if action in ("carry", "hold", "grip", "take", "handoff", "regrip"):
        need(owner and hand, "缺少持有者或接触部位")
        if action in ("carry", "hold"):
            need(not anchor and not state.get("airborne"), f"仍在{anchor or '空中'}，缺取回或接住依据")
        if action in ("take", "handoff", "regrip"):
            need(event.get("source"), "取回、交接或换手须注明证据")
        if action == "take":
            need(anchor or state.get("airborne"), "取回前缺少原落点或离手记录")
            need(not location or location == anchor, f"取回位置与原落点 {anchor} 不符")
            state.pop("location", None)
            state.pop("airborne", None)
        if action in ("handoff", "regrip"):
            need(old[0], "交接前未登记持有者")
            if action == "regrip":
                need(owner == old[0], "换手时持有者改变，需登记交接")
        elif old[0]:
            need(old == (owner, hand), f"原为 {old}，变为 {(owner, hand)}，缺少换手或交接")
        need(not (action == "grip" and state.get("airborne")), "空中接住须登记 take")
        state.update(owner=owner, hand=hand)
    elif action in ("land", "put_down", "embed"):
        need(location, "缺少落点")
        need(not anchor or location == anchor, f"仍在{anchor}，不能同时位于{location}")
        need(not (action == "land" and old[0]), "仍在手中，缺少离手记录")
        if action == "put_down":
            need(old[0], "未握住就放下")
        if action != "embed":
            state.pop("hand", None)
            state.pop("owner", None)
        state.pop("airborne", None)
        state["location"] = location
    elif action in ("release", "throw"):
        need(old[0], "离手前未登记握持")
        if action == "throw":
            need(not anchor, f"仍在{anchor}，需先取回")
        state.pop("hand", None)
        state.pop("owner", None)
        if not anchor:
            state["airborne"] = True
    elif action in ("reappear", "observe", "touch"):
        if action == "reappear":
            need(state.get("visibility") in ("occluded", "offscreen"), "未登记遮挡或出画")
        if action != "touch":
            for key in ("owner", "hand", "location"):
                if key in event:
                    need(event[key] == state.get(key), f"{key} 与上次可见状态不符，需补交接或取回")
    else:
        raise ValueError(f"不支持的动作 {action}")
    state["visibility"] = "visible"
    state["last_visible"] = [event["shot_id"], event["frame"]]
    if "point" in event:
        state["point"] = event["point"]
    return state


def state_observations(root,spec):
    """Load optional evidence thumbnails without admitting an unverified file."""
    entries=rows(root,spec)
    for entry in entries:
        if entry.get("thumbnail"):
            path=local(root,entry["thumbnail"])
            need(digest(path)==entry.get("thumbnail_sha256"),"State thumbnail changed")
    return entries


def audit(root, data):
    shots = data["shots"]
    keys = [s["shot_id"] for s in shots]
    catalog = registry(root, data.get("assets", []))
    scenes = rows(root, data.get("scenes", []))
    locations = {s["scene_id"]: s for s in scenes}
    need(len(locations) == len(scenes), "场景编号重复")
    events = rows(root, data.get("events", []))
    grouped = {key: [] for key in keys}
    for e in events:
        need(e["shot_id"] in grouped, f"未列入计划的镜头 {e['shot_id']}")
        need(type(e["frame"]) is int and e["frame"] >= 0, "事件帧应为非负整数")
        grouped[e["shot_id"]].append(e)
    issues, trace, states, seen = [], [], {}, {}
    for i, shot in enumerate(shots):
        key = keys[i]

        def issue(level, cause, event=None):
            item = dict(level=level, shot_id=key, reason=cause,
                        review=keys[max(0, i-1):i+2])
            if event:
                item.update(event=event, before=dict(states.get(event["asset_id"], {})))
            issues.append(item)

        versions = {}
        for ref in shot.get("refs", []):
            try:
                x = reference(ref, catalog)
                need(versions.setdefault(x["asset_id"], x["version"]) == x["version"],
                     f"同一镜头引用冲突版本 {x['asset_id']}")
            except ValueError as exc:
                issue("error", str(exc))
        scene = locations.get(shot.get("scene_id"))
        if not scene or not all(scene.get(k) for k in ("unit", "axis", "light", "camera")):
            issue("pending", "缺场景、单位、轴线、主光或机位")
        prev = shots[i-1] if i else {}
        cut = shot.get("transition", {})
        for tag, label, types in [("axis_side", "跨轴", ("cross", "scene", "time")),
                                  ("scene_id", "换景", ("scene", "time"))]:
            if prev.get(tag) and shot.get(tag) and prev[tag] != shot[tag]:
                if not (cut.get("kind") in types and cut.get("reason")):
                    issue("pending", f"{label}未注明理由")
        if cut.get("kind") in ("scene", "time", "cross") and not cut.get("reason"):
            issue("pending", "转场缺少说明")
        if cut.get("kind") == "time" and cut.get("reason"):
            states.clear()
        for mark in ("start", "peak", "end"):
            if not shot.get("views", {}).get(mark):
                issue("pending", f"{mark} 缺少画面")
        if not grouped[key] and not shot.get("no_props"):
            issue("pending", "无连续性事件，尚未确认是否有道具")
        required = shot.get("verify_visible", [])
        need(isinstance(required, list) and all(isinstance(k, str) and k for k in required),
             "verify_visible 须为需要拍清楚的实体编号数组")
        visible = set()
        for event in sorted(grouped[key], key=lambda e: e["frame"]):
            obj = event["asset_id"]
            before = states.get(obj, {})
            record = {"event": event, "before": before}
            trace.append(record)
            try:
                need(event["frame"] < shot.get("edit_frames", float("inf")), "帧号超出当前镜长")
                need(any(k[0] == obj for k in catalog), f"未登记实体 {obj}")
                if not event.get("source"):
                    issue("pending", f"{obj} 缺少画面或场记依据", event)
                    record["accepted"] = False
                    continue
                evidence = (event["shot_id"], event["frame"], obj)
                if evidence in seen and {event["action"], seen[evidence]} & {"land", "embed", "put_down"} and (
                        {event["action"], seen[evidence]} & {"carry", "take", "hold"}):
                    raise ValueError("同一帧既留在原处又被带走，请核对实体与时刻")
                if "support" in event or "support" in before:
                    need(evidence not in seen, "同一帧合并为一条共同接触记录")
                state = advance(before, event)
                expected = shot.get("expected", {}).get(obj, {})
                for field in ("owner", "hand", "location"):
                    if field in expected and field in state:
                        need(state[field] == expected[field],
                             f"{field} 应为 {expected[field]}，记录为 {state[field]}")
                if before.get("visibility") in ("occluded", "offscreen") and state["visibility"] == "visible":
                    issue("review", f"{obj} 重现，核对上次清楚可见位置 {before.get('last_visible')}", event)
                seen[evidence] = event["action"]
                if state.get("support_visibility") == "visible":
                    visible.add(obj)
                states[obj] = state
                record.update(accepted=True, after=state)
            except ValueError as exc:
                record["accepted"] = False
                issue("error", f"{obj} {exc}", event)
        for obj in sorted(set(required) - visible):
            issue("pending", f"{obj} 缺少清楚可见的动作依据，反应镜或裁切不可替代")
    from h3continuity import summarize
    return dict(continuity=summarize(trace, shots), schema_version=1, assets=list(catalog.values()), scenes=scenes, shots=keys,
                events=trace, states=states, issues=issues, visual_review="pending")


def compare_views(root, shots, out):
    pictures = {}
    for i, shot in enumerate(shots):
        for name in ("start", "peak", "end"):
            v = shot.get("views", {}).get(name)
            if not v:
                continue
            item = frame(root, v)
            with Image.open(local(root, item["path"])) as im:
                thumb = ImageOps.contain(ImageOps.exif_transpose(im).convert("RGB"), (600, 360))
            file = f"{i:04d}-{name}.jpg"
            thumb.save(out / file, quality=90)
            pictures[str(i), name] = {**item, "preview": file}
    result = {}
    for i, s in enumerate(shots):
        strip = []
        sheet = Image.new("RGB", (5*480, 270), "#16232c")
        for col, (idx, k) in enumerate([(i-1, "end"), (i, "start"), (i, "peak"),
                                        (i, "end"), (i+1, "start")]):
            pic = pictures.get((str(idx), k))
            strip.append(pic)
            if pic:
                with Image.open(out / pic["preview"]) as src:
                    mini = ImageOps.contain(src, (476, 266))
                    sheet.paste(mini, (col*480+(480-mini.width)//2, (270-mini.height)//2))
        sheet.save(out / f"strip-{i:04d}.jpg", quality=90)
        result[s["shot_id"]] = strip
    return result


def page(title, shots, report, extra=""):
    esc = html.escape
    body = ['<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            '<style>body{background:#121f29;color:#f4f5eb;font:16px/1.65 system-ui;margin:4%}a{color:#83d9ce}'
            'article{background:#1c303d;padding:1em;margin:1em 0}section{display:grid;grid-template-columns:repeat(5,1fr);gap:6px}'
            'img,video{max-width:100%;background:#0f1820}small{display:block;color:#b8d8db}b{color:#ffce86}p{margin:.3em 0}'
            '@media(max-width:750px){section{grid-template-columns:1fr 1fr}}</style>',
            f'<title>{esc(title)}</title><h1>{esc(title)}</h1>',
            '<p>只核对已登记状态。实帧来源按清单标注，画面仍需复审。草图不能作为实际末帧。</p>', extra]
    for i, shot in enumerate(shots):
        key = shot["shot_id"]
        body.append(f'<article><h2>{esc(key)} · {esc(shot.get("title", ""))}</h2>')
        body.append(f'<p>{esc(shot.get("purpose", ""))}</p><section>')
        for label, pic in zip(("上镜落幅", "本镜起势", "动作顶点", "本镜落幅", "下镜起幅"), report["views"][key]):
            caption = "无相邻镜头或待补"
            image = ""
            if pic:
                caption = f'实帧 F{pic["index"]} · {pic["source"]}' if pic["kind"] == "actual" else "草图"
                image = f'<a href="{pic["preview"]}"><img src="{pic["preview"]}" alt="{label}"></a>'
            body.append(f'<div>{label}{image}<small>{esc(caption)}</small></div>')
        body.append(f'</section><a href="strip-{i:04d}.jpg">查看五幅对照图</a>')
        for item in report["issues"]:
            if item.get("shot_id") == key:
                event = item.get("event", {})
                pos = f' F{event["frame"]}' if event else ""
                body.append(f'<p><b>{esc(item["level"])}{pos}</b> {esc(item["reason"])}'
                            f'　{" → ".join(map(esc, item.get("review", [])))}</p>')
        for row in report.get("events", []):
            e = row["event"]
            if e["shot_id"] == key:
                fields = " · ".join(str(e.get(k, "")) for k in ("asset_id", "action", "owner", "hand", "location", "source") if e.get(k))
                mark = "记录" if row["accepted"] else "未采纳"
                body.append(f'<small>F{e["frame"]}　{mark}　{esc(fields)}</small>')
        extra = report.get("continuity", {})
        for interval in extra.get("periods", []):
            if interval["shot_id"] == key:
                summary = json.dumps(interval["observed"], ensure_ascii=False)
                limit = interval["end_exclusive"]
                label = "已登记" if interval["accepted"] else "未采纳"
                body.append(f'<p>{esc(interval["asset_id"])} F{interval["start"]} 至 '
                            f'{limit if limit is not None else "镜尾"} 前 · {label}　{esc(summary)}</p>')
        for join in extra.get("joins", []):
            if join["right"][0] == key:
                info = "，".join(join["review"]) or "未见记录冲突，待看画面"
                body.append(f'<p><b>{esc(join["left"][0])} → {esc(key)}</b> '
                            f'{esc(join["asset_id"])}　{esc(info)}</p>')
        body.append("</article>")
    return "".join(body) + "</html>"


def check(root, manifest, out):
    data = read_project(root, manifest)
    report = audit(root, data)
    out.mkdir(parents=True, exist_ok=False)
    report["views"] = compare_views(root, data["shots"], out)
    write(out/"continuity.json", report)
    (out/"index.html").write_text(page("连续性复核", data["shots"], report), encoding="utf-8")
    return report


def command(verb, func):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=[verb])
    parser.add_argument("root", type=Path)
    parser.add_argument("manifest", help="项目根目录内的相对路径")
    parser.add_argument("--out", type=Path, required=True, help="新的输出目录")
    a = parser.parse_args()
    try:
        report = func(a.root.resolve(strict=True), a.manifest, a.out)
    except (OSError, ValueError, KeyError, TypeError, AttributeError, RuntimeError) as exc:
        parser.exit(1, f"检查失败  {exc}\n")
    levels = [x["level"] for x in report["issues"]]
    print(a.out/"index.html", {name: levels.count(name) for name in ("error", "pending", "review")})
    return 2 if "error" in levels else 3 if "pending" in levels else 0


def look_changes(entry):
    """Keep appearance differences separate from a justified reverse angle."""
    result=[]
    for key,expected in entry.get("expected",{}).items():
        actual=entry.get("observed",{}).get(key)
        if expected==actual:
            continue
        if key=="screen" and {expected,actual}=={"left","right"} and entry.get("reverse_angle"):
            continue
        decision=entry.get("exceptions",{}).get(key,{})
        if decision.get("actor") and decision.get("reason") and decision.get("from")==expected and decision.get("to")==actual:
            continue
        result.append(dict(role=entry["role"],field=key,expected=expected,observed=actual))
    return result


if __name__ == "__main__":
    raise SystemExit(command("check", check))

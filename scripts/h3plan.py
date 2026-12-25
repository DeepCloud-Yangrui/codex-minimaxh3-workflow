"""Build a local director's board, space diagrams, shot dependencies and two silent animatics."""
from fractions import Fraction
from html import escape
import json
from pathlib import Path
import subprocess as sp

import h3beats
from PIL import Image, ImageDraw, ImageFont, ImageOps

from h3assets import (audit, command, compare_views, digest, frame, inside, local,
                      need, page, read_project, write)


def xy(pos):
    need(inside(pos), f"俯视图坐标应在 0 到 1 之间 {pos}")
    return round(80 + pos[0]*800), round(80 + pos[1]*400)


def diagram(scene):
    """Scene coordinates are normalized floor-plan positions, not world measurements."""
    body = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 570" '
            'style="font:17px sans-serif;fill:#ecf7f8"><rect width="960" height="570" fill="#172733"/>'
            '<defs><marker id="end" markerWidth="8" markerHeight="8" refX="6" refY="3" orient="auto">'
            '<path fill="#d6ecef" d="M0,0 L6,3 L0,6"/></marker></defs>',
            f'<text x="28" y="35">{escape(scene["scene_id"])} · 俯视示意</text>']
    for x in range(80, 881, 80):
        body.append(f'<path d="M{x},80 v400" stroke="#2a404c"/>')
    for y in range(80, 481, 40):
        body.append(f'<path d="M80,{y} h800" stroke="#2a404c"/>')

    def arrow(start, end, color, dash=""):
        x, y = xy(start)
        a, b = xy(end)
        body.append(f'<path d="M{x},{y} L{a},{b}" stroke="{color}" stroke-width="3" '
                    f'{dash} marker-end="url(#end)"/>')

    def marker(pos, label, color):
        x, y = xy(pos)
        side = 'end' if x > 740 else 'start'
        body.append(f'<circle cx="{x}" cy="{y}" r="7" fill="{color}"/>'
                    f'<text x="{x}" y="{y-14}" fill="{color}" text-anchor="{side}">{escape(label)}</text>')

    a, b = scene["axis"]
    arrow(a, b, "#f89b81", 'stroke-dasharray="8 6"')
    target = scene.get("target", [(x+y)/2 for x, y in zip(a, b)])
    for key, label, color in (("light", "主光", "#ffd365"), ("camera", "机位", "#77dbff")):
        arrow(scene[key], target, color)
        marker(scene[key], label, color)
    for key, label, color in (("fixed", "", "#efdaae"), ("entry", "出入 · ", "#b5d2fd"),
                              ("positions", "", "#76e3bc")):
        for name, pos in scene.get(key, {}).items():
            marker(pos, label+name, color)
    order = " → ".join(scene.get("occlusion", [])) or "待填"
    body.append(f'<text x="28" y="542">红色虚线为轴线　｜　近到远　{escape(order)}</text></svg>')
    return "".join(body)


def route(root, shot, previous):
    """Select only an input strategy. Never submit, redraw, or infer an approved frame."""
    inputs = dict(shot.get("inputs", {}))
    need(set(inputs) <= {"first", "last", "reference"}, "输入只支持 first、last 和 reference")
    locked = set(shot.get("locked", []))
    deps = list(shot.get("depends_on", []))
    if shot.get("continue_from"):
        key = shot["continue_from"]
        need(key in previous and key == next(reversed(previous)), "续拍必须接上一镜")
        old = previous[key].get("views", {}).get("end", {})
        need(isinstance(old, dict) and old.get("kind") == "actual" and old.get("selected") is True
             and old.get("sha256"), f"{key} 尚无带摘要的已选实际末帧")
        need(not inputs.get("first") or frame(root, inputs["first"])["sha256"] == old["sha256"],
             "指定首帧与续拍依据冲突")
        inputs["first"] = old
        locked.add("first")
        if key not in deps:
            deps.append(key)
    need(locked <= set(inputs), "缺少已锁定的输入")
    for k in locked:
        need(isinstance(inputs[k], dict) and inputs[k].get("sha256"), f"锁定 {k} 需要原始摘要")
    files = {k: frame(root, v) for k, v in inputs.items()}
    need("last" not in files or "first" in files, "仅尾图无法走现有单镜路线")
    need(not ("first" in files and "reference" in files), "已有起幅时不应再用参考图重画")
    if "first" in files:
        mode = ("existing_first_last_frame" if "last" in files else
                "existing_first_generate_last_frame" if shot.get("last_image_prompt") else
                "existing_first_frame")
        method = "复用双端图" if "last" in files else "复用首图"
        if mode == "existing_first_generate_last_frame":
            method += "并补尾图"
    else:
        need(shot.get("image_prompt"), "新画或改图缺少生图描述")
        mode = "first_last_frame" if shot.get("last_image_prompt") else "first_frame"
        method = "千问参考改图" if "reference" in files else "千问新画"
    return dict(mode=mode, method=method, inputs=files, locked=sorted(locked), depends_on=deps)


def batches(routes):
    groups = []
    done = set()
    while len(done) < len(routes):
        ready = [k for k, v in routes.items() if k not in done and set(v["depends_on"]) <= done]
        if not ready:
            break
        groups.append(ready)
        done.update(ready)
    return groups, [k for k in routes if k not in done]


def analyze(root, data, *, route_fn=route):
    shots = data["shots"]
    for shot in shots:
        if "edit_frames" not in shot and {"start", "end"} <= shot.keys():
            shot["edit_frames"] = shot["end"] - shot["start"]
        need(type(shot.get("edit_frames")) is int and shot["edit_frames"] > 0,
             f'{shot["shot_id"]} 缺少正整数成片帧数')
    preview_shots = [h3beats.three_views(s) for s in shots]
    report = audit(root, dict(data, shots=preview_shots))
    report["coverage"] = {}
    report.update(routes={}, timeline=[], director=data.get("director", {}), boards=shots)
    known = set(data.get("initial_facts", []))
    previous = {}
    cursor = 0
    for i, shot in enumerate(shots):
        key = shot["shot_id"]

        def issue(level, message):
            report["issues"].append(dict(shot_id=key, level=level, reason=message,
                                         review=report["shots"][max(0, i-1):i+2]))

        if "camera_plan" in shot:
            from h3action import compile_actions
            from h3camera import propose_shots
            from h3intent import camera_notes
            need("action" in shot,"先填写 action 再使用 camera_plan")
            camera=propose_shots(compile_actions(shot,shot["action"]),shot["camera_plan"],data.get("fps",24))
            report.setdefault("camera_plans",{})[key]=camera
            for note in camera_notes(camera):
                issue(note["level"],note["reason"])
        report["coverage"][key] = h3beats.coverage(root, shot, cursor)
        if i == 0:
            for name in ("goal", "obstacle", "turn", "result", "emotion", "focus", "color", "rhythm"):
                if not report["director"].get(name):
                    issue("pending", f"导演设计待补 {name}")
        for name in ("purpose", "scale", "camera", "gaze", "motion", "cause", "reaction", "margin"):
            if not shot.get(name):
                issue("pending", f"镜头说明待补 {name}")
        for name in ("prepare", "drive", "contact", "recover"):
            if not shot.get("action_beats", {}).get(name):
                issue("pending", f"动作阶段待补 {name}")
        for fact in shot.get("requires", []):
            if fact not in known:
                issue("error", f"前面尚未交代 {fact}")
        known.update(shot.get("establishes", []))
        if i >= 2 and shot.get("scale") and all(s.get("scale") == shot["scale"] for s in shots[i-2:i]):
            issue("review", f'连续三镜使用{shot["scale"]}，核对节奏')
        if shot.get("done_at_start"):
            issue("error", "起势已完成主要动作，请将首图前移")
        left, top, right, bottom = shot.get("crop", [0, 0, 1, 1])
        need(0 <= left < right <= 1 and 0 <= top < bottom <= 1, f"{key} 取景窗无效")
        for name, pos in shot.get("must_show_points", {}).items():
            if not inside(pos) or not (left <= pos[0] <= right and top <= pos[1] <= bottom):
                issue("error", f"关键部位 {name} 超出取景范围")
        for rule in shot.get("checks", []):
            if not rule.get("observed") or not rule.get("expected"):
                issue("pending", f'{rule["name"]} 缺实见或预期状态')
            elif rule["observed"] != rule["expected"]:
                issue("error", f'{rule["name"]} 实见「{rule["observed"]}」，预期「{rule["expected"]}」。'
                      + rule.get("basis", "请对照临近镜头"))
        proposed = shot.get("gen_frames")
        if proposed is not None and (type(proposed) is not int or not 39 <= proposed <= 345 or (proposed-5)%17):
            issue("error", "本地 FL 计划生成长度应为 39 到 345 内的 17k+5 帧")
        try:
            report["routes"][key] = route_fn(root, shot, previous)
        except (ValueError, FileNotFoundError) as exc:
            issue("error", str(exc))
        previous[key] = shot
        n = shot["edit_frames"]
        report["timeline"].append(dict(shot_id=key, start=cursor, end=cursor+n,
                                       edit_frames=n, gen_frames=proposed, gen_fps=24))
        cursor += n
    for key, reason in h3beats.protect_inputs(root, data, report["coverage"]):
        report["issues"].append(dict(shot_id=key, level="error", reason=reason))
    if "state_tracking" in data:
        from h3assets import state_observations
        from h3continuity import scene_trace
        spec=data["state_tracking"]
        evidence=state_observations(root,spec["observations"])
        track=scene_trace(spec["scene"],spec["cuts"],evidence)
        need([(s["shot_id"],s["start"],s["end"]) for s in track["cuts"]]==
             [(s["shot_id"],s["start"],s["end"]) for s in report["timeline"]],
             "Scene state shot order or frame range changed")
        report["state_tracking"]=track
        report["issues"].extend(track["issues"])
    report["frames"] = cursor
    unresolved = {i["shot_id"] for i in report["issues"] if i["level"] in ("error", "pending")}
    report["batches"], blocked = batches({k:v for k,v in report["routes"].items() if k not in unresolved})
    for key in blocked:
        report["issues"].append(dict(shot_id=key, level="error", reason="依赖缺失或存在循环"))
    report["blocked"] = sorted(unresolved | set(blocked))
    report["pilot"] = [dict(shot_id=s["shot_id"], reason=s["risk"], priority=s.get("priority", 100))
                       for s in sorted(shots, key=lambda x: x.get("priority", 100)) if s.get("risk")]
    return report


def font(size):
    for family in ("msyh.ttc", "simhei.ttf", "NotoSansCJK-Regular.ttc", "Arial Unicode.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(family, size)
        except OSError:
            pass
    return ImageFont.load_default()


def stills(root, shot, size, *, annotated=False):
    """Hold each pose exactly as planned. Never burn annotations into the clean version."""
    for pose in h3beats.sequence(shot):
        name = pose["phase"]
        canvas = Image.new("RGB", size, "#192733")
        ref = pose.get("image")
        marked = pose.get("source_kind") == "marked" or (
            h3beats.review_only(ref if isinstance(ref, dict) else {"path": ref or ""})
            and pose.get("source_kind") != "sketch")
        if ref and (annotated or not marked):
            f = frame(root, ref)
            with Image.open(local(root, f["path"])) as img:
                src = ImageOps.contain(ImageOps.exif_transpose(img).convert("RGB"), size)
                canvas.paste(src, ((size[0]-src.width)//2, (size[1]-src.height)//2))
        if shot.get("performance"):
            name = pose.get("label") or h3beats.LABELS[name]
            if not ref:
                name += " · 缺素材占位"
        yield name, pose["frames"], canvas


def video(root, report, path, annotated):
    w, h, fps = report["width"], report["height"], report["fps"]
    cmd = ["ffmpeg", "-v", "error", "-n", "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}",
           "-framerate", str(fps), "-i", "pipe:0", "-an", "-c:v", "libx264", "-threads", "2",
           "-preset", "veryfast", "-pix_fmt", "yuv420p", "-crf", "17", "-movflags", "+faststart", str(path)]
    size = max(10, min(h//25, w//41))
    face = font(size)
    cursor = 0
    with sp.Popen(cmd, stdin=sp.PIPE) as proc:
        try:
            for shot in report["boards"]:
                for name, count, im in stills(root, shot, (w, h), annotated=annotated):
                    if annotated:
                        draw = ImageDraw.Draw(im)
                        draw.rectangle((0,h-3*size,w,h), fill="#0e2231")
                        head = f'{shot["shot_id"]}  {name}  F{cursor}–{cursor+count-1}  {shot.get("scale", "")}'
                        draw.text((8,h-3*size), head, fill="#9ceada", font=face)
                        label = (shot.get("purpose") or "") + "　视线 " + (shot.get("gaze") or "待补")
                        if draw.textlength(label, font=face) > w-16:
                            while label and draw.textlength(label+"…", font=face) > w-16:
                                label = label[:-1]
                            label += "…"
                        draw.text((8,h-1.6*size), label, fill="white", font=face)
                    buf = im.tobytes()
                    for _ in range(count):
                        proc.stdin.write(buf)
                    cursor += count
        finally:
            proc.stdin.close()
    if proc.returncode:
        raise RuntimeError(f"预演编码失败 {path.name}")
    streams = json.loads(sp.check_output(["ffprobe", "-v", "error", "-count_frames", "-show_streams",
                                          "-of", "json", str(path)]))["streams"]
    need(len(streams) == 1 and streams[0]["codec_type"] == "video" and
         int(streams[0]["nb_read_frames"]) == cursor == report["frames"]
         and (streams[0]["width"], streams[0]["height"]) == (w, h)
         and Fraction(streams[0]["avg_frame_rate"]) == fps, f"预演规格不符 {path.name}")
    return dict(path=path.name, sha256=digest(path), frames=cursor, fps=fps, duration=cursor/fps)


def preview(root, manifest, out):
    data = read_project(root, manifest)
    report = analyze(root, data)
    for name, default, low, high in (("width", 1280, 64, 4096), ("height", 720, 64, 4096), ("fps", 24, 1, 120)):
        n = data.get(name, default)
        need(type(n) is int and low <= n <= high and (name == "fps" or n%2 == 0), f"{name} 无效")
        report[name] = n
    out.mkdir(parents=True, exist_ok=False)
    report["views"] = compare_views(root, [h3beats.three_views(s) for s in data["shots"]], out)
    write(out/"coverage.json", report["coverage"])
    intro = ['<p><a href="coverage.json">动作覆盖与选择</a>　<a href="plan.json">分镜与来源</a>　<a href="schedule.json">试拍与依赖顺序</a></p>']
    for label, key in zip(("目标","阻力","转折","结果","情绪","视觉","色彩","节奏"),
                          ("goal","obstacle","turn","result","emotion","focus","color","rhythm")):
        intro.append(f'<p><b>{label}</b>　{escape(str(report["director"].get(key,"待补")))}</p>')
    for i, scene in enumerate(report["scenes"]):
        name = f"scene-{i:03d}.svg"
        if not all(scene.get(s) for s in ("axis", "light", "camera")):
            continue
        (out/name).write_text(diagram(scene), encoding="utf-8")
        intro.append(f'<img width="720" src="{name}" alt="场景俯视图">')
    report["videos"] = {}
    for kind, label in [("clean", "干净预演"), ("notes", "注释预演")]:
        movie = f"preview-{kind}.mp4"
        report["videos"][kind] = video(root, report, out/movie, kind=="notes")
        intro.append(f'<h2>{label}</h2><video src="{movie}" controls preload="metadata" width="800"></video>')
    intro.append(h3beats.summary(report["coverage"]))
    intro.append("<h2>优先试拍</h2>")
    for pilot in report["pilot"]:
        intro.append(f'<p>{escape(pilot["shot_id"])}　{escape(pilot["reason"])}</p>')
    intro.append("<h2>修订对照</h2>")
    for shot in data["shots"]:
        for rule in shot.get("checks", []):
            if "before" in rule and "after" in rule:
                pair = []
                for k in ("before", "after"):
                    item = frame(root, rule[k])
                    file = f"revision-{len(intro)}-{k}.jpg"
                    with Image.open(local(root, item["path"])) as im:
                        ImageOps.contain(im.convert("RGB"), (960, 540)).save(out/file, quality=92)
                    pair.append(f'<img src="{file}" style="width:48%" alt="{k}">')
                intro.append(f'<p><b>{escape(shot["shot_id"])} · {escape(rule["name"])}</b>　'
                             f'{escape(rule.get("basis", ""))}</p><p>左为原画面，右为修订参考</p>'+"".join(pair))
    report["planning_only"] = True
    write(out/"plan.json", report)
    write(out/"schedule.json", {k: report[k] for k in ("pilot", "routes", "batches", "blocked", "issues", "planning_only")})
    (out/"index.html").write_text(page("导演预演 · 待审", data["shots"], report, "".join(intro)), encoding="utf-8")
    return report


def dynamic_preview(spec, out):
    """Render an explicitly requested local motion rehearsal, leaving stills intact."""
    from h3animatic import render_animatic, export
    report = render_animatic(**spec)
    export(report, out)
    return report


if __name__ == "__main__":
    raise SystemExit(command("preview", preview))

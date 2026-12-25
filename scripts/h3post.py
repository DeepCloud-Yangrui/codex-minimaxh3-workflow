"""Offline H3 finishing. Input pictures stay immutable. All time ranges are [start, end)."""
import argparse
from fractions import Fraction
import hashlib
import json
import math
from pathlib import Path
import re
import subprocess
import sys


def require(condition, message):
    if not condition:
        raise ValueError(message)


def integer(value, name, low=0, high=None):
    require(type(value) is int and value >= low and (high is None or value <= high), f"{name}: {value!r}")
    return value


def numeric(value, name, low, high):
    require(type(value) in (int, float) and math.isfinite(value) and low <= value <= high,
            f"{name}: expected {low}..{high}")
    return value


def read(path):
    return Path(path).read_text(encoding="utf-8-sig")


def load(path):
    return json.loads(read(path))


def save(path, value):
    with path.open("x", encoding="utf-8") as f:
        json.dump(value, f, ensure_ascii=False, indent=2, allow_nan=False)


def sha(path):
    h = hashlib.sha256()
    with Path(path).open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def run(*args, cwd=None):
    p = subprocess.run(list(map(str, args)), cwd=cwd, stdin=subprocess.DEVNULL,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    log = p.stderr.decode("utf-8", "replace")
    if p.returncode:
        raise ValueError(f"{args[0]} failed: {log[-1600:]}")
    return p.stdout, log


def ff(*args, cwd=None, level="error"):
    return run("ffmpeg", "-nostdin", "-n", "-hide_banner", "-v", level, "-xerror", *args, cwd=cwd)


def local(path):
    name = str(path)
    require(not name.startswith(("//", "\\\\")) and "://" not in name, "Use local materials")
    p = Path(path).resolve(strict=True)
    require(p.is_file() and not str(p).startswith(("//", "\\\\")), f"Not a local file: {p}")
    return p


def source(path):
    return ["-protocol_whitelist", "file,pipe", "-i", local(path)]


def streams(path):
    raw, _ = run("ffprobe", "-v", "error", "-count_frames", "-show_streams", "-of", "json", *source(path))
    return json.loads(raw)["streams"]


def video_hash(path):
    data, _ = ff(*source(path), "-map", "0:v:0", "-c:v", "copy", "-f", "hash", "-")
    return data.decode().strip().split("=")[-1]


def sync_audit(events, fps, frames):
    """Manual observations are sample offsets from the first delivered video frame."""
    thirds, checks = set(), []
    for i, e in enumerate(events, 1):
        f = integer(e["frame"], f"sync event {i}", 0, frames - 1)
        samples = integer(e["measured_sample"], "measured_sample")
        offset = e.get("creative_offset_samples",0)
        require(type(offset) is int and (not offset or isinstance(e.get("offset_reason"),str)
                                        and e["offset_reason"].strip()), "Creative offset needs a reason")
        delta = Fraction((samples-offset) * fps, 48000) - f
        require(abs(delta) <= 1, f"sync event {i}: drift {float(delta):.3f} frames")
        thirds.add(3 * f // frames)
        checks.append({"frame": f, "drift_frames": float(delta)})
    return {"status": "checked" if thirds == {0, 1, 2} else "pending",
            "listening_status": "unverified", "checks": checks}


def check(movie, *, av=False, expected=None, reference=None, events=None, target=-16):
    path = local(movie)
    info = streams(path)
    v = [s for s in info if s["codec_type"] == "video"]
    a = [s for s in info if s["codec_type"] == "audio"]
    require(len(info) == 1 + int(av) and len(v) == 1 and len(a) == int(av),
            "Expected one picture stream and " + ("one audio stream" if av else "zero audio streams"))
    v = v[0]
    fps = Fraction(v["avg_frame_rate"])
    require(fps in (24, 30) and Fraction(v["r_frame_rate"]) == fps, "Expected 24/30 fps CFR")
    fps, n = int(fps), int(v["nb_read_frames"])
    require(n > 0, "No video frames")
    result = dict(frames=n, fps=fps, width=v["width"], height=v["height"], pix_fmt=v["pix_fmt"],
                  audio_streams=len(a), sha256=sha(path), file=path.name)
    if expected is not None:
        for k in ("width", "height", "fps", "frames"):
            require(expected[k] == result[k], f"Changed {k} for {path.name}")
    if reference:
        master = check(reference)
        require(all(master[k] == result[k] for k in ("width", "height", "fps", "frames")),
                "Picture metadata differs from silent master")
        result["video_sha256"] = video_hash(path)
        require(result["video_sha256"] == video_hash(reference), "Compressed picture changed")
    if av:
        a = a[0]
        require(a["channels"] == 2 and int(a["sample_rate"]) == 48000, "Expected stereo at 48 kHz")
        require(abs(float(a["duration"]) - n / fps) <= 1 / fps + 1e-6, "Audio duration differs by >1 frame")
        require(abs(float(a.get("start_time", 0)) - float(v.get("start_time", 0))) <= 1/fps,
                "Audio/video stream start differs by >1 frame")
        _, log = ff(*source(path), "-vn", "-af", "ebur128=peak=true", "-f", "null", "-", level="info")
        block = log.rsplit("Summary:", 1)[-1]
        loud = re.search(r"\bI:\s+([-\d.]+|-inf) LUFS", block)
        peak = re.search(r"\bPeak:\s+([-\d.]+|-inf) dB", block)
        require(loud and peak, "No integrated loudness or true peak measurement")
        lu, db = float(loud[1]), float(peak[1])
        require(db < 0, f"True peak {db} dBTP: check for clipping")
        target = numeric(target, "reference_lufs", -70, 0)
        result.update(channels=2, sample_rate=48000, audio_seconds=float(a["duration"]),
                      integrated_lufs=lu if math.isfinite(lu) else None, reference_lufs=target,
                      loudness_warning=abs(lu - target) > 2, true_peak_dbtp=db if math.isfinite(db) else None)
        if events is not None:
            require(events["sha256"] == result["sha256"], "Sync evidence belongs to another delivery")
        result["sync"] = sync_audit(events["events"] if events else [], fps, n)
        # A silent transport test cannot prove audible event alignment.
        if not math.isfinite(db):
            result["sync"]["status"] = "unverified_silence"
    return result


def span(entry, label, count):
    a = integer(entry["start"], label + " start", 0, count - 1)
    b = integer(entry["end"], label + " end", a + 1, count)
    return a, b


def times(frame, fps, scale):
    # A rounded-up ASS timestamp can delay a cue by one frame.
    s, part = divmod(frame * scale // fps, scale)
    if scale == 100:
        return f"{s//3600}:{s//60%60:02}:{s%60:02}.{part:02}"
    return f"{s//3600:02}:{s//60%60:02}:{s%60:02},{part:03}"


def captions(plan, picture, warnings):
    from PIL import ImageFont
    w, h, fps, n = (picture[k] for k in ("width", "height", "fps", "frames"))
    size = integer(plan.get("font_size", max(12, h//17)), "font_size", 6, h//3)
    font = plan.get("font", "msyh.ttc")
    require(Path(font).name == font and "/" not in font and "\\" not in font,
            "Use the file name of a locally installed font")
    for f in dict.fromkeys([font, "msyh.ttc", "DejaVuSans.ttf", "Arial.ttf"]):
        try:
            face = ImageFont.truetype(f, size)
            if f != font:
                warnings.append(f"字体缺失 {font}，改用 {f}，请复查字形")
            break
        except OSError:
            continue
    else:
        raise ValueError("字体缺失。请提供已安装的本机字体文件")
    family = face.getname()[0]
    require(not re.search(r"[,\r\n{}\\]", family), "Unsafe ASS font name")
    x, y = math.ceil(w*.08), math.ceil(h*.08)
    ass = [
        "[Script Info]", "ScriptType: v4.00+", f"PlayResX: {w}", f"PlayResY: {h}", "WrapStyle: 2",
        "[V4+ Styles]",
        "Format: Name,Fontname,Fontsize,PrimaryColour,SecondaryColour,OutlineColour,BackColour,"
        "Bold,Italic,Underline,StrikeOut,ScaleX,ScaleY,Spacing,Angle,BorderStyle,Outline,Shadow,"
        "Alignment,MarginL,MarginR,MarginV,Encoding",
        f"Style: Main,{family},{size},&H00FFFFFF,&H00FFFFFF,&H00101010,&H90000000,"
        f"0,0,0,0,100,100,0,0,1,1,0,2,{x},{x},{y},1",
        "[Events]", "Format: Layer,Start,End,Style,Name,MarginL,MarginR,MarginV,Effect,Text",
    ]
    faces = []
    for i, f in enumerate(plan.get("face_boxes", []), 1):
        a, b = span(f, f"face {i}", n)
        l, top, r, bottom = f["xyxy"]
        require(0 <= l < r <= w and 0 <= top < bottom <= h, f"face {i}: invalid rectangle")
        faces.append((a, b, l, top, r, bottom))
    srt = []
    last = 0
    for i, cue in enumerate(plan.get("captions", []), 1):
        label = f"字幕第 {i} 行"
        a, b = span(cue, label, n)
        require(a >= last, label + " 重叠或时间乱序")
        last = b
        text = cue["text"].strip()
        require(text and not re.search(r"[{}\\\r\x00]|<[^>]+>", text), label + " 只接受纯文本")
        lines = text.split("\n")
        require(len(lines) <= 2 and all(s.strip() for s in lines), label + " 需重新断句")
        width = max(face.getlength(s) for s in lines)
        height = size * 1.45 * len(lines)
        require(width + 4 <= w - 2*x and height <= h - 2*y, label + " 超出字幕安全区")
        if len(text) > (b-a)/fps * plan.get("max_chars_per_second", 12):
            warnings.append(label + " 阅读时间偏短，建议断句")
        if not any(af <= a and bf >= b for af, bf, *_ in faces):
            warnings.append(label + " 缺少覆盖整个字幕时段的人脸框，请人工检查")
        for af, bf, l, top, r, bottom in faces:
            if a < bf and af < b and l < (w+width)/2 and r > (w-width)/2 and top < h-y and bottom > h-y-height:
                warnings.append(label + " 可能遮挡人脸")
                break
        srt.append(f"{i}\n{times(a,fps,1000)} --> {times(b,fps,1000)}\n{text}\n")
        ass.append(f"Dialogue: 0,{times(a,fps,100)},{times(b,fps,100)},Main,,0,0,0,," + r"\N".join(lines))
    return "\n".join(srt) + "\n", "\n".join(ass) + "\n"


def grade_filters(plan, n):
    filters, edges = [], set()
    last = 0
    for i, item in enumerate(plan.get("grades", []), 1):
        label = f"grade {i}"
        a, b = span(item, label, n)
        require(last <= a, label + " overlaps another grade")
        require(any(k in item for k in ("exposure", "kelvin", "saturation")), label + " has no adjustment")
        last = b
        enabled = f":enable='between(n,{a},{b-1})'"
        edges.update({a, b})
        if "exposure" in item:
            ev = numeric(item["exposure"], label, -3, 3)
            filters.append(f"exposure=exposure={ev}" + enabled)
        if "kelvin" in item:
            k = numeric(item["kelvin"], label, 1000, 40000)
            filters.append(f"colortemperature=temperature={k}" + enabled)
        if "saturation" in item:
            sat = numeric(item["saturation"], label, 0, 3)
            filters.append(f"eq=saturation={sat}" + enabled)
    return filters, edges


def grade(path, stage, picture, filters, grades):
    """Keep ungraded frames off the filter chain, including implicit RGB conversions."""
    pixel = picture["pix_fmt"]
    work = "gbrp" if pixel in ("gbrp", "bgr0", "rgb24", "bgr24") else pixel
    require(re.fullmatch("[a-z0-9]+", work), "Unsupported pixel format")
    intervals = [(g["start"], g["end"]) for g in grades]
    active = "+".join(f"between(n,{a},{b-1})" for a, b in intervals)
    graph = (f"[0:v]format={work},split[original][work];[work]{','.join(filters)},format={work}[graded];"
             f"[original][graded]blend=all_expr=B:enable='{active}'[out]")
    ff(*source(path), "-filter_complex", graph, "-map", "[out]", "-an", "-c:v", "ffv1", stage)

    def hashes(movie):
        data, _ = ff(*source(movie), "-an", "-pix_fmt", work, "-fps_mode", "passthrough", "-f", "framehash", "-")
        return [line.split(b",")[-1] for line in data.splitlines() if line.startswith(b"0,")]

    before, after = hashes(path), hashes(stage)
    require(len(before) == len(after) == picture["frames"], "Grade changed frame count")
    checked = 0
    for i, (a, b) in enumerate(zip(before, after)):
        if not any(start <= i < end for start, end in intervals):
            require(a == b, f"Grade changed unselected frame {i}")
            checked += 1
    return checked


def sample_frames(path, indices, out):
    """Small visual witnesses for cut, flash, face and caption checks."""
    n = len(indices)
    if not n:
        return []
    from PIL import Image, ImageStat
    expr = "+".join(f"eq(n,{i})" for i in sorted(indices))
    raw, _ = ff(*source(path), "-an", "-vf",
                f"select='{expr}',scale=384:216:force_original_aspect_ratio=decrease,pad=384:216:(ow-iw)/2:(oh-ih)/2",
                "-fps_mode", "passthrough", "-pix_fmt", "rgb24", "-f", "rawvideo", "-")
    stride = 384*216*3
    require(len(raw) == n*stride, "Review frame count differs")
    out.mkdir()
    rows = []
    for i, f in enumerate(sorted(indices)):
        im = Image.frombytes("RGB", (384, 216), raw[i*stride:(i+1)*stride])
        im.save(out / f"F{f:06}.png")
        rows.append({"frame": f, "mean_luma_with_padding": round(ImageStat.Stat(im.convert("L")).mean[0], 2)})
    return rows


def tracks(plan, base, picture):
    missing, ready = [], []
    fps, n = picture["fps"], picture["frames"]
    for i, item in enumerate(plan.get("tracks", []), 1):
        label = f"音轨 {i}"
        a, b = span(item, label, n)
        role = item["kind"]
        require(role in ("dialogue", "ambience", "foley", "music"), label + " 类型错误")
        name = item.get("file")
        if not name or not (item.get("authorized") is True and str(item.get("license") or "").strip()):
            missing.append({"track": i, "kind": role, "reason": "缺少文件或授权依据"})
            continue
        require(not Path(name).is_absolute() and not Path(name).drive and ".." not in Path(name).parts,
                label + " 只接受工程目录中的相对路径")
        path = (base/name).resolve()
        require(path.is_relative_to(base), label + " 路径越界")
        if not path.is_file():
            missing.append({"track": i, "kind": role, "reason": "文件缺失"})
            continue
        require(path.suffix.lower() in (".wav", ".flac", ".m4a", ".mp3", ".aac", ".ogg", ".opus"),
                label + " 仅接受本地独立音频")
        sound = streams(path)
        require(len(sound) == 1 and sound[0]["codec_type"] == "audio", label + " 必须为纯音频")
        offset = integer(item.get("offset_samples", 0), label)
        samples = (b-a)*48000//fps
        require(float(sound[0]["duration"])*48000 + 1 >= offset+samples, label + " 源文件长度不足")
        gain = numeric(item.get("gain_db", 0), label, -120, 24)
        fi = integer(item.get("fade_in", 0), label, 0, b-a)
        fo = integer(item.get("fade_out", 0), label, 0, b-a-fi)
        digest = sha(path)
        require(item.get("sha256", digest) == digest, label + " 已换素材")
        chain = (f"aresample=48000,aformat=channel_layouts=stereo,atrim=start_sample={offset}:"
                 f"end_sample={offset+samples},asetpts=PTS-STARTPTS,volume={gain}dB")
        if fi:
            chain += f",afade=t=in:ss=0:ns={fi*48000//fps}"
        if fo:
            length = fo*48000//fps
            chain += f",afade=t=out:ss={samples-length}:ns={length}"
        chain += f",adelay={a*48000//fps}S:all=1"
        ready.append((path, chain, {"track": i, "kind": role, "sha256": digest}))
    return ready, missing


def mix(silent, take, ready, count, fps):
    args, chains, labels = [], [], []
    for i, (path, chain, _) in enumerate(ready, 1):
        args.extend(source(path))
        chains.append(f"[{i}:a]{chain}[s{i}]")
        labels.append(f"[s{i}]")
    chains.append("".join(labels) + f"amix=inputs={len(ready)}:normalize=0,"
                  f"apad=whole_len={count*48000//fps},atrim=end_sample={count*48000//fps}[audio]")
    ff(*source(silent), *args, "-filter_complex", ";".join(chains), "-map", "0:v", "-map", "[audio]",
       "-c:v", "copy", "-c:a", "aac", "-ar", 48000, "-ac", 2, "-b:a", "192k", take)


def activity(path, chain):
    """Ranges of nonzero samples in the positioned stem. Never infer which sound was heard."""
    raw,_ = ff(*source(path), "-vn", "-af", chain, "-ar", "48000", "-ac", "2", "-f", "s16le", "-")
    windows = []
    for left in range(0,len(raw),4*240):
        part = raw[left:left+4*240]
        if part == bytes(len(part)):
            continue
        a,b = left//4, (left+len(part))//4
        if windows and windows[-1][1]==a:
            windows[-1][1] = b
        else:
            windows.append([a,b])
    return windows


def render(movie, planfile, out):
    path, planfile = local(movie), local(planfile)
    plan = load(planfile)
    picture = check(path)
    require(plan["picture_sha256"] == picture["sha256"], "Picture changed, review the post plan again")
    n, fps = picture["frames"], picture["fps"]
    warnings = []
    filters, edges = grade_filters(plan, n)
    edges.update(integer(f, "cut", 0, n) for f in plan.get("cuts", []))
    indices = {0, n//2, n-1} | {j for i in edges for j in (i-1, i) if 0 <= j < n}
    if plan.get("captions"):
        srt, ass = captions(plan, picture, warnings)
        for cue in plan["captions"]:
            indices.update((cue["start"], cue["end"]-1))
    ready, missing = tracks(plan, planfile.parent, picture)
    out = Path(out).resolve()
    out.mkdir(parents=True, exist_ok=False)
    save(out/"post.json", plan)
    data = dict(schema_version=1, input=picture, native_size=plan.get("native_size", "unknown"),
                plan_sha256=sha(planfile), visual_review="pending", warnings=warnings,
                audio_inputs=[x[2] for x in ready], missing_tracks=missing, audio_status="not_requested")
    save(out/"missing.json", missing)
    silent, stage = out/"silent.mp4", path
    if filters:
        stage = out/"graded.mkv"
        data["ungraded_verified"] = grade(path, stage, picture, filters, plan["grades"])
        data["graded"] = check(stage, expected=picture)
        data["before"] = sample_frames(path, indices, out/"before")
    codec = ["-c:v", "libx264", "-crf", "15", "-pix_fmt", "yuv420p"]
    if stage == path and path.suffix.lower() == ".mp4":
        import shutil
        shutil.copyfile(path, silent)
    else:
        ff(*source(stage), "-an", *codec, silent)
    data["silent"] = check(silent, expected=picture)
    data["after"] = sample_frames(silent, indices, out/"after")
    if plan.get("captions"):
        (out/"captions.srt").write_text(srt, encoding="utf-8-sig")
        (out/"captions.ass").write_text(ass, encoding="utf-8")
        if plan.get("burn") is True:
            burned = out/"subtitled.mp4"
            _, log = ff(*source(stage), "-an", "-vf", "ass=captions.ass", *codec,
                        burned, cwd=out, level="info")
            (out/"burn.log").write_text(log, encoding="utf-8")
            if re.search("glyph .*not found|failed to find.*font|fontselect: failed", log, re.I):
                warnings.append("烧录时字形缺失或替换，检查 burn.log")
            data["subtitled"] = check(burned, expected=picture)
            data["subtitle_review"] = sample_frames(burned, indices, out/"subtitles")
    if missing:
        data["audio_status"] = "incomplete"
    elif ready:
        candidate = out/"av_candidate.mp4"
        data['av_picture'] = 'subtitled' if plan.get('burn') and plan.get('captions') else 'silent'
        source_picture = burned if data['av_picture']=='subtitled' else silent
        for audio_path,chain,entry in ready:
            entry["active_windows"] = activity(audio_path,chain)
            require(sha(audio_path)==entry["sha256"],"Changed stem while checking audio")
        mix(source_picture, candidate, ready, n, fps)
        require(all(sha(p)==r["sha256"] for p,_,r in ready), "Changed stem while mixing")
        data["av"] = check(candidate, av=True, reference=source_picture, expected=picture,
                           target=plan.get("reference_lufs", -16))
        data["audio_status"] = data["av"]["sync"]["status"]
    save(out/"post-report.json", data)
    from h3delivery import create_manifest
    create_manifest(out,data)
    return data


def affected(plan, first, delta, fps=None):
    integer(first, "from frame")
    require(type(delta) is int and delta != 0, "Need a nonzero integer frame delta")
    result = []
    fps = fps if fps is not None else plan.get("fps")
    require(fps is None or type(fps) is int and fps in (24,30),"Expected 24/30 fps")
    left = first+min(delta,0)
    require(left>=0,"Deletion begins before the picture")
    for group in ("captions","tracks","grades","face_boxes","cuts","events"):
        for i,item in enumerate(plan.get(group,[]),1):
            point = group in ("cuts","events")
            if point:
                a = item["frame"] if isinstance(item,dict) else item
                b = a+1
            else:
                a,b = item["start"],item["end"]
            if b<=left:
                continue
            slide = a>=first
            row = dict(group=group,line=i,delta=delta,action="shift/review" if slide else "resize/review",
                       old=a if point else [a,b],proposed=None)
            if slide:
                row["proposed"] = a+delta if point else [a+delta,b+delta]
                if fps:
                    row.update(shift_seconds=delta/fps,shift_samples=delta*48000//fps)
            elif a>=left and b<=first:
                row["action"] = "removed/review"
            if group=="events" and isinstance(item,dict):
                row["event_id"] = item.get("event_id")
                row["track"] = item.get("track")
            result.append(row)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="cmd", required=True)
    audit = actions.add_parser("check")
    audit.add_argument("movie")
    audit.add_argument("--av", action="store_true")
    audit.add_argument("--reference")
    audit.add_argument("--events")
    audit.add_argument("--target", type=float, default=-16)
    build = actions.add_parser("render")
    build.add_argument("movie")
    build.add_argument("plan")
    build.add_argument("--out", required=True)
    diff = actions.add_parser("affected")
    diff.add_argument("plan")
    diff.add_argument("--from-frame", type=int, required=True)
    diff.add_argument("--delta", type=int, required=True)
    diff.add_argument("--fps", type=int, choices=(24,30))
    args = parser.parse_args()
    if args.cmd == "check":
        require(not args.events or args.av, "Use --av with sync events")
        data = check(args.movie, av=args.av, reference=args.reference,
                     events=load(args.events) if args.events else None, target=args.target)
    elif args.cmd == "render":
        data = render(args.movie, args.plan, args.out)
    else:
        data = affected(load(args.plan), args.from_frame, args.delta, args.fps)
    print(json.dumps(data, ensure_ascii=False, indent=2, allow_nan=False))


def sample_window(start, stop, fps):
    """Translate a visible interval into 48 kHz samples. Round each endpoint once."""
    require(type(fps) is int and fps in (24,30) and type(start) is int and type(stop) is int
            and 0 <= start < stop, 'Expected a nonempty frame interval')
    return [round(Fraction(n*48000, fps)) for n in (start,stop)]


if __name__ == "__main__":
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError, ZeroDivisionError) as err:
        sys.exit(f"h3post: {err}")
